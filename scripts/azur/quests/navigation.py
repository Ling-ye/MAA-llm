"""Use a tracked quest's own map pin and registered minimap for short field approaches."""

import json
import hashlib
import math
import random
import re
from pathlib import Path
import time

import cv2
import numpy as np
from PIL import Image

from azur.flight import climb, descend, dismount
from azur_flight_scan import SCENES
from azur_map import Atlas, NAV
from azur_navigation import NavigationResult, map_fit, minimap_position


QUEST_TELEPORT_DISTANCE_M = 200
MIN_QUEST_TELEPORT_SAVING_M = 10

FLIGHT_RECOVERY_CLIMBS = (2.0, 3.0, 4.0)
QUEST_ARRIVAL_DESCENTS = (0.7, 1.0, 1.3)


def ground_recovery(client, frame, stalls, distance):
    """One pulse per observed stall. Re-localize before advancing to the next one."""
    from azur_cloud import observed_hud
    if stalls not in (2, 3, 4) or distance <= 2:
        return False
    hud = observed_hud(frame)
    if not hud.get("in_world_hud") or any(hud.get(k) for k in (
            "in_combat", "is_flying", "loading", "hazard_vignette", "confirm_dialog")):
        return False
    from azur.takeoff import mount_mode
    if mount_mode(frame) != "on_foot":
        return False
    # A backward diagonal moves about 135 degrees off the blocked route.
    keys = {2: ["w", "space"], 3: ["w", "d", "space"], 4: ["s", "a"]}[stalls]
    client.check()
    if not client.backend.hold_keys(keys, min(distance / 12, .6 if stalls < 4 else 1.1), gw=client.window):
        raise RuntimeError("Quest obstacle recovery movement was not delivered")
    return True


def flight_climb_seconds(stalls):
    """Increase clearance on consecutive failed attempts, not on normal flight."""
    i = stalls - 2
    return FLIGHT_RECOVERY_CLIMBS[i] if 0 <= i < len(FLIGHT_RECOVERY_CLIMBS) else None


def try_quest_takeoff(client, frame):
    """Only attempt takeoff on a verified safe, grounded mount."""
    from azur.takeoff import mount_mode

    if mount_mode(frame) != "grounded_mount":
        return False
    client.quest_landing_due = True
    client.check()
    if not client.backend.hold_keys(["space"], 0.8, gw=client.window):
        raise RuntimeError("Quest takeoff input was not delivered")
    return True


def descend_at_quest(client, attempts, objective):
    """Lower altitude first; dismount only as a bounded, near-pin fallback."""
    i = attempts.get(objective, 0)
    client.check()
    if i < len(QUEST_ARRIVAL_DESCENTS):
        descend(client, QUEST_ARRIVAL_DESCENTS[i])
        attempts[objective] = i + 1
        return "descended"
    if i == len(QUEST_ARRIVAL_DESCENTS):
        dismount(client)
        attempts[objective] = i + 1
        return "dismounted"
    return None


def finish_quest_landing(client, attempts, objective):
    """A changing camera can hide the near marker during descent. Keep observing mount state."""
    from azur.flight import flight_mode

    dismounted = False
    for _ in range(len(QUEST_ARRIVAL_DESCENTS)+4):
        frame=client.frame()
        mode=flight_mode(frame)
        if mode=="on_foot":
            client.quest_landing_due=False
            return True
        if dismounted:
            # Cloud frames may still show the mount after T. Never toggle it back on.
            time.sleep(.35)
            continue
        if mode=="grounded_mount":
            dismount(client)
            dismounted = True
        elif mode=="flying":
            action = descend_at_quest(client,attempts,objective)
            if not action:
                return False
            dismounted = action == "dismounted"
        else:
            return False
        time.sleep(.35)
    return False


def closer_quest_waypoints(nodes, map_id, target, distance_m, scale, excluded=None):
    """Keep only same-map landings with a meaningful saving over walking."""
    if distance_m <= QUEST_TELEPORT_DISTANCE_M:
        return []
    return [
        n for n in nodes
        if n["ArrivalMapId"] == map_id and n["Name"] != excluded
        and math.dist(target, (n["LandingX"], n["LandingY"])) / scale
        <= distance_m - MIN_QUEST_TELEPORT_SAVING_M
    ]


def field_range_candidates(atlas, samples, scale):
    """Choose a waypoint only when all positions consistent with the HUD ranges agree.
    Range geometry is for travel planning only; arrival still needs a live quest marker.
    """
    if len(samples)<2:
        return []
    latest=samples[-1]
    base=max(samples[:-1],key=lambda r:math.dist(r["xy"],latest["xy"]))
    start=np.asarray(base["xy"],dtype=float)
    leg=np.asarray(latest["xy"],dtype=float)-start
    length=float(np.linalg.norm(leg))
    if length<60*scale:
        return []
    r1,r2=base["meters"]*scale,latest["meters"]*scale
    along=(r1*r1-r2*r2+length*length)/(2*length)
    height_squared=r1*r1-along*along
    if height_squared<0:
        return []
    unit=leg/length
    cross=np.array([-unit[1],unit[0]])*math.sqrt(height_squared)
    centers=[start+along*unit+offset for offset in (cross,-cross)]
    possible=[c for c in centers if 0<=c[0]<atlas.map["Width"] and 0<=c[1]<atlas.map["Height"]
              and all(abs(math.dist(c,s["xy"])/scale-s["meters"])<=8 for s in samples)]
    return possible


def waypoint_from_field_ranges(atlas,samples,scale):
    if not samples or samples[-1]["meters"]<=QUEST_TELEPORT_DISTANCE_M:
        return None
    possible=field_range_candidates(atlas,samples,scale)
    if not possible:
        return None
    latest=samples[-1]
    nodes=[n for n in atlas.map["Teleports"] if n["ArrivalMapId"]==atlas.map["Id"]
           and n["Name"].endswith(("星脉节点","简易节点"))]
    if not nodes:
        return None
    choices=[min(nodes,key=lambda n:math.dist(c,(n["LandingX"],n["LandingY"]))) for c in possible]
    if len({n["Id"] for n in choices})!=1:
        return None
    node=choices[0]
    if max(math.dist(c,(node["LandingX"],node["LandingY"]))/scale for c in possible)>latest["meters"]-80:
        return None
    return node


def observe_range_route(client, frame, map_id, route, meters):
    from azur_cloud import field
    from azur_navigation import position, travel_to_node, WaypointUnavailable
    samples=route.setdefault("samples",[])
    previous=route.get("last_attempt_m")
    if previous is not None and abs(previous-meters)<55:
        return False
    route["last_attempt_m"]=meters
    atlas=Atlas(NAV,map_id)
    scale=SCENES[map_id].atlas_size/(SCENES[map_id].east-SCENES[map_id].west)
    fix=minimap_position(atlas,frame,near=None)
    if fix is not None and fix[1]>=15:
        xy,q=fix[0].tolist(),fix[1]
    else:
        from azur_cloud import ScreenTimeout
        try:
            xy,q=position(client,atlas,end_species_tracking=True)
        except ScreenTimeout:
            field(client)
            return False
        field(client)
    if q<15:
        return False
    samples.append({"xy":list(map(float,xy)),"meters":meters,"inliers":int(q)})
    node=waypoint_from_field_ranges(atlas,samples,scale)
    if not node or node["Id"] in route.setdefault("tried",[]):
        return False
    route["tried"].append(node["Id"])
    possible=field_range_candidates(atlas,samples,scale)
    if len(samples)>=3 and len(possible)==1:
        route["approach_xy"]=possible[0].tolist()
    try:
        route["landing"]=travel_to_node(client,atlas,node)
    except WaypointUnavailable:
        field(client)
        return False
    field(client)
    return True


def centered_quest_pin(hsv, *, dimmed=False):
    # The quest drawer dims the map before the selected pin animation ends.
    minimum = (87, 75, 47) if dimmed else (83, 100, 125)
    mask = cv2.inRange(hsv, minimum, (129, 255, 255))
    _, _, boxes, _ = cv2.connectedComponentsWithStats(mask)
    return sum(
        18 <= w <= (34 if dimmed else 65)
        and 20 <= h <= (34 if dimmed else 65)
        and l < 38 < l + w and t < 38 < t + h
        and abs(l + w / 2 - 38) < (5 if dimmed else 10)
        and abs(t + h / 2 - 38) < (5 if dimmed else 10)
        and (not dimmed or n >= w * h * 0.35)
        for l, t, w, h, n in boxes[1:]
    ) == 1


def map_pin(map_file, title, goal, allow_player_overlap=False):
    words = json.loads(map_file.read_text("utf8"))
    right = [r for r in words if r["at"][0] > 860]
    if not {title, "任务目标", "取消追踪"} <= {r["text"] for r in right}:
        return None
    label_y = next(r["at"][1] for r in right if r["text"] == "任务目标")
    target_rows = [
        re.sub(
            r"[（(]在\d{1,2}点到\d{1,2}点继续[）)]$",
            "",
            re.sub(r"^[^\u4e00-\u9fff]+", "", r["text"]).replace("〇", "", 1),
        )
        for r in right
        if label_y + 8 < r["at"][1] < label_y + 65
    ]
    if goal not in target_rows:
        return None
    maps = json.loads((NAV / "maps.json").read_text("utf-8-sig"))["Maps"]
    header = [r["text"] for r in words if 450 < r["at"][0] < 810 and r["at"][1] < 64]
    region = [r["text"] for r in words if r["at"][0] > 900 and 63 < r["at"][1] < 110]
    # The drawer repeats the destination region. Map registration independently
    # verifies the atlas even when the title OCR substitutes 佛 for 弗.
    keys = [m["Id"] for m in maps if m["Id"] in SCENES and m["Name"] in region]
    if not keys:
        keys = [m["Id"] for m in maps if m["Id"] in SCENES and m["Name"] in header]
    if len(keys) != 1:
        return None
    key = keys[0]
    atlas = Atlas(NAV, key)
    with Image.open(map_file.with_suffix(".png")) as im:
        frame = im.convert("RGB")
        width, height = frame.size
        fit = map_fit(atlas, frame)
        if fit is None:
            return None
        rgb = cv2.resize(np.asarray(frame), (1280, 720))
    x, y = 640, 360
    crop = rgb[y - 38 : y + 39, x - 38 : x + 39]
    hsv = cv2.cvtColor(crop, cv2.COLOR_RGB2HSV)
    centered = centered_quest_pin(hsv) or centered_quest_pin(hsv, dimmed=True)
    gold = rgb[y - 8 : y + 8, x - 8 : x + 8].astype(np.int16)
    player_overlap = (
        allow_player_overlap
        and np.count_nonzero(
            (gold[:, :, 0] > 200)
            & (gold[:, :, 1] > 147)
            & (gold[:, :, 0] - gold[:, :, 2] > 75)
        )
        >= 6
    )
    if not centered and not player_overlap:
        # Lake water can join the blue pin fill. Its inner glyph remains the same
        # as the registered pin independently verified by toggling quest tracking.
        known = map_file.parent / "quest-map-target.json"
        if not known.is_file():
            return None
        basis = json.loads(known.read_text("utf8"))
        original = Path(basis["map_source"]).with_suffix(".png")
        if not original.is_file() or original == map_file.with_suffix(".png"):
            return None
        with Image.open(original) as im:
            reference = cv2.resize(np.asarray(im.convert("L")), (1280, 720))
        scene_gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        locations = []
        for image, model, cutoff in (
            (scene_gray, reference, 0.88),
            (
                cv2.Laplacian(scene_gray, cv2.CV_32F, ksize=3),
                cv2.Laplacian(reference, cv2.CV_32F, ksize=3),
                0.83,
            ),
        ):
            patch = model[y - 11 : y + 12, x - 11 : x + 12]
            area = image[y - 21 : y + 22, x - 21 : x + 22]
            _, score, _, pos = cv2.minMaxLoc(
                cv2.matchTemplate(area, patch, cv2.TM_CCOEFF_NORMED)
            )
            if score < cutoff or math.dist(pos, (10, 10)) > 6:
                return None
            locations.append(pos)
        if math.dist(*locations) > 2:
            return None
    target = fit[0] @ [width / 2, height / 2, 1]
    scene = SCENES[key]
    return atlas, scene.atlas_size / (scene.east - scene.west), target, int(fit[1])


def recorded_target(directory, title, goal, transfers, *, reference=None):
    from runner import atomic_json

    identity = hashlib.sha256((title + "\0" + goal).encode("utf8")).hexdigest()[:18]
    pinned = directory / ("registered-reference-" + identity + ".json")
    sources = [
        p
        for p in (
            directory / "quest-marker-reference.json",
            pinned,
            directory / "quest-tracking-restored.json",
        )
        if p.is_file()
    ]
    reports = (
        [reference]
        if reference is not None
        else [json.loads(p.read_text("utf8")) for p in sources]
    )
    for report in reports:
        if (
            report.get("quest") != title
            or not report.get("control_evidence")
            or (report.get("goal") and report["goal"] != goal)
        ):
            continue
        map_file = Path(report["control_evidence"])
        selected = map_pin(map_file, title, goal)
        confirm_file = (
            Path(report["map_confirmation"]) if report.get("map_confirmation") else None
        )
        overlap = False
        if selected is None and confirm_file:
            strong = map_pin(confirm_file, title, goal)
            if strong:
                selected = strong
                map_file, confirm_file = confirm_file, map_file
            else:
                selected = map_pin(map_file, title, goal, allow_player_overlap=True)
                overlap = selected is not None
        if selected is None:
            continue
        atlas, scale, target, inliers = selected
        key = atlas.map["Id"]
        mark = report.get("target")
        paired = False
        if not mark or report.get("map_confirmation"):
            other = confirm_file
            if other and Path(other) != map_file:
                second = map_pin(Path(other), title, goal, allow_player_overlap=True)
                paired = (
                    second is not None
                    and second[0].map["Id"] == key
                    and math.dist(target, second[2]) / scale <= 2
                )
            if not mark and not paired:
                continue
        near = next(
            (r["position"] for r in reversed(transfers) if r["map"] == key), None
        )
        with Image.open(Path(report["world"]).with_suffix(".png")) as im:
            image = im.convert("RGB")
            fix = minimap_position(atlas, image, near)
            if fix is None and near is not None:
                fix = minimap_position(atlas, image, None)
        if fix is None and (overlap or not paired):
            continue
        metres = math.dist(target, fix[0]) / scale if fix is not None else None
        if overlap and (not paired or metres > 3):
            continue
        matched_range = (
            mark[0]
            if mark and metres is not None and abs(metres - mark[0]) <= 4
            else None
        )
        if not paired and matched_range is None:
            continue
        # A later obscured pin or a different tracked quest cannot erase a
        # previously registered pair for this exact journal objective.
        if not pinned.is_file() or json.loads(pinned.read_text("utf8")) != report:
            atomic_json(pinned, report)
        return (
            atlas,
            scale,
            {
                "title": title,
                "goal": goal,
                "map": key,
                "target_px": target.tolist(),
                "reference_px": fix[0].tolist() if fix is not None else None,
                "registered_map_inliers": inliers,
                "projected_m": round(metres, 2) if metres is not None else None,
                "world_range_m": matched_range,
                "basis": "player_in_selected_area"
                if overlap
                else "field_range"
                if matched_range is not None
                else "repeated_selected_pin",
                "map_source": str(map_file),
                "world_source": report["world"],
            },
        )
    return None


class QuestApproach:
    def __init__(self, registered, trace):
        self.atlas, self.scale, self.proof = registered
        self.target = np.asarray(self.proof["target_px"])
        self.final = self.target.copy()
        self.via = []
        self.detours = []
        self.near = (
            np.asarray(self.proof["reference_px"])
            if self.proof["reference_px"] is not None
            else None
        )
        self.before_forward = None
        self.walk_camera = None
        self.walk_offset = None
        self.stalls = 0
        self.mount_attempted = False
        self.travel_checked = False
        self.last_climb_stall = None
        self.searching = False
        self.searched = False
        self.trace = trace
        self.distance_to_goal = None
        self.boss_detour = False

    def inspect_area(self):
        if self.searched:
            return False
        self.searched = True
        self.searching = True
        offsets = (
            (-4, 0),
            (0, 4),
            (4, 0),
            (0, -4),
            (-7, -4),
            (-7, 4),
            (0, 7),
            (7, 4),
            (7, -4),
            (0, -7),
        )
        self.via = [(self.final + self.scale * np.asarray(v)).tolist() for v in offsets]
        self.target = np.asarray(self.via[0])
        self.stalls = 0
        self.before_forward = None
        with self.trace.open("a", encoding="utf8") as out:
            out.write(
                json.dumps({"at": time.time(), "quest_area_search": self.via}) + "\n"
            )
        return True

    def another_entry(self, client, loc):
        from azur_navigation import (
            travel_to_node,
            WaypointUnavailable,
            record_blocked_direction,
            village_walk,
        )
        from azur_cloud import field
        from runner import atomic_json

        record_blocked_direction(self.atlas.map["Id"], loc, self.target)
        ledger = self.trace.parent / "quest-alternate-entries.json"
        entries = json.loads(ledger.read_text("utf8")) if ledger.is_file() else []
        task = (self.proof["title"], self.proof["goal"])
        village = self.atlas.map["Id"] == "200000"
        used = {
            r["node"]
            for r in entries
            if (r["quest"], r["goal"]) == task
            and (
                not village
                or r.get("method") == "recorded_village_streets"
                or r.get("status") == "unavailable"
            )
        }
        journal = self.trace.parent / "quest-transfers.json"
        if journal.is_file():
            for r in json.loads(journal.read_text("utf8")):
                if (
                    not village
                    and r.get("objective", "").startswith(task[0] + "/")
                    and r["map"] == self.atlas.map["Id"]
                ):
                    used.add(r["node"])
        start = loc - self.final

        def rank(node):
            vec = np.array([node["LandingX"], node["LandingY"]]) - self.final
            angle = float(np.dot(start, vec)) / max(
                1, float(np.linalg.norm(start) * np.linalg.norm(vec))
            )
            return (angle > 0.90, float(np.linalg.norm(vec)))

        nodes = [
            n
            for n in self.atlas.map["Teleports"]
            if n["ArrivalMapId"] == self.atlas.map["Id"]
            and n["Name"] not in used
            and math.dist((n["LandingX"], n["LandingY"]), self.final)
            < math.dist(loc, self.final)
        ]
        if not nodes:
            return False
        node = min(nodes, key=rank)
        row = {
            "quest": task[0],
            "goal": task[1],
            "node": node["Name"],
            "blocked_at": loc.tolist(),
            "at": time.time(),
        }
        if village:
            row["method"] = "recorded_village_streets"
        try:
            result = travel_to_node(client, self.atlas, node)
        except WaypointUnavailable:
            row["status"] = "unavailable"
            entries.append(row)
            atomic_json(ledger, entries)
            field(client)
            return False
        row.update(status="landed", position=result["position"])
        entries.append(row)
        atomic_json(ledger, entries)
        self.near = np.asarray(result["position"])
        self.target = self.final
        self.via = []
        self.stalls = 0
        self.before_forward = None
        self.mount_attempted = False
        if village:
            self.via = [
                p
                for p in village_walk(self.near.tolist(), self.final.tolist())
                if math.dist(p, self.near) / self.scale > 2
                and math.dist(p, self.final) / self.scale > 2
            ]
            if self.via:
                self.target = np.asarray(self.via[0])
            with self.trace.open("a", encoding="utf8") as out:
                out.write(
                    json.dumps(
                        {"at": time.time(), "recorded_village_streets": self.via}
                    )
                    + "\n"
                )
        field(client)
        print(
            json.dumps(
                {"event": "verified_alternate_quest_entry", **row}, ensure_ascii=False
            ),
            flush=True,
        )
        return True

    def advance(self, client, frame, flying, *, facing_marker=False):
        from azp.minimap import estimate_player_heading
        from .boss_retreat import avoiding_route, hazards_for

        from azur_cloud import observed_hud
        if observed_hud(frame)["in_combat"]:
            return NavigationResult.ENCOUNTER
        fix = minimap_position(self.atlas, frame, self.near)
        if fix is None:
            from azur_navigation import position
            from azur_cloud import field, ScreenTimeout

            try:
                point, inliers = position(client, self.atlas)
                loc = np.asarray(point)
            except ScreenTimeout:
                field(client)
                return NavigationResult.TARGET_LOST
            frame = field(client)
            if observed_hud(frame)["in_combat"]:
                return NavigationResult.ENCOUNTER
        else:
            loc, inliers = fix[0], fix[1]
        hazards = hazards_for(self.trace.parent, self.atlas.map["Id"])
        if hazards:
            bypass = avoiding_route(loc, self.target, hazards)
            if bypass is None:
                raise RuntimeError("No verified route outside the recorded boss encounter")
            if bypass:
                if self.boss_detour:
                    raise RuntimeError("The boss detour drifted toward the recorded encounter")
                self.via = [*bypass, *(self.via or [])]
                self.target = np.asarray(self.via[0])
                self.boss_detour = True
                self.before_forward = None
                facing_marker = False
                # Don't transfer back onto the far side of the same unverified route.
                self.travel_checked = True
                with self.trace.open("a", encoding="utf8") as out:
                    out.write(json.dumps({"boss_avoidance_waypoints": bypass}) + "\n")
        distance = float(np.linalg.norm(self.target - loc) / self.scale)
        self.distance_to_goal = math.dist(self.final, loc) / self.scale
        heading = estimate_player_heading(frame)
        moved = None
        if self.before_forward is not None:
            delta = loc - self.before_forward
            moved = float(np.linalg.norm(delta) / self.scale)
            if moved >= 1:
                heading = math.degrees(math.atan2(delta[0], -delta[1]))
                if not flying and self.walk_offset is not None:
                    self.walk_camera = (heading - self.walk_offset) % 360
            old_distance = float(
                np.linalg.norm(self.target - self.before_forward) / self.scale
            )
            self.stalls = self.stalls + 1 if old_distance - distance < 0.5 else 0
            if not self.stalls:
                self.last_climb_stall = None
        self.near = loc
        self.before_forward = None
        with self.trace.open("a", encoding="utf8") as out:
            out.write(
                json.dumps(
                    {
                        "at": time.time(),
                        "position_px": loc.tolist(),
                        "target_m": round(distance, 2),
                        "final_target_m": round(
                            math.dist(self.final, loc) / self.scale, 2
                        ),
                        "movement_m": None if moved is None else round(moved, 2),
                        "inliers": int(inliers),
                        "heading": None if heading is None else float(heading),
                        "stalls": self.stalls,
                    }
                )
                + "\n"
            )
        if not self.travel_checked:
            self.travel_checked = True
            nodes = [
                n
                for n in self.atlas.map["Teleports"]
                if n["ArrivalMapId"] == self.atlas.map["Id"]
            ]
            transfer_log = self.trace.parent / "quest-transfers.json"
            recent = (
                json.loads(transfer_log.read_text("utf8"))
                if transfer_log.is_file()
                else []
            )
            excluded = next(
                (
                    r["requested_node"]
                    for r in reversed(recent)
                    if r.get("map") == self.atlas.map["Id"]
                    and r.get("requested_node")
                    and r["requested_node"] != r.get("node")
                    and math.dist(loc, r["position"]) / self.scale < 12
                ),
                None,
            )
            candidates = closer_quest_waypoints(
                nodes, self.atlas.map["Id"], self.final, self.distance_to_goal,
                self.scale, excluded
            )
            if candidates:
                from azur_navigation import travel, WaypointUnavailable
                from azur_cloud import field

                eligible_names = {n["Name"] for n in candidates}
                try:
                    receipt = travel(
                        client, self.atlas, self.final,
                        allowed_node=lambda n: n["Name"] in eligible_names,
                    )
                except WaypointUnavailable:
                    field(client)
                else:
                    self.near = np.asarray(receipt["position"])
                    with self.trace.open("a", encoding="utf8") as out:
                        out.write(
                            json.dumps(
                                {
                                    "at": time.time(),
                                    "before_m": round(self.distance_to_goal, 2),
                                    "after_m": round(math.dist(self.final, self.near) / self.scale, 2),
                                    "verified_quest_transfer": receipt,
                                },
                                ensure_ascii=False,
                            )
                            + "\n"
                        )
                    field(client)
                return NavigationResult.MOVING
        from azur_navigation import passed_waypoint

        if self.searching:
            if distance <= 1.5 or self.stalls >= 5:
                self.via.pop(0)
                self.before_forward = None
                self.stalls = 0
                if not self.via:
                    self.searching = False
                    return NavigationResult.SEARCHED
                self.target = np.asarray(self.via[0])
                return NavigationResult.MOVING
        elif self.via and (
            distance <= 3
            or (not self.boss_detour and passed_waypoint(
                loc, self.target, self.via[1] if len(self.via) > 1 else self.final
            ))
        ):
            self.via.pop(0)
            self.target = np.asarray(self.via[0]) if self.via else self.final
            if not self.via:
                self.boss_detour = False
            self.stalls = 0
            return NavigationResult.MOVING
        if not self.via and (
            distance <= 1.25
            or (distance <= 2.8 and flying)
            or (distance <= 5 and self.stalls >= 1)
        ):
            return NavigationResult.ABOVE_TARGET if flying else NavigationResult.ARRIVED
        climb_seconds = flight_climb_seconds(self.stalls) if flying and not self.searching else None
        if climb_seconds is not None and self.last_climb_stall != self.stalls:
            self.last_climb_stall = self.stalls
            if not climb(client, climb_seconds):
                return NavigationResult.MOVING
            with self.trace.open("a", encoding="utf8") as out:
                out.write(json.dumps({"flight_climb_s": climb_seconds, "stalls": self.stalls}) + "\n")
            # The next registered frame steers toward the target before testing forward again.
            return NavigationResult.MOVING
        if (not flying and not self.via and not self.searching and not hazards
                and ground_recovery(client, frame, self.stalls, distance)):
            self.before_forward = loc.copy()
            self.walk_offset = None
            return NavigationResult.MOVING
        if (
            not self.searching
            and self.stalls >= (5 if flying else 3)
            and not any(math.dist(loc, p) / self.scale < 5 for p in self.detours)
        ):
            from azur_navigation import terrain_waypoints, village_walk

            direction = (self.target - loc) / np.linalg.norm(self.target - loc)
            route = []
            if self.atlas.map["Id"] == "200000":
                streets = village_walk(loc.tolist(), self.final.tolist())
                points = [loc, *streets, self.final]
                if sum(
                    math.dist(a, b) for a, b in zip(points, points[1:])
                ) <= 2 * math.dist(loc, self.final):
                    route = streets
            if not route:
                with Image.open(
                    Path(self.proof["map_source"]).with_suffix(".png")
                ) as im:
                    route = terrain_waypoints(
                        self.atlas,
                        im.convert("RGB"),
                        loc,
                        self.final,
                        blocked_patch=(
                            loc + direction * 4 * self.scale,
                            4 * self.scale,
                        ),
                    )
            self.detours.append(loc.copy())
            route = [
                p
                for p in route
                if math.dist(p, loc) / self.scale > 3
                and math.dist(p, self.final) / self.scale > 3
            ]
            if route:
                self.via = route
                self.target = np.asarray(route[0])
                self.stalls = 0
                with self.trace.open("a", encoding="utf8") as out:
                    out.write(
                        json.dumps({"at": time.time(), "azp_terrain_waypoints": route})
                        + "\n"
                    )
                return NavigationResult.MOVING
        if not flying and not self.mount_attempted and (
            distance > 25 or (distance > 8 and self.stalls >= 2)
        ):
            from azur.takeoff import mount_mode

            mode = mount_mode(frame)
            if mode == "grounded_mount":
                self.mount_attempted = True
                try_quest_takeoff(client, frame)
                return NavigationResult.MOVING
            if mode == "on_foot":
                self.mount_attempted = True
                client.quest_landing_due = True
                client.key("t")
                time.sleep(0.75)
                mounted = client.frame()
                if mount_mode(mounted) == "on_foot":
                    from azur_cloud import words

                    notice = "".join(
                        r["text"] for r in words(mounted, (300, 90, 1700, 655))
                    )
                    if "体型过大" in notice and "坐骑" in notice:
                        key = random.choice(("w", "a", "s", "d"))
                        seconds = random.uniform(2.1, 2.9)
                        client.check()
                        if not client.backend.hold_keys(
                            [key], seconds, gw=client.window
                        ):
                            raise RuntimeError("Mount clearance step was not delivered")
                        time.sleep(0.3)
                        ground = client.frame()
                        if mount_mode(ground) == "on_foot":
                            client.key("t")
                            time.sleep(0.75)
                            mounted = client.frame()
                try_quest_takeoff(client, mounted)
                return NavigationResult.MOVING
        if self.stalls >= 5:
            return NavigationResult.MOVING if self.another_entry(client, loc) else NavigationResult.BLOCKED
        angle = math.degrees(
            math.atan2(self.target[0] - loc[0], loc[1] - self.target[1])
        )
        keys = ["w"]
        if not flying:
            directions = (
                ("w",),
                ("w", "d"),
                ("d",),
                ("d", "s"),
                ("s",),
                ("s", "a"),
                ("a",),
                ("a", "w"),
            )
            direction = (
                0
                if self.walk_camera is None
                else round((angle - self.walk_camera) / 45) % 8
            )
            keys = list(directions[direction])
            self.walk_offset = 45 * direction
        elif heading is not None and not facing_marker:
            self.walk_offset = None
            turn = (angle - heading + 180) % 360 - 180
            if abs(turn) > 8:
                client.check()
                if not client.backend.turn_camera(
                    round(turn * 5.8), 0, gw=client.window
                ):
                    raise RuntimeError("Quest approach turn was not delivered")
        client.check()
        duration = min(0.75, max(0.12, distance / 18)) if heading is not None else 0.4
        if distance < 12:
            duration = min(duration, max(.08, (distance - 1) / (30 if flying else 21)))
        if (
            heading is not None
            and moved is not None
            and moved >= 1
            and not self.stalls
            and distance > 30
        ):
            from azp.vision import check_hud_state

            # Keep making physical progress between expensive OCR/localization
            # passes. A scene transition or takeover releases the key immediately.
            duration = min(2.1, (distance - 8) / 16)
            window = client.window
            pressed = []
            try:
                for key in keys:
                    if not client.backend.key_down(key, gw=window):
                        raise RuntimeError("Quest approach movement was not delivered")
                    pressed.append(key)
                until = time.monotonic() + duration
                while time.monotonic() < until:
                    client.check()
                    hud = check_hud_state(client.frame())
                    if not hud["in_world_hud"] or any(
                        hud[k]
                        for k in (
                            "in_combat",
                            "loading",
                            "confirm_dialog",
                            "hazard_vignette",
                        )
                    ):
                        break
                    time.sleep(min(0.15, max(0, until - time.monotonic())))
            finally:
                for key in reversed(pressed):
                    client.backend.key_up(key, gw=window)
        elif not client.backend.hold_keys(keys, duration, gw=client.window):
            raise RuntimeError("Quest approach movement was not delivered")
        self.before_forward = loc.copy()
        return NavigationResult.MOVING
