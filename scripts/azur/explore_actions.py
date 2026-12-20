"""Site visits through the existing guarded cloud controller."""
from math import dist
import time

from azur_cloud import (ScreenTimeout, close_receipt_point, field, observed_hud, panel,
                        words, world)
from azur_navigation import approach, kibo_hint, position
from runner import atomic_json, game_day
from .explore_games import BATTLES, DANGER, active, can_start, fight, labels, play, safe, target
from .explore_plan import COUNTERS, increment, key, xy
from .explore_review import advise
from .providers import open_chest, pickup_lines
from .state import read
from .world import prompt


def miss(reason):
    return {"status": "unobserved", "reason": str(reason)}


def interaction(frame, point):
    from azp.screen_semantics import read_interact_prompt
    if not safe(frame):
        return False
    task, kind = point["task"], point["kind"]
    p = read_interact_prompt(frame)
    label = (p.get("primary") or "").replace(" ", "")
    if not p.get("has_interact_f") or not label or DANGER.search(label):
        return False
    if task in ("chest", "wumi"):
        return prompt(frame, task, kind)
    if task == "challenge":
        return (kind in label or (label in {"开启挑战", "开始挑战"}
                and kind in labels(frame, (315, 80, 1690, 860))))
    if task == "node":
        return label in ("激活星脉节点", "开启星脉节点", "解锁星脉节点", "激活传送点", "激活简易节点")
    if task == "star":
        return label in {"星律神瞳", "拾取星律", "拾取神瞳", "拾取星律神瞳", "塔拉萨神瞳", "弗利斯神瞳"}
    if task == "book":
        return kind.strip("《》") in label and ("阅读" in label or "拾取" in label or "《" in label)
    if task == "photo":
        return label in ("拍照打卡", "风景打卡", "观景点", "拍摄风景", "拍照") and any(
            t in labels(frame) for t in ("风景打卡", "观景", "拍照点"))
    return False


def chest_target(marks, previous=None):
    """Pick a well-aligned chest, then follow its bearing and distance across frames."""
    candidates = []
    for mark in marks:
        d = mark.get("distance_m")
        if (mark.get("kind") != "chest" or mark.get("score",0) < .82 or d is None
                or not 0 < d <= 95):
            continue
        if previous:
            diff = previous["distance_m"] - d
            if not -3 <= diff <= 16:
                continue
            score = abs(diff) + abs(mark["err_x"]-previous["err_x"]) / 50
        else:
            score = d + abs(mark["err_x"]) / 28
        candidates.append((score, mark))
    candidates.sort(key=lambda item:item[0])
    if not candidates or (previous and len(candidates)>1 and candidates[1][0]-candidates[0][0] < 1):
        return None
    return candidates[0][1]


def chase(client, kind, goal=None):
    """Move only with a fresh field marker. Interactions are verified separately."""
    from azp.screen_semantics import detect_floating_markers
    best, stalled = 1e6, 0
    previous, refreshed, detours = None, 0, 0
    lifted = landed = False
    for _ in range(55 if kind == "chest" else 30):
        im = client.frame()
        if not safe(im) or (goal and not active(im, goal)):
            return False
        if kind == "chest" and interaction(im, {"task": kind, "kind": ""}):
            return True
        marks = [m for m in detect_floating_markers(im, kinds=(kind,))
                 if m.get("distance_m") is not None and 0 < m["distance_m"] <= 90]
        if kind == "chest":
            mark = chest_target(marks,previous)
            if not mark and previous and time.monotonic()-refreshed > 5.5:
                client.key("tab")
                refreshed = time.monotonic()
                time.sleep(.65)
                continue
        else:
            mark = marks[0] if len(marks)==1 else None
        if mark is None:
            return False
        d = mark["distance_m"]
        if kind=="chest":
            previous = dict(mark)
            from azur_cloud import output
            output({"chest_m":d, "offset":mark["err_x"], "height":mark["y"]})
            if d <= 6 and not landed and observed_hud(im)["is_flying"]:
                from .flight import land_on_foot
                if not land_on_foot(client,above_confirmed=True):
                    return False
                landed = True
                best, stalled = 1e6, 0
                continue
        stalled = stalled + 1 if d >= best and abs(mark["err_x"]) <= 100 else 0
        best = min(best, d)
        if kind == "chest" and stalled >= 3 and d > 4 and detours < 2:
            from .flight import climb, takeoff
            if d > 10 and not lifted:
                if not takeoff(client,client.frame()) or not climb(client,1.1):
                    return False
                lifted = True
            elif not sidestep(client,mark,detours):
                return False
            detours += 1
            best, stalled = 1e6, 0
            continue
        if stalled > 4:
            return False
        if abs(mark["err_x"]) > 100:
            ok = client.backend.turn_camera(mark["steer_dx"], 0, gw=client.window)
            if previous:
                previous["err_x"] = 0
        else:
            keys = ["w"]
            if observed_hud(im)["is_flying"] and mark["y"] > 655:
                keys = ["ctrl"] if d < 5 else ["w", "ctrl"]
            elif kind=="chest" and d>8 and mark["y"] < 320 and observed_hud(im)["is_flying"]:
                keys = ["w","space"]
            ok = client.backend.hold_keys(keys, min(.75, .09 + d/18), gw=client.window)
        if not ok:
            raise RuntimeError("Cloud marker navigation failed")
        time.sleep(.22)
    return False


def sidestep(client, mark, attempt):
    """Pass a trunk or a low ledge without interacting with anything nearby."""
    from .takeoff import mount_mode
    frame = client.frame()
    if mount_mode(frame) != "on_foot" or not safe(frame):
        return False
    left = (mark["err_x"] <= 0) != bool(attempt)
    side = "a" if left else "d"
    for keys, seconds in (([side], 1.05 if not attempt else 1.55), (["w","space"],.8)):
        if not safe(client.frame()):
            return False
        if not client.backend.hold_keys(keys,seconds,gw=client.window):
            raise RuntimeError("Chest detour input failed")
        time.sleep(.3)
    return True


def chest(client, ledger, k, frame):
    site = {"task": "chest", "kind": ""}
    if not interaction(frame, site) or not interaction(client.frame(), site):
        return miss("chest_prompt_changed")

    def open_once():
        result = open_chest(client)
        verified = result.get("ok") and result.get("reason") == "reward_verified"
        state = "verified" if verified else "unknown" if result.get("input_sent", True) else "unobserved"
        return {"status": state, "result": result}, client.frame()

    return ledger.submit(k, frame, open_once)


def sonar(client, atlas, ledger, day):
    """A new chest is recorded at its measured position, never at the scan waypoint."""
    from azp.screen_semantics import detect_floating_markers
    f = field(client)
    if not safe(f):
        return miss("unsafe_sonar")
    client.key("tab")
    time.sleep(.65)
    frame = client.frame()
    if not safe(frame):
        return miss("sonar_screen_lost")
    if frame.resize((320,180)).tobytes() == f.resize((320,180)).tobytes():
        return miss("sonar_frame_unchanged")
    marks = detect_floating_markers(frame, kinds=("chest",))
    site = {"task": "chest", "kind": ""}
    if not interaction(frame, site):
        if not marks:
            return {"status": "scanned"}
        if not chase(client, "chest"):
            return miss("chest_marker_lost_or_ambiguous")
    from .takeoff import mount_mode
    from .flight import land_on_foot
    if mount_mode(client.frame()) in ("flying","grounded_mount") and not land_on_foot(client,above_confirmed=True):
        return miss("chest_landing_unconfirmed")
    loc, _ = position(client, atlas)
    frame = field(client)
    if not interaction(frame, site):
        return miss("chest_no_longer_selected")
    prefix = f"chest/{day}/{atlas.map['Id']}/live-"
    k = prefix + "-".join(str(round(float(v))) for v in loc)
    for previous, row in ledger.rows.items():
        if previous.startswith(prefix) and row["status"] == "verified":
            coords = previous[len(prefix):].split("-")
            if len(coords) == 2 and all(v.isdigit() for v in coords) and dist(loc, list(map(int,coords))) < 12:
                return miss("ambiguous_near_previous_chest")
    if game_day() != day:
        return miss("game_day_changed")
    return chest(client, ledger, k, frame)


def nearby_puzzle(client, atlas, loc, points, history):
    """Return a stable, uncatalogued glyph only when the player can interact."""
    from azur_navigation import minimap_position, nearest_symbol
    import numpy as np
    from .explore_plan import new_puzzle
    fixes = []
    for _ in range(2):
        frame = client.frame()
        if not safe(frame) or not kibo_hint(frame):
            return None
        mini = minimap_position(atlas,frame,loc)
        if mini is None or dist(mini[0],loc)>18:
            return None
        pin = nearest_symbol(frame,mini[2],np.subtract(loc,mini[0]),loc)
        if pin is None or dist(pin,loc)>24:
            return None
        fixes.append(pin)
    if dist(*fixes)>6:
        return None
    return new_puzzle(atlas.map["Id"],fixes[-1],points,history)


def puzzle(client, atlas, point, root):
    from azur_kibo import solve, ELEMENTS, KIND_ELEMENT
    from .flight import land_on_foot
    from .takeoff import mount_mode
    path = root / "state/azur-kibo/survey.json"
    element = point.get("element") or KIND_ELEMENT.get(point["kind"])
    result = solve(client, atlas, point, element, survey_pass=True)
    if result["status"] in ("approach_stalled", "height_unresolved", "unstable_at_site"):
        loc, _ = position(client,atlas)
        im = field(client)
        # At the correct horizontal position a rider may still be over a roof.
        # Only re-enter the solver after a verified landing and a new Q prompt.
        if (dist(loc,xy(point)) <= 25 and mount_mode(im) in ("flying","grounded_mount")
                and land_on_foot(client,above_confirmed=True) and kibo_hint(client.frame())):
            result = solve(client,atlas,point,element)
    if result["status"] == "needs_element":
        choice = advise(client, root, point, ELEMENTS, lambda f: safe(f) and kibo_hint(f))
        if choice:
            result = solve(client, atlas, point, choice)
    if result["status"] == "approach_stalled" and advise(client, root, point, {"detour"}, safe) == "detour":
        from azur_navigation import travel, WaypointUnavailable
        try:
            travel(client,atlas,xy(point))
        except WaypointUnavailable:
            field(client)
        else:
            result = solve(client,atlas,point,element)
    if not result.get("previous_attempt"):
        survey = read(path, {})
        survey[point["id"]] = result
        atomic_json(path, survey)
    return result


def receipt(client):
    """Only dismiss a positively identified reward overlay."""
    frame = client.frame()
    point = close_receipt_point(frame)
    if point:
        client.click(point)
        return client.wait(world)
    return frame


def photo_shutter(client):
    def shutter(im):
        rows = words(im, (15, 15, 1905, 1065))
        text = "".join(r["text"] for r in rows)
        buttons = [r["center"] for r in rows if r["text"] in ("拍照", "拍摄") and r["center"][0] > 1250]
        if (len(buttons) == 1 and not DANGER.search(text)
                and any(t in text for t in ("观景", "打卡", "取景"))):
            return buttons[0]
    first = shutter(client.frame())
    if first and shutter(client.frame()) == first:
        client.click(first)


def extra_result(client, point, old_lines):
    task, kind = point["task"], point["kind"]
    signs = {"node": ("星脉节点已激活", "传送点已解锁", "简易节点已激活", "星脉节点已解锁"),
             "photo": ("打卡成功", "观景点已记录", "首次打卡", "拍照成功"),
             "boss": ("首次击败", "首次讨伐成功", "首次战胜"), "book": ("阅读完成", "收录成功", "已收录")}
    deadline = time.monotonic()+8
    while True:
        im = client.frame()
        text = labels(im, (40, 28, 1850, 1020))
        new = pickup_lines(im)-old_lines
        matched = next((s for s in signs[task] if s in text), None)
        if task == "book" and any(kind.strip("《》") in s for s in new):
            matched = "book_received"
        if matched and (task != "boss" or (kind in text and not observed_hud(im)["in_combat"]
                                          and any(w in text for w in ("击败成功", "战斗胜利", "探索经验")))):
            return {"status": "verified", "receipt": matched}, im
        if time.monotonic() > deadline:
            return {"status": "unknown", "reason": "no_attributable_result"}, im
        time.sleep(.25)


def visit(client, atlas, point, ledger, day):
    from .flight import land_on_foot
    from .takeoff import mount_mode
    task, kind = point["task"], point["kind"]
    k = key(point, day)
    if task == "puzzle":
        return puzzle(client, atlas, point, ledger.root)
    if task == "challenge" and not can_start(point):
        return miss("unrecognized_challenge")
    baseline = []
    battle = task == "boss" or kind in BATTLES

    def at_site():
        baseline.append(panel(client)[1])

    def encounter(im, loc):
        return dist(xy(point), loc) <= 38 and target(im, point)

    def hint(im):
        return interaction(im, point) or (battle and target(im, point))

    direct = None
    if task == "chest":
        from .flight import takeoff
        loc,_ = position(client,atlas)
        # A ground-cost path through a camp can strand a rider on a canopy.
        # Use a straight initial flight leg. The navigator still checks stalls.
        if dist(loc,xy(point)) > 80 and takeoff(client,field(client)):
            direct = lambda start,end: []
    result = approach(client, atlas, point, hint=hint, follow_symbol=False,
                      plan_guarded_route=direct,
                      on_arrival=at_site if task in COUNTERS else None,
                      encounter_visible=encounter if battle else None,
                      position_radius_px={"star":4, "chest":6}.get(task))
    if result not in ("hint", "encounter", "arrived"):
        return miss(result)
    if task in COUNTERS and not baseline:
        return miss("no_pre_action_region")
    frame = client.frame()
    if task == "chest":
        if mount_mode(frame) in ("flying","grounded_mount"):
            if not land_on_foot(client, above_confirmed=True):
                return miss("chest_landing_unconfirmed")
            frame = client.frame()
        if not interaction(frame,point):
            result = sonar(client,atlas,ledger,day)
            return miss("no_live_chest") if result["status"] == "scanned" else result
    if task == "star" and not interaction(frame, point):
        after_frame, after = panel(client)
        if increment(baseline[0], after, task):
            return ledger.observe(k, after_frame, status="verified", before=baseline[0], after=after)
        frame = field(client)
    # F on a grounded mount can dismount the rider without entering the challenge.
    if task == "challenge" and interaction(frame, point):
        if mount_mode(frame) in ("grounded_mount", "flying"):
            if not land_on_foot(client, above_confirmed=True):
                return miss("challenge_landing_unconfirmed")
            frame = client.frame()
        if mount_mode(frame) != "on_foot" or not interaction(frame, point):
            return miss("challenge_prompt_not_confirmed_on_foot")
    elif observed_hud(frame)["is_flying"] and interaction(frame, point):
        if not land_on_foot(client, above_confirmed=True):
            raise ScreenTimeout("Landing beside interaction unconfirmed")
        frame = client.frame()
    if task == "chest":
        return chest(client, ledger, k, frame) if day == game_day() else miss("game_day_changed")
    engage = battle and target(frame, point)
    if not engage and not interaction(frame, point):
        return miss("interaction_absent")
    if DANGER.search(labels(frame)):
        return miss("excluded_cost_or_choice")
    old_lines = pickup_lines(frame) if task not in COUNTERS else set()

    def act():
        check = client.frame()
        if DANGER.search(labels(check)):
            return miss("excluded_cost_or_choice"), check
        if engage:
            if not target(check, point):
                return miss("combat_target_changed"), check
            fight(client, point)
        else:
            if (task == "challenge" and mount_mode(check) != "on_foot") or not interaction(check, point):
                return miss("interaction_changed"), check
            client.key("f")
            time.sleep(.6)
            if task == "challenge":
                play(client, point)
            elif task == "photo":
                photo_shutter(client)
        if task not in COUNTERS:
            return extra_result(client, point, old_lines)
        seen = receipt(client)
        if not safe(seen):
            seen = client.wait(safe, timeout=14, description="safe world after challenge")
        loot = None
        if task == "challenge" and interaction(seen, {"task": "chest", "kind": ""}):
            loot = chest(client, ledger, "reward/" + k, seen)
            if loot["status"] != "verified":
                return {"status": "unknown", "reason": "unverified_reward", "loot": loot}, client.frame()
            receipt(client)
        after_frame, after = panel(client)
        ok = increment(baseline[0], after, task)
        return {"status": "verified" if ok else "unknown", "before": baseline[0],
                "after": after, "loot": loot}, after_frame

    return ledger.submit(k, frame, act, intent={"task": task, "site": point["id"], "kind": kind})
