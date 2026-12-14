"""Two-map flight survey. Rebuild coverage from confirmed airborne observations only."""

import json
import math
import time

from azur_cloud import CloudDisconnected, InputPaused, ScreenTimeout, entrance, field, open_map, output, world
from azur_flight_scan import SCENES, lanes
from azur_map import Atlas, MARKERS, NAV
from azur_navigation import map_fit, minimap_position, position
from project_paths import runtime_root
from runner import atomic_json, game_day
from .patrol_area import CITY_CENTER, CITY_MAP, excluded, patrol_travel, segment_allowed
from .state import read, timestamp
from .sweep_plan import FlightPlan, probe_reason, recent_failures


MAPS = ("100000", CITY_MAP)
SPACING = 160
RADIUS = 100
INTERVAL = 1.0
CELL = 10
LOW_RADIUS = 90
SURFACE_DISTANCE = 55
SURFACE_SECONDS = 12
# The old teleport buffer includes marked wild habitats. Fly around the central
# waypoint and observe its interior from the ring, without erasing any survey cells.
CORE_PX = 40 * SCENES[CITY_MAP].atlas_size / (SCENES[CITY_MAP].east - SCENES[CITY_MAP].west)


class Survey:
    """Cover a grid square only when its farthest corner is inside one detection disk."""

    def __init__(self, key, folder, markers, extra=None, night=(), *, low=False, bosses=(), charts=None):
        import numpy as np
        import cv2
        from hashlib import sha256

        scene = SCENES[key]
        self.key = key
        self.low = low
        self.folder = folder
        self.width = scene.east - scene.west
        self.scale = scene.atlas_size / self.width
        self.cols = [round(scene.atlas_xy(*a)[0] / self.scale, 3) for a, _ in lanes(scene, spacing=SPACING)]
        self.axis = np.arange(CELL / 2, self.width, CELL)
        self.strip = np.argmin(abs(self.axis[None, :] - np.array(self.cols)[:, None]), axis=0)
        self.open = np.ones((len(self.axis), len(self.axis)), dtype=bool)
        self.habitats = [(int(y / self.scale / CELL), int(x / self.scale / CELL)) for x, y in markers]
        charts = charts or folder
        boundary = read(charts / f"bounds-{key}.json", None)
        self.scope = "atlas"
        self.interior = self.open.copy()
        if boundary:
            if (
                boundary["map"] != key
                or boundary["basis"] != "reviewed_map_red_perimeter"
                or len(boundary["sources"]) < 2
            ):
                raise ValueError("Unverified survey boundary")
            for proof in boundary["sources"]:
                source = charts.parents[2] / "evidence/azur/dual-reviews" / proof["file"]
                if proof["inliers"] < 100 or sha256(source.read_bytes()).hexdigest() != proof["sha256"]:
                    raise ValueError("Survey map evidence unavailable")
            contour = np.asarray(boundary["atlas_xy"], dtype=float) / self.scale
            if (
                len(contour) < 10
                or not np.isfinite(contour).all()
                or contour.min() < 0
                or contour.max() > self.width
            ):
                raise ValueError("Map outline outside the chart")
            mask = np.zeros((self.width, self.width), np.uint8)
            cv2.fillPoly(mask, [np.rint(contour).astype(np.int32)], 1)
            grid = (slice(CELL // 2, None, CELL),) * 2
            # The outer margin covers edge cells and red-line digitization error.
            self.open = cv2.distanceTransform(1 - mask, cv2.DIST_L2, 5)[grid] <= 20
            self.interior = cv2.distanceTransform(mask, cv2.DIST_L2, 5)[grid] >= 22
            for row, col in self.habitats:
                self.open[row, col] = True
            self.scope = "reviewed_perimeter_plus_margin"
        self.total = int(self.open.sum())
        self.hazards = [(x, y, self.scale * 54) for x, y in bosses]
        self.obstructions = set()
        if key == CITY_MAP:
            self.hazards.append((*CITY_CENTER, CORE_PX))
        for x, y, radius in self.hazards:
            self.interior &= (
                np.hypot(self.axis[None, :] * self.scale - x, self.axis[:, None] * self.scale - y)
                > radius + 12 * self.scale
            )
        self.required = self.open.copy()
        self.habitat_mask = np.zeros_like(self.open)
        for p in self.habitats:
            self.habitat_mask[p] = True
        self.local_groups = int(self.habitat_mask.sum())
        self.night = np.zeros_like(self.open)
        for x, y in night:
            self.night[int(y / self.scale / CELL), int(x / self.scale / CELL)] = True
        for p, flags in (extra or {}).items():
            if self.required[p]:
                self.habitat_mask[p] = True
                self.night[p] |= bool(flags & 2)
        self.record_count = 0
        self.plan = FlightPlan(self)
        self.samples = 0
        self.unresolved_samples = 0
        self.anchor = None
        self.track = folder / (("low-" if low else "") + key + ".jsonl")
        self.gaps = []
        if self.track.exists():
            with self.track.open(encoding="utf8") as stream:
                for line in stream:
                    row = json.loads(line)
                    self.record_count += 1
                    self.ingest(row)

    def ingest(self, row):
        import numpy as np

        event = row["event"]
        self.plan.remember(row)
        if event in ("obstacle", "climb", "clearance"):
            self.anchor = None
        if event == "height_check":
            self.anchor = row["xy"] if row["stable_pairs"] >= 2 else None
        elif event == "obstacle":
            self.gaps.append(row)
            if row.get("reason") in {"switch_clearance", "no_advance", "no_progress", "boss_encounter"}:
                x, y = row["xy"]
                tile = (round(x / self.scale / 25), round(y / self.scale / 25))
                if tile not in self.obstructions:
                    self.obstructions.add(tile)
                    radius = self.scale * (60 if row["reason"] == "boss_encounter" else 25)
                    self.interior &= (
                        np.hypot(self.axis[None, :] * self.scale - x, self.axis[:, None] * self.scale - y)
                        > radius + 8 * self.scale
                    )
        elif event == "sample":
            if self.low and (self.anchor is None or row.get("surface", {}).get("xy") != self.anchor):
                self.unresolved_samples += 1
                return
            self.credit(row)

    def credit(self, row):
        if self.low and "surface" not in row:
            raise ValueError("Horizontal-only observation cannot enter the low flight ledger")
        if (
            row["map"] != self.key
            or row["from"] == row["to"]
            or row["to"] not in (1, 2, 3)
            or row["from"] not in (1, 2, 3)
            or row["flying"] is not True
            or row["inliers"] < 8
            or excluded(self.key, row["xy"], CORE_PX)
        ):
            raise ValueError("Invalid flight observation")
        x, y = (p / self.scale for p in row["xy"])
        if not (0 <= x <= self.width and 0 <= y <= self.width):
            raise ValueError("Flight fix outside the map")

        def window(center):
            return slice(max(0, int((center - RADIUS) // CELL)), int((center + RADIUS) // CELL) + 1)

        ix, iy = window(x), window(y)
        dx = abs(self.axis[ix] - x) + CELL / 2
        dy = abs(self.axis[iy] - y) + CELL / 2
        reach = radius_for_fix(row, self.scale)
        self.open[iy, ix] &= dx[None, :] ** 2 + dy[:, None] ** 2 > reach**2
        self.samples += 1

    def append(self, event):
        event.update(map=self.key, time=timestamp())
        self.ingest(event)
        with self.track.open("a", encoding="utf8") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")
        self.record_count += 1

    def summary(self):
        remaining = int(self.open.sum())
        return dict(
            name=SCENES[self.key].name,
            lanes=len(self.cols),
            samples=self.samples,
            excluded_unconfirmed=self.unresolved_samples,
            profile="ground_following" if self.low else "horizontal_history",
            scope=self.scope,
            outside=int(self.open.size) - self.total,
            grid_m=CELL,
            cells=self.total,
            remaining=remaining,
            pct=round(100 * (self.total - remaining) / self.total, 3),
            habitats=len(self.habitats),
            habitats_left=sum(bool(self.open[p]) for p in self.habitats),
            local_groups=self.local_groups,
            groups=int(self.habitat_mask.sum()),
            groups_left=int((self.open & self.habitat_mask).sum()),
            night_groups=int(self.night.sum()),
            night_spatial_gaps=int((self.open & self.night).sum()),
            obstacle_events=len(self.gaps),
            complete=remaining == 0,
        )

    def approach_point(self, x, y, row, strip):
        """Keep the main line at its planned x. At a shore, observe from the reachable side."""
        import numpy as np

        col = min(len(self.axis) - 1, max(0, int(x / CELL)))
        if self.interior[int(y / CELL), col]:
            return (x * self.scale, float(y * self.scale))
        candidates = np.flatnonzero(self.open[row] & (self.strip == strip))
        cx = self.axis[candidates].mean()
        dr, dc = np.nonzero(self.interior)
        best = ((self.axis[dr] - self.axis[row]) ** 2 + (self.axis[dc] - cx) ** 2).argmin()
        return (float(self.axis[dc[best]] * self.scale), float(self.axis[dr[best]] * self.scale))

    def target(self, loc, *, skip=()):
        """Expose the next lane without reserving it."""
        choice = self.plan.target(loc, skip=skip)
        if choice:
            section, start, end = choice
            return section[0], start, end
        return None

    def fill_target(self, loc, skip):
        """After the main passes, pick one attainable hover point per cluster of missing cells."""
        import cv2
        import numpy as np

        # Leave room for the 10 m stopping tolerance, cell corners and chart fallback.
        v = np.arange(-8, 9) * CELL
        kernel = ((v[:, None] ** 2 + v[None, :] ** 2) <= 75**2).astype(np.float32)

        def nearby(mask):
            return np.rint(cv2.filter2D(mask.astype(np.float32), -1, kernel, borderType=cv2.BORDER_CONSTANT))

        gain = nearby(self.open)
        groups = nearby(self.open & self.habitat_mask)
        x, y = self.axis[None, :] * self.scale, self.axis[:, None] * self.scale
        candidates = self.interior & (gain > 0)
        if self.key == CITY_MAP:
            candidates &= np.hypot(x - CITY_CENTER[0], y - CITY_CENTER[1]) > CORE_PX + 60
        for px, py in skip:
            candidates &= np.hypot(x - px, y - py) > 70 * self.scale
        if not candidates.any():
            return None
        distance = np.hypot(x - loc[0], y - loc[1]) / self.scale
        score = (gain + 2000 * groups) / (220 + distance)
        for event in self.gaps:
            px, py = event.get("target", event["xy"])
            score[np.hypot(x - px, y - py) < 95 * self.scale] *= 0.25
        row, col = np.unravel_index(np.argmax(np.where(candidates, score, -1)), score.shape)
        point = (float(x[0, col]), float(y[row, 0]))
        return int(self.strip[col]), point, point

    def ingress(self, avoid=()):
        """Join the largest remaining habitat group when the previous corridor stalled."""
        import numpy as np

        if not self.gaps:
            return None
        rr, cc = np.where(self.open & self.habitat_mask)
        if not len(rr):
            rr, cc = np.where(self.open)
        if not len(rr):
            return None
        points = np.column_stack((self.axis[cc], self.axis[rr]))
        # Density on the 160 m strips favours a fresh approach over a known blocked one.
        bins, counts = np.unique((points // SPACING).astype(int), axis=0, return_counts=True)
        for i in np.argsort(-counts):
            p = ((bins[i] + 0.5) * SPACING * self.scale).tolist()
            if any(math.dist(anchor, p)<300*self.scale for anchor in avoid):
                continue
            if not self.unsafe(p) and not any(math.dist(g["xy"], p) < 130 * self.scale for g in self.gaps):
                return p
        return None

    def add_challenge(self, xy):
        import numpy as np

        if any(math.dist((x,y), xy) < 5*self.scale for x,y,_ in self.hazards):
            return
        radius = 54*self.scale
        self.hazards.append((*xy, radius))
        self.interior &= np.hypot(self.axis[None,:]*self.scale-xy[0],
                                  self.axis[:,None]*self.scale-xy[1]) > radius + 12*self.scale

    def unsafe(self, xy, margin=0):
        return any(math.hypot(x - xy[0], y - xy[1]) < r + margin for x, y, r in self.hazards)

    def route(self, loc, dest):
        from .quests.boss_retreat import avoiding_route, _clear

        blockers = [h for h in self.hazards if not _clear(loc, dest, [h])]
        if not blockers:
            return []
        for _ in range(3):
            via = avoiding_route(loc, dest, blockers)
            if via is None:
                return None
            extra = [
                h
                for h in self.hazards
                if h not in blockers and any(not _clear(a, b, [h]) for a, b in zip([loc, *via], [*via, dest]))
            ]
            if not extra:
                return via
            blockers.extend(extra)
        return None


def radius_for_fix(row, scale):
    """Only a bracketed stationary role switch can use the adventure map as a fallback."""
    radius = RADIUS
    if "surface" in row:
        proof = row["surface"]
        if (
            proof["stable_pairs"] < 2
            or not 0 <= proof["age_s"] <= SURFACE_SECONDS
            or math.dist(row["xy"], proof["xy"]) > SURFACE_DISTANCE * scale
        ):
            raise ValueError("Stale or missing terrain reference")
        radius = LOW_RADIUS
    if row.get("basis", "minimap") == "minimap":
        return radius
    if (
        row.get("basis") != "stationary_map_pair"
        or row["inliers"] < 50
        or row["before_inliers"] < 50
        or not math.dist(row["xy"], row["before_xy"]) <= 3 * scale
    ):
        raise ValueError("Unverified stationary flight position")
    return radius - 5


class TrialEnd(Exception):
    pass


def checkpoint(client):
    deadline = getattr(client, "survey_deadline", None)
    if isinstance(deadline, (int, float)):
        extra = getattr(client, "survey_extra", 0)
        if isinstance(extra, int) and extra > 0 and not client.survey_rerouted:
            deadline += extra
        if time.monotonic() < deadline:
            return
        client.release()
        raise TrialEnd


class Pilot:
    """A single input owner for navigation, role changes and stop-on-sighting."""

    def __init__(self, client, atlas, survey, refresh, loc, report):
        self.client, self.atlas, self.survey = client, atlas, survey
        self.refresh = refresh
        self.refresh.fast_label = True
        self.loc, self.report = loc, report
        self.last_fix = time.monotonic()
        self.next_switch = self.last_fix
        self.sent = self.last_report = None
        self.forward = False
        self.forward_since = None
        self.heading = None
        self.last_turn = 0
        self.switched = 0
        self.rejections = 0
        self.started = self.last_fix
        self.last_slot = None
        self.last_chart = None
        self.next_map_sample = None
        self.resynced = False
        self.recoveries = 0
        self.last_recovery = None
        self.recovered_at = self.started
        self.surface = None
        self.next_descent = 0.0
        self.surface_failures = 0
        self.probe_at = None
        self.last_skip = None

    def surface_proof(self):
        if not self.surface:
            return None
        age = time.monotonic() - self.surface["at"]
        if (
            age > SURFACE_SECONDS
            or math.dist(self.loc, self.surface["xy"]) > SURFACE_DISTANCE * self.survey.scale
        ):
            return None
        return dict(stable_pairs=self.surface["stable_pairs"], xy=self.surface["xy"], age_s=round(age, 3))

    def level(self):
        from .sweep_height import probe
        from .flight import climb

        self.move(False)
        self.surface = None
        if self.survey.unsafe(self.loc):
            raise RuntimeError("Reposition before descending near a boss")
        frame, event = probe(
            self.client, attempts=6 if not self.switched else 4, cruising=self.probe_at is not None
        )
        if not self.fix(frame):
            self.loc, _ = position(self.client, self.atlas)
            self.client.watch.fix(self.atlas, self.loc)
            field(self.client)
        event.update(xy=self.loc, clearance_s=0.6 if event["stable_pairs"] >= 2 else 0.0)
        self.probe_at = self.loc
        self.last_skip = None
        self.survey.append(event)
        if event["stable_pairs"] >= 2:
            self.surface_failures = 0
            # Leave clearance for rocks without repeatedly climbing above the tree line.
            if not climb(self.client, event["clearance_s"]):
                self.refresh.flight_sample(self.client.frame())
                return
            self.surface = dict(event, at=time.monotonic())
        else:
            self.surface_failures += 1
            # A downward probe can slide along an incline. Seek a new surface, not
            # another series of identical observations against the same obstacle.
            if self.surface_failures % 3 == 0:
                self.survey.append(dict(event="obstacle", xy=self.loc, reason="surface_unconfirmed"))
                self.step_clear("a" if self.surface_failures % 2 else "d")
            # Failed texture matching alone is not evidence of an obstacle.
            self.next_descent = time.monotonic() + 10
            if self.surface_failures >= 9:
                raise RuntimeError("Several different terrain references remain unconfirmed")
        self.last_fix = self.recovered_at = time.monotonic()

    def record_switch(self, row):
        if self.survey.low:
            proof = self.surface_proof()
            if not proof:
                self.survey.append(dict(event="height_unverified", xy=self.loc))
                return
            row["surface"] = proof
        self.survey.append(row)

    def clear_wall(self):
        from .flight import climb

        c = self.client
        self.move(False)
        if self.last_recovery is None or math.dist(self.loc, self.last_recovery) > self.survey.scale * 35:
            self.recoveries = 0
        if self.recoveries >= 4:
            self.brake()
            self.survey.append(dict(event="obstacle", xy=self.loc, reason="switch_clearance"))
            raise RuntimeError("No safe clearance after four different flight maneuvers")
        self.last_recovery = self.loc
        self.recoveries += 1
        if self.recoveries >= 2:
            self.step_clear(("s", "d", "a")[self.recoveries - 2])
        self.surface = None
        duration = 1.8 if self.recoveries == 1 else 2.2
        self.survey.append(dict(event="climb", xy=self.loc, seconds=duration))
        if not climb(c, duration):
            raise RuntimeError("Flight clearance interrupted")
        self.heading = None
        self.last_fix = time.monotonic()
        self.recovered_at = self.last_fix
        self.next_descent = self.last_fix + 8
        self.rejections = 0

    def step_clear(self, key):
        """Back out of an overhang before another climb, with no coverage credit."""
        c = self.client
        self.surface = None
        self.brake()
        if (
            self.survey.key == CITY_MAP
            and math.dist(self.loc, CITY_CENTER) < CORE_PX + 35 * self.survey.scale
        ):
            raise RuntimeError("Not enough room to reverse near the central waypoint")

        def safe_frame():
            from .takeoff import mount_mode

            frame = c.frame()
            if mount_mode(frame) != "flying":
                raise RuntimeError("Flight interrupted during clearance")
            return frame

        safe_frame()
        origin = self.loc
        if not c.backend.key_down(key, gw=c.window):
            raise RuntimeError("No response to clearance key")
        try:
            until = time.monotonic() + 1.7
            while time.monotonic() < until:
                safe_frame()
        finally:
            c.release()
        time.sleep(0.3)
        frame = safe_frame()
        if not self.fix(frame):
            self.loc, _ = position(c, self.atlas)
            c.watch.fix(self.atlas, self.loc)
            field(c)
        self.survey.append(dict(event="clearance", key=key, xy=self.loc, previous=origin))
        self.heading = None

    def brake(self):
        self.client.release()
        self.forward = False
        self.client.check()
        if not self.client.backend.key_up("w", gw=self.client.window):
            raise RuntimeError("Flight brake not delivered")

    def move(self, enabled):
        c = self.client
        if enabled == self.forward:
            return
        if enabled:
            c.check()
            if not c.backend.key_down("w", gw=c.window):
                raise RuntimeError("Forward key not delivered")
            self.forward_since = time.monotonic()
        else:
            c.release()
        self.forward = enabled

    def fix(self, frame):
        found = minimap_position(self.atlas, frame, self.loc)
        if found is None:
            found = minimap_position(self.atlas, frame, None)
        if found is not None:
            xy, quality, _ = found
            now = time.monotonic()
            if math.dist(xy, self.loc) <= self.survey.scale * (12 + 24 * (now - self.last_fix)):
                self.last_fix = now
                self.loc = xy.tolist()
                self.client.watch.fix(self.atlas, self.loc)
                return int(quality)
        return 0

    def sample(self, frame):
        from azur_cloud import observed_hud
        import numpy as np

        c = self.client

        def dim(im):
            hud = observed_hud(im)
            if (
                not hud["in_world_hud"]
                or not hud["is_flying"]
                or any(hud[k] for k in ("loading", "confirm_dialog", "in_combat", "hazard_vignette"))
            ):
                return False
            slots = self.refresh.read_hud(np.asarray(im.convert("RGB"))[:, :, ::-1])
            return len(slots) == 3 and all(25 < v < 100 for v in slots)

        if dim(frame) and not self.refresh.match_label(frame):
            self.move(False)
            proof = c.frame()
            if dim(proof) and not self.refresh.match_label(proof):
                # Re-establish a known slot on two safe airborne HUDs. This is not a credited change.
                target = 1 if self.last_slot == 2 else 2
                c.key(str(target))
                self.resynced = True
                self.next_switch = time.monotonic() + INTERVAL
                self.survey.append(dict(event="dim_badges", xy=self.loc, target=target))
                time.sleep(0.35)
                return self.refresh.flight_sample(expected=target)
            frame = proof
        return self.refresh.flight_sample(frame)

    def observe(self):
        from azp.minimap import estimate_player_heading

        c = self.client
        self.resynced = False
        if self.forward and time.monotonic() - self.forward_since >= 2.0:
            self.move(False)
        frame = c.frame()
        frame, sample = self.sample(frame)
        self.last_slot = sample["leader"]
        if not c.held:
            self.forward = False
        now = time.monotonic()
        if self.heading is None:
            self.heading = estimate_player_heading(frame)
        change = None
        if 0 < self.next_switch - now < 0.34:
            time.sleep(self.next_switch - now)
            now = time.monotonic()
        if now >= self.next_switch:
            leader = sample["leader"]
            import numpy as np

            slots = self.refresh.read_hud(np.asarray(frame.convert("RGB"))[:, :, ::-1])
            count = 3 if len(slots) >= 3 and slots[2] else 2
            target = leader % count + 1
            sent = time.monotonic()
            c.key(str(target))
            self.next_switch = sent + INTERVAL + 0.04
            time.sleep(0.22)
            frame, after = self.sample(c.frame())
            if self.resynced:
                return False
            if after["leader"] != target:
                # During motion the cloud HUD may update one frame after the switch.
                # A positively unchanged slot is a missed tick, never an observation.
                until = sent + INTERVAL
                while after["leader"] == leader and time.monotonic() < until:
                    frame, after = self.sample(c.frame())
                    if self.resynced:
                        return False
                if after["leader"] != target:
                    self.move(False)
                    if after["leader"] != leader:
                        raise RuntimeError("Unexpected active character while switching")
                    self.rejections += 1
                    self.survey.append(
                        dict(event="unchanged_leader", xy=self.loc, leader=leader, target=target)
                    )
                    if self.rejections >= 2:
                        self.clear_wall()
                        return False
                    self.next_switch = time.monotonic() + 0.25
                    self.fix(frame)
                    return False
            self.rejections = 0
            if not c.held:
                self.forward = False
            self.switched += 1
            self.last_slot = target
            gap = round(sent - self.sent, 3) if self.sent else None
            self.sent = sent
            change = {
                "from": leader,
                "to": after["leader"],
                "interval_s": gap,
                "confirmation_s": round(time.monotonic() - sent, 3),
            }
        quality = self.fix(frame)
        if excluded(self.survey.key, self.loc, CORE_PX):
            self.move(False)
            raise RuntimeError("City buffer reached; review the current fix")
        if quality and change:
            self.record_switch(dict(event="sample", xy=self.loc, inliers=quality, flying=True, **change))
        if not quality and time.monotonic() - self.last_fix > 1.8:
            self.move(False)
            self.loc, inliers = position(c, self.atlas)
            c.watch.fix(self.atlas, self.loc)
            frame, check = self.sample(field(c))
            self.last_fix = time.monotonic()
            self.heading = estimate_player_heading(frame)
            self.survey.append(dict(event="map_fix", xy=self.loc, inliers=int(inliers)))
            if excluded(self.survey.key, self.loc, CORE_PX):
                raise RuntimeError("City buffer reached on map check")
            if inliers >= 50 and (
                not self.next_map_sample or math.dist(self.loc, self.next_map_sample) > 32 * self.survey.scale
            ):
                self.stationary_sample(check["leader"], int(inliers))
                self.last_fix = time.monotonic()
            self.last_chart = self.last_fix
            return True
        return bool(quality) and not self.rejections

    def stationary_sample(self, leader, quality):
        """Bracket a fresh switch between independent chart reads on sparse terrain."""
        c = self.client
        self.resynced = False
        first = self.loc
        target = 1 if leader != 1 else 2
        sent = time.monotonic()
        c.key(str(target))
        self.next_switch = sent + INTERVAL
        time.sleep(0.35)
        _, after = self.sample(c.frame())
        if after["leader"] != target or self.resynced:
            return
        delay = time.monotonic() - sent
        self.switched += 1
        self.last_slot = target
        gap = round(sent - self.sent, 3) if self.sent else None
        self.sent = sent
        self.loc, n = position(c, self.atlas)
        c.watch.fix(self.atlas, self.loc)
        _, final = self.sample(field(c))
        if (
            self.resynced
            or final["leader"] != target
            or n < 50
            or math.dist(first, self.loc) > 3 * self.survey.scale
            or excluded(self.survey.key, self.loc, CORE_PX)
        ):
            return
        self.next_map_sample = self.loc
        self.record_switch(
            {
                "event": "sample",
                "from": leader,
                "to": target,
                "flying": True,
                "xy": self.loc,
                "inliers": int(n),
                "basis": "stationary_map_pair",
                "before_xy": first,
                "before_inliers": quality,
                "interval_s": gap,
                "confirmation_s": round(delay, 3),
            }
        )

    def leg(self, dest, lane):
        c, survey = self.client, self.survey
        scale = survey.scale
        best, last_gain, rises = math.inf, time.monotonic(), 0
        start = self.loc
        wall_time = time.monotonic()
        while True:
            checkpoint(c)
            if survey.unsafe(self.loc):
                self.move(False)
                raise RuntimeError("Reposition before entering a guarded patrol area")
            if survey.low and not self.surface_proof() and time.monotonic() >= self.next_descent:
                decision = probe_reason(survey, self.loc, self.probe_at, self.surface_failures)
                if decision == "measure":
                    self.level()
                    last_gain = time.monotonic()
                    if survey.plan.stalled():
                        self.move(False)
                        c.survey_pending_reroute = (survey.key, survey.plan.previous, self.loc)
                        survey.append(
                            dict(
                                event="obstacle",
                                reason="no_terrain_gain",
                                xy=self.loc,
                                target=dest,
                                section=survey.plan.previous,
                                failed_checks=survey.plan.dry_checks,
                            )
                        )
                        return False
                elif decision != self.last_skip:
                    survey.append(dict(event="probe_skipped", reason=decision, xy=self.loc))
                    self.last_skip = decision
            previous, advancing = self.loc, self.forward
            fixed = self.observe()
            pending = getattr(c, "survey_pending_reroute", None)
            if fixed and isinstance(pending, tuple):
                key, section, origin = pending
                if (
                    key == survey.key
                    and section != survey.plan.previous
                    and math.dist(origin, self.loc) >= 10 * scale
                ):
                    survey.append(
                        dict(
                            event="reroute_confirmed",
                            xy=self.loc,
                            previous=section,
                            section=survey.plan.previous,
                        )
                    )
                    c.survey_pending_reroute = None
                    c.survey_rerouted = True
                    checkpoint(c)
            now = time.monotonic()
            distance = math.dist(self.loc, dest) / scale
            if self.last_report is None or now - self.last_report >= 12:
                self.report(
                    "flying",
                    map=survey.key,
                    lane=lane + 1,
                    xy=self.loc,
                    target=dest,
                    remaining_m=round(distance, 1),
                    switches=self.switched,
                    duration_s=round(now - self.started, 1),
                )
                self.last_report = now
            if fixed and distance <= 10:
                self.move(False)
                return True
            if distance < best - 2:
                best, last_gain, rises = distance, now, 0
                wall_time = now
            elif fixed and self.last_chart == self.last_fix:
                # Exclude time spent taking a fresh chart fix from the motion timeout.
                last_gain = now
                if self.forward:
                    self.move(False)
            if now - wall_time > 40:
                self.brake()
                survey.append(
                    dict(event="obstacle", xy=self.loc, target=dest, lane=lane, reason="no_progress")
                )
                return False
            last_gain = max(last_gain, self.recovered_at)
            if now - last_gain > 5:
                self.move(False)
                if rises >= 3:
                    survey.append(
                        dict(
                            event="obstacle",
                            xy=self.loc,
                            target=dest,
                            lane=lane,
                            reason="no_advance" if fixed else "localization_lost",
                        )
                    )
                    return False
                rises += 1
                if rises > 1:
                    self.step_clear("s" if rises == 2 else "d")
                from .flight import climb

                self.surface = None
                if not climb(c, min(2.4, 1.1 * rises)):
                    self.refresh.flight_sample(c.frame())
                last_gain = time.monotonic()
                self.next_descent = last_gain + 8
                self.last_fix = last_gain
                self.heading = None
                continue
            if not fixed:
                continue
            if advancing and now - self.last_turn > 0.8 and math.dist(previous, self.loc) > scale * 1.5:
                self.heading = math.degrees(math.atan2(self.loc[0] - previous[0], previous[1] - self.loc[1]))
            route = survey.route(self.loc, dest)
            if route is None:
                self.move(False)
                return False
            aim = route[0] if route else dest
            dx, dy = aim[0] - self.loc[0], self.loc[1] - aim[1]
            if not route and abs(start[0] - dest[0]) < 15 * scale:
                dy = max(-44 * scale, min(44 * scale, dy))
            wanted = math.degrees(math.atan2(dx, dy))
            if self.heading is None:
                self.move(False)
                continue
            turn = (wanted - self.heading + 180) % 360 - 180
            if abs(turn) > 8 and now - self.last_turn > 0.65:
                self.move(False)
                c.check()
                if not c.backend.turn_camera(round(turn * 5.8), 0, gw=c.window):
                    raise RuntimeError("Flight turn not delivered")
                self.heading, self.last_turn = wanted, time.monotonic()
            if not segment_allowed(survey.key, self.loc, aim, CORE_PX):
                self.move(False)
                return False
            self.move(True)

    def approach(self, entry):
        from azur_navigation import travel_to_node, WaypointUnavailable

        survey = self.survey
        c = self.client
        option = survey.plan.transfer(self.loc, entry, self.atlas.map["Teleports"])
        if not option:
            survey.append(dict(event="direct_flight", xy=self.loc, target=entry))
            return
        saving, node = option
        self.move(False)
        self.surface = self.probe_at = None
        survey.append(
            dict(
                event="landing_reserved",
                node=node["Name"],
                xy=self.loc,
                target=entry,
                estimated_saving_s=round(saving, 1),
            )
        )
        self.report("shortcut", map=survey.key, node=node["Name"], target=entry)
        try:
            landing = travel_to_node(c, self.atlas, node)
        except WaypointUnavailable:
            field(c)
            self.heading = None
            return
        self.loc = landing["position"]
        c.watch.fix(self.atlas, self.loc)
        self.refresh = prepare_team(c, self.atlas, landing, self.loc, self.report)
        self.refresh.fast_label = True
        # Takeoff recovery may have moved to a different verified landing.
        self.loc = c.watch.last_fix["atlas_xy"]
        self.last_fix = time.monotonic()
        self.heading = self.last_slot = self.next_map_sample = None
        self.surface_failures = self.rejections = 0

    def run(self):
        plan = self.survey.plan
        try:
            while self.survey.open.any():
                checkpoint(self.client)
                if self.survey.unsafe(self.loc):
                    raise RuntimeError("Reposition before continuing near a boss")
                chosen = plan.target(self.loc)
                if not chosen:
                    self.survey.append(
                        dict(event="strip_pass_end", xy=self.loc, remaining=int(self.survey.open.sum()))
                    )
                    break
                section, entry, endpoint = chosen
                lane = section[0]
                self.survey.append(
                    dict(event="strip_start", section=section, entry=entry, target=endpoint, xy=self.loc)
                )
                before = int(self.survey.open.sum())
                reached = False
                try:
                    self.approach(entry)
                    reached = self.leg(entry, lane) and (endpoint == entry or self.leg(endpoint, lane))
                finally:
                    if not reached:
                        self.surface = None
                    self.survey.append(
                        dict(
                            event="strip_end",
                            section=section,
                            xy=self.loc,
                            gain=before - int(self.survey.open.sum()),
                            reached=reached,
                        )
                    )
        finally:
            self.client.release()


def leave_home(client):
    from azur_cloud import words, world, observed_hud

    def home(frame):
        names = {r["text"] for r in words(frame, (1580, 675, 1900, 836))}
        return {"家园中枢", "离开家园"} <= names

    def exit_button(frame):
        labels = words(frame, (420, 300, 1500, 810))
        prompt = "".join(r["text"] for r in labels)
        buttons = [r["center"] for r in labels if r["text"] in ("确认", "确定")]
        if (
            "离开" in prompt
            and "家园" in prompt
            and "取消" in prompt
            and len(buttons) == 1
            and not any(k in prompt for k in ("购买", "付费", "消耗"))
        ):
            return buttons[0]

    frame = client.frame()
    if home(frame) and home(client.frame()):
        client.key("h")
        time.sleep(0.9)
        frame = client.wait(
            lambda f: world(f) or observed_hud(f)["confirm_dialog"], description="leave home prompt"
        )
    if observed_hud(frame)["confirm_dialog"]:
        button = exit_button(frame)
        if not button:
            raise RuntimeError("Unrecognized home exit dialog")
        client.click(button)
        client.wait(world, timeout=35, description="world after exit from home")


def prepare_team(client, atlas, landing, loc, report):
    from .rare import Refresh
    from .takeoff import mount_mode

    key = atlas.map["Id"]
    start = time.monotonic()

    def takeoff(event):
        report("takeoff", map=key, detail=event)

    cached = getattr(client, "survey_team", None)
    frame = field(client)
    if cached is not None and cached.same_team(client):
        report(
            "team_reused",
            map=key,
            xy=loc,
            node=landing["node"] if landing else None,
            checked_s=round(time.monotonic() - start, 2),
        )
        if mount_mode(frame) != "flying":
            cached.ensure_flight(atlas, client.frame(), takeoff)
        cached.flight_sample(client.frame())
        return cached
    report("formation", map=key, xy=loc, node=landing["node"] if landing else None)
    refresh = Refresh(client, atlas, landing=landing, destination=loc, record_takeoff=takeoff)
    client.survey_team = refresh
    return refresh


def safe_reposition(client, atlas, survey, target, recent):
    exclude = recent[-1]["node"] if recent else None
    if any(survey.plan.allowed(n) and n["Name"] != exclude for n in atlas.map["Teleports"]):
        return patrol_travel(client, atlas, target, exclude=exclude)
    # Safety relocation must remain possible after all normal shortcuts were used.
    avoid = {r["node"] for r in recent}
    normal = client.survey_node_allowed
    client.survey_node_allowed = lambda n: (
        n["Name"] not in avoid and n["Name"].endswith(("星脉节点", "简易节点"))
        and survey.plan.safe_node(n)
    )
    try:
        return patrol_travel(client, atlas, target, exclude=exclude)
    finally:
        client.survey_node_allowed = normal


def fly(client, survey, report, *, airborne=False, escaped=None):
    from .rare import Refresh

    key = survey.key
    atlas = Atlas(NAV, key)
    report("locating", map=key)
    client.watch.last_fix = client.watch.atlas = None
    landing = None
    center = [SCENES[key].atlas_size / 2] * 2
    if airborne:
        from azur_cloud import map_title

        if map_title(client.frame()):
            field(client)
        refresh = Refresh.airborne(client)
        client.survey_team = refresh
        found = minimap_position(atlas, client.frame(), None)
        if found is None:
            loc, _ = position(client, atlas)
            field(client)
        else:
            loc = found[0].tolist()
        client.watch.fix(atlas, loc)
        report("airborne_resume", map=key, xy=loc)
        Pilot(client, atlas, survey, refresh, loc, report).run()
        return
    if escaped is not None:
        # Reuse the verified retreat landing for formation checks, without a second transfer.
        landing = escaped
        loc = landing["position"]
    elif map_fit(atlas, open_map(client)):
        loc, _ = position(client, atlas)
        # Repeatedly arriving at the same node can return to the same blocked corridor.
        history = read(runtime_root() / "state/azur/dual-160m/transit.json", {}).get("quest_landings", [])
        recent = [
            r
            for r in history[-3:]
            if any(n["Name"] == r["node"] and n["ArrivalMapId"] == key for n in atlas.map["Teleports"])
        ]
        ingress = survey.ingress([r["position"] for r in recent])
        if ingress and (
            survey.unsafe(loc) or any(math.dist(loc, g["xy"]) < 100 * survey.scale for g in survey.gaps)
        ):
            option = survey.plan.transfer(loc, ingress, atlas.map["Teleports"])
            if option is None and not survey.unsafe(loc):
                ingress = None
            elif option:
                from azur_navigation import travel_to_node, WaypointUnavailable

                saving, node = option
                report("alternative_ingress", map=key, xy=loc, target=ingress, node=node["Name"])
                survey.append(
                    dict(
                        event="landing_reserved",
                        node=node["Name"],
                        xy=loc,
                        target=ingress,
                        estimated_saving_s=round(saving, 1),
                    )
                )
                try:
                    landing = travel_to_node(client, atlas, node)
                except WaypointUnavailable:
                    field(client)
                if landing:
                    loc = landing["position"]
        if survey.unsafe(loc):
            ingress = ingress or center
            report("alternative_ingress", map=key, xy=loc, target=ingress)
            landing = safe_reposition(client, atlas, survey, ingress, recent)
            loc = landing["position"]
    else:
        landing = patrol_travel(client, atlas, center)
        loc = landing["position"]
    if excluded(key, loc):
        landing = patrol_travel(client, atlas, loc)
        loc = landing["position"]
    client.watch.fix(atlas, loc)
    refresh=prepare_team(client,atlas,landing,loc,report)
    from .flight import climb

    if not survey.low and not climb(client, 3.0):
        raise RuntimeError("Initial flight clearance interrupted")
    loc, _ = position(client, atlas)
    client.watch.fix(atlas, loc)
    field(client)
    Pilot(client, atlas, survey, refresh, loc, report).run()


def recognized_recovery(client, frame, reason):
    """Only explicit, verified field problems may change the point of entry."""
    from azur_cloud import observed_hud
    from .takeoff import mount_mode

    hud = observed_hud(frame)
    if not hud["in_world_hud"] or any(
        hud[k] for k in ("loading", "confirm_dialog", "in_combat", "hazard_vignette")
    ):
        return False
    recognized = (
        "No safe clearance after",
        "Several different terrain references",
        "Reposition before",
        "Not enough room to reverse",
        "Flight interrupted during clearance",
        "No safe flight HUD during altitude check",
        "Flight clearance interrupted",
        "Flight observation unresolved:",
        "City buffer reached",
    )
    return str(reason).startswith(recognized) and mount_mode(frame) in ("flying", "on_foot", "grounded_mount")


def record_landings(survey, record):
    """Track mandatory formation and recovery landings as well as planned shortcuts."""

    def observe(node, position=None):
        record(node, position)
        if position is not None:
            survey.append(dict(event="landing_used", node=node, xy=position))

    return observe


def guarded_fly(client, survey, report, airborne, ledger, escaped=None):
    from .session import Sighting
    from .sweep_challenge import ChallengeWatch

    guard = ChallengeWatch(client, ledger)
    client.survey_guard = guard
    try:
        fly(client, survey, report, airborne=airborne, escaped=escaped)
    except (Sighting, InputPaused, CloudDisconnected):
        raise
    except RuntimeError:
        client.release()
        client.survey_guard = None
        if not ledger.get("pending_quest_travel"):
            guard(client.frame(), force=True)
        raise
    finally:
        client.survey_guard = None


def patrol_maps(client, surveys, report, args, folder):
    from .quests.completion import waypoint_observer
    from .sweep_challenge import ChallengeEntered, escape
    from .session import Sighting
    from azp.cloud_session import _resume_screen

    transit = folder / "transit.json"
    ledger = read(transit, {})
    if ledger.get("pending_quest_travel") or ledger.get("pending_challenge_exit"):
        raise RuntimeError("Unresolved flight transfer. Check the original landing")
    record = waypoint_observer(transit, ledger)
    airborne = args.resume_airborne
    if not airborne:
        leave_home(client)
    for key, survey in surveys.items():
        if key == CITY_MAP and surveys[MAPS[0]].open.any() and not args.city_first:
            break
        client.quest_travel_observer = record_landings(survey, record)
        client.survey_node_allowed = survey.plan.allowed
        for zone in ledger.get("challenge_zones", []):
            if zone["map"] == key:
                survey.add_challenge(zone["xy"])
        last_escape = None
        escaped = None
        last_resume = None
        previous_remaining = int(survey.open.sum())
        empty_entries = 0
        while survey.open.any():
            try:
                checkpoint(client)
                landing, escaped = escaped, None
                guarded_fly(client, survey, report, airborne, ledger, landing)
                airborne = False
                break
            except ChallengeEntered:
                escaped = escape(client, Atlas(NAV, key), survey, transit, ledger, report)
                if last_escape == survey.samples:
                    raise RuntimeError("Second challenge escaped without new observations; holding at safe landing")
                last_escape = survey.samples
                airborne = False
                continue
            except (Sighting, InputPaused):
                raise
            except RuntimeError as exc:
                client.release()
                if ledger.get("pending_quest_travel"):
                    raise
                frame = client.frame()
                if recognized_recovery(client, frame, exc):
                    fresh = client.frame()
                    if not recognized_recovery(client, fresh, exc):
                        raise
                    current = int(survey.open.sum())
                    empty_entries = empty_entries + 1 if current == previous_remaining else 0
                    if empty_entries >= 2:
                        raise
                    previous_remaining = current
                    loc = client.watch.last_fix
                    if not loc or loc["map"] != key:
                        raise
                    survey.append(dict(event="obstacle", reason="verified_field_hold", xy=loc["atlas_xy"]))
                    report("alternate_landing", map=key, reason=str(exc), xy=loc["atlas_xy"])
                    airborne = False
                    continue
                if last_resume is not None and survey.samples - last_resume < 5:
                    raise
                if world(frame) or _resume_screen(frame)[0] != "exit_1020":
                    raise
                last_resume = survey.samples
                client.survey_team = None
                report("reconnecting", map=key, reason="exit_1020")
                client.check()
                entrance(client, allow_home=True)
                leave_home(client)
                airborne = False


def run(args):
    from .session import connect, Sighting

    root = runtime_root()
    charts = root / "state/azur/dual-160m"
    day = game_day() if args.today else None
    folder = charts / day if day else charts
    maps = MAPS[::-1] if args.city_first else MAPS
    surveys = {}
    for key in maps:
        from .sweep_groups import hints, boss_locations
        from .sweep_challenge import challenge_locations

        records = json.loads((MARKERS / f"markers_{key[:3]}.json").read_text("utf-8-sig"))
        habitats = [r for r in records if (r["t"], r["sub"]) == (5, 3)]
        points = [(r["x"], r["y"]) for r in habitats]
        night = [(r["x"], r["y"]) for r in habitats if "夜晚" in r["n"] or "夜间" in r["n"]]
        surveys[key] = Survey(
            key,
            folder,
            points,
            hints(MARKERS, key, CELL),
            night,
            low=not args.flat_history,
            bosses=boss_locations(MARKERS, key, records) + challenge_locations(records),
            charts=charts,
        )

    def summary():
        return dict(
            game_day=day,
            spacing_m=SPACING,
            radius_m=RADIUS,
            switch_seconds=INTERVAL,
            horizontal_budget_m=RADIUS if args.flat_history else LOW_RADIUS,
            maps={k: s.summary() for k, s in surveys.items()},
        )

    if not args.execute:
        if args.audit_flight:
            from .sweep_audit import audit

            checked = audit(surveys)
            ok = all(m["identical_coverage"] for m in checked.values())
            return dict(
                status="consistent" if ok else "mismatch", input_sent=False, maps=checked
            ), 0 if ok else 2
        return dict(status="preview", input_sent=False, **summary()), 0
    if all(not s.open.any() for s in surveys.values()):
        return dict(status="finished", input_sent=False, **summary()), 0
    transfers = read(charts / "transit.json", {})
    if transfers.get("pending_quest_travel") or transfers.get("pending_challenge_exit"):
        return dict(status="partial", reason="Unresolved survey travel or challenge exit", input_sent=False, **summary()), 2
    path = folder / "progress.json"
    import os
    from uuid import uuid4

    run_id = uuid4().hex
    stream = folder / "events.jsonl"
    if stream.exists():
        with stream.open(encoding="utf8") as log:
            history = [json.loads(line) for line in log]
        catalog = json.loads((NAV / "maps.json").read_text("utf-8-sig"))
        for event in history:
            key = event.get("map")
            if (
                key in surveys
                and event["phase"] in ("formation", "team_reused")
                and event.get("xy")
                and "node" not in event
            ):
                region = next(m for m in catalog["Maps"] if m["Id"] == key)
                nodes = [
                    n
                    for n in region["Teleports"]
                    if n["ArrivalMapId"] == key
                    and math.dist(event["xy"], (n["LandingX"], n["LandingY"])) < 30
                ]
                if len(nodes) == 1:
                    event["node"] = nodes[0]["Name"]
        for key, name in recent_failures(history):
            if key in surveys:
                surveys[key].plan.bad_landings.add(name)

    def report(phase, **data):
        row = dict(phase=phase, time=timestamp(), run=run_id, pid=os.getpid(), **data, **summary())
        atomic_json(path, row)
        if phase != "flying":
            with stream.open("a", encoding="utf8") as log:
                log.write(json.dumps(row, ensure_ascii=False) + "\n")
        if not args.events_only or phase in ("paused", "interrupted", "partial", "finished"):
            output(row)

    try:
        with connect(
            True, start=args.start, survey=True, survey_under_exploration_pause=args.under_exploration_pause
        ) as client:
            try:
                client.survey_deadline = time.monotonic() + args.trial_seconds if args.trial_seconds else None
                client.survey_extra = args.reroute_extra_seconds
                client.survey_rerouted = False
                client.survey_pending_reroute = None
                report("survey_started", trial_seconds=args.trial_seconds, reroute_extra_seconds=client.survey_extra)
                patrol_maps(client, surveys, report, args, charts)
            except TrialEnd:
                from .sweep_hover import stop_and_verify

                client.release()
                hover = stop_and_verify(client.frame(), client.frame, lambda: client.key("s"))
                report("trial_stopped", hover=hover, rerouted=client.survey_rerouted)
                return dict(status="trial_stopped", hover=hover, **summary()), 2
            finally:
                client.release()
    except Sighting:
        event = read(root / "state/azur/latest-sighting.json", {})
        report("paused", reason="sighting", sighting=event)
        return dict(status="paused", sighting=event, **summary()), 3
    except InputPaused as exc:
        report("paused", reason=exc.reason)
        return dict(status="paused", reason=exc.reason, **summary()), 3
    except (CloudDisconnected, ScreenTimeout, RuntimeError) as exc:
        report("interrupted", reason=str(exc))
        return dict(status="partial", reason=str(exc), **summary()), 2
    from .sweep_audit import audit

    checked = audit(surveys)
    done = all(r["identical_coverage"] and not r["remaining"] for r in checked.values())
    report("finished" if done else "partial")
    return dict(status="finished" if done else "partial", **summary()), 0 if done else 2
