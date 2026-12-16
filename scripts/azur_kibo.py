"""Supervised cloud Kibo exploration with local, persistent completion evidence."""

from __future__ import annotations

import argparse
from contextlib import nullcontext
import datetime as dt
import json
import math
import os
from pathlib import Path
import re
import sys
import time

from azur_cloud import (
    Cloud,
    CloudWindowTakeover,
    CloudDisconnected,
    ScreenTimeout,
    audit_regions,
    close_receipt_point,
    entrance,
    field,
    map_title,
    observed_hud,
    open_map,
    open_map_from_combat,
    output,
    panel,
    stable_field,
    words,
    world,
)
from azur_map import Atlas, MARKERS, NAV, SCENES, read_markers
from azur_navigation import (
    WaypointUnavailable,
    approach,
    kibo_hint,
    map_fit,
    minimap_position,
    nearest_symbol,
    position,
    probe_height,
    travel,
)
import azur_village
from project_paths import PROJECT, runtime_root
from runner import atomic_json, exclusive_lock

ELEMENTS = (
    "fire",
    "water",
    "grass",
    "earth",
    "wind",
    "ice",
    "thunder",
    "light",
    "dark",
)
# Candidate skills only. The region counter independently accepts or rejects each visit.
KIND_ELEMENT = {"花苞": "grass", "缠绕石碑": "fire", "碎裂雕像": "thunder"}


def guide_markers(map_id):
    chapters = json.loads(
        (PROJECT / "policies/azur-kibo-routes.json").read_text("utf-8")
    )["maps"][map_id]
    casts = guide_casts()
    points = []
    for chapter in chapters:
        page = chapter["page"]
        labels = [(f"q{n}", coords) for n, *coords in chapter.get("points", [])]
        labels.extend(
            (f"p{page}-{i}", coords)
            for i, coords in enumerate(chapter.get("sites", []), 1)
        )
        for label, (x, y, *element) in labels:
            key = f"{map_id}/{label}"
            observed = casts.get(key, {})
            points.append(
                {
                    "id": key,
                    "kind": "攻略奇波点",
                    "x": x,
                    "y": y,
                    "element": element[0] if element else observed.get("element"),
                    "guide_cast": observed,
                    "page": page,
                }
            )
    return points


def guide_casts():
    file = PROJECT / "policies/azur-kibo-guide-casts.json"
    return json.loads(file.read_text("utf-8"))["observations"]


def verified_increment(before, after):
    if (
        not before.get("ok")
        or not after.get("ok")
        or before["region"] != after["region"]
    ):
        return False
    old, new = before["kibo_puzzles"], after["kibo_puzzles"]
    return old["total"] == new["total"] and new["completed"] == old["completed"] + 1


def landing_result(before, first, repeat):
    """Reconcile only an immediately observed pair at the same cast location."""
    if not (first.get("ok") and repeat.get("ok") and first["region"] == repeat["region"]
            and first["kibo_puzzles"] == repeat["kibo_puzzles"]):
        return "pending_verification"
    if verified_increment(before, first):
        return "verified"
    if (before.get("ok") and before["region"] == first["region"]
            and before["kibo_puzzles"] == first["kibo_puzzles"]):
        return "observed_no_increment"
    return "pending_verification"


def read_element(client, key, clues):
    from azur_affinity import closest_affinity, scan_badges

    folder = MARKERS / "elements"
    from azp.vision import mask_uid_image

    candidates = []
    scans = []
    next_scan = 0
    for view in range(8):
        time.sleep(max(0, next_scan - time.monotonic()))
        baseline = stable_field(client, client.frame())
        static = scan_badges(baseline, folder)
        client.key("tab")
        next_scan = time.monotonic() + 5.3
        time.sleep(0.7)
        first = scan_badges(client.frame(), folder)
        time.sleep(0.22)
        scan = client.frame()
        scans.append(scan)
        second = scan_badges(scan, folder)

        def same_badge(a, b):
            return (
                a["element"] == b["element"]
                and math.hypot(a["x"] - b["x"], a["y"] - b["y"]) < 16
            )

        stable = [
            b
            for b in second
            if any(same_badge(a, b) for a in first)
            and not (
                b["diameter"] < 14
                and b["score"] < 0.53
                and any(same_badge(a, b) for a in static)
            )
        ]
        for badge in stable:
            candidates.append((badge, view, scan))
        if view == 3 and (candidates or not observed_hud(scan)["is_flying"]):
            break
        if view < 7:
            client.check()
            # A mounted player can hover above the mechanism with foliage at
            # eye level. Sweep the ground below only when the level scan is empty.
            pitch = 150 if view == 3 else 0
            if not client.backend.turn_camera(520, pitch, steps=15, gw=client.window):
                raise RuntimeError("Cloud camera input not delivered")
    # Close mechanisms display a larger disk. Their badge can be high above the
    # player on a tall sculpture, so vertical reticle distance is misleading.
    selected = closest_affinity(candidates)
    if selected is None:
        for i, frame in enumerate(scans):
            w, h = frame.size
            crop = frame.crop(
                (round(0.10 * w), round(0.07 * h), round(0.90 * w), round(0.83 * h))
            )
            crop.save(clues / f"view-{i}.webp", lossless=True)
        output(
            {
                "candidate": key,
                "evidence": str(clues),
                "scan_badges": [{"view": i, **b} for b, i, _ in candidates],
            }
        )
        if len(scans) == 8:
            client.check()
            if not client.backend.turn_camera(0, -150, gw=client.window):
                raise RuntimeError("Cloud camera input not delivered")
        return None
    best, view, scan = selected
    image_path = clues / "scan.png"
    mask_uid_image(scan, str(image_path))
    turns = (view - 3 + 2) % 4 - 2
    if turns:
        client.check()
        if not client.backend.turn_camera(
            520 * turns, 0, steps=15 * abs(turns), gw=client.window
        ):
            raise RuntimeError("Could not face the selected elemental badge")
        time.sleep(0.6)
    return best["element"]


def reconcile(client, record):
    from azp.vision import mask_uid_image

    previous = json.loads(record.read_text("utf-8"))
    if previous["status"] == "verified":
        return previous
    if previous.get("verification") == "village_onsite_receipt":
        return {
            **previous,
            "review": "No regional counter. Review the original on-site evidence.",
        }
    im, now = panel(client)
    if (
        now["region"] != previous["region"]
        or now["kibo_puzzles"]["total"] != previous["before"]["total"]
    ):
        raise RuntimeError("Recheck requires the original region and counter total")
    previous["after_region"], previous["after"] = now["region"], now["kibo_puzzles"]
    if now["kibo_puzzles"] == previous["before"]:
        previous["status"] = "observed_no_increment"
    else:
        previous["status"] = "pending_verification"
    # A later increase can include another site. Keep it unattributed during recovery.
    mask_uid_image(im, str(Path(previous["evidence"]) / "recheck.png"))
    atomic_json(record, previous)
    return previous


def update_region_snapshot(directory, map_id, panel_reading):
    path = directory / f"coverage-{map_id}.json"
    if path.is_file():
        coverage = json.loads(path.read_text("utf-8"))
        coverage[panel_reading["region"]] = panel_reading["kibo_puzzles"]
        atomic_json(path, coverage)


def investigate(client, atlas, marker):
    """Complete a revealed investigation at an unchanged, previously cast site."""
    filename = marker["id"].replace("/", "-") + ".json"
    record = runtime_root() / "state/azur-kibo" / filename
    prior = json.loads(record.read_text("utf-8"))
    if (
        prior["status"] != "observed_no_increment"
        or prior.get("investigated")
        or not prior.get("cast", {}).get("cast_dispatched")
    ):
        return prior
    frame, before = panel(client)
    if before["region"] != prior["region"] or before["kibo_puzzles"] != prior["before"]:
        raise RuntimeError("Original region and unchanged counter required for investigation")
    from azp import ocr_tpl
    from azp.vision import mask_uid_image
    from PIL import Image
    import numpy as np
    folder = Path(prior["evidence"])
    anchor = (marker["x"], marker["y"])
    loc, _ = position(client, atlas)
    mini = minimap_position(atlas, field(client), loc)
    if mini is not None and math.dist(loc, mini[0]) < 18:
        with Image.open(folder / "mechanism.png") as original:
            at_cast = minimap_position(atlas, original, anchor)
            if at_cast is not None:
                point = nearest_symbol(original, at_cast[2], np.subtract(loc, mini[0]), anchor)
                if point is not None:
                    marker = {**marker, "x": float(point[0]), "y": float(point[1])}

    def prompt(frame):
        return (
            world(frame)
            and not kibo_hint(frame)
            and ocr_tpl.read_interact_prompt(frame)["options"] == ["调查"]
        )

    if approach(client, atlas, marker, hint=prompt) != "hint":
        prior["followup"] = "investigation_not_found"
        atomic_json(record, prior)
        return prior
    at_site = client.frame()
    if not prompt(at_site) or not prompt(client.frame()):
        return {**prior, "followup": "investigation_not_confirmed"}
    mask_uid_image(frame, str(folder / "investigation-before.png"))
    mask_uid_image(at_site, str(folder / "investigation-prompt.png"))
    prior.update(investigated=True, status="pending_verification")
    atomic_json(record, prior)
    client.key("f")
    time.sleep(1.5)
    receipt = close_receipt_point(client.frame())
    if receipt is not None:
        client.click(receipt)
        client.wait(world)
    frame, after = panel(client)
    mask_uid_image(frame, str(folder / "investigation-after.png"))
    prior.update(after_region=after["region"], after=after["kibo_puzzles"])
    if verified_increment(before, after):
        prior["status"] = "verified"
    elif after["region"] == before["region"] and after["kibo_puzzles"] == before["kibo_puzzles"]:
        prior["status"] = "observed_no_increment"
    atomic_json(record, prior)
    update_region_snapshot(record.parent, atlas.map["Id"], after)
    return prior


def solve(client, atlas, marker, element, survey_pass=False):
    from azp import actions, ocr_tpl
    from azp.vision import mask_uid_image

    key = marker["id"]
    # A supervised run can add a reviewed guide observation while a map is
    # still being swept. Read that public evidence at the time of the visit.
    guide = guide_casts().get(key, {}) if "page" in marker else {}
    state_dir = runtime_root() / "state" / "azur-kibo"
    record = state_dir / (key.replace("/", "-") + ".json")
    attempted = []
    if record.exists():
        last = json.loads(record.read_text("utf-8"))
        no_cast = (
            last.get("cast", {}).get("reason") == "not_on_kibo_puzzle"
            or last["status"] == "wheel_not_selected"
        )
        attempted = list(last.get("earlier_elements", []))
        if not no_cast:
            attempted.append(last["element"])
        if not no_cast and (
            last["status"] != "observed_no_increment" or element in attempted
        ):
            return {**last, "previous_attempt": True}
        atomic_json(Path(last["evidence"]) / "attempt.json", last)
    if element is None and guide.get("element") not in attempted:
        element = guide.get("element")
    baseline = []

    def observe_arrival():
        baseline.append(
            azur_village.arrival_panel(client, atlas)
            if key.startswith("200000/")
            else panel(client)
        )

    outcome = approach(client, atlas, marker, on_arrival=observe_arrival, survey_pass=survey_pass)
    pose = guide.get("position")
    if (outcome in {"no_symbol_at_site", "no_hint_at_site", "height_unresolved", "unstable_at_site"}
            and pose and math.dist(pose, (marker["x"], marker["y"])) > 14):
        baseline.clear()
        output({"candidate": key, "guide_cast_second": guide["second"], "alternate_position": pose})
        marker = {**marker, "x": pose[0], "y": pose[1]}
        # The guide position is the caster's stance, which can be offset from
        # the minimap symbol by a rock, doorway, or raised platform.
        outcome = approach(client, atlas, marker, on_arrival=observe_arrival,
                           survey_pass=survey_pass, follow_symbol=False)
    if outcome != "hint":
        return {"candidate": key, "status": outcome}
    if element is None:
        current = client.frame()
        clue = "".join(v["text"] for v in words(current, (350, 520, 1550, 890)))
        elements = {
            e
            for term, e in (
                ("火", "fire"),
                ("水", "water"),
                ("木", "grass"),
                ("草", "grass"),
                ("风", "wind"),
                ("雷", "thunder"),
                ("光", "light"),
                ("暗", "dark"),
                ("地", "earth"),
                ("冰", "ice"),
            )
            if term + "元素" in clue
        }
        if len(elements) == 1:
            element = elements.pop()
        else:
            stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            clues = runtime_root() / "evidence/azur-kibo/clues" / key.replace("/", "-") / stamp
            clues.mkdir(parents=True)
            element = read_element(client, key, clues)
        if element is None:
            path = clues / "mechanism.png"
            mask_uid_image(current, str(path))
            return {
                "candidate": key,
                "status": "needs_element",
                "kind": marker["kind"],
                "frame": str(path),
            }
    if element in attempted:
        return {
            "candidate": key,
            "status": "observed_no_increment",
            "element": element,
            "previous_attempt": True,
        }
    # The near-site counter was read before acquiring the final altitude and Q hint.
    before_frame, before = baseline[0]
    near = client.frame()
    counter = before["kibo_puzzles"]
    if counter is not None and counter["completed"] == counter["total"]:
        return {"status": "region_already_full", "region": before["region"]}
    if not kibo_hint(near):
        try:
            near = client.wait(
                lambda frame: world(frame) and kibo_hint(frame), timeout=4
            )
        except ScreenTimeout:
            client.check()
            near = client.frame()
            if not world(near) or probe_height(client, near) != "hint":
                return {"candidate": key, "status": "hint_lost_after_region_check"}
            near = client.frame()
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = runtime_root() / "evidence" / "azur-kibo" / stamp
    mask_uid_image(before_frame, str(folder / "before.png"))
    mask_uid_image(near, str(folder / "mechanism.png"))
    result = {
        "candidate": key,
        "region": before["region"],
        "element": element,
        "earlier_elements": attempted,
        "evidence": str(folder),
        "before": before["kibo_puzzles"],
        "status": "pending_verification",
    }
    if guide:
        result["guide_cast_second"] = guide["second"]
    if counter is None:
        result["verification"] = "village_onsite_receipt"
        result["local_before"] = azur_village.field_observation(
            atlas, near, (marker["x"], marker["y"])
        )
    client.check()
    atomic_json(record, result)
    from azur_affinity import puzzle_wheel as inspect_wheel

    client.check()
    if not client.backend.key_press("q", hold=0.85, after=0.55, gw=client.window):
        raise RuntimeError("Wheel input not delivered")
    try:
        wheel = client.wait(lambda f: inspect_wheel(f)["ok"], timeout=3)
    except ScreenTimeout:
        client.check()
        mask_uid_image(client.frame(), str(folder / "wheel-unrecognized.png"))
        result["status"] = "wheel_not_selected"
        atomic_json(record, result)
        return result
    if element not in inspect_wheel(wheel)["elements"]:
        client.key("esc")
        result["status"] = "wheel_not_selected"
        atomic_json(record, result)
        return result
    layout = inspect_wheel(wheel)
    if layout.get("profile") == "five_dual":
        mask_uid_image(wheel, str(folder / "wheel.png"))
        slot = layout["elements"][element]
        if inspect_wheel(client.frame()) != layout:
            result["status"] = "wheel_not_selected"
            atomic_json(record, result)
            return result
        if not client.backend.click(*slot, hold=.08, gw=client.window):
            raise RuntimeError("Element click delivery unknown")
        time.sleep(.65)
        cast = {"element":element, "profile":layout["profile"], "slot":slot, "cast_dispatched":True}
    else:
        cast = actions.kibo_puzzle(element, wait_after=0.65)
    result["cast"] = cast
    atomic_json(record, result)
    if not cast.get("cast_dispatched"):
        before_click = {
            "not_on_kibo_puzzle",
            "wheel_input_not_sent",
            "element_badge_not_confirmed",
            "wheel_changed_before_click",
            "unsupported_aspect",
            "wheel_banner_not_detected",
            "unrecognized_wheel_layout",
        }
        result["status"] = (
            "wheel_not_selected"
            if cast.get("reason") in before_click
            else "unconfirmed_cast"
        )
        atomic_json(record, result)
        return result
    if counter is None:
        result = azur_village.finish_site(client, atlas, marker, result, folder, record)
        if result["status"] == "verified":
            village_id = atlas.map["Id"]
            atomic_json(
                state_dir / f"coverage-{village_id}.json",
                azur_village.local_coverage(guide_markers(village_id)),
            )
        return result
    # Some cleared objects reveal a separate investigation. An adjacent ore, chest,
    # or mixed interaction list is not evidence of a Kibo follow-up.
    current = client.frame()
    mask_uid_image(current, str(folder / "cast.png"))
    cleared_hint = world(current) and not kibo_hint(current)
    feedback = [
        v["text"]
        for v in words(current, (385, 286, 1540, 747))
        if any(k in v["text"] for k in ("元素", "解谜", "力量", "需要", "似乎", "或许"))
    ]
    if feedback:
        result["feedback"] = feedback
        atomic_json(record, result)
    receipt = close_receipt_point(current)
    if receipt is not None:
        client.click(receipt)
        current = client.wait(world)
    time.sleep(2)
    current = client.frame()
    prompt = ocr_tpl.read_interact_prompt(current)
    if world(current) and prompt["options"] == ["调查"]:
        confirm = ocr_tpl.read_interact_prompt(client.frame())
        if confirm["options"] == ["调查"]:
            client.key("f")
            result["investigated"] = True
            time.sleep(1)
    after_frame, after = panel(client)
    if (
        after["region"] == before["region"]
        and after["kibo_puzzles"] == before["kibo_puzzles"]
    ):
        field(client)
        time.sleep(3)
        after_frame, after = panel(client)
    mask_uid_image(after_frame, str(folder / "after.png"))
    result["after_region"], result["after"] = after["region"], after["kibo_puzzles"]
    if verified_increment(before, after):
        result["status"] = "verified"
    elif (
        after["region"] == before["region"]
        and after["kibo_puzzles"] == before["kibo_puzzles"]
    ):
        result["status"] = "observed_no_increment"
    atomic_json(record, result)
    update_region_snapshot(state_dir, key.split("/")[0], after)
    # Some casts settle only after leaving the mount. Do this in the same
    # transaction, before visiting any other site or trying an investigation.
    if (result["status"] == "observed_no_increment" and marker.get("task")=="puzzle"
            and not result.get("investigated") and observed_hud(near).get("is_flying")):
        from azur.flight import land_on_foot
        from azur.takeoff import mount_mode
        from azur_cloud import read_region_progress
        loc, _ = position(client, atlas)
        if mount_mode(field(client)) in ("flying","grounded_mount"):
            result.update(status="pending_verification", before_landing=result["after"])
            atomic_json(record, result)
            if not land_on_foot(client, above_confirmed=True):
                return result
            landed, _ = position(client, atlas)
            if math.dist(landed,loc)>25:
                return result
            field(client)
            time.sleep(2)
            first_frame, first = panel(client)
            time.sleep(.7)
            second_frame = client.frame()
            repeat = read_region_progress(second_frame)
            mask_uid_image(first_frame,str(folder/"landed.png"))
            mask_uid_image(second_frame,str(folder/"landed-repeat.png"))
            result.update(status=landing_result(before,first,repeat),
                          after_region=first["region"], after=first["kibo_puzzles"])
            atomic_json(record,result)
            if result["status"] == "verified":
                update_region_snapshot(state_dir,key.split("/")[0],first)
            return result
    if result["status"] == "observed_no_increment" and cleared_hint and not result.get("investigated"):
        return investigate(client, atlas, marker)
    return result


def map_coverage(client, atlas):
    if atlas.map["Id"] == "200000":
        _, observed = azur_village.arrival_panel(client, atlas)
        if observed["kibo_puzzles"] is None:
            return azur_village.local_coverage(guide_markers("200000"))
    return audit_regions(client, atlas.map["Id"])


def readable_region_count(count):
    if not isinstance(count, dict):
        return False
    completed, total = count.get("completed"), count.get("total")
    return type(completed) is int and type(total) is int and total > 0 and 0 <= completed <= total


def read_coverage_snapshot(client, atlas, directory):
    regions = map_coverage(client, atlas) or {}
    if regions and all(readable_region_count(count) for count in regions.values()):
        atomic_json(directory / f"coverage-{atlas.map['Id']}.json", regions)
    return regions


def coverage_complete(regions):
    return bool(regions) and all(
        readable_region_count(count) and count["completed"] == count["total"]
        for count in regions.values()
    )


def next_site(markers, survey, location, observations, retry_missed):
    choices = []
    for marker in markers:
        previous = survey.get(marker["id"], {})
        status = previous.get("status")
        cast = observations.get(marker["id"], {})
        skill = marker.get("element") or cast.get("element")
        new_skill = (
            status in ("needs_element", "observed_no_increment")
            and skill and skill != previous.get("element")
            and skill not in previous.get("earlier_elements", [])
        )
        new_pose = (
            status in ("no_hint_at_site", "no_symbol_at_site", "height_unresolved", "unstable_at_site")
            and cast and cast["second"] != previous.get("guide_cast_second")
            and math.dist(cast["position"], (marker["x"], marker["y"])) > 14
        )
        missed = status in (
            "needs_element", "no_hint_at_site", "no_symbol_at_site", "height_unresolved",
            "approach_stalled", "unstable_at_site", "combat_interrupted", "hint_lost_after_region_check",
            "wheel_not_selected", "observed_no_increment",
        )
        if not previous or new_skill or new_pose or (retry_missed and missed):
            distance = math.dist(location, (marker["x"], marker["y"]))
            choices.append((not bool(new_skill), distance, marker["id"], marker))
    return min(choices)[-1] if choices else None


def sweep(client, map_ids, retry_missed=False):
    """Resume a pass over public candidates. Region counters decide completion."""
    journal = runtime_root() / "state" / "azur-kibo" / "survey.json"
    survey = json.loads(journal.read_text("utf-8")) if journal.exists() else {}
    coverage = {}
    map_ids = list(map_ids)
    if len(map_ids) > 1:
        field(client)
        current_map = open_map(client)
        titles = "".join(v["text"] for v in words(current_map, (720, 16, 1220, 122)))
        catalog = json.loads((NAV / "maps.json").read_text("utf-8-sig"))["Maps"]
        current = next((m["Id"] for m in catalog if m["Name"] in titles), None)
        map_ids.sort(key=lambda k: k != current)
    for map_id in map_ids:
        atlas = Atlas(NAV, map_id)
        markers = guide_markers(map_id) + read_markers(MARKERS, map_id)
        frame = open_map(client)
        if map_fit(atlas, frame) is None:
            travel(client, atlas, (markers[0]["x"], markers[0]["y"]))
        baseline = read_coverage_snapshot(client, atlas, journal.parent)
        if coverage_complete(baseline):
            coverage[map_id] = baseline
            continue
        field(client)
        loc, _ = position(client, atlas)
        for guide in (True, False):
            pending = [p for p in markers if ("page" in p) == guide]
            while pending:
                observations = guide_casts() if guide else {}
                marker = next_site(pending, survey, loc, observations, retry_missed)
                if marker is None:
                    break
                target = marker["x"], marker["y"]
                waypoint = None
                if math.dist(loc, target) > 650:
                    nodes = [
                        n for n in atlas.map["Teleports"] if n["ArrivalMapId"] == map_id
                    ]
                    nearby = min(
                        math.dist(target, (n["LandingX"], n["LandingY"])) for n in nodes
                    )
                    if nearby + 300 < math.dist(loc, target):
                        try:
                            waypoint = travel(client, atlas, target)["node"]
                        except WaypointUnavailable:
                            field(client)
                element = marker.get("element") or KIND_ELEMENT.get(marker["kind"])
                previous = survey.get(marker["id"], {})
                if (
                    retry_missed
                    and previous.get("status") == "observed_no_increment"
                    and previous.get("element") == element
                ):
                    element = None
                try:
                    result = solve(client, atlas, marker, element, survey_pass=not retry_missed)
                    if result["status"] == "approach_stalled":
                        try:
                            travel(client, atlas, target, exclude=waypoint)
                        except WaypointUnavailable:
                            field(client)
                        else:
                            result = solve(client, atlas, marker, element, survey_pass=not retry_missed)
                except ScreenTimeout:
                    if not open_map_from_combat(client):
                        raise
                    record = journal.parent / (marker["id"].replace("/", "-") + ".json")
                    result = (json.loads(record.read_text("utf-8")) if record.is_file()
                              else {"candidate": marker["id"], "status": "combat_interrupted"})
                    survey[marker["id"]] = result
                    atomic_json(journal, survey)
                    travel(client, atlas, target)
                pending.remove(marker)
                if marker["id"] in observations:
                    result.setdefault("guide_cast_second", observations[marker["id"]]["second"])
                survey[marker["id"]] = result
                atomic_json(journal, survey)
                output(result)
                loc, _ = position(client, atlas)
            coverage[map_id] = read_coverage_snapshot(client, atlas, journal.parent)
            if coverage_complete(coverage[map_id]):
                break
            field(client)
            loc, _ = position(client, atlas)
    full = bool(map_ids) and set(coverage) == set(map_ids) and all(
        coverage_complete(regions) for regions in coverage.values()
    )
    return {
        "scope": list(map_ids),
        "regions": coverage,
        "status": "verified" if full else "incomplete",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=(
            "catalog",
            "start",
            "status",
            "progress",
            "audit",
            "locate",
            "travel",
            "visit",
            "solve",
            "recheck",
            "investigate",
            "sweep",
        ),
    )
    parser.add_argument(
        "--execute", action="store_true", help="allow cloud launch or in-game input"
    )
    parser.add_argument(
        "--map", choices=SCENES, help="sweep defaults to all three world maps"
    )
    parser.add_argument(
        "--id", help="numeric community ID or q-number from the recorded route"
    )
    parser.add_argument(
        "--element", choices=ELEMENTS, help="element identified for the mechanism"
    )
    parser.add_argument(
        "--retry-missed",
        action="store_true",
        help="sweep: revisit sites without a verified result",
    )
    args = parser.parse_args(argv)
    if args.retry_missed and args.action != "sweep":
        parser.error("--retry-missed is only available for sweep")
    if args.action in ("solve", "visit", "travel", "recheck", "investigate") and args.id is None:
        parser.error("a point ID is required")
    if (
        args.id is not None
        and re.fullmatch(r"(?:q?|p[1-9][0-9]*-)[1-9][0-9]*", args.id) is None
    ):
        parser.error("invalid point ID")
    if args.action == "catalog":
        output(
            {
                k: {
                    "community": len(read_markers(MARKERS, k)),
                    "guide": len(guide_markers(k)),
                }
                for k in SCENES
            }
        )
        return 0
    if args.action != "status" and not args.execute:
        output({"mode": "preview", "action": args.action, "input_sent": False})
        return 0
    fork = Path(os.environ["AZP_ROOT"])
    if not (fork / "azp/cloud_session.py").is_file():
        raise ValueError("AZP_ROOT must contain the cloud-session fork")
    sys.path.insert(0, str(fork))
    from azp import coop
    from azp.screen_semantics import read_region_progress

    lock = runtime_root() / "state" / "azur-kibo.lock"
    active = args.action != "status"
    with (
        exclusive_lock(lock) if active else nullcontext(),
        coop.PhysicalInputMonitor() if active else nullcontext() as monitor,
    ):
        guard = CloudWindowTakeover(monitor) if active else None
        client = Cloud(guard, start=args.action in ("start", "sweep"))
        if active and client.sightings is not None:
            client.sightings.stage = "legacy_puzzle"
        if active and args.action not in ("start", "sweep"):
            from azp.cloud_session import _resume_screen

            im = client.frame()
            if (
                not world(im)
                and not map_title(im)
                and _resume_screen(im)[0]
                in ("exit_1020", "start_game", "start_journey")
            ):
                entrance(client)
        if args.action == "start":
            result = entrance(client)
        elif args.action == "status":
            im = client.frame()
            from azp.cloud_session import _resume_screen

            progress = read_region_progress(im)
            screen = (
                "region_panel"
                if progress["ok"]
                else "world"
                if world(im)
                else "adventure_map"
                if map_title(im)
                else _resume_screen(im)[0]
            )
            result = {
                "running": True,
                "screen": screen,
                "capture": "MaaFramework.PrintWindow",
                "size": im.size,
                "hud": observed_hud(im),
                "panel": progress,
            }
        elif args.action in ("progress", "audit"):
            frame = open_map(client)
            name = "".join(v["text"] for v in words(frame, (695, 20, 1260, 105)))
            if "夏露露村" in name:
                result = map_coverage(client, Atlas(NAV, "200000"))
            else:
                result = (
                    audit_regions(client)
                    if args.action == "audit"
                    else panel(client)[1]
                )
        elif args.action == "recheck":
            record = (
                runtime_root()
                / "state"
                / "azur-kibo"
                / f"{args.map or '100000'}-{args.id}.json"
            )
            result = reconcile(client, record)
        elif args.action == "sweep":
            entrance(client)
            last_disconnect = None
            while True:
                try:
                    result = sweep(
                        client, [args.map] if args.map else SCENES, args.retry_missed
                    )
                    break
                except CloudDisconnected:
                    # Only reconnect a repeated 1020 after another site made progress.
                    journal = runtime_root() / "state/azur-kibo/survey.json"
                    checkpoint = journal.stat().st_mtime_ns if journal.exists() else 0
                    if last_disconnect == checkpoint:
                        raise
                    last_disconnect = checkpoint
                    entrance(client)
        else:
            map_id = args.map or "100000"
            atlas = Atlas(NAV, map_id)
            markers = guide_markers(map_id) + read_markers(MARKERS, map_id)
            if args.action == "locate":
                loc, inliers = position(client, atlas)
                result = {
                    "position": loc,
                    "inliers": inliers,
                    "map": atlas.map["Name"],
                    "nearest": sorted(
                        markers, key=lambda p: math.dist(loc, (p["x"], p["y"]))
                    )[:8],
                }
            else:
                marker = next(
                    (m for m in markers if m["id"] == f"{map_id}/{args.id}"), None
                )
                if marker is None:
                    raise ValueError("Unknown Kibo marker on selected map")
                if args.action == "travel":
                    result = travel(client, atlas, (marker["x"], marker["y"]))
                elif args.action == "investigate":
                    result = investigate(client, atlas, marker)
                elif args.action == "visit":
                    result = {
                        "candidate": marker["id"],
                        "status": approach(client, atlas, marker),
                    }
                else:
                    result = solve(
                        client, atlas, marker, args.element or marker.get("element")
                    )
        output(result)
        if args.action in ("solve", "investigate") and result["status"] not in (
            "verified",
            "region_already_full",
        ):
            return 2
        if args.action == "visit" and result["status"] != "hint":
            return 2
        if args.action == "sweep" and result["status"] != "verified":
            return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ImportError, KeyError, OSError, RuntimeError, ValueError) as exc:
        output({"status": "blocked", "reason": str(exc)})
        sys.exit(2)
