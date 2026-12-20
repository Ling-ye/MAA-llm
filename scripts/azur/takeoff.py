"""Bounded recovery for rare patrol startup; no cursor writes."""
import math
import random
import time

from azur_cloud import ScreenTimeout, field, observed_hud, output, words
from azur_navigation import grounded_mount, minimap_translation, position, travel
from project_paths import runtime_root
from .patrol_area import CITY_MAP, excluded, eligible_node


def mount_mode(frame):
    from azp.flight import detect_mount_state

    hud = observed_hud(frame)
    if not hud["in_world_hud"] or any(
        hud[key] for key in ("loading", "confirm_dialog", "in_combat", "hazard_vignette")
    ):
        return "unsafe"
    mode = detect_mount_state(frame, hud)
    return "grounded_mount" if mode == "unknown" and grounded_mount(frame, hud) else mode


GROUND = ("on_foot", "grounded_mount")
MOUNT_NAME = "森彩林蝶"


def mount_card(frame, template):
    """Match the operator-calibrated masked portrait, not a fixed slot or current speed."""
    import cv2
    import numpy as np
    from PIL import Image

    with Image.open(template) as file:
        reference = np.asarray(file.convert("RGBA"))
    h, w = reference.shape[:2]
    mask = reference[:, :, 3].copy()
    mask = np.where(mask >= 128, 255, 0).astype("uint8")
    if not (16 <= h <= 90 and 16 <= w <= 90 and np.count_nonzero(mask) >= 150):
        raise ValueError("Invalid calibrated flight mount portrait")
    screen = np.asarray(frame.convert("RGB").resize((1280, 720)))
    candidates = []
    for index in range(8):
        angle = math.radians(45 * index)
        x, y = round(640+164*math.sin(angle)), round(337-152*math.cos(angle))
        x0, y0 = x-48, y-50
        tile = screen[y0:y+40, x0:x+48]
        scores = cv2.matchTemplate(tile, reference[:, :, :3].copy(), cv2.TM_SQDIFF_NORMED, mask=mask)
        scores[~np.isfinite(scores)] = float("inf")
        score, _, (px, py), _ = cv2.minMaxLoc(scores)
        candidates.append((score, index, (round(1.5*(x0+px+w/2)), round(1.5*(y0+py+h/2)))))
    candidates.sort()
    score, slot, point = candidates[0]
    if score <= .11 and candidates[1][0] - score >= .035:
        return slot, point
    # On a dim wheel the RGB error rises. Require agreement of the shape at
    # the same pixel and a large margin over every other portrait.
    if score <= .15 and candidates[1][0] - score >= .20:
        px,py = (round(p/1.5) for p in point)
        left,top = round(px-w/2),round(py-h/2)
        tile = screen[top-2:top+h+3,left-2:left+w+3]
        scores = cv2.matchTemplate(tile,reference[:,:,:3].copy(),cv2.TM_CCOEFF_NORMED,mask=mask)
        scores[~np.isfinite(scores)] = -1
        _,peak,_,(x,y) = cv2.minMaxLoc(scores)
        if .80<=peak<=1 and abs(x-2)<=1 and abs(y-2)<=1:
            return slot,point


def mount_wheel(frame):
    return all(any(item["text"] == label and item["score"] >= .85 for item in words(frame, area))
               for label, area in (("坐骑", (760,130,880,200)),
                                   ("点击编辑轮盘", (820,455,1100,640))))


def launch_from_ground(client, frame):
    """Some mounts only accept the ascent key once their initial jump is underway."""
    if getattr(client, "use_current_mount", False) is True:
        def double_jump(im):
            hints = "".join(r["text"] for r in words(im, (1575,589,1900,835))
                            if r.get("score",0) >= .8).replace(" ", "").lower()
            return "起飞双击space" in hints and "退出骑乘" in hints

        if mount_mode(frame) != "grounded_mount" or mount_wheel(frame):
            return False
        if double_jump(frame):
            check = client.frame()
            if mount_mode(check) != "grounded_mount" or not double_jump(check) or mount_wheel(check):
                return False
            client.key("space")
            time.sleep(.23)
            client.check()
            return client.backend.hold_keys(["space"], .9, gw=client.window)
    client.check()
    return client.backend.hold_keys(["space"], 1.0, gw=client.window)


def select_flying_mount(client, frame, template, record):
    if mount_mode(frame) not in GROUND:
        raise RuntimeError("Safe ground not confirmed for the mount wheel")
    client.check()
    if not client.backend.hold_keys(["t"], 1.15, gw=client.window):
        raise RuntimeError("Mount wheel input not confirmed")
    frame = client.wait(mount_wheel, timeout=8, description="mount wheel, not wheel editor")
    first = mount_card(frame, template)
    frame = client.frame()
    second = mount_card(frame, template) if mount_wheel(frame) else None
    if first is None or second is None:
        # The title can render before the portraits. Wait without input for
        # a distinct match, then verify it again on a separate current frame.
        frame = client.wait(lambda im: mount_wheel(im) and mount_card(im,template),
                            description=f"fully rendered {MOUNT_NAME} wheel portrait")
        first = mount_card(frame,template)
        frame = client.frame()
        second = mount_card(frame,template) if mount_wheel(frame) else None
    if first is None or second is None or first[0] != second[0] or math.dist(first[1],second[1]) > 12:
        raise RuntimeError(f"No unique stable {MOUNT_NAME} portrait in the configured mount wheel")
    client.click(second[1])
    try:
        frame = client.wait(lambda f: not mount_wheel(f) and mount_mode(f) in ("flying","grounded_mount"),
                            timeout=8, description=f"mounted result after selecting {MOUNT_NAME}")
    except ScreenTimeout:
        frame = client.frame()
        if mount_wheel(frame) or mount_mode(frame) != "on_foot":
            raise
        record({"phase":"mount_selection_still_on_foot","mount":MOUNT_NAME})
        return frame
    record({"phase": "configured_mount_selected", "mount": MOUNT_NAME, "slot": second[0]+1})
    return frame


def recover(client, atlas, frame, record=output, template=None, *, avoid_patrol_city=True):
    """Try the current mount, clear nearby terrain, then try one verified alternate landing."""
    def read():
        return client.frame()

    def hold(key, seconds):
        client.check()
        if not client.backend.hold_keys([key], seconds, gw=client.window):
            raise RuntimeError(f"Cloud input not confirmed: {key}")

    def attempt(im):
        mode = mount_mode(im)
        if mode == "on_foot":
            client.key("t")
            try:
                im = client.wait(lambda f: mount_mode(f) in ("flying", "grounded_mount"),
                                 timeout=6, description="verified mounted state")
            except ScreenTimeout:
                im = read()
            mode = mount_mode(im)
        if mode == "grounded_mount" and not launch_from_ground(client, im):
            raise RuntimeError("Grounded takeoff state or input unconfirmed")
        if mode in ("flying", "grounded_mount"):
            streak = 0

            def airborne(sample):
                nonlocal streak
                streak = streak + 1 if mount_mode(sample) == "flying" else 0
                return streak >= 2

            try:
                return client.wait(airborne, timeout=5, description="two airborne HUD readings"), "flying"
            except ScreenTimeout:
                im = read()
        mode = mount_mode(im)
        if mode not in GROUND:
            raise RuntimeError(f"Takeoff state unresolved ({mode}); no blind movement or teleport")
        return im, mode

    def try_from(im, phase):
        im, mode = attempt(im)
        record({"phase": phase, "mode": mode})
        return im, mode

    if template is not None and mount_mode(frame) in GROUND:
        frame = select_flying_mount(client, frame, template, record)
    im, mode = try_from(frame, "initial")
    if mode == "flying":
        return im
    for key in random.sample(("w", "a", "s", "d"), 4):
        if avoid_patrol_city and atlas.map["Id"] == CITY_MAP:
            xy, _ = position(client, atlas)
            im = field(client)
            if not eligible_node(CITY_MAP, {"LandingX":xy[0], "LandingY":xy[1]}):
                record({"phase":"clearance_move_skipped_near_city", "position":xy})
                break
        if mount_mode(im) not in GROUND:
            raise RuntimeError("Safe ground lost before takeoff clearance move")
        seconds = round(random.uniform(1.1, 1.8), 2)
        before = im
        hold(key, seconds)
        im = client.wait(lambda f: mount_mode(f) in (*GROUND, "flying"),
                         timeout=5, description="safe HUD after clearance move")
        if mount_mode(im) != "flying":
            translation = minimap_translation(before, im)
            record({"phase": "clearance_move", "key": key, "seconds": seconds,
                    "minimap_shift_px": None if translation is None else
                    round(math.hypot(*translation[0]), 2)})
        im, mode = try_from(im, "after_clearance_move")
        if mode == "flying":
            return im

    if atlas is None:
        # Marker-guided tasks must keep their current destination; patrol alone
        # may relocate to an alternate registered node.
        return im

    # Resolve the player on the selected atlas, not the stale route target.
    xy, _ = position(client, atlas)
    nodes = [n for n in atlas.map["Teleports"] if n["ArrivalMapId"] == atlas.map["Id"]]
    if not nodes:
        raise RuntimeError("No same-map takeoff recovery waypoint")
    origin = min(nodes, key=lambda n: math.dist(xy, (n["LandingX"], n["LandingY"])))
    # Existing travel code may skip unavailable choices before submission;
    # after a submitted teleport it only waits and verifies the landing.
    criteria = ({"allowed_node": lambda node: eligible_node(CITY_MAP, node)}
                if avoid_patrol_city and atlas.map["Id"] == CITY_MAP else {})
    landing = travel(client, atlas, xy, exclude=origin["Name"], **criteria)
    if avoid_patrol_city and excluded(atlas.map["Id"], landing["position"]):
        raise RuntimeError("Takeoff recovery landed inside the city exclusion")
    client.watch.fix(atlas, landing["position"])
    record({"phase": "alternate_landing", "node": landing["node"],
            "position": landing["position"]})
    im = field(client)
    if template is not None and mount_mode(im) in GROUND:
        im = select_flying_mount(client, im, template, record)
    im, mode = try_from(im, "after_alternate_landing")
    if mode != "flying":
        raise RuntimeError(f"Takeoff still blocked after clearance recovery and {landing['node']}; "
                           "check that the selected mount can fly")
    return im
