"""Survey live adventure-map pins, then approach and collect the indicated eggs."""
from functools import cache
import math
import re
import time
import json

from azur_cloud import ScreenTimeout, field, map_title, observed_hud, open_map, words, world
from azur_map import MARKERS, SCENES
from azur_navigation import approach, face_puzzle, map_fit, minimap_position, position, select_map, travel
from .providers import pickup_lines
from .state import Journal


class EggEncounter(RuntimeError):
    pass


def check_encounter(client,frame):
    # Some group encounters have no combat-vignette flag, even as HP drops.
    labels = "".join(r["text"] for r in words(frame,(25,220,550,530)) if r["score"] >= .8)
    if "挑战目标" in labels and ("清理群落" in labels or "重新挑战" in labels):
        client.release()
        raise EggEncounter("Entered a hostile group challenge during egg flight")


def observe_flight(client,frame,atlas,xy,refresh):
    check_encounter(client,frame)
    return refresh.observe(frame,atlas,xy)


def refresh_egg_view(client, atlas, refresh):
    """Read the player's local map after two verified airborne role changes."""
    xy, inliers = position(client, atlas)
    start = refresh.confirmed_switches
    frame = field(client)
    mini_pins = []
    field_distances = set()
    unread_pin = False
    while refresh.confirmed_switches - start < 2:
        previous = refresh.confirmed_switches
        observe_flight(client,frame,atlas,xy,refresh)
        time.sleep(.25)
        frame = client.frame()
        if refresh.confirmed_switches != previous:
            frame, _ = refresh.flight_sample(frame)
            try:
                for p in minimap_eggs(frame,atlas,xy):
                    if all(math.dist(p,q)>12 for q in mini_pins):
                        mini_pins.append(p)
            except UnregisteredMap:
                unread_pin = True
            field_distances.update(m["distance_m"] for m in field_eggs(frame))
    if unread_pin and not mini_pins and not field_distances:
        # When terrain cannot register the minimap, look for the current
        # distance-labelled egg while hovering. Never invent an atlas fix.
        if face_puzzle(client,frame,field_eggs):
            field_distances.update(m["distance_m"] for m in field_eggs(client.frame()))
    view = open_map(client)
    matrix = registered(atlas, view)
    pins = list(mini_pins)
    adventure_pins = visible_eggs(view,matrix)
    for target in adventure_pins:
        if all(math.dist(target,other) > 12 for other in pins):
            pins.append(target)
    return {"position":xy, "position_inliers":inliers, "confirmed_air_switches":refresh.confirmed_switches-start,
            "vision_m":80, "minimap_pins":mini_pins, "field_distances_m":sorted(field_distances),
            "minimap_unlocalized":unread_pin and not mini_pins,
            "adventure_pins":adventure_pins, "pins":pins}, view


# Usable map canvas in a normalized 1280x720 frame, excluding map controls.
CANVAS = (152, 88, 1128, 595)


@cache
def egg_templates(heights):
    import numpy as np
    from PIL import Image
    with Image.open(MARKERS / "tex_icon_mapnode_kiboegg.webp") as source:
        icon = source.convert("RGBA")
        icon = icon.crop(icon.getbbox())
    templates = []
    for height in heights:
        tile = np.array(icon.resize((round(height * icon.width / icon.height), height), Image.Resampling.LANCZOS))
        templates.append((tile[:, :, :3].copy(), (tile[:, :, 3] >= 200).astype("uint8")))
    return templates


def icon_centers(frame, box, heights, detail_threshold=.82):
    import cv2
    import numpy as np
    left, top, right, bottom = box
    patch = np.array(frame.convert("RGB").resize((1280, 720)))[top:bottom, left:right]
    hits = []
    for rgb, mask in egg_templates(heights):
        scores = cv2.matchTemplate(patch, rgb, cv2.TM_SQDIFF_NORMED, mask=mask)
        height, width = mask.shape
        # The inner half is opaque. Reject flat terrain across the whole frame
        # before enumerating local minima (a flat patch can have thousands).
        x1, y1, x2, y2 = width//4, height//4, width*3//4, height*3//4
        core = cv2.matchTemplate(patch[y1:patch.shape[0]-height+y2, x1:patch.shape[1]-width+x2],
                                 rgb[y1:y2, x1:x2], cv2.TM_CCOEFF_NORMED)
        lows = (scores < .025) & (core >= .7) & (scores == cv2.erode(scores, np.ones((7, 7), np.uint8)))
        for y, x in zip(*np.nonzero(lows)):
            # Pale terrain can match the egg's mean colour. Require the face
            # and shell detail to correlate independently of that mean.
            candidate = patch[y:y+height, x:x+width]
            detail = cv2.matchTemplate(candidate, rgb, cv2.TM_CCOEFF_NORMED, mask=mask)[0,0]
            if detail_threshold <= detail <= 1.001:
                hits.append((scores[y, x], (x + left + width/2, y + top + height/2), height))
    chosen = []
    for _, xy, height in sorted(hits):
        if all(math.dist(xy, old) > height/2 for old in chosen):
            chosen.append(xy)
    return [(x * frame.width/1280, y * frame.height/720) for x, y in chosen]


def visible_eggs(frame, matrix):
    return [(matrix @ [x,y,1]).tolist() for x,y in icon_centers(frame, CANVAS, range(16,49,3))]


def minimap_eggs(frame, atlas, near, *, anchored=False):
    from azp.vision import MINIMAP_CX, MINIMAP_CY, MINIMAP_R
    center = (MINIMAP_CX*frame.width/1920, MINIMAP_CY*frame.height/1080)
    radius = MINIMAP_R*frame.height/1080
    # Miniature pins pulse gold after switching. Their shell has less contrast
    # than on the adventure map; the inner face and colour checks still apply.
    points = icon_centers(frame, (31,17,161,144), range(13,19), detail_threshold=.65)
    points = [p for p in points if math.dist(p,center) < radius-2]
    if not points:
        return []
    match = minimap_position(atlas,frame,near)
    if match is None:
        match = minimap_position(atlas,frame,None)
    if match is None:
        raise UnregisteredMap("Egg visible on minimap; could not register its position")
    # For landing, a fresh adventure-map player fix is taken at this exact
    # hover position. Apply the observed minimap displacement to that fix.
    offset = near-match[0] if anchored else 0
    return [(match[2] @ [*p,1]+offset).tolist() for p in points]


class UnregisteredMap(RuntimeError):
    pass


def registered(atlas, frame):
    fit = map_fit(atlas, frame) if map_title(frame) else None
    if fit is None:
        raise UnregisteredMap("Adventure map registration lost during egg survey")
    return fit[0]


def map_tiles(atlas, matrix, frame):
    """Overlapping views cover the indexed terrain, including maps without known nests."""
    scale = math.hypot(*matrix[:, 0]) * frame.width / 1280
    # Leave an icon-width overlap so a pin clipped at one edge appears whole in the next view.
    left, top, right, bottom = CANVAS
    sx, sy = (right-left-100)*scale*.8, (bottom-top-100)*scale*.8
    columns = math.ceil(atlas.map["Width"]/sx)
    rows = math.ceil(atlas.map["Height"]/sy)
    dx, dy = atlas.map["Width"]/columns, atlas.map["Height"]/rows
    for row in range(rows):
        for col in (range(columns) if row % 2 == 0 else reversed(range(columns))):
            yield ((col+.5)*dx, (row+.5)*dy), (dx/2, dy/2)


def tile_view(client, atlas, frame, center, half):
    import cv2
    import numpy as np
    last = None
    origins = ((835,630), (1280,425), (555,465))
    origin = 0
    while True:
        matrix = registered(atlas, frame)
        inverse = cv2.invertAffineTransform(matrix)
        scale = np.array((1280,720)) / frame.size
        x, y = center
        corners = [(inverse @ [x+dx, y+dy, 1])*scale
                   for dx in (-half[0], half[0]) for dy in (-half[1], half[1])]
        l, t, r, b = CANVAS
        if all(l+24 <= u <= r-24 and t+24 <= v <= b-24 for u,v in corners):
            return frame, matrix
        delta = np.array(((l+r)/2, (t+b)/2)) - (inverse @ [x, y, 1])*scale
        distance = float(np.linalg.norm(delta))
        if last is not None and distance >= last-5:
            origin += 1
            if origin == len(origins):
                return frame, None
        last = distance
        dx, dy = np.clip(delta * 1.5, (-540,-335), (540,335))
        # A clickable map object can absorb the press. Use a different
        # quadrant if registration proves that the first gesture did not pan.
        sx,sy = origins[origin]
        client.check()
        if not client.backend.move_to(sx,sy,gw=client.window):
            raise RuntimeError("Could not place the map pointer")
        time.sleep(.25)
        ex,ey = np.clip((sx+dx,sy+dy),(210,120),(1700,900))
        if not client.backend.drag(sx,sy,ex,ey,duration=.65,gw=client.window):
            raise RuntimeError("Cloud map drag failed")
        time.sleep(.55)
        frame = client.frame()


def points_in_canvas(frame, matrix, points):
    """A clamped edge view can still show real nests even when a whole atlas tile will not fit."""
    import cv2
    import numpy as np
    inverse = cv2.invertAffineTransform(matrix)
    scale = np.array((1280,720))/frame.size
    l,t,r,b = CANVAS
    visible = set()
    for point in points:
        x,y = (inverse @ [*point,1])*scale
        if l+24 <= x <= r-24 and t+24 <= y <= b-24:
            visible.add(point)
    return visible


def inspect_map_sites(client, atlas, points):
    """Check the remaining named map positions using the actual visible area of each frame."""
    frame = select_map(client,atlas)
    waiting, unread, seen, pins = set(points), [], set(), []
    views = 0
    while waiting:
        matrix = registered(atlas,frame)
        center = matrix @ [frame.width/2,frame.height/2,1]
        point = min(waiting,key=lambda p:math.dist(center,p))
        try:
            frame,fit = tile_view(client,atlas,frame,point,(0,0))
            matrix = fit if fit is not None else registered(atlas,frame)
        except UnregisteredMap:
            unread.append(point)
            waiting.remove(point)
            field(client)
            frame = select_map(client,atlas)
            continue
        visible = points_in_canvas(frame,matrix,waiting)
        for xy in visible_eggs(frame,matrix):
            if all(math.dist(xy,p)>12 for p in pins):
                pins.append(xy)
        views += 1
        seen.update(visible)
        waiting.difference_update(visible)
        if point in waiting:
            unread.append(point)
            waiting.remove(point)
    return {"checked_sites":sorted(seen),"unread_sites":unread,"registered_views":views,"pins":pins}


def survey(client, atlas, *, unchecked_sites=None):
    from azur_cloud import output
    frame = select_map(client, atlas)
    matrix = registered(atlas, frame)
    # Markers may be hidden on the wide overview. Use the same detail zoom as node selection.
    while matrix[0,0]*frame.width/1280 >= 2.3:
        previous = matrix[0,0]*frame.width
        client.check()
        if not client.backend.scroll(2, 960, 530, gw=client.window):
            raise RuntimeError("Egg map zoom failed")
        frame = client.wait(lambda im: map_title(im) and (fit := map_fit(atlas, im)) is not None
                            and fit[0][0,0]*im.width < previous*.95, description="detailed egg map zoom")
        matrix = registered(atlas, frame)
    targets = visible_eggs(frame, matrix)
    if unchecked_sites is not None:
        unchecked_sites.difference_update(points_in_canvas(frame,matrix,unchecked_sites))
    gaps = []
    checked = 0
    for index,(center, half) in enumerate(map_tiles(atlas, matrix, frame)):
        try:
            frame, fit = tile_view(client, atlas, frame, center, half)
        except UnregisteredMap:
            # An outer ocean tile may have too little terrain for SIFT. Reopen
            # from the field for the next tile instead of treating this one as empty.
            gaps.append(center)
            field(client)
            frame = select_map(client, atlas)
            continue
        if fit is None:
            gaps.append(center)
            fit = registered(atlas, frame)
        else:
            checked += 1
        if unchecked_sites is not None:
            unchecked_sites.difference_update(points_in_canvas(frame,fit,unchecked_sites))
        for xy in visible_eggs(frame, fit):
            if all(math.dist(xy, other) > 12 for other in targets):
                targets.append(xy)
        if index % 12 == 0:
            output({"egg_map":atlas.map["Id"], "checked_views":checked, "unread_tiles":len(gaps),
                    "examined_tiles":index+1,"egg_pins":len(targets)})
    return targets, checked, gaps


def egg_name(text):
    return bool(re.fullmatch(r"(?:神秘的蛋[?？]*|奇波蛋|(?:奇特|普通|稀有)的(?:丰壤|恩赞)奇波蛋|"
                             r"(?:普通|闪耀的)奇波蛋(?:·[光冰地暗木水火雷风]|-[\u4e00-\u9fff]+)?)", text))


def selected_egg(frame, *, riding_disabled=False):
    from azp.screen_semantics import read_interact_prompt
    hud = observed_hud(frame)
    if not hud["in_world_hud"] or any(hud[k] for k in ("loading","confirm_dialog","in_combat","hazard_vignette")):
        return None
    from azp.flight import detect_mount_state
    mode = detect_mount_state(frame,hud)
    if mode != "on_foot" and not (riding_disabled and mode == "unknown" and not hud["is_flying"]):
        return None
    prompt = read_interact_prompt(frame)
    label = prompt["primary"]
    if prompt["has_interact_f"] and egg_name(label):
        return label


def field_eggs(frame):
    import numpy as np
    from azp.ocr_engine import get_ocr
    from azp.screen_semantics import detect_floating_markers
    normalized = frame.convert("RGB").resize((1280,720))
    markers = []
    for cx,cy in icon_centers(normalized,(100,90,1160,615),range(14,27,2),.67):
        x,y = round(cx),round(cy)
        # The text is often superimposed on the rider. Reading the one line
        # under the transparent pin avoids needing an OCR text detector there.
        label = normalized.crop((x-18,y+14,x+18,y+33)).resize((180,95))
        rows,_ = get_ocr()(np.asarray(label),use_det=False,use_cls=False)
        if not rows:
            continue
        text,confidence = rows[0]
        match = re.fullmatch(r"(\d{1,4})[mM米]",text.strip())
        if match and confidence >= .8:
            err = x*1.5-960
            markers.append({"x":x*1.5,"y":y*1.5,"distance_m":int(match[1]),"err_x":err,"steer_dx":round(err*.55)})
    if not markers:
        # A stone outline beside unrelated digits once read as a 1 m egg
        # while the actual egg was 99 m away. A bare number needs a stronger
        # icon match; a clearly attached metre suffix is independent evidence.
        markers = [m for m in detect_floating_markers(frame,kinds=("egg",))
                   if re.search(r"[mM米]",m.get("distance_text","")) or m.get("score",0) >= .80]
    # The 80 m discovery range does not cap an existing onscreen marker's
    # distance. A refreshed egg was still labelled 92 m after climbing a cliff.
    return sorted((m for m in markers if m["distance_m"] is not None and m["distance_m"] >= 0),
                  key=lambda m:m["distance_m"])


def nearby_egg(frame):
    return next((m for m in field_eggs(frame) if m["distance_m"] <= 4), None)


def chase_egg(client, atlas, xy, refresh, *, line_up=True):
    """Follow the live distance-labelled egg; stop when the marker ceases to guide movement."""
    from azur_cloud import output
    from .takeoff import mount_mode
    best = None
    misses = 0
    moved = False
    deadline = time.monotonic()+150
    while time.monotonic() < deadline:
        frame = client.frame()
        fix = minimap_position(atlas,frame,xy)
        if fix is not None:
            xy = fix[0].tolist()
        marks = field_eggs(frame)
        if marks and marks[0]["distance_m"] <= 20:
            # The egg is now measured at the nest. Finish placing the mount
            # above its surface without a switch animation interrupting landing.
            check_encounter(client,frame)
            if mount_mode(frame) != "flying":
                return "flight_state_lost_at_nest"
            distance = marks[0]["distance_m"]
            if line_up and distance > 2:
                try:
                    fixes = minimap_eggs(frame,atlas,xy)
                except UnregisteredMap:
                    fixes = []
                if len(fixes) == 1:
                    return "align_nest"
        else:
            current = observe_flight(client,frame,atlas,xy,refresh)
            if current is not frame:
                marks = field_eggs(current)
        if not marks:
            # A confirmed switch or closing the adventure map can briefly
            # hide the marker. Hover and wait for its current distance to render.
            def visible(im):
                nonlocal marks
                marks = field_eggs(im)
                return bool(marks)
            try:
                client.wait(visible,timeout=9,description="current egg distance after HUD transition")
            except ScreenTimeout:
                return "field_marker_lost"
        mark = marks[0]
        distance = mark["distance_m"]
        output({"egg_distance_m":distance, "screen_xy":[mark["x"],mark["y"]]})
        if mark["y"] >= 480 and (distance <= 2 or distance <= 4 and misses >= 2):
            return "near_egg"
        if best is None or distance < best:
            best, misses = distance, 0
            deadline = time.monotonic()+150
        elif moved:
            misses += 1
        if misses > 5:
            return "field_marker_stalled"
        client.check()
        if abs(mark["err_x"]) > 120:
            moved = False
            if not client.backend.turn_camera(mark["steer_dx"],0,gw=client.window):
                raise RuntimeError("Egg marker camera turn failed")
        else:
            vertical = mark["y"]
            keys = ["w"]
            if distance <= 6 and vertical < 480:
                keys = ["space"] if distance <= 4 else ["w","space"]
            elif vertical > 785:
                keys = ["ctrl"]
            elif vertical > 670:
                keys.append("ctrl")
            elif vertical < 350:
                keys.append("space")
            if not client.backend.hold_keys(keys,min(.9, .18+distance/45),gw=client.window):
                raise RuntimeError("Egg marker approach failed")
            moved = True
        time.sleep(.35)
    return "field_marker_unreached"


def walk_to_egg_pin(client,atlas,target):
    """Close the last few metres on foot using the measured nest, not the airborne screen bearing."""
    from azp.minimap import estimate_player_heading
    from .egg_body import walk_visible_body
    from azur_flight_scan import SCENES as FLIGHT
    from .takeoff import mount_mode
    scene = FLIGHT[atlas.map["Id"]]
    scale = scene.atlas_size/(scene.east-scene.west)
    directions = (("w",),("w","d"),("d",),("s","d"),("s",),("s","a"),("a",),("w","a"))
    previous = None
    angle = 0
    last_distance = None
    stalled = 0
    try:
        return client.wait(selected_egg,timeout=3,description="settled walking interaction after dismount")
    except ScreenTimeout:
        found = walk_visible_body(client,selected_egg,check_encounter)
        if found is not None:
            return found
    for _ in range(6):
        try:
            return client.wait(selected_egg,timeout=2,description="standing at the measured egg")
        except ScreenTimeout:
            pass
        xy,_ = position(client,atlas)
        field(client)
        frame = client.wait(lambda im:mount_mode(im)=="on_foot",description="walking controls after checking landing")
        check_encounter(client,frame)
        distance = math.dist(xy,target)/scale
        stalled = stalled+1 if last_distance is not None and distance >= last_distance-.12 else 0
        last_distance = distance
        if distance > 7 or stalled >= 2:
            break
        if distance < .6:
            if face_puzzle(client,frame,selected_egg):
                return client.wait(selected_egg)
            break
        heading = estimate_player_heading(frame)
        if previous is not None and math.dist(xy,previous)>2:
            heading = math.degrees(math.atan2(xy[0]-previous[0],previous[1]-xy[1]))-angle
        if heading is None:
            break
        wanted = math.degrees(math.atan2(target[0]-xy[0],xy[1]-target[1]))
        index = round((wanted-heading)/45)%8
        previous,angle = xy,index*45
        client.check()
        if not client.backend.hold_keys(list(directions[index]),min(.48,.14+distance*.11),gw=client.window):
            raise RuntimeError("Walking step into the nest not delivered")
        time.sleep(.5)
    raise ScreenTimeout("Standing egg interaction not confirmed at the measured nest")


def dismount_at_egg(client, *, aligned_above=False, landing=None):
    """The measured on-site nest is a surface anchor; never dismount from a map pin alone."""
    from .takeoff import mount_mode
    observed = {}
    def ready(im):
        mode = mount_mode(im)
        mark = nearby_egg(im) if mode in ("flying","grounded_mount") else None
        observed.update(mode=mode,mark=mark)
        return mode == "on_foot" or bool(mark and (aligned_above or mark["y"] >= 480))
    frame = client.wait(ready,timeout=10,description="fresh close egg at a dismountable surface")
    mark = observed["mark"]
    if mark:
        client.key("t")
        frame = client.wait(lambda im: mount_mode(im) == "on_foot", description="on foot beside the egg")
    if landing is not None:
        return walk_to_egg_pin(client,*landing)
    from .egg_body import walk_visible_body
    if not selected_egg(frame):
        found = walk_visible_body(client,selected_egg,check_encounter)
        if found is not None:
            return found
    if mark:
        # The camera recentres on dismount. Give the walking HUD time to load,
        # then close just the last few metres within the confirmed nest.
        side = "d" if mark["err_x"] >= 0 else "a"
        for keys in ([side], ["w",side], ["w"]):
            try:
                return client.wait(selected_egg,timeout=2,description="on-foot egg prompt")
            except ScreenTimeout:
                if mount_mode(client.frame()) != "on_foot":
                    raise
            client.check()
            if not client.backend.hold_keys(keys,.32,gw=client.window):
                raise RuntimeError("On-foot step at egg nest failed")
    return client.wait(selected_egg, description="selected on-foot egg interaction")


def showcase(frame):
    rows = [(r["text"].replace(" ",""), *r["center"]) for r in words(frame,(180,120,1740,1030)) if r["score"] >= .8]
    if not any(s.rstrip("!！") == "获得" and 840 <= x <= 1080 and 235 <= y <= 327 for s,x,y in rows):
        return None
    # Named species eggs use e.g. 火花雀蛋 on the obtained-item card, even
    # though their world interaction still reads 神秘的蛋？？.
    names = [s for s,x,y in rows if 814 <= x <= 1106 and 700 <= y <= 766
             and (egg_name(s) or re.fullmatch(r"[\u4e00-\u9fff]{2,10}蛋",s))]
    return names[0] if len(names) == 1 else None


def collect(client, ledger, key, xy, before, selected=None):
    selected = selected or selected_egg
    label = selected(before)
    old = pickup_lines(before)
    def recovered(im):
        return {line for line in pickup_lines(im)-old if egg_name(line.split("×")[0])}
    def submit():
        fresh = client.frame()
        def same(im):
            return label and (selected(im) or "").rstrip("?？") == label.rstrip("?？")
        if not same(fresh):
            try:
                fresh = client.wait(same,timeout=2,description="same settled walking egg prompt")
            except ScreenTimeout:
                return {"status":"unobserved","reason":"egg_prompt_changed","pickup_input_sent":False}, fresh
        old.update(pickup_lines(fresh))
        client.key("f")
        after = client.wait(lambda im: showcase(im) or world(im) and not selected(im) and recovered(im),
                            timeout=15, description="egg-specific pickup receipt")
        name = showcase(after)
        result = {"status": "verified", "target_xy": xy, "egg": name or sorted(recovered(after))}
        if name:
            client.click((960,935))
            returned = client.wait(lambda im: world(im) and not showcase(im), description="closed egg obtained card")
            # Two nests can be within the same walking interaction radius. The
            # new item card proves this pickup; a remaining prompt needs its own fresh check.
            result["egg_prompt_after"] = selected(returned)
        return result, after
    return ledger.submit(key, before, submit)


@cache
def flight_sites(map_id):
    """Static sites guide the flight only. They never authorize an interaction."""
    rows = json.loads((MARKERS / f"markers_{SCENES[map_id]}.json").read_text("utf-8-sig"))
    nests = [p for p in rows if (p["t"],p["sub"]) == (5,1)]
    # The village has no indexed nests. Inspect the inhabited area around its
    # mapped landmarks rather than interpreting an empty list as an empty map.
    return frozenset((float(p["x"]),float(p["y"])) for p in (nests or rows))


def flying_frame(client,frame):
    from .takeoff import mount_mode
    def verified(im):
        check_encounter(client,im)
        return mount_mode(im) == "flying"
    if verified(frame):
        return frame
    client.release()
    return client.wait(verified,description="airborne controls after closing the map")


def center_above_nest(client,atlas):
    """A 3 m marker can be above the mount on a branch. Align horizontally before dropping."""
    from azur_flight_scan import SCENES as FLIGHT
    from .takeoff import mount_mode
    key = atlas.map["Id"]
    scene = FLIGHT[key]
    scale = scene.atlas_size/(scene.east-scene.west)
    xy,_ = position(client,atlas)
    field(client)
    close = {}
    def measured(im):
        close["mark"] = next((m for m in field_eggs(im) if m["distance_m"] <= 20),None)
        return close["mark"] and mount_mode(im) == "flying"
    frame = client.wait(measured,description="fresh close egg before lining up the landing")
    # Catalog sites can be metres away from the actual egg in this spawn.
    # Use only a stable, current interior minimap pin for the landing footprint.
    def fixes(im):
        try:
            return [p for p in minimap_eggs(im,atlas,xy,anchored=True)
                    if math.dist(xy,p)/scale <= close["mark"]["distance_m"]+3]
        except UnregisteredMap:
            return []
    previous = None
    def stable(im):
        nonlocal previous
        points = fixes(im)
        point = points[0] if len(points)==1 else None
        same = point is not None and previous is not None and math.dist(point,previous) <= 2*scale
        previous = point
        return same
    stable(frame)
    try:
        client.wait(stable,timeout=9,description="two consistent live minimap egg positions")
    except ScreenTimeout:
        return None
    p = previous
    client.check()
    if not client.backend.hold_keys(["space"],min(1.6,max(.65,close["mark"]["distance_m"]/6)),gw=client.window):
        raise RuntimeError("Could not clear the nest edge")
    def hover(im,at,loc):
        im = flying_frame(client,im)
        client.watch.fix(at,loc)
        return im
    site = {"id":"live nest landing","x":p[0],"y":p[1]}
    approach(client,atlas,site,follow_symbol=False,position_radius_px=2.3*scale,on_navigation_frame=hover)
    actual,_ = position(client,atlas)
    frame = field(client)
    if math.dist(actual,p) > 2.6*scale:
        raise ScreenTimeout("Could not align above the confirmed nest")
    descend_to_egg(client,frame)
    return p


def descend_to_egg(client,frame):
    """At a confirmed nest footprint, descend only while its measured range approaches zero."""
    previous_distance = None
    stationary = 0
    closest = math.inf
    while stationary < 3:
        frame = flying_frame(client,frame)
        if not face_puzzle(client,frame,field_eggs):
            break
        frame = client.frame()
        marks = field_eggs(frame)
        if not marks:
            break
        mark = marks[0]
        decreasing = previous_distance is not None and mark["distance_m"] < previous_distance
        if mark["distance_m"] <= 4 and (decreasing or mark["y"] >= 480):
            return True
        if previous_distance is not None and mark["distance_m"] > previous_distance+1:
            break
        stationary = 0 if mark["distance_m"] < closest else stationary+1
        closest = min(closest,mark["distance_m"])
        previous_distance = mark["distance_m"]
        if not client.backend.hold_keys(["ctrl"],min(.8,max(.25,mark["distance_m"]/32)),gw=client.window):
            raise RuntimeError("Could not descend onto the nest")
        time.sleep(.3)
        frame = client.frame()
    raise ScreenTimeout("Nest surface below the mount not confirmed")


def collect_nearby(client, atlas, refresh, ledger, target, origin):
    """Pick up a live observation and verify it at the actual on-foot location."""
    map_id = atlas.map["Id"]
    result = chase_egg(client, atlas, origin, refresh)
    if result not in ("near_egg","align_nest"):
        return {"status":"unobserved", "target_xy":target, "reason":result}
    try:
        landing = center_above_nest(client,atlas)
        if landing is None and result == "align_nest":
            # A dimmed/overlapping minimap pin need not cancel an egg that is
            # still visibly distance-labelled in the field.
            result = chase_egg(client,atlas,origin,refresh,line_up=False)
            if result != "near_egg":
                return {"status":"unobserved","target_xy":target,"reason":result}
        dismount_at_egg(client,aligned_above=bool(landing),landing=(atlas,landing) if landing else None)
        xy,_ = position(client,atlas)
        field(client)
        before = client.wait(selected_egg, description="current egg prompt after landing position check")
    except ScreenTimeout as exc:
        return {"status":"unobserved","target_xy":target,"reason":str(exc),"pickup_input_sent":False}
    key = f"egg/{map_id}/{round(xy[0])}-{round(xy[1])}"
    try:
        return collect(client,ledger,key,xy,before)
    except ScreenTimeout as exc:
        return {**ledger.rows[key], "target_xy":xy, "reason":str(exc), "interrupted":True}


def village_mount_restriction(client, frame):
    """A missing T button alone does not establish a scene restriction."""
    from .takeoff import mount_mode
    if mount_mode(frame) != "unknown":
        return False
    hud = observed_hud(frame)
    if not hud["in_world_hud"] or any(hud[k] for k in ("is_flying","loading","confirm_dialog","in_combat","hazard_vignette")):
        raise RuntimeError("Unsafe or unreadable village field")
    client.key("t")
    note = lambda im: any(r["text"].strip()=="当前场景无法骑乘" and r["score"] >= .8
                          for r in words(im,(350,110,1610,790)))
    # This toast disappears while OCR is still processing the first (empty)
    # frame. Sample the short transition before running recognition.
    frames = []
    for _ in range(7):
        time.sleep(.17)
        frames.append(client.frame())
    if any(note(im) for im in frames):
        return True
    after = client.wait(lambda im: note(im) or mount_mode(im) in ("flying","grounded_mount"),
                        description="explicit village mount restriction or riding HUD")
    return note(after)


def walk_village_pins(client,atlas,pins,ledger):
    """An explicitly ride-disabled village still allows a confirmed on-foot pickup."""
    selected = lambda im: selected_egg(im,riding_disabled=True)
    visits = []
    for xy in pins:
        view,matrix = tile_view(client,atlas,select_map(client,atlas),xy,(0,0))
        if matrix is None or not any(math.dist(xy,p)<=12 for p in visible_eggs(view,matrix)):
            visits.append({"status":"unobserved","target_xy":xy,"reason":"map_pin_disappeared"})
            continue
        field(client)
        key = f"egg/{atlas.map['Id']}/{round(xy[0])}-{round(xy[1])}"
        site = {"id":key,"x":xy[0],"y":xy[1]}
        outcome = approach(client,atlas,site,hint=selected,follow_symbol=False)
        frame = client.frame()
        if outcome == "hint" and selected(frame):
            visit = collect(client,ledger,key,xy,frame,selected)
        else:
            visit = {"status":"unobserved","target_xy":xy,"reason":outcome}
        visits.append(visit)
    return visits


class EggAlongRoute(Exception):
    """An airborne switch exposed an egg before the planned observation site."""


def fly_to_view(client,atlas,site,radius,refresh):
    def observe(frame,current_atlas,xy):
        switches = refresh.confirmed_switches
        frame = observe_flight(client,frame,current_atlas,xy,refresh)
        if switches != refresh.confirmed_switches:
            if field_eggs(frame) or icon_centers(frame,(31,17,161,144),range(13,19),.65):
                raise EggAlongRoute
        return frame
    try:
        return approach(client,atlas,site,follow_symbol=False,position_radius_px=radius,
                        on_navigation_frame=observe)
    except EggAlongRoute:
        client.release()
        return "egg_along_route"


def fly_survey(client, atlas, map_pins, limit, ledger):
    from azur_flight_scan import SCENES as FLIGHT
    from .rare import Refresh
    from .takeoff import mount_mode, recover
    from azur_cloud import output
    from project_paths import runtime_root

    key = atlas.map["Id"]
    scene = FLIGHT[key]
    scale = scene.atlas_size/(scene.east-scene.west)
    sites = flight_sites(key)
    waiting = set(sites)
    blocked = []
    samples, visits = [], []
    field(client)
    landing = None
    if not map_fit(atlas,open_map(client)):
        landing = travel(client,atlas,next(iter(map_pins), (atlas.map["Width"]/2,atlas.map["Height"]/2)))
    xy,_ = position(client,atlas)
    client.watch.fix(atlas,xy)
    if key == "200000" and village_mount_restriction(client,field(client)):
        walked = walk_village_pins(client,atlas,map_pins[:limit],ledger)
        return {"status":"flight_unavailable","samples":[], "reason":"当前场景无法骑乘",
                "unvisited_sites":len(waiting), "blocked":[], "pickups":walked}
    refresh = Refresh(client,atlas,landing=landing,destination=xy,avoid_patrol_city=False)
    def flight_guard(frame, current_atlas, location):
        return observe_flight(client,frame,current_atlas,location,refresh)
    marked = [tuple(p) for p in map_pins]
    known_pins = list(marked)
    first = True
    while first or waiting or marked:
        pin_visit = False
        if first:
            dest = tuple(xy)
        elif marked:
            dest = marked.pop(0)
            pin_visit = True
            view,matrix = tile_view(client,atlas,select_map(client,atlas),dest,(0,0))
            visible = matrix is not None and any(math.dist(dest,p)<=12 for p in visible_eggs(view,matrix))
            field(client)
            if not visible:
                blocked.append({"position":dest,"reason":"map_pin_disappeared"})
                continue
        else:
            dest = min(waiting,key=lambda p:math.dist(xy,p))
        first = False
        radius = (6 if pin_visit else 64)*scale
        interrupted_route = False
        if math.dist(xy,dest) > radius:
            site = {"id":"egg-flight-view", "x":dest[0], "y":dest[1]}
            outcome = fly_to_view(client,atlas,site,radius,refresh)
            interrupted_route = outcome == "egg_along_route"
            if outcome != "arrived" and not interrupted_route:
                waiting.discard(dest)
                blocked.append({"position":dest,"reason":outcome})
                xy,_ = position(client,atlas)
                continue
        sample,_ = refresh_egg_view(client,atlas,refresh)
        samples.append(sample)
        xy = sample["position"]
        for p in sample["adventure_pins"]:
            if all(math.dist(p,q)>12 for q in known_pins):
                marked.append(tuple(p))
                known_pins.append(tuple(p))
        if pin_visit and interrupted_route and math.dist(xy,dest) > radius:
            marked.append(dest)
        elif pin_visit and not (sample["minimap_pins"] or sample["field_distances_m"]):
            blocked.append({"position":dest,"reason":"egg_not_seen_at_map_pin"})
        if sample["minimap_unlocalized"] and not sample["field_distances_m"]:
            blocked.append({"position":xy,"reason":"minimap_egg_unlocalized"})
        covered = {p for p in waiting if math.dist(xy,p) <= 80*scale}
        waiting.difference_update(covered)
        if dest in waiting and not interrupted_route:
            waiting.remove(dest)
            blocked.append({"position":dest,"reason":"outside_verified_flight_radius"})
        output({"map":key, "egg_flight_view":sample, "unvisited_sites":len(waiting)})
        field(client)
        if interrupted_route and not (sample["minimap_pins"] or sample["field_distances_m"]):
            blocked.append({"position":xy,"reason":"in_flight_egg_not_reconfirmed"})
            # Finish this segment on the normal flight observer if a glint
            # disappeared while hovering; do not keep interrupting at it.
            site = {"id":"egg-flight-view","x":dest[0],"y":dest[1]}
            outcome = approach(client,atlas,site,follow_symbol=False,position_radius_px=radius,
                               on_navigation_frame=flight_guard)
            xy,_ = position(client,atlas)
            if outcome != "arrived":
                waiting.discard(dest)
                blocked.append({"position":dest,"reason":outcome})
            continue
        # A mini-only egg can be behind the rider. Face its verified horizontal
        # location using the existing navigation before following the 3D cue.
        while sample["minimap_pins"] or sample["field_distances_m"]:
            hint = sample["minimap_pins"][0] if sample["minimap_pins"] else xy
            if not sample["field_distances_m"]:
                try:
                    confirmed = minimap_eggs(client.frame(),atlas,xy)
                except UnregisteredMap:
                    confirmed = []
                if not any(math.dist(hint,p) <= 12 for p in confirmed):
                    blocked.append({"position":hint,"reason":"minimap_pin_not_confirmed"})
                    break
                site = {"id":"observed-egg", "x":hint[0], "y":hint[1]}
                outcome = approach(client,atlas,site,follow_symbol=False,position_radius_px=8*scale,
                                   on_navigation_frame=flight_guard)
                if outcome != "arrived":
                    blocked.append({"position":hint,"reason":outcome})
                    break
            visit = collect_nearby(client,atlas,refresh,ledger,hint,xy)
            visits.append(visit)
            if visit.get("interrupted") or limit and len(visits) >= limit:
                return {"status":"partial","interrupted":bool(visit.get("interrupted")), "samples":samples,
                        "unvisited_sites":len(waiting), "blocked":blocked, "pickups":visits}
            mode = mount_mode(client.frame())
            if mode == "on_foot":
                template = runtime_root()/"config"/"azur"/"rare-flight-mount.png"
                recover(client,atlas,client.frame(),template=template if template.is_file() else None,
                        avoid_patrol_city=False)
            if visit["status"] != "verified":
                if interrupted_route:
                    waiting.discard(dest)
                    blocked.append({"position":dest,"reason":"route_interrupted_by_unresolved_sighting"})
                    if dest in marked:
                        marked.remove(dest)
                break
            sample,_ = refresh_egg_view(client,atlas,refresh)
            samples.append(sample)
            xy = sample["position"]
            field(client)
    complete = not blocked and all(v["status"]=="verified" for v in visits)
    return {"status":"scanned" if complete else "partial","samples":samples,"unvisited_sites":len(waiting),
            "blocked":blocked,"excluded_sites":0,"pickups":visits}


def gather_eggs(client, atlas, limit):
    map_id = atlas.map["Id"]
    ledger = Journal("world")
    for key in ledger.rows:
        if key.startswith("egg/"):
            ledger.require_resolved(key)
    unchecked = set(flight_sites(map_id))
    site_count = len(unchecked)
    targets, checked, gaps = survey(client, atlas, unchecked_sites=unchecked)
    extra = inspect_map_sites(client,atlas,unchecked) if unchecked else {"unread_sites":[],"pins":[]}
    for p in extra["pins"]:
        if all(math.dist(p,q)>12 for q in targets):
            targets.append(p)
    live = []
    for xy in targets:
        frame,matrix = tile_view(client,atlas,select_map(client,atlas),xy,(0,0))
        if matrix is not None and any(math.dist(xy,p) <= 12 for p in visible_eggs(frame,matrix)):
            live.append(xy)
    previous_evidence = {k:v.get("evidence") for k,v in ledger.rows.items() if k.startswith(f"egg/{map_id}/")}
    try:
        flight = fly_survey(client,atlas,live,limit,ledger)
    except EggEncounter as exc:
        from azur_cloud import open_map_from_combat
        open_map_from_combat(client)
        loc,_ = position(client,atlas)
        landing = travel(client,atlas,loc,allowed_node=lambda n:"星脉节点" in n["Name"])
        field(client)
        pickups = [v for k,v in ledger.rows.items() if k.startswith(f"egg/{map_id}/")
                   and v.get("evidence") != previous_evidence.get(k)]
        return {"map":map_id,"status":"partial","interrupted":True,"reason":str(exc),"retreat":landing,"pickups":pickups,
                "checked_views":checked,"unread_tiles":gaps,"map_markers":targets}
    full = checked and not gaps and not extra["unread_sites"] and len(live)==len(targets) and flight["status"]=="scanned"
    return {**flight, "map":map_id, "status":("verified" if flight["pickups"] else "scanned") if full else "partial",
            "checked_views":checked,"unread_tiles":gaps,"map_markers":targets,"reconfirmed_map_markers":live,
            "visible_catalog_sites":site_count-len(extra["unread_sites"]),"unread_catalog_sites":extra["unread_sites"]}
