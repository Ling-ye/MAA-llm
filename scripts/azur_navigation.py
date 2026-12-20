"""Registered in-game map travel and approach to Kibo mechanisms."""

from __future__ import annotations

from enum import StrEnum
import math
import json
import time

from azur_cloud import (
    field,
    map_title,
    observed_hud,
    open_map,
    output,
    stable_field,
    words,
    world,
)
from azur_map import (
    MARKERS,
    NAV,
    player_marker,
    visible_puzzle_symbols,
    walking_waypoints,
)
from project_paths import PROJECT, runtime_root
from runner import atomic_json


class NavigationResult(StrEnum):
    MOVING = "moving"
    ABOVE_TARGET = "above_target"
    ARRIVED = "arrived"
    ENCOUNTER = "encounter"
    BLOCKED = "approach_stalled"
    TARGET_LOST = "target_lost"
    DISTANT = "distant_target"
    LANDING_UNCONFIRMED = "landing_unconfirmed"
    SEARCHED = "searched"


class WaypointUnavailable(RuntimeError):
    """The requested travel point could not be selected before submitting a teleport."""


def map_fit(atlas, image):
    width, height = image.size
    return atlas.match(
        image, (width // 12, height // 8, width * 11 // 12, height * 7 // 8)
    )


def node_icon(image, predicted, template_file, *, min_score=.70):
    import cv2
    import numpy as np
    from PIL import Image

    x, y = map(round, predicted)
    gray = image.convert("L").resize((1920, 1080), Image.Resampling.BILINEAR)
    patch = np.asarray(gray.crop((x - 55, y - 60, x + 55, y + 50)))
    with Image.open(template_file) as resource:
        template = np.asarray(resource.convert("L"))
    _, score, _, at = cv2.minMaxLoc(
        cv2.matchTemplate(patch, template, cv2.TM_CCOEFF_NORMED)
    )
    if score < min_score:
        return None
    point = (
        x - 55 + at[0] + template.shape[1] / 2,
        y - 60 + at[1] + template.shape[0] / 2,
    )
    return point if math.dist(point, predicted) < 33 else None


def travel(client, atlas, target, exclude=None, allowed_node=None):
    """Use a named, available in-game teleport, then check its actual landing on the atlas."""
    survey_node_allowed = getattr(client, "survey_node_allowed", None)
    nodes = sorted(
        (n for n in atlas.map["Teleports"]
         if n["ArrivalMapId"] == atlas.map["Id"] and n["Name"] != exclude
         and (survey_node_allowed is None or survey_node_allowed(n))
         and (allowed_node is None or allowed_node(n))),
        key=lambda n: math.dist(target, (n["LandingX"], n["LandingY"])),
    )
    for node in nodes:
        try:
            return travel_to_node(client, atlas, node)
        except WaypointUnavailable as exc:
            output({"unavailable_waypoint": node["Name"], "reason": str(exc)})
    raise WaypointUnavailable("No remaining same-map waypoint could be selected")


def select_map(client, atlas):
    """Display and register a region without teleporting the player."""
    im = open_map(client)
    if map_fit(atlas, im) is None:
        control = [
            v["center"]
            for v in words(im, (1590, 865, 1919, 1075))
            if "世界地图" in v["text"]
        ]
        if len(control) != 1:
            raise RuntimeError("World-map button unreadable")
        point = control[0]
        if (getattr(client,"explore_frames",None) is not None and point[1]>995
                and any(r["text"]=="家园" for r in words(im,(770,15,1180,110)))):
            # In the home map the text ribbon itself can ignore a click.
            point = (point[0],point[1]-80)
        client.click(point)
        zone = atlas.map["Name"]

        def zone_buttons(frame):
            return [
                v["center"]
                for v in words(frame, (100, 160, 1770, 985))
                if zone in v["text"]
            ]

        view = client.wait(lambda f: len(zone_buttons(f)) == 1)
        client.click(zone_buttons(view)[0])
        im = client.wait(lambda f: map_title(f) and map_fit(atlas, f) is not None)
    return im


def pan_map(client, frame, start, delta):
    """Swipe in window pixels from 1920x1080 logical map coordinates."""
    sx, sy = start
    dx, dy = delta
    wx, wy = frame.width / 1920, frame.height / 1080
    client.check()
    if not client.maa.post_swipe(round(sx*wx), round(sy*wy),
                                 round((sx+dx)*wx), round((sy+dy)*wy), 560).wait().succeeded:
        raise RuntimeError("MaaFramework map pan failed")


def travel_to_node(client, atlas, node, *, named_pin=False, before_submit=None):
    import cv2
    import numpy as np
    from azp.cloud_config import LOGICAL_WIDTH, LOGICAL_HEIGHT

    im = select_map(client, atlas)
    if atlas.map["Id"]=="100000":
        # With a species drawer open, drags can be consumed by the drawer even
        # when the selected destination is an ordinary node.
        im = player_map_after_tracking(client, im)
    # Pan a bounded viewport step and rematch, never click an off-screen projection.
    previous = None
    failed_pans = 0
    icon_deadline = None
    match_full_title = named_pin
    while True:
        match = map_fit(atlas, im)
        if match is None:
            raise RuntimeError("Map lost during teleport selection")
        px = cv2.invertAffineTransform(match[0]) @ [node["X"], node["Y"], 1]
        logical = px * np.array((LOGICAL_WIDTH, LOGICAL_HEIGHT)) / im.size
        x, y = map(float, logical)
        client.check()
        if 325 < x < 1530 and 190 < y < 813:
            # Boss portraits have their own art. Open the registered pin, then verify
            # its exact drawer title and teleport action before making any transfer.
            if named_pin:
                icon = (round(x), round(y))
                break
            icon = node_icon(im, (x, y), NAV / (node["IconTemplate"] + ".png"))
            simple = NAV / "map-simple-node-icon.png"
            if icon is None and node["Name"].endswith("简易节点") and simple.is_file():
                icon = node_icon(im,(x,y),simple,min_score=.50)
                match_full_title = icon is not None
            if icon is not None:
                break
            if match[0][0, 0] * im.width / 1280 < 2.3:
                if icon_deadline is None:
                    icon_deadline = time.monotonic() + 3
                if time.monotonic() >= icon_deadline:
                    raise WaypointUnavailable(
                        f"Teleport icon not visible for {node['Name']}"
                    )
                time.sleep(0.3)
                im = client.frame()
                continue
            if not client.backend.scroll(3, x, y, gw=client.window):
                raise RuntimeError("Map zoom was not delivered")
            previous = None
        else:
            if (
                previous is not None
                and math.dist(previous, (960, 530)) - math.dist((x, y), (960, 530)) < 15
            ):
                failed_pans += 1
                if failed_pans >= 3:
                    raise WaypointUnavailable(
                        "Map pan did not move towards the teleport"
                    )
            previous = x, y
            dx, dy = np.clip(np.array((960 - x, 530 - y)), (-490, -320), (490, 320))
            sx, sy = ((845, 575), (1080, 460), (820, 420))[failed_pans]
            pan_map(client, im, (sx, sy), (dx, dy))
        time.sleep(0.8)
        im = client.frame()
    client.check()
    if not client.backend.move_to(*icon, gw=client.window):
        raise RuntimeError("Could not position the map pointer over the teleport")
    time.sleep(.35)
    client.click(icon)
    return finish_node_selection(client, atlas, node, exact_title=match_full_title, before_submit=before_submit)


def finish_node_selection(client, atlas, node, *, exact_title=False, before_submit=None):
    """Resolve overlapping map items by the full node label, then verify the landing."""
    name = node["Name"].split("·")[0]

    def destination(frame):
        labels = words(frame, (1260, 10, 1918, 1060))
        text = "".join(v["text"] for v in labels)
        buttons = [
            v["center"]
            for v in labels
            if v["text"].strip() == "传送" and v["center"][1] > 810
        ]
        if exact_title:
            titles = {name, node["Name"], "回响特异体·" + name, "首领·" + name}
            title = any("".join(v["text"].split()) in titles and v["center"][1] < 360 for v in labels)
            return buttons if title else []
        return buttons if name in text else []

    def exact_choices(frame):
        return [v["center"] for v in words(frame, (120, 100, 1840, 930))
                if "".join(v["text"].split()) == node["Name"]]

    def selection_ready(frame):
        return len(destination(frame)) == 1 or (map_title(frame) and len(exact_choices(frame)) == 1)

    drawer = client.wait(selection_ready)
    if not destination(drawer):
        choice, = exact_choices(drawer)
        client.click(choice)
        drawer = client.wait(lambda f: len(destination(f)) == 1)
    button, = destination(drawer)
    if before_submit:
        before_submit()
    observe_travel = getattr(client, "quest_travel_observer", None)
    if observe_travel:
        observe_travel(node["Name"])
    client.click(button)
    time.sleep(1)
    from azur_cloud import ScreenTimeout
    try:
        client.wait(world, timeout=35)
    except ScreenTimeout:
        # The request was already submitted. A cold cross-map load can
        # outlast the usual wait. Extend observation once, without another click.
        output({"teleport": node["Name"], "status": "waiting_for_landing"})
        client.wait(world, timeout=55, description=f"world after submitted teleport to {node['Name']}")
    loc=None
    if getattr(client,"farm_map_controls",False) is True:
        expected=(node["LandingX"],node["LandingY"])
        first=minimap_position(atlas,client.frame(),near=expected)
        if first is not None and math.dist(first[0],expected)<=node["ArrivalRadius"]:
            second=minimap_position(atlas,client.frame(),near=expected)
            if second is not None and math.dist(first[0],second[0])<12:
                loc=second[0].tolist()
    if loc is None:
        loc, _ = position(client, atlas, end_species_tracking=True)
    if math.dist(loc, (node["LandingX"], node["LandingY"])) > node["ArrivalRadius"]:
        raise RuntimeError("Actual landing does not match the selected waypoint")
    if observe_travel:
        observe_travel(node["Name"], loc)
    return {"node": node["Name"], "position": loc}


def player_map_after_tracking(client, frame):
    """Recenter the map when it opened on a tracked species instead of the player."""
    from azur.farm_tracking import drawer, leave_tracking

    tracked = drawer(frame)
    if not tracked:
        return frame
    if tracked[1] in ("取消追踪", "取消跟踪"):
        client.click(tracked[2])

        def cleared(im):
            if world(im):
                return True
            if not map_title(im):
                return False
            current = drawer(im)
            return not current or (current[0] == tracked[0] and current[1] in ("追踪", "跟踪"))

        client.wait(cleared, description="end current species tracking")
    leave_tracking(client)
    return open_map(client)


def edge_player_ring(image):
    """At the chart edge the arrow can pulse inside a concentric golden ring."""
    import cv2
    import numpy as np
    rgb = np.asarray(image.convert("RGB").resize((1280,720)))
    h,s,v = cv2.split(cv2.cvtColor(rgb,cv2.COLOR_RGB2HSV))
    mask = ((h>=10)&(h<=37)&(s>=65)&(v>=155)).astype(np.uint8)
    _,_,stats,centers = cv2.connectedComponentsWithStats(mask)
    rings, arrows = [], []
    for (x,y,w,height,size),(cx,cy) in zip(stats[1:],centers[1:]):
        if not (abs(cx-640)<8 and 85<cy<635 and abs(cy-360)>10):
            continue
        if 38<=w<=49 and 38<=height<=49 and abs(w-height)<=3 and 270<=size<=900:
            rings.append((x+w/2,y+height/2))
        if 16<=w<=28 and 16<=height<=28 and 110<=size<=500:
            if (v[y:y+height,x:x+w]>235).sum()>=18:
                arrows.append((cx,cy))
    matches = [r for r in rings if sum(math.dist(r,p)<4 for p in arrows)==1]
    if len(matches)==1:
        x,y = matches[0]
        return x*image.width/1280, y*image.height/720


def position(client, atlas, *, end_species_tracking=False):
    import numpy as np

    im = open_map(client)
    if end_species_tracking and atlas.map["Id"] == "100000":
        im = player_map_after_tracking(client, im)
    width, height = im.size
    cx, cy = width // 2, height // 2

    # A newly opened map is centred on the gold player arrow. Panning breaks this invariant.
    def centered(frame):
        pixels = np.asarray(
            frame.crop((cx - 8, cy - 7, cx + 8, cy + 7)).convert("RGB"), dtype=int
        )
        gold = (
            (pixels[:, :, 0] > 200)
            & (pixels[:, :, 1] > 147)
            & (pixels[:, :, 0] - pixels[:, :, 2] > 75)
        )
        return gold.sum() >= 6

    marker = player_marker(im, NAV / "map-player-arrow.png")
    if marker is None and atlas.map["Id"] == "200000":
        # Village map scrolling is clamped at the edges. Localize the HUD minimap
        # on the same atlas when terrain colours obscure the player arrow.
        if map_fit(atlas, im) is None:
            raise RuntimeError("Current map does not match the village")
        mini = minimap_position(atlas, field(client), near=None)
        open_map(client)
        if mini is None:
            raise RuntimeError("Village player arrow and minimap location unreadable")
        point, inliers, _ = mini
        return point.tolist(), inliers
    if marker is None and not centered(im) and getattr(client,"farm_map_controls",False) is True:
        # Species tracking can keep the large map focused on the selected monster.
        # The HUD minimap remains centered on the player at every zoom level.
        if map_fit(atlas,im) is not None:
            first=minimap_position(atlas,field(client),near=None)
            if first is not None:
                second=minimap_position(atlas,client.frame(),near=first[0])
                if second is not None and math.dist(first[0],second[0])<12:
                    open_map(client)
                    return second[0].tolist(),second[1]
            im=open_map(client)
            marker=player_marker(im,NAV/"map-player-arrow.png")
    if marker is None and not centered(im):
        def ready(frame):
            nonlocal marker
            if not map_title(frame):
                return False
            marker = player_marker(frame, NAV / "map-player-arrow.png")
            if marker is None and getattr(getattr(client,"watch",None),"survey",False) is True:
                marker = edge_player_ring(frame)
            return marker is not None or centered(frame)
        im = client.wait(ready, timeout=4, description="registered player arrow")
    px, py = marker if marker is not None else (cx, cy)
    match = map_fit(atlas, im)
    if match is None:
        raise RuntimeError(f"Current map does not match {atlas.map['Name']}")
    transform, inliers = match
    return (transform @ [px, py, 1]).tolist(), inliers


def minimap_position(atlas, im, near):
    from azp.vision import MINIMAP_CX, MINIMAP_CY, MINIMAP_R

    width, height = im.size
    cx, cy = MINIMAP_CX * width / 1920, MINIMAP_CY * height / 1080
    r = MINIMAP_R * height / 1080
    crop = tuple(round(v) for v in (cx - r, cy - r, cx + r, cy + r))
    match = atlas.match(im, crop, circular=True, near=near)
    return None if match is None else (match[0] @ [cx, cy, 1], match[1], match[0])


def minimap_translation(before, after):
    """Track scrolling terrain between absolute fixes, excluding the player arrow and rim."""
    import cv2
    import numpy as np
    from azp.vision import MINIMAP_CX, MINIMAP_CY, MINIMAP_R

    if before.size != after.size:
        return None
    w, h = before.size
    x, y, r = round(MINIMAP_CX*w/1920), round(MINIMAP_CY*h/1080), round(MINIMAP_R*h/1080)
    box = (x-r, y-r, x+r, y+r)
    first, second = (np.asarray(im.crop(box).convert("L")) for im in (before, after))
    mask = np.zeros_like(first)
    cv2.circle(mask, (r, r), r-5, 255, -1)
    cv2.circle(mask, (r, r), max(8, r//5), 0, -1)
    points = cv2.goodFeaturesToTrack(first, 90, 0.012, 4, mask=mask)
    if points is None or len(points) < 8:
        return None
    moved, ok, _ = cv2.calcOpticalFlowPyrLK(first, second, points, None)
    if moved is None:
        return None
    back, ok_back, _ = cv2.calcOpticalFlowPyrLK(second, first, moved, None)
    if back is None:
        return None
    good = (ok.ravel() & ok_back.ravel()).astype(bool)
    good &= np.linalg.norm((back-points).reshape(-1, 2), axis=1) < 0.85
    p, q = points[good].reshape(-1, 2), moved[good].reshape(-1, 2)
    if len(p) < 8:
        return None
    delta = q - p
    offset = np.median(delta, axis=0)
    fit = np.linalg.norm(delta-offset, axis=1) < 1.1
    if fit.sum() < 8 or fit.mean() < 0.65 or np.min(np.ptp(p[fit], axis=0)) < r*0.5:
        return None
    return np.median(delta[fit], axis=0), int(fit.sum())


def obstacle_file(map_id):
    return runtime_root() / "state/azur-kibo" / f"terrain-{map_id}.json"


def record_blocked_direction(map_id, location, towards):
    from azp.navmesh_memory import ObstacleMemory

    distance = math.dist(location, towards)
    if not distance:
        return
    # Put a soft obstacle ahead of the last reachable position, leaving space
    # to retreat. Store it in atlas coordinates across map zoom and pan changes.
    point = [a + (b - a) * min(1, 14 / distance) for a, b in zip(location, towards)]
    path = obstacle_file(map_id)
    memory = ObstacleMemory.load(str(path))
    memory.record_obstacle(*point, radius=28, reason="approach_stalled")
    atomic_json(path, memory.to_dict())


def terrain_waypoints(atlas, image, start, goal, *, blocked_patch=None):
    """Plan in the visible game map, then transform intermediate turns to atlas pixels."""
    import cv2
    import numpy as np
    from azp.navmesh import CostMap25D
    from azp.navmesh_memory import ObstacleMemory

    fit = map_fit(atlas, image)
    if fit is None:
        return []
    transform, _ = fit
    inverse = cv2.invertAffineTransform(transform)
    scale = np.array((1920, 1080)) / image.size
    endpoints = [(inverse @ [*point, 1]) * scale for point in (start, goal)]
    if any(not (0 < x < 1920 and 0 < y < 1080) for x, y in endpoints):
        return []
    grid = CostMap25D.bake_from_image(image, name=atlas.map["Id"])
    units_to_screen = math.hypot(inverse[0, 0], inverse[1, 0]) * scale[0]
    for obstacle in ObstacleMemory.load(str(obstacle_file(atlas.map["Id"]))).obstacles:
        x, y = (inverse @ [obstacle.x, obstacle.y, 1]) * scale
        if 0 <= x < 1920 and 0 <= y < 1080:
            grid.memory.record_obstacle(x, y, radius=obstacle.radius * units_to_screen,
                                        penalty=obstacle.penalty)
    if blocked_patch is not None:
        point, radius = blocked_patch
        x, y = (inverse @ [*point, 1]) * scale
        grid.memory.record_obstacle(x, y, radius=radius * units_to_screen, penalty=1000)
    route = grid.find_path(*endpoints, allow_push_through=False)
    if not route["ok"]:
        return []
    return [
        (transform @ [*(point / scale), 1]).tolist()
        for point in route["waypoints"][1:-1]
    ]


def nearest_symbol(frame, transform, offset, anchor):
    points = [
        transform @ [x, y, 1] + offset
        for x, y in visible_puzzle_symbols(
            frame, MARKERS / "tex_icon_mapnode_qibo.webp"
        )
    ]
    near = sorted(
        (p for p in points if math.dist(anchor, p) < 50),
        key=lambda p: math.dist(anchor, p),
    )
    if (
        not near
        or len(near) > 1
        and math.dist(anchor, near[1]) - math.dist(anchor, near[0]) < 12
    ):
        return None
    return near[0]


def grounded_mount(frame, hud):
    if (not hud["in_world_hud"] or hud["is_flying"] or hud["loading"] or hud["confirm_dialog"]
            or hud["in_combat"] or hud["hazard_vignette"]):
        return False
    hints = "".join(item["text"] for item in words(frame,(1535,540,1897,871))).replace(" ","")
    jump = any(item["text"].strip().lower()=="space" for item in words(frame,(1500,1007,1770,1078)))
    return "退出骑乘" in hints and "骑乘轮盘" in hints and jump


def rise(client, im):
    from azp import flight

    def state(f):
        hud = observed_hud(f)
        mode = flight.detect_mount_state(f,hud)
        return "grounded_mount" if mode=="unknown" and grounded_mount(f,hud) else mode
    mode = state(im)
    if mode == "on_foot":
        client.key("t")
        im = client.wait(lambda f: state(f) in ("flying","grounded_mount"),
                         description="mounted flight or verified ground mount")
        mode = state(im)
    if mode == "grounded_mount":
        # Some selected flying mounts start on the ground. Ascend once in place,
        # then require the airborne HUD instead of repeating the mount toggle.
        client.check()
        if not client.backend.hold_keys(["space"],1.0,gw=client.window):
            return False
        im = client.wait(lambda f: state(f)=="flying",description="airborne mount after a single takeoff")
        return bool(im)
    if mode != "flying":
        return False
    client.check()
    return client.backend.hold_keys(["space"], 1.2, gw=client.window)


def kibo_hint(im):
    from azp import vision

    if vision.check_hud_state(im)["near_kibo_puzzle"]:
        return True
    labels = words(im, (555, 743, 1385, 891))
    return any("奇波技能进行解谜" in v["text"].replace(" ", "") for v in labels)


def background_motion(before, after):
    """Median motion of terrain features outside the rider, HUD and minimap in native pixels."""
    import cv2
    import numpy as np

    gray = np.asarray(before.convert("L"))
    mask = np.zeros_like(gray)
    h, w = gray.shape
    for lo, hi in ((0.16, 0.39), (0.64, 0.81)):
        mask[round(h * 0.32) : round(h * 0.81), round(w * lo) : round(w * hi)] = 255
    points = cv2.goodFeaturesToTrack(gray, 120, 0.015, 6, mask=mask)
    if points is None:
        return None
    advanced, valid, _ = cv2.calcOpticalFlowPyrLK(
        gray, np.asarray(after.convert("L")), points, None
    )
    if advanced is None or valid.sum() < 10:
        return None
    displacement = np.linalg.norm((advanced - points).reshape(-1, 2), axis=1)
    return float(np.median(displacement[valid.ravel().astype(bool)]))


def face_puzzle(client, im, hint=kibo_hint, *, settle=stable_field):
    for _ in range(4):
        im = settle(client, im)
        if hint(im):
            return True
        client.check()
        if not client.backend.turn_camera(520, 0, steps=15, gw=client.window):
            raise RuntimeError("Cloud camera input not delivered")
        time.sleep(0.6)
        im = client.frame()
    return hint(im)


def probe_height(client, im, still_at_site=None, hint=kibo_hint):
    if still_at_site is not None:
        if not still_at_site(im):
            return "drifted_from_site"
        im = stable_field(client, client.frame())
    if face_puzzle(client, im, hint):
        return "hint"
    if not observed_hud(im)["is_flying"] and not rise(client, im):
        return "no_hint_at_site"
    im = client.frame()
    for key in ("ctrl", "space"):
        settled = 0
        deadline = time.monotonic() + 90
        next_position_check = 0
        while time.monotonic() < deadline:
            im = stable_field(client, im)
            if still_at_site is not None and time.monotonic() >= next_position_check:
                if not still_at_site(im):
                    return "drifted_from_site"
                im = stable_field(client, client.frame())
                next_position_check = time.monotonic() + 5
            hud = observed_hud(im)
            if hint(im):
                return "hint"
            if not hud["is_flying"]:
                return "no_hint_at_site"
            client.check()
            if not client.backend.hold_keys([key], 0.85, gw=client.window):
                raise RuntimeError("Cloud altitude input not delivered")
            time.sleep(0.5)
            after = client.frame()
            if hint(after):
                return "hint"
            delta = background_motion(im, after)
            settled = settled + 1 if delta is not None and delta < 0.6 else 0
            im = after
            if settled >= 3:
                if face_puzzle(client, im, hint):
                    return "hint"
                break
        else:
            return "height_unresolved"
    for _ in range(3):
        if hint(client.frame()):
            return "hint"
        time.sleep(0.45)
    return "no_hint_at_site"


def passed_waypoint(location, corner, following):
    if math.dist(location, corner) <= 14:
        return True
    # A short movement pulse can overshoot a corner onto the next walkable
    # segment. Turning back to touch the corner can pin the mount on a wall.
    dx, dy = following[0] - corner[0], following[1] - corner[1]
    length2 = dx * dx + dy * dy
    if not length2:
        return False
    t = ((location[0] - corner[0]) * dx + (location[1] - corner[1]) * dy) / length2
    return 0 < t <= 1 and math.dist(location, (corner[0] + t * dx, corner[1] + t * dy)) <= 14


def detour_after_stall(client, atlas, location, blocked_waypoint, goal, tried_locations):
    record_blocked_direction(atlas.map["Id"], location, blocked_waypoint)
    if any(math.dist(location, old) <= 28 for old in tried_locations):
        return []
    route = terrain_waypoints(atlas, open_map(client), location, goal)
    route = [point for point in route if math.dist(point, location) > 14]
    if not route:
        return []
    def bearing(point):
        return math.atan2(point[1] - location[1], point[0] - location[0])

    turn = bearing(route[0]) - bearing(blocked_waypoint)
    return route if math.cos(turn) < math.cos(math.pi / 4) else []


def village_walk(start, goal):
    recorded = json.loads((PROJECT / "policies/azur-village-walks.json").read_text("utf-8"))
    sample = json.loads((NAV.parent / "routes/夏露露村测试.json").read_text("utf-8-sig"))
    # Reuse only the path, including the landing. Pickup actions belong to the
    # sample task and are not part of a puzzle visit.
    navigation = [[p["x"], p["y"]] for p in sample["points"] if "x" in p and "y" in p]
    routes = [walking_waypoints(start, goal, path) for path in (recorded["walks"], [navigation])]
    def length(route):
        points = [start, *route, goal]
        return sum(math.dist(a, b) for a, b in zip(points, points[1:]))

    return min(routes, key=length)


def approach(client, atlas, marker, on_arrival=None, hint=kibo_hint, survey_pass=False,
             follow_symbol=True, on_navigation_frame=None, position_radius_px=None,
             plan_guarded_route=None, segment_guard=None, ground_only=False, field_observer=None, ground_fix=None,
             encounter_visible=None):
    from azp import minimap
    import numpy as np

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
    target = marker["x"], marker["y"]
    anchor = target
    last_symbol = None
    previous = None
    camera = None
    angle = 0
    stalls = 0
    stall_climbs = 0
    best_distance = math.inf
    drift_recoveries = 0
    detours = []
    loc, inliers = (ground_fix or position)(client, atlas)
    encounter = False

    def stop_at_encounter(image):
        nonlocal encounter
        encounter = encounter_visible(image, loc)
        return encounter

    village = atlas.map["Id"] == "200000"
    via = []
    deferred_walk = False
    if plan_guarded_route is not None:
        via = plan_guarded_route(loc, anchor)
        if via is None:
            return "patrol_area_guard"
    elif village:
        via = village_walk(loc, anchor)
        # The collection video visits unrelated sites on the way. Use the
        # visible road map for a shortcut and keep the recorded walk for recovery.
        route = [loc, *via, anchor]
        tour_length = sum(math.dist(a, b) for a, b in zip(route, route[1:]))
        if tour_length > 2 * math.dist(loc, anchor):
            deferred_walk = True
            via = terrain_waypoints(atlas, open_map(client), loc, anchor)
    elif math.dist(loc, anchor) > 100:
        # A ground-cost route also gives a flying mount a way around a cliff
        # face instead of repeatedly trying to climb vertically against it.
        via = terrain_waypoints(atlas, open_map(client), loc, anchor)
    im = field(client)
    if (
        not ground_only and not village and plan_guarded_route is None
        and math.dist(target, loc) > 150
        and not observed_hud(im)["is_flying"]
    ):
        if rise(client, im):
            im = client.frame()
    mini = minimap_position(atlas, im, loc)
    offset = (
        np.subtract(loc, mini[0]) if mini and math.dist(loc, mini[0]) < 18 else None
    )
    while True:
        previous_target = target
        while via and passed_waypoint(loc, via[0], via[1] if len(via) > 1 else anchor):
            via.pop(0)
            previous = None
            stalls = 0
            best_distance = math.inf
            if not via:
                target = anchor
        if via:
            target = via[0]
        if segment_guard is not None and not segment_guard(loc, target):
            via = plan_guarded_route(loc, anchor) if plan_guarded_route is not None else None
            if via is None:
                return "patrol_area_guard"
            target = via[0] if via else anchor
            if not segment_guard(loc, target):
                return "patrol_area_guard"
            previous = None
            stalls = 0
        if (
            follow_symbol and not via
            and mini is not None
            and offset is not None
            and math.dist(loc, anchor) < 160
        ):
            symbol = nearest_symbol(im, mini[2], offset, anchor)
            if (
                symbol is not None
                and last_symbol is not None
                and math.dist(last_symbol, symbol) < 10
            ):
                target = ((symbol + last_symbol) / 2).tolist()
            last_symbol = symbol
        if math.dist(previous_target, target) >= 10:
            best_distance = math.inf
        distance = math.dist(target, loc)
        if not via and distance <= 25 and on_arrival is not None:
            on_arrival()
            on_arrival = None
            im = field(client)
        if encounter_visible:
            im = stable_field(client, im, observe=field_observer, stop_when=stop_at_encounter)
            if encounter:
                return NavigationResult.ENCOUNTER
        else:
            im = stable_field(client, im, observe=field_observer) if field_observer else stable_field(client, im)
        if on_navigation_frame is not None:
            im = on_navigation_frame(im, atlas, loc)
        hud = observed_hud(im)
        output(
            {
                "candidate": marker["id"],
                "position": [round(float(x), 1) for x in loc],
                "waypoint": [round(float(x), 1) for x in target],
                "distance_px": round(distance, 1),
                "inliers": inliers,
            }
        )
        if position_radius_px is not None:
            if not via and distance <= position_radius_px:
                return NavigationResult.ARRIVED
        elif not via and distance <= 25 and hint(im):
            return "hint"
        if position_radius_px is None and not via and distance < 10:
            if village:
                return "hint" if face_puzzle(client, im, hint) else "no_hint_at_site"
            if survey_pass:
                sprite = MARKERS / "tex_icon_mapnode_qibo.webp"
                if not visible_puzzle_symbols(im, sprite):
                    if face_puzzle(client, im, hint):
                        return "hint"
                    if not visible_puzzle_symbols(stable_field(client, client.frame()), sprite):
                        return "no_symbol_at_site"

            def still_at_site(frame):
                check = minimap_position(atlas, frame, target) if offset is not None else None
                if check is not None:
                    return math.dist(check[0] + offset, target) <= 25
                observed, _ = position(client, atlas)
                field(client)
                return math.dist(observed, target) <= 25

            outcome = probe_height(client, im, still_at_site, hint)
            if outcome != "drifted_from_site":
                return outcome
            if drift_recoveries >= 2:
                # We already reached the site. Teleporting back and flying the
                # same approach cannot resolve a mount drifting during descent.
                return "unstable_at_site"
            drift_recoveries += 1
            loc, inliers = (ground_fix or position)(client, atlas)
            im = field(client)
            previous = mini = offset = None
            stalls = 0
            continue
        if previous is None:
            camera = minimap.estimate_player_heading(im)
            best_distance = distance
        else:
            dx, dy = loc[0] - previous[0], loc[1] - previous[1]
            if math.hypot(dx, dy) >= 4:
                camera = (math.degrees(math.atan2(dx, -dy)) - angle) % 360
            # Alternating left/right against a fence can improve every second
            # sample without getting any closer than the first approach.
            if best_distance - distance < 2:
                stalls += 1
                if stalls >= 3:
                    if position_radius_px is None and not via and distance <= 25 and face_puzzle(client, im, hint):
                        return "hint"
                    if deferred_walk:
                        deferred_walk = False
                        via = village_walk(loc, anchor)
                        if via:
                            previous = None
                            stalls = 0
                            im = client.frame()
                            continue
                    if ground_only or village or stall_climbs or not rise(client, im):
                        output({
                            "candidate": marker["id"],
                            "blocked_at": [round(float(x), 1) for x in loc],
                            "towards": [round(float(x), 1) for x in target],
                        })
                        via = detour_after_stall(client, atlas, loc, target, anchor, detours)
                        if not via:
                            return NavigationResult.BLOCKED
                        detours.append(loc)
                        previous = None
                        stall_climbs = stalls = 0
                        im = field(client)
                        continue
                    stall_climbs += 1
                    stalls = 0
                    im = field(client)
            else:
                stalls = 0
                stall_climbs = 0
                best_distance = distance
        wanted = math.degrees(math.atan2(target[0] - loc[0], loc[1] - target[1]))
        index = 0 if camera is None else round((wanted - camera) / 45) % 8
        angle = index * 45
        keys = list(directions[index])
        if stalls == 2 and not hud["is_flying"]:
            keys.append("space")
        client.check()
        duration = 0.55 if previous is None else min(1.65, max(0.22, distance / 48))
        precision = position_radius_px is not None and not via and distance < 4*position_radius_px
        if precision:
            # Short taps immediately after a map or leader transition can be
            # absorbed entirely. Allow for movement onset, and shorten only
            # the travel portion as the target approaches.
            duration = min(.55, .16 + (distance - position_radius_px / 2) / 48)
        if hud["is_flying"]:
            # Flying backwards turns the mount and its camera around. Align the
            # camera first using AZP's cloud flight calibration, then move forward.
            delta = 0 if camera is None else (wanted - camera + 180) % 360 - 180
            if abs(delta) > 7:
                if not client.backend.turn_camera(round(delta * 5.8), 0, gw=client.window):
                    raise RuntimeError("Cloud flight camera input not delivered")
                if precision:
                    camera = wanted % 360
            keys, angle = ["w"], 0
            duration = min(duration, 0.65)
            client.check()
            if precision:
                output({"precision_bearing": round(wanted), "turn_degrees": round(delta),
                        "pulse_seconds": round(duration, 2)})
        if not client.backend.hold_keys(keys, duration, gw=client.window):
            raise RuntimeError("Cloud movement not delivered")
        previous = loc
        time.sleep(0.28 if ground_fix is not None else 0.65)
        im = client.frame()
        mini = (
            minimap_position(atlas, im, loc)
            if (not precision or ground_fix is not None) and offset is not None and world(im)
            else None
        )
        if mini is not None and math.dist(previous, mini[0] + offset) < 135:
            loc, inliers = (mini[0] + offset).tolist(), mini[1]
        else:
            loc, inliers = (ground_fix or position)(client, atlas)
            im = field(client)
            mini = minimap_position(atlas, im, loc)
            offset = (
                np.subtract(loc, mini[0])
                if mini and math.dist(loc, mini[0]) < 18
                else None
            )
