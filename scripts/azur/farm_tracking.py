"""Select ordinary Kibo habitats through the game's regional exploration panel."""

import math
import time
from functools import lru_cache

from azur_cloud import (
    map_title,
    panel,
    read_region_progress,
    words,
)
from azur_map import MARKERS
from azur_navigation import map_fit
from prepare_azur_assets import asset
from .farm_map import PETS

PIXELS = {
    500043: "672503eeb829213d8edeb64663475fd9ee94607b4fe1cae3c9c1aff0a6bd4f08",
    500044: "762d7807e641d71f9763ba26dec083891c9fe505bfc96a6307f84f1fd04aad93",
    500045: "fdcb9a79e06b75f4421bc327454e3f811704cf4e5976050e0865d753b3fdb1f9",
    500185: "c77a0da1acd40d7939847bf1bd2abf5d93bc81207ab3b23b2e346581aca852ce",
    500573: "86cdca2b2aa80a47f888c3e4969e68cb87a33e101e31946f52158cfd0ee4518e",
    500574: "1963511537b7663afcf3ff660c9e6f99ac666f789c3083e878a5799d980cb431",
    500575: "3a12f6acba1b362b6ac85befeefbfa09b37c59b45f4536cd265ff2d362324f91",
    500360: "3fece6c551b52dbf428a8a8f3fd481475d23df3d66c2c2eca981cd95961991da",
}
GRID = (1310, 270, 1890, 930)
FOREST = "雾叶密林"


def pet_file(name, download=False):
    number = next(k for k, v in PETS.items() if v == name)
    url = f"https://ap-map.csxylic.com/icons/pet_pixels/tex_icon_pet_{number}_1.png"
    folder = MARKERS / "farm-pets"
    asset(
        folder,
        f"{number}.png",
        url,
        PIXELS[number],
        download,
        referer="https://ap-map.csxylic.com/",
    )
    return folder / f"{number}.png"


@lru_cache(maxsize=64)
def scaled(path, scale):
    import numpy as np
    from PIL import Image

    im = Image.open(path).convert("RGBA")
    im = im.crop(im.getchannel("A").getbbox())
    size = (max(6, round(im.width * scale)), max(6, round(im.height * scale)))
    tile = np.asarray(im.resize(size, Image.Resampling.NEAREST))
    return tile[:, :, :3].copy(), (tile[:, :, 3] > 180).astype(np.uint8)


def sprite_points(frame, path, box, scales, limit=6):
    import cv2
    import numpy as np

    arr = np.asarray(frame.convert("RGB").resize((1280, 720)))
    left, top, right, bottom = (round(n / 1.5) for n in box)
    area = arr[top:bottom, left:right]
    candidates = []
    for scale in scales:
        tile, mask = scaled(str(path), scale)
        h, w = mask.shape
        if h >= area.shape[0] or w >= area.shape[1] or mask.sum() < 18:
            continue
        score = cv2.matchTemplate(area, tile, cv2.TM_SQDIFF_NORMED, mask=mask)
        score[~np.isfinite(score)] = 1.0
        for i in range(limit):
            low, _, (x, y), _ = cv2.minMaxLoc(score)
            if low > 0.21:
                break
            # Test colour structure on opaque interior pixels as well as RGB distance.
            sample = area[y : y + h, x : x + w][mask != 0].astype(float).ravel()
            ref = tile[mask != 0].astype(float).ravel()
            if sample.std() > 4 and ref.std() > 4:
                corr = np.corrcoef(sample, ref)[0, 1]
                if corr > 0.70:
                    candidates.append(
                        (
                            1 - float(low),
                            (x + left + w / 2) * 1.5,
                            (y + top + h / 2) * 1.5,
                            w,
                            h,
                            float(corr),
                        )
                    )
            score[
                max(0, y - h // 2) : y + h // 2 + 1, max(0, x - w // 2) : x + w // 2 + 1
            ] = 1.0
    found = []
    for row in sorted(candidates, reverse=True):
        if all(
            (row[1] - o[1]) ** 2 + (row[2] - o[2]) ** 2 > (min(row[3], o[3]) * 0.7) ** 2
            for o in found
        ):
            found.append(row)
    return found


def region_panel(client, name=FOREST):
    from azur_cloud import exploration_button, open_map

    frame = client.frame()
    state = read_region_progress(frame)
    if not state.get("ok"):
        frame = open_map(client)
        if not exploration_button(frame):
            selected = drawer(frame)
            if selected:
                client.key("esc")
                frame = client.wait(
                    lambda f: map_title(f) and exploration_button(f),
                    description="exploration button after closing species details",
                )
        frame, state = panel(client)
    seen = set()
    while state["region"] != name and state["region"] not in seen:
        previous = state["region"]
        seen.add(previous)
        client.click((1862, 110))

        def advanced(im):
            current = read_region_progress(im)
            return current.get("ok") and current["region"] != previous

        frame = client.wait(advanced, description="next exploration region")
        state = read_region_progress(frame)
    return frame, state


def list_rows(frame):
    return words(frame, (1270, 185, 1904, 990))


def same_page(before, after):
    from PIL import ImageChops, ImageStat

    def thumb(im):
        f = im.resize((640, 360))
        return f.crop((438, 115, 623, 306)).convert("L")

    return (
        ImageStat.Stat(ImageChops.difference(thumb(before), thumb(after))).mean[0] < 1.4
    )


def find_avatar(client, frame, name):
    path = pet_file(name)
    opened = False
    rewound = False
    from azur_navigation import pan_map

    for _ in range(14):
        rows = list_rows(frame)
        heads = [r for r in rows if "星结奇波" in r["text"]]
        other = [
            r["center"][1]
            for r in rows
            if any(
                w in r["text"]
                for w in ("星脉激活", "建造增效设施", "强敌挑战", "灵域挑战")
            )
        ]
        ytop = max(270, heads[0]["center"][1] + 20) if heads else 285
        yend = min([v - 12 for v in other if v > ytop] + [955])
        if heads and yend - ytop < 70 and not opened:
            client.click(heads[0]["center"])
            opened = True
            time.sleep(0.35)
            frame = client.frame()
            continue
        if ytop < yend:
            found = sprite_points(
                frame,
                path,
                (GRID[0], ytop, GRID[2], yend),
                (
                    0.40,
                    0.46,
                    0.52,
                    0.58,
                    0.60,
                    0.61,
                    0.62,
                    0.63,
                    0.64,
                    0.65,
                    0.70,
                    0.76,
                    0.82,
                    0.88,
                    0.94,
                    1.0,
                    1.08,
                    1.16,
                ),
            )
            if found:
                return (found[0][1], found[0][2])
        # The gallery is a draggable inner list. A wheel event may only move the map.
        pan_map(client, frame, (1630, min(797, yend - 32)), (0, -324))
        time.sleep(0.42)
        after = client.frame()
        if same_page(frame, after):
            if rewound:
                return None
            rewound = True
            pan_map(client, after, (1630, max(421, ytop + 40)), (0, 430))
            time.sleep(0.42)
            after = client.frame()
            if same_page(frame, after):
                return None
        frame = after
    return None


def drawer(frame):
    heading = words(frame, (1430, 18, 1900, 157))
    names = [r["text"].strip() for r in heading if r["text"].strip() in PETS.values()]
    if len(names) != 1 or not any("新芽山谷" in r["text"] for r in heading):
        return None
    controls = words(frame, (1430, 915, 1913, 1040))
    buttons = [
        r
        for r in controls
        if r["text"].strip() in ("追踪", "取消追踪", "跟踪", "取消跟踪")
    ]
    if len(buttons) != 1:
        return None
    return names[0], buttons[0]["text"].strip(), buttons[0]["center"]


def focused_marker(frame, atlas):
    import cv2
    import numpy as np

    fit = map_fit(atlas, frame)
    if fit is None:
        return None
    gray = np.asarray(frame.convert("L").resize((1280, 720)))
    crop = gray[312:409, 592:689]
    circles = cv2.HoughCircles(
        crop, cv2.HOUGH_GRADIENT, 1, 6, param1=80, param2=20, minRadius=11, maxRadius=36
    )
    if circles is None:
        return None
    near = [c for c in circles[0] if math.hypot(c[0] - 48, c[1] - 48) < 9]
    if not near:
        return None
    x, y, _ = min(near, key=lambda c: math.hypot(c[0] - 48, c[1] - 48))
    xy = fit[0] @ [
        (592 + float(x)) * frame.width / 1280,
        (312 + float(y)) * frame.height / 720,
        1,
    ]
    return list(map(float, xy)), int(fit[1])


def confirm_prompt(rows):
    if not any(
        "是否追踪该奇波" in r["text"] or "是否跟踪该奇波" in r["text"] for r in rows
    ):
        return None
    buttons = [r["center"] for r in rows if r["text"].strip() == "确认"]
    return buttons[0] if len(buttons) == 1 else None


class NoTrackingTarget(Exception):
    """A game notice in direct response to this species selection."""


def not_found_notice(rows, name):
    import re

    lines = ["".join(r["text"].split()).strip("。！!") for r in rows]
    for t in lines + ["".join(lines)]:
        if re.fullmatch(r"(?:未找到|没有找到|未搜索到|未发现)", t):
            return t
        absent = r"(?:未能找到|未找到|没有找到|找不到|未搜索到|未发现|暂无|没有|不存在)"
        subject = (
            r"(?:奇波|可追踪.{0,4}目标|追踪目标|目标奇波|目标|" + re.escape(name) + r")"
        )
        if re.search(
            absent + r".{0,16}" + subject + "|" + subject + r".{0,12}" + absent, t
        ):
            return t
    return None


def wait_tracking(client, predicate, name, description):
    def response(im):
        notice = not_found_notice(words(im, (450, 260, 1490, 735)), name)
        if notice:
            raise NoTrackingTarget(notice)
        return predicate(im)

    return client.wait(response, description=description)


def activate(client, atlas, name):
    try:
        return select_species(client, atlas, name)
    except NoTrackingTarget as exc:
        return {"status": "game_not_found", "name": name, "notice": str(exc)}


def select_species(client, atlas, name):
    """Only follow a named drawer and its registered, visibly selected map marker."""
    try:
        pet_file(name)
    except FileNotFoundError:
        return {"status": "missing_tracking_sprite", "name": name}
    f = client.frame()
    current = drawer(f) if map_title(f) else None
    if not current or current[0] != name:
        if current:
            client.key("esc")
            client.wait(
                map_title, description="adventure map after closing the species drawer"
            )
        f, region = region_panel(client)
        if region["region"] != FOREST:
            return {"status": "region_unavailable", "name": name}
        candidate = find_avatar(client, f, name)
        if candidate is None:
            return {
                "status": "portrait_not_found",
                "name": name,
                "region": region["region"],
            }
        client.click(candidate)

        def question(im):
            return confirm_prompt(words(im, (480, 376, 1426, 758)))

        modal = wait_tracking(client, question, name, "是否追踪该奇波")
        client.click(question(modal))

        def selected(im):
            row = drawer(im)
            return row is not None and row[0] == name

        f = wait_tracking(client, selected, name, f"{name} map details")
        current = drawer(f)
    if current[1] in ("追踪", "跟踪"):
        client.click(current[2])

    def active(im):
        row = drawer(im)
        return (
            row
            and row[0] == name
            and row[1] in ("取消追踪", "取消跟踪")
            and focused_marker(im, atlas)
        )

    f = wait_tracking(client, active, name, f"confirmed tracking of {name}")
    first, quality = focused_marker(f, atlas)
    f = client.frame()
    if not active(f):
        return {"status": "marker_unconfirmed", "name": name}
    xy, quality = focused_marker(f, atlas)
    if math.dist(first, xy) > 12:
        return {"status": "marker_unstable", "name": name}
    from .farm_vision import save_learned
    from io import BytesIO
    from project_paths import runtime_root

    icon = runtime_root() / "config/azur/farm-guides" / (name + ".png")
    thumbnail = f.convert("RGB").resize((1280, 720)).crop((632, 353, 648, 369))
    buf = BytesIO()
    thumbnail.save(buf, format="PNG")
    save_learned(icon, buf.getvalue())
    return {
        "status": "tracking",
        "name": name,
        "map": "100000",
        "atlas_xy": xy,
        "inliers": quality,
    }


def tracked_site(result, sites):
    if result.get("status") != "tracking":
        return None
    x, y = result["atlas_xy"]
    name = result["name"]
    candidates = [s for s in sites if name in s["species"]]
    nearest = min(candidates, key=lambda s: math.hypot(s["x"] - x, s["y"] - y))
    if math.hypot(nearest["x"] - x, nearest["y"] - y) <= 18:
        return {**nearest, "x": x, "y": y, "native_tracking": name}
    # An unseen game pin is a new destination; a nearby habitat does not establish its floor.
    bosses = {b["id"]: b for s in sites for b in s.get("bosses", [])}
    return {
        "id": f"tracked-{name}-{round(x)}-{round(y)}",
        "x": x,
        "y": y,
        "height": None,
        "species": [name],
        "levels": {},
        "cave": name in tuple(PETS.values())[4:],
        "boss_levels": nearest["boss_levels"],
        "bosses": [b for b in bosses.values() if math.dist(b["xy"], (x, y)) <= 160],
        "native_tracking": name,
    }


def leave_tracking(client):
    from azur_cloud import field, world

    frame = client.frame()
    if world(frame):
        return frame
    if map_title(frame) and drawer(frame):
        client.key("esc")
        frame = client.wait(
            lambda f: world(f) or (map_title(f) and drawer(f) is None),
            description="closed tracked species drawer",
        )
        if world(frame):
            return frame
    if map_title(frame) and any(
        "世界地图" in r["text"] for r in words(frame, (1650, 940, 1918, 1067))
    ):
        client.click((1868, 45))
        return client.wait(world, description="field after closing the adventure map")
    return field(client)


def hud_range(frame, name):
    from project_paths import runtime_root
    import cv2
    import numpy as np
    import re

    path = runtime_root() / "config/azur/farm-guides" / (name + ".png")
    if not path.is_file():
        return None
    gray = np.asarray(frame.convert("L").resize((1280, 720)))
    view = gray[90:650, 90:1160]
    ref = guide_tile(str(path))
    hints = []
    for size in (16, 19, 22):
        tile = cv2.resize(ref, (size, size))
        scores = cv2.matchTemplate(view, tile, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score >= 0.69:
            hints.append((score, x + 90 + size / 2, y + 90 + size / 2))
    for _, x, y in sorted(hints, reverse=True):
        roi = tuple(round(v * 1.5) for v in (x - 46, y - 22, x + 58, y + 60))
        labels = words(frame, roi)
        meters = [
            int(m[1])
            for r in labels
            if abs(r["center"][0] - x * 1.5) < 53
            and 13 < r["center"][1] - y * 1.5 < 64
            and (m := re.fullmatch(r"(\d{1,4})\s*(?:m|米)", r["text"].strip(), re.I))
        ]
        if len(meters) == 1:
            return x * 1.5, meters[0]
    return None


@lru_cache(maxsize=8)
def guide_tile(path):
    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        return np.asarray(im.convert("L"))


def land_for_farm(client, name=None, *, above_confirmed=False):
    from .takeoff import mount_mode
    from azur_flight_height import stationary_terrain_patches

    mode = mount_mode(client.frame())
    if mode == "on_foot":
        return True
    if mode == "flying":
        for attempt in range(6):
            before = client.frame()
            if mount_mode(before) != "flying":
                break
            if not client.backend.hold_keys(["ctrl"], 1.0, gw=client.window):
                raise RuntimeError("Farm flight descent not delivered")
            time.sleep(0.25)
            after = client.frame()
            before_mark = hud_range(before, name) if name else None
            after_mark = hud_range(after, name) if name else None
            at_floor = (
                before_mark
                and after_mark
                and max(before_mark[1], after_mark[1]) <= 9
                and abs(before_mark[1] - after_mark[1]) <= 1
            )
            if attempt >= 1 and (at_floor or stationary_terrain_patches(before, after)):
                break
        else:
            # Grass and foliage animate at the landing. After the horizontal arrival
            # fix and six verified descent pulses, use the game's dismount feedback.
            final = client.frame()
            guide = hud_range(final, name) if name else None
            if not (
                above_confirmed
                and guide
                and guide[1] <= 15
                and mount_mode(final) == "flying"
            ):
                return False
    mode = mount_mode(client.frame())
    if mode in ("grounded_mount", "flying"):
        client.key("t")
        client.wait(
            lambda f: mount_mode(f) == "on_foot",
            description="landed on foot at Kibo habitat",
        )
    return mount_mode(client.frame()) == "on_foot"


def farm_takeoff(client, frame):
    from .takeoff import mount_mode, select_flying_mount
    from azur_navigation import rise
    from project_paths import runtime_root

    from .farm_combat import fighting

    if fighting(frame):
        return False
    if mount_mode(frame) == "flying":
        return True
    if mount_mode(frame) not in ("on_foot", "grounded_mount"):
        return False
    template = runtime_root() / "config/azur/rare-flight-mount.png"
    if template.is_file():
        select_flying_mount(client, frame, template, lambda *args, **kwargs: None)
        frame = client.frame()
    return rise(client, frame) and mount_mode(client.frame()) == "flying"


def fly_to_marker(client, atlas, site):
    """Use the world marker and the minimap in flight; the large map focuses the creature."""
    from azp.minimap import estimate_player_heading
    from azur_navigation import minimap_position
    from azur_cloud import output, world
    from .farm_combat import fighting, turn
    from .takeoff import mount_mode
    from azur.quests.navigation import climb_for_quest

    goal = [site["x"], site["y"]]
    near = client.watch.last_fix["atlas_xy"] if client.watch.last_fix else goal
    best = math.inf
    stagnant = 0
    recovery = 0
    previous = None
    for _ in range(100):
        frame = client.frame()
        if not world(frame) or fighting(frame) or mount_mode(frame) != "flying":
            return False
        mini = minimap_position(atlas, frame, near)
        if mini is None:
            mini = minimap_position(atlas, frame, None)
        name = site.get("native_tracking")
        guide = hud_range(frame, name) if name else None
        current = None
        if mini is not None:
            current = list(map(float, mini[0]))
            client.watch.fix(atlas, current)
            near = current
            distance = math.dist(current, goal) / 3.9
            if distance <= 4:
                output(
                    {
                        "farm_above_target": site["id"],
                        "horizontal_m": round(distance, 1),
                        "position": current,
                    }
                )
                return True
        elif guide:
            distance = guide[1]
            if distance <= 8:
                return True
        else:
            return False
        if guide:
            delta = (guide[0] - 960) * 0.33
        else:
            heading = estimate_player_heading(frame)
            if previous and math.dist(previous, current) > 5:
                heading = math.degrees(
                    math.atan2(current[0] - previous[0], previous[1] - current[1])
                )
            desired = math.degrees(
                math.atan2(goal[0] - current[0], current[1] - goal[1])
            )
            delta = (
                0 if heading is None else ((desired - heading + 180) % 360 - 180) * 5.8
            )
        if abs(delta) > 32:
            turn(client, max(-520, min(520, delta)))
        if distance + 1 < best:
            best = distance
            stagnant = 0
        else:
            stagnant += 1
        if stagnant >= 4:
            if recovery >= 2 or not climb_for_quest(client, 1.4 + recovery):
                return False
            recovery += 1
            stagnant = 0
        previous = current
        output({"farm_airborne": name or site["id"], "remaining_m": round(distance, 1)})
        if not client.backend.hold_keys(
            ["w"], min(1.45, max(0.22, (distance - 2) / 23)), gw=client.window
        ):
            raise RuntimeError("Tracked forward flight failed")
        time.sleep(0.22)
    return False


def fly_over_blockage(client, atlas, waypoint, locate):
    from azur_cloud import ScreenTimeout, output, world
    from azur.quests.navigation import climb_for_quest
    from .farm_combat import fighting
    from .takeoff import mount_mode

    frame = client.frame()
    if not world(frame) or fighting(frame) or not farm_takeoff(client, frame):
        return False
    trace = {
        "site": waypoint["id"],
        "target": [waypoint["x"], waypoint["y"]],
        "phase": "ascent",
    }
    output({"farm_detour": trace.copy()})
    reached = False
    try:
        if mount_mode(client.frame()) == "flying" and climb_for_quest(client, 2.4):
            trace["phase"] = "airborne_approach"
            output({"farm_detour": trace.copy()})
            reached = fly_to_marker(client, atlas, waypoint)
    except ScreenTimeout as exc:
        trace["interruption"] = str(exc)
    landed = land_for_farm(
        client, waypoint.get("native_tracking"), above_confirmed=reached
    )
    trace.update(phase="landed" if landed else "landing_unconfirmed", reached=reached)
    output({"farm_detour": trace})
    if not landed:
        raise RuntimeError(
            "Farm flight landing unconfirmed; movement and attacks stopped"
        )
    return reached


def approach_tracked(client, site, on_target, blocked_flight=None):
    from azur_cloud import observed_hud, output, world
    from .farm_combat import BossEncounter, fighting, is_boss, turn

    name = site["native_tracking"]
    last_range = None
    aligned_attempts = 0
    misses = 0
    previous_x = None
    static_bearing = 0
    flight_tried = False
    while True:
        frame = client.frame()
        if not world(frame):
            return False
        if is_boss(frame, []):
            raise BossEncounter()
        if not observed_hud(frame)["is_flying"] and on_target(frame):
            if last_range is not None and last_range <= 12:
                return True
            continue
        if fighting(frame):
            # A combat bar hands control to on-foot combat, before any mount or navigation action.
            return True
        guide = hud_range(frame, name)
        if not guide:
            misses += 1
            if misses >= 2:
                return False
            time.sleep(0.2)
            continue
        misses = 0
        x, meters = guide
        client.farm_hud_fix = (name, meters, time.monotonic())
        flying = observed_hud(frame)["is_flying"]
        if meters <= (11 if flying else 6):
            return land_for_farm(client, name) if flying else True
        if not flight_tried and aligned_attempts >= 2 and blocked_flight is not None:
            flight_tried = True
            return blocked_flight(site)
        if previous_x is not None and abs(previous_x - x) < 7 and abs(x - 960) > 110:
            static_bearing += 1
        else:
            static_bearing = 0
        previous_x = x
        if abs(x - 960) > 110:
            if static_bearing >= 5:
                return False
            turn(
                client,
                max(-380, min(380, (x - 960) * (0.45 if static_bearing else 0.32))),
            )
            continue
        if last_range is not None and meters >= last_range:
            aligned_attempts += 1
            if aligned_attempts >= 3:
                return False
        else:
            aligned_attempts = 0
        last_range = meters
        duration = min(1.7, max(0.22, (meters - 5) / (22 if flying else 10)))
        output({"farm_hud": name, "distance_m": meters})
        if not client.backend.hold_keys(["w"], duration, gw=client.window):
            raise RuntimeError("Tracked field movement failed")
        time.sleep(0.23)
