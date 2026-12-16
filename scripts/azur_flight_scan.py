"""Plan metric flight lanes and replay special Kibo sightings without game input."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
from time import perf_counter

from azur_map import MARKERS
from prepare_azur_assets import asset


# World-metre bounds and atlas sizes from the public interactive map's scene catalog.
@dataclass(frozen=True)
class Scene:
    name: str
    west: float
    east: float
    south: float
    north: float
    atlas_size: int
    rotation: int = 0
    origin_z: float | None = None

    def atlas_xy(self, x, z):
        angle = math.radians(self.rotation)
        dx = x - (self.west + self.east) / 2
        dz = z - (self.origin_z if self.origin_z is not None else (self.north + self.south) / 2)
        scale = self.atlas_size / (self.east - self.west)
        return (
            self.atlas_size / 2 + scale * (dx * math.cos(angle) + dz * math.sin(angle)),
            self.atlas_size / 2 - scale * (-dx * math.sin(angle) + dz * math.cos(angle)),
        )


SCENES = {
    "100000": Scene("新芽山谷", -1039, 1061, -1094, 1006, 8192),
    "101000": Scene("弗利斯城邦", -650, 1850, -650, 1850, 8192),
    "200000": Scene("夏露露村", -155, 195, -177, 173, 2048, 180, -2.2894),
    "701001": Scene("家园海岛", -350, 350, -350, 350, 8192, 90),
}
FIELD_MAPS = ("100000", "101000", "200000")
SPACING_M = 80
SWITCH_SECONDS = 2.0
CONSECUTIVE_FAILURE_LIMIT = 5


class RouteFailureCounter:
    """Count distinct failed operations on one lane, across interruptions."""

    def __init__(self, state=None):
        self.state = state if state is not None else {}

    def select(self, lane):
        if self.state.get("lane") != lane:
            self.state = {"lane": lane, "failures": [], "goal": None, "best_remaining_m": None}

    def progress(self, lane, goal, remaining_m):
        self.select(lane)
        if self.state["goal"] != goal:
            self.state.update(goal=goal, best_remaining_m=remaining_m)
        elif self.state["best_remaining_m"] - remaining_m >= 2:
            self.state.update(failures=[], best_remaining_m=remaining_m)
            return True
        return False

    def failed(self, lane, event, reason, position):
        self.select(lane)
        failures = self.state["failures"]
        if not any(row["event"] == event for row in failures):
            failures.append({"event": event, "reason": reason, "position": list(position)})
        return len(failures) >= CONSECUTIVE_FAILURE_LIMIT


def next_adjacent_lane(current, remaining, count, direction=1):
    """Zero-based lane to start after a verified transfer, following the planned direction."""
    upcoming = next((lane for lane in remaining if lane != current), None)
    if upcoming is not None:
        return current + (1 if upcoming > current else -1)
    step = -1 if direction < 0 else 1
    if 0 <= current + step < count:
        return current + step
    return min(count - 1, max(0, current - step))


def lanes(scene, entry=None, *, spacing=SPACING_M):
    """North/south passes with fixed cross-track spacing and equal margins."""
    count = math.ceil((scene.east - scene.west) / spacing)
    margin = ((scene.east - scene.west) - (count - 1) * spacing) / 2
    east_first = entry is not None and entry[0] > (scene.west + scene.east) / 2
    south_first = entry is not None and entry[1] < (scene.north + scene.south) / 2
    for i in range(count):
        x = scene.west + margin + i * spacing
        if east_first:
            x = scene.east - margin - i * spacing
        start, end = (scene.north, scene.south)
        if bool(i % 2) != south_first:
            start, end = end, start
        yield (x, start), (x, end)


class ScanRoute:
    """Serpentine waypoints for a pass starting partway along its nearest lane."""
    def __init__(self, scene):
        self.scene = scene
        self.lines = list(lanes(scene))
        self.steps = math.ceil((scene.north - scene.south) / 30)

    def start(self, xy, pass_number):
        first = min(range(len(self.lines)),
                    key=lambda i: abs(self.scene.atlas_xy(*self.lines[i][0])[0] - xy[0]))
        a, b = (self.scene.atlas_xy(*p) for p in self.lines[first])
        fraction = (xy[1]-a[1]) / (b[1]-a[1])
        index = max(0, min(self.steps, round(self.steps*fraction)))
        return {"start_lane": first, "start_waypoint": index, "segments_done": 0,
                "waypoint": index, "gaps": [], "pass": pass_number}

    def current(self, cursor):
        if cursor is None:
            return None
        segment = cursor["segments_done"]
        # The second visit to the start lane ends *before* its first verified waypoint.
        last = cursor["start_waypoint"]-1 if segment == len(self.lines) else self.steps
        index = cursor["waypoint"]
        if segment > len(self.lines) or index > last:
            return None
        lane = (cursor["start_lane"] + segment) % len(self.lines)
        (x, start), (_, end) = self.lines[lane]
        xy = self.scene.atlas_xy(x, start + (end-start)*index/self.steps)
        return {"lane": lane, "waypoint": index, "last": last, "id": f"lane-{lane}/{index}",
                "x": xy[0], "y": xy[1]}

    def advance(self, cursor, site, outcome):
        """Only a finished observation can advance a cursor; interruption has no outcome."""
        index, last = site["waypoint"], site["last"]
        excluded = outcome == "excluded_multiplayer_city"
        streak = (0 if outcome == "arrived" else cursor.get("consecutive_misses", 0)
                  + int(not excluded))
        handoff = streak >= CONSECUTIVE_FAILURE_LIMIT
        if excluded:
            cursor.setdefault("excluded", []).append({"lane":site["lane"], "waypoint":index,
                                                      "reason":outcome})
        elif outcome != "arrived":
            gap = {"lane": site["lane"], "waypoint": index, "reason": outcome}
            if handoff and index < last:
                gap["unvisited_waypoints"] = [index+1, last]
            cursor["gaps"].append(gap)
        if index == last or handoff:
            cursor.update(segments_done=cursor["segments_done"]+1, waypoint=0, consecutive_misses=0)
        else:
            cursor.update(waypoint=index+1, consecutive_misses=streak)


def route_plan(map_id, details, entry=None):
    scene = SCENES[map_id]
    lines = list(lanes(scene, entry))
    length = sum(math.dist(a, b) for a, b in lines) + (len(lines) - 1) * SPACING_M
    result = dict(map=map_id, name=scene.name, lanes=len(lines), distance_m=length,
                  spacing_m=SPACING_M, edge_margin_m=min(lines[0][0][0] - scene.west, scene.east - lines[0][0][0]),
                  scope="atlas_extent", flown_m=0)
    if details:
        result["route"] = [
            dict(lane=i, world_xz_m=[a, b], atlas_xy=[scene.atlas_xy(*a), scene.atlas_xy(*b)])
            for i, (a, b) in enumerate(lines, 1)
        ]
    return result


GUIDE = "tex_guide_pic_15902.png"
GUIDE_SHA = "b3980333266c69d53afe38f9bddb1c827b62b4d474be3dfb478d4a2069d8ee07"
MAP_ICON = "tex_icon_mapnode_specialqibo.webp"


def guide_file(download=False):
    asset(MARKERS, GUIDE, f"https://ap-cbt3.csxylic.com/icons/guide/{GUIDE}",
          GUIDE_SHA, download)
    return MARKERS / GUIDE


def map_icon_file(download=False):
    asset(MARKERS, MAP_ICON, f"https://ap-map.csxylic.com/icons/individual/{MAP_ICON}",
          "fb0172d1ce3d6a8fedb997d88ae1c96c163059dd07e1425012eccd58dd06ab79", download)
    return MARKERS / MAP_ICON


class SpecialIcon:
    """Propose red stems, then check the dot, stem and pale backing at native scale."""

    def __init__(self, guide):
        import cv2
        import numpy as np
        from PIL import Image

        with Image.open(guide) as im:
            crop = np.array(im.convert("RGB").crop((682, 253, 722, 302)))
        red, white = self.colors(crop)
        self.red = red
        self.ink = red != 0
        self.kernel = np.ones((3, 3), np.uint8)
        self.red_tolerance = cv2.dilate(red, self.kernel)
        # Use the whole connected backing. A few light pixels around a red
        # edge can match the rim without forming the white speech bubble.
        _, light_labels = cv2.connectedComponents(white)
        near_ink = cv2.dilate(red, np.ones((5, 5), np.uint8)) != 0
        attached = np.unique(light_labels[near_ink & (white != 0)])
        self.paper = np.isin(light_labels, attached)
        self.white = self.paper.astype(np.uint8) * 255
        # Compression weakens the ink. Preserve its distinction from the pale
        # backing, even when warm skin or fabric produces the same binary shape.
        self.min_ink_contrast = self.ink_contrast(crop) / 3
        _, _, components, _ = cv2.connectedComponentsWithStats(red)
        self.stem = max(components[1:], key=lambda row: row[cv2.CC_STAT_AREA])[:4]

    @staticmethod
    def colors(rgb):
        import cv2

        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        red = cv2.bitwise_or(cv2.inRange(hsv, (0, 48, 128), (12, 222, 255)),
                             cv2.inRange(hsv, (170, 48, 128), (179, 222, 255)))
        white = cv2.inRange(hsv, (0, 0, 175), (179, 54, 255))
        return red, white

    def ink_contrast(self, tile):
        import numpy as np

        channels = tile.astype(np.int16)
        redness = channels[:, :, 0] - np.maximum(channels[:, :, 1], channels[:, :, 2])
        return float(np.median(redness[self.ink]) - np.median(redness[self.paper]))

    def find(self, rgb):
        import cv2
        import numpy as np

        red, white = self.colors(rgb)
        contours, _ = cv2.findContours(red, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        sx, sy, _, sh = self.stem
        height, width = red.shape
        best = None
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if not 6 <= h <= height * 0.13 or not 0.38 <= w / h <= 1.0:
                continue
            scale = h / sh
            left, top = round(x - sx * scale), round(y - sy * scale)
            right = left + round(self.red.shape[1] * scale)
            bottom = top + round(self.red.shape[0] * scale)
            if left < 0 or top < 0 or right > width or bottom > height:
                continue
            size = (self.red.shape[1], self.red.shape[0])
            r = cv2.resize(red[top:bottom, left:right], size, interpolation=cv2.INTER_NEAREST)
            overlap = np.count_nonzero(r & self.red) / np.count_nonzero(r | self.red)
            if overlap < 0.45:
                continue
            precision = np.count_nonzero(r & self.red_tolerance) / max(1, np.count_nonzero(r))
            recall = np.count_nonzero(cv2.dilate(r, self.kernel) & self.red) / np.count_nonzero(self.red)
            if min(precision, recall) < 0.82:
                continue
            # A red slash alone is common on the HUD. Require the detached dot below it.
            dot = self.red[sy + sh:]
            if np.count_nonzero(cv2.dilate(r, self.kernel)[sy + sh:] & dot) < 0.55 * np.count_nonzero(dot):
                continue
            light = cv2.resize(white[top:bottom, left:right], size, interpolation=cv2.INTER_NEAREST)
            backing = np.count_nonzero(cv2.dilate(light, self.kernel) & self.white) / np.count_nonzero(self.white)
            if backing < 0.67:
                continue
            color_tile = cv2.resize(rgb[top:bottom, left:right], size)
            if self.ink_contrast(color_tile) < self.min_ink_contrast:
                continue
            # The red glyph is printed on a lighter backing. A bright contour
            # alone can pass the outline check even when its interior is dark.
            luma = cv2.cvtColor(color_tile, cv2.COLOR_RGB2GRAY)
            if np.median(luma[self.paper]) <= np.median(luma[self.ink]):
                continue
            score = (precision + recall + backing) / 3
            if best is None or score > best["score"]:
                best = dict(source="field_exclamation", bbox=[left, top, right, bottom],
                            score=round(score, 3))
        return best


def distance_glyphs(strokes):
    """A short distance label has separated upright strokes on the same rows."""
    import numpy as np

    count = 0
    # The metre label sits under the centre of the sprite. Ignore pale
    # patches at the outer edges, such as other flowers in the same field.
    for row in strokes[2:-1, 3:-3]:
        pixels = np.flatnonzero(row)
        if (len(pixels) >= 3 and pixels[-1]-pixels[0] >= 9
                and np.count_nonzero(np.diff(pixels) > 1) >= 2):
            count += 1
    return count >= 3


def field_marker(rgb, templates):
    """The tracked world marker uses the special sprite over a distance label."""
    import cv2
    import numpy as np

    h, w = rgb.shape[:2]
    frame = cv2.resize(rgb, (1280, 720)) if (w, h) != (1280, 720) else rgb
    blue = cv2.inRange(cv2.cvtColor(frame, cv2.COLOR_RGB2HSV), (101, 40, 160), (148, 200, 255))
    contours = cv2.findContours(blue, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    best = None
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        if not (7 <= bw <= 21 and 10 <= bh <= 34):
            continue
        cx, base = x + bw // 2, y + bh
        if not (20 <= cx <= 1260 and 30 <= base <= 688) or (cx - 95) ** 2 + (base - 90) ** 2 < 75**2:
            continue
        if cv2.countNonZero(blue[y:base, x : x + bw]) < 48:
            continue
        # Compression can merge the lower edge with the blue highlight.
        foot = frame[base - 3 : base + 10, cx - 8 : cx + 8].astype(np.int16)
        warm = (foot[:, :, 0] > 157) & (foot[:, :, 1] > 85) & (foot[:, :, 0] - foot[:, :, 2] > 30)
        if np.count_nonzero(warm) < 4:
            continue
        roi = frame[base - 30 : base + 13, cx - 20 : cx + 20]
        for tile, mask in templates:
            th, tw = tile.shape[:2]
            scores = cv2.matchTemplate(roi, tile, cv2.TM_SQDIFF_NORMED, mask=mask)
            scores[~np.isfinite(scores)] = 1
            error, _, (u, v), _ = cv2.minMaxLoc(scores)
            if error > 0.085:
                continue
            left, top = cx - 20 + u, base - 30 + v
            if abs(left + tw / 2 - cx) > 5 or not 2 <= top + th - base <= 11:
                continue
            patch = frame[top : top + th, left : left + tw]
            score = float(cv2.matchTemplate(patch, tile, cv2.TM_CCOEFF_NORMED, mask=mask)[0, 0])
            threshold = 0.60 if np.count_nonzero(warm) < 12 else 0.52
            if not np.isfinite(score) or score < threshold or (best and score <= best["score"]):
                continue
            # Require a narrow line of pale strokes below the sprite, not a bright background.
            line = frame[top + th + 4 : top + th + 22, cx - 18 : cx + 18]
            strokes = (line.min(axis=2) > 145) & (np.ptp(line, axis=2) < 68)
            cols = np.flatnonzero(strokes.sum(axis=0) >= 2)
            if not (18 <= strokes.sum() <= 180 and len(cols) >= 9 and cols[0] < 16 and cols[-1] > 20):
                continue
            # For weak sprite matches, broad petals and diagonal music effects
            # can also meet the pixel count without any digits below the icon.
            if score < .65:
                # Distance text is white with a contrasting outline. A bright
                # petal over light grass lacks the dark edge beside the stroke.
                grey = cv2.cvtColor(line, cv2.COLOR_RGB2GRAY)
                shadow = cv2.erode(grey, np.ones((5,5),np.uint8))
                if not distance_glyphs(strokes & (grey > 180) & (shadow < 136)):
                    continue
            best = dict(
                source="field_special_marker",
                score=round(score, 3),
                bbox=[
                    round(left * w / 1280),
                    round(top * h / 720),
                    round((left + tw) * w / 1280),
                    round((top + th) * h / 720),
                ],
            )
    return best


class FlightIcons:
    """Recognize field prompts, distance markers and minimap icons in their respective contexts."""

    def __init__(self, *, minimap_only=False):
        import numpy as np
        from PIL import Image

        self.field = None if minimap_only else SpecialIcon(guide_file())
        self.map_templates = []
        self.tracking_templates = []
        with Image.open(map_icon_file()) as image:
            sprite = image.convert("RGBA")
            for h in (12, 16, 20, 24, 30, 36):
                tile = np.array(
                    sprite.resize((round(h * sprite.width / sprite.height), h), Image.Resampling.LANCZOS)
                )
                self.map_templates.append((tile[:, :, :3].copy(), (tile[:, :, 3] > 220).astype("uint8")))
            if not minimap_only:
                for h in range(23, 30):
                    tile = np.array(
                        sprite.resize((round(h * sprite.width / sprite.height), h), Image.Resampling.LANCZOS)
                    )
                    self.tracking_templates.append(
                        (tile[:, :, :3].copy(), (tile[:, :, 3] > 210).astype("uint8"))
                    )

    def find(self, rgb):
        import cv2
        import numpy as np

        hit = self.field.find(rgb) if self.field is not None else None
        if hit is None and self.tracking_templates:
            hit = field_marker(rgb, self.tracking_templates)
        if hit is not None:
            return hit
        # Same HUD geometry as azur_navigation.minimap_position (1920 x 1080 reference).
        height, width = rgb.shape[:2]
        cx, cy, radius = 143 * width / 1920, 121 * height / 1080, 86 * height / 1080
        left, top, right, bottom = (round(v) for v in (cx - radius, cy - radius, cx + radius, cy + radius))
        if min(left, top) < 0 or right <= left or bottom <= top or right > width or bottom > height:
            return None
        patch = cv2.resize(rgb[top:bottom, left:right], (172, 172))
        best = None
        for tile, mask in self.map_templates:
            h, w = tile.shape[:2]
            scores = cv2.matchTemplate(patch, tile, cv2.TM_SQDIFF_NORMED, mask=mask)
            ys, xs = np.ogrid[:scores.shape[0], :scores.shape[1]]
            inside = (xs + w / 2 - 86) ** 2 + (ys + h / 2 - 86) ** 2 <= 86 ** 2
            candidates = inside & np.isfinite(scores) & (scores <= 0.038)
            if not candidates.any():
                continue
            shape = cv2.matchTemplate(patch, tile, cv2.TM_CCOEFF_NORMED, mask=mask)
            shape[~candidates | ~np.isfinite(shape)] = -1
            _, score, _, (x, y) = cv2.minMaxLoc(shape)
            if score < 0.76 or (best is not None and score <= best["score"]):
                continue
            x_box = [round(left + n * (right - left) / 172) for n in (x, x + w)]
            y_box = [round(top + n * (bottom - top) / 172) for n in (y, y + h)]
            best = dict(source="community_minimap_candidate",
                        bbox=[x_box[0], y_box[0], x_box[1], y_box[1]], score=round(score, 3))
        return best


@dataclass
class Patrol:
    """One input owner. A sighting latches even when a switch is due on that frame."""
    next_switch: float
    phase: str = "patrol"
    expected_leader: int | None = None
    menu_deadline: float | None = None

    def confirm_switch(self, leader, now):
        if self.expected_leader is None or leader != self.expected_leader:
            raise ValueError("Leader does not match the pending switch")
        self.expected_leader = None
        if now > self.next_switch:
            self.next_switch = now + SWITCH_SECONDS

    def observe(self, now, *, sighting=False, flying=None, companions_stowed=None,
                safe_switch_pair=None, combat=None, leader=None, menu=False, in_field=False):
        if self.phase == "await_menu":
            if menu is True:
                self.phase = "menu_open"
                return ("notify_menu_confirmed",)
            if now >= self.menu_deadline:
                self.phase = "needs_operator"
                return ("notify_menu_unconfirmed",)
            return ()
        if self.phase != "patrol":
            return ()
        if sighting:
            if menu is True:
                self.phase = "needs_operator"
                return ("release_motion", "notify_unsafe_state")
            if in_field is not True or menu is not False:
                self.phase = "needs_operator"
                return ("release_motion", "notify_sighting", "notify_menu_unconfirmed")
            self.phase = "await_menu"
            self.menu_deadline = now + 2
            return ("release_motion", "open_menu_once", "notify_sighting")
        safe = all(flag is True for flag in (in_field, flying, companions_stowed, safe_switch_pair))
        ready = (safe and combat is False and type(leader) is int
                 and leader in (1, 2, 3) and menu is False)
        if self.expected_leader is not None and not ready and now < self.next_switch:
            # Switching can briefly hide the HUD. Movement was released before the switch.
            # Wait for proof while continuing to check each frame for a sighting.
            unsafe = (combat is True or flying is False or companions_stowed is False
                      or safe_switch_pair is False or menu is True)
            if not unsafe:
                return ()
        if not ready:
            self.phase = "needs_operator"
            return ("release_motion", "notify_unsafe_state")
        if self.expected_leader is not None:
            if leader == self.expected_leader:
                self.confirm_switch(leader, now)
            elif now >= self.next_switch:
                self.phase = "needs_operator"
                return ("release_motion", "notify_switch_unconfirmed")
            else:
                return ()
        if now >= self.next_switch:
            self.expected_leader = 2 if leader == 1 else 1
            self.next_switch = now + SWITCH_SECONDS
            return ("release_motion", f"switch_leader_{self.expected_leader}")
        return ("follow_lane",)


def read_frame(path, detector):
    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        frame = np.asarray(im.convert("RGB"))
    start = perf_counter()
    hit = detector.find(frame)
    return dict(file=str(path), sighting=hit, detector_ms=round((perf_counter() - start) * 1000, 2))


def menu_visible(path, ocr):
    import numpy as np
    from PIL import Image

    with Image.open(path) as image:
        w, h = image.size
        footer = image.crop((0, round(h * 0.83), w, h)).convert("RGB")
    items, _ = ocr(np.asarray(footer))
    labels = {name for _, text, score in items or [] if score >= 0.65
              for name in ("家园中枢", "星临图志", "星源之庭") if name in text}
    return len(labels) >= 2


def rehearse(path, detector):
    """Replay ordered, labeled frames. Every returned action is an offline intention."""
    rows = json.loads(path.read_text("utf-8-sig"))
    if not rows:
        raise ValueError("A rehearsal needs at least one observation")
    events = []
    last_time = None
    ocr = None
    for row in rows:
        now = row["t"]
        if not math.isfinite(now) or (last_time is not None and now <= last_time):
            raise ValueError("Frame timestamps must be finite and strictly increasing")
        if last_time is None:
            patrol = Patrol(now + SWITCH_SECONDS)
        frame = path.parent / row["frame"]
        hud = row["hud"]
        menu = False
        if patrol.phase == "await_menu" or hud.get("in_field") is not True:
            if ocr is None:
                from rapidocr_onnxruntime import RapidOCR

                ocr = RapidOCR(use_cls=False, intra_op_num_threads=2, inter_op_num_threads=2)
            menu = menu_visible(frame, ocr)
        visible = not menu and hud.get("in_field") is True
        observed = (read_frame(frame, detector) if visible else
                    {"file": str(frame), "sighting": None, "detector_ms": None})
        observed["guidance_observable"] = visible
        hit = observed["sighting"] is not None
        actions = patrol.observe(now, sighting=hit, menu=menu, **hud)
        events.append(dict(t=now, phase=patrol.phase, actions=actions, **observed))
        last_time = now
    return {"mode": "offline", "input_sent": False, "events": events}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    plan = commands.add_parser("plan")
    plan.add_argument("--map", choices=SCENES, action="append")
    plan.add_argument("--waypoints", action="store_true")
    plan.add_argument("--entry", nargs=2, metavar=("WORLD_X", "WORLD_Z"), type=float,
                      help="start at the nearest end of the outermost lanes on one map")
    commands.add_parser("prepare-icon").add_argument("--download", action="store_true")
    commands.add_parser("replay").add_argument("frames", nargs="+", type=Path)
    commands.add_parser("rehearse").add_argument("sequence", type=Path)
    args = cli.parse_args(argv)
    if args.action == "plan":
        if args.entry and (len(args.map or ()) != 1 or not all(map(math.isfinite, args.entry))):
            cli.error("--entry needs finite world coordinates and exactly one --map")
        result = [route_plan(key, args.waypoints, args.entry) for key in args.map or FIELD_MAPS]
    elif args.action == "prepare-icon":
        result = {"verified": [guide_file(args.download).name, map_icon_file(args.download).name]}
    elif args.action == "rehearse":
        result = rehearse(args.sequence, FlightIcons())
    else:
        detector = FlightIcons()
        result = [read_frame(path, detector) for path in args.frames]
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
