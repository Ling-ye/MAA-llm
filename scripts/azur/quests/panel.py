"""Supervised cloud actions for the current account; evidence stays local."""

import json
from functools import cache
import math
from pathlib import Path
import re
import time

from azur_cloud import CloudDisconnected, close_receipt_point, field, map_title, observed_hud, world
from azur_session_stages import (
    added_quest_ranges,
    combat_subject,
    cooking_action,
    hud_confirms_quest,
    journal_instruction, known_field_goal,
    match_quest_step, match_journal_hud_goal,
    quest_interaction,
    journal_entries,
    journal_tabs,
    quest_waypoint,
    side_quest_total,
    tracked_distance,
    waiting_for_game_time,
    world_ranges,
)
from runner import atomic_json
from azur_navigation import NavigationResult
from azur.flight import climb, descend, dismount, flight_mode, land_on_foot, takeoff
from .resources import catalog
from .clock import CLOCK_READER, advance_quest_time
from .completion import centered_completion, empty_journal_page, observe_goal, pending_effects, reconcile_effects

class QuestNavigationBlocked(RuntimeError):
    """Only a field navigation problem; no uncertain interaction to replay."""


def ready_for_field_action(client, frame):
    if getattr(client, "quest_landing_due", False) is not True and not observed_hud(frame)["is_flying"]:
        return True
    if flight_mode(frame) == "on_foot":
        client.quest_landing_due = False
        return True
    client.quest_landing_due = True
    if not land_on_foot(client):
        raise QuestNavigationBlocked("Quest action requires a verified on-foot landing")
    client.quest_landing_due = False
    return False  # Re-read the objective and interaction on a post-landing frame.


def note_navigation_progress(state, title, goal, distance=None, *, now=None):
    if not title or not goal:
        return
    now = time.time() if now is None else now
    rows = state.setdefault("quest_navigation_progress", {})
    row = rows.get(title)
    if row is None or row.get("goal") != goal:
        rows[title] = {"goal": goal, "at": now, "best_m": distance}
    elif distance is not None and (
        row.get("best_m") is None or distance <= row["best_m"] - 2
    ):
        row.update(at=now, best_m=distance)


def same_quest_recovery_due(state, title, *, now=None):
    row = state.get("quest_navigation_progress", {}).get(title)
    now = time.time() if now is None else now
    return bool(row and 0 <= now - row["at"] < 600)


def quest_marker_turn(x, tolerance=45):
    return round((x - 640) * 0.45) if abs(x - 640) > tolerance else 0


def quest_field(frame):
    if world(frame):
        return True
    from ..daily_tasks import activity_recovery_surface
    from ..seeds import home_field
    return home_field(frame) and activity_recovery_surface(frame) == "field"


def send_quest_interaction(client, directory, state, title, goal, label, proof, *, at_pin=False):
    if (not title or pending_effects(state) or cooking_action(state.get("quest_tracker") or "")
            or not quest_interaction(goal, label, at_pin=at_pin)):
        raise RuntimeError("Quest interaction requires a verified goal and no unresolved input")
    state["pending_quest_interaction"] = dict(quest=title, goal=goal, label=label, before=str(proof))
    atomic_json(directory / "state.json", state)
    client.key("f")


TRACK_ON = {"追踪目标", "追踪任务", "任务追踪", "追踪", "开始追踪"}
TRACK_OFF = {"取消追踪", "停止追踪", "追踪中"}


@cache
def quest_steps(title):
    index_file = catalog("side-quest-index.json")
    if not title or not index_file.is_file():
        return ()
    known = json.loads(index_file.read_text("utf8"))["quests"].get(title)
    if not known:
        return ()
    steps_file = index_file.with_name("side-quest-" + str(known["id"]) + ".json")
    if not steps_file.is_file():
        return ()
    steps = json.loads(steps_file.read_text("utf8"))["steps"]
    return [(s["id"], g) for s in steps for g in s["objectives"] if g]


def quest_objective(title, tracker):
    return match_quest_step(quest_steps(title), tracker)


def held_at_goal(event, step):
    if not step:
        return False
    goal = step.get("goal")
    return bool(
        (step.get("step") and event.get("step") == step["step"])
        or (
            goal and (event.get("goal") == goal or goal in str(event.get("step") or ""))
        )
    )


def requested_escort_entry(entries, title):
    matches = [entry for entry in entries if entry[0] == title]
    if len(matches) != 1:
        raise RuntimeError("The requested escort could not be uniquely selected in the current journal")
    return matches[0]


def journal_menu_entry(frame):
    """The pause menu's top shortcut strip includes 任务, 编队 and 游记."""
    from azur_cloud import words
    rows = [r for r in words(frame,(1220,5,1880,128)) if r["score"] >= .75]
    labels = {r["text"].strip() for r in rows}
    if not {"编队","游记"} <= labels:
        return None
    names = [r["center"] for r in words(frame,(1230,52,1323,126))
             if r["score"]>=.8 and r["text"].strip()=="任务"]
    if len(names)==1:
        x,y = names[0]
        return x,y-34  # The pictogram above the caption owns the click target.
    return None


def combat_rejects_journal(frame):
    from azur_cloud import words
    return any("战斗中无法查看任务" in r["text"].replace(" ","")
               for r in words(frame,(660,92,1260,193)))


def open_quest_journal(client, *, shortcut=None, disengage=False):
    escape_steps = (["d","shift"], ["w","d","shift"], ["w","shift"])
    for attempt in range(1+len(escape_steps) if disengage else 1):
        if shortcut:
            client.click(shortcut)
            shortcut = None
        else:
            client.key("j")
        # Capture the one-second toast before doing slow journal OCR.
        frames = []
        for _ in range(4):
            time.sleep(.15)
            frames.append(client.frame())
        if not any(combat_rejects_journal(f) for f in frames[1:]):
            return client.wait(journal_open,timeout=9,description="current quest journal")
        if not disengage or attempt==len(escape_steps):
            break
        frame = client.frame()
        if journal_menu_entry(frame):
            client.key("esc")
            frame = client.wait(world,description="field for journal disengagement")
        if not world(frame) or flight_mode(frame)!="on_foot":
            break
        client.check()
        if not client.backend.hold_keys(escape_steps[attempt],2.4,gw=client.window):
            raise RuntimeError("Quest disengage movement was not delivered")
    raise QuestNavigationBlocked("战斗中无法查看任务")


def journal_open(frame):
    from .vision import labels, quest_ocr

    ocr = quest_ocr()
    words = labels(frame, (0, 0, 175, 84), ocr, 2.8) + labels(
        frame, (245, 620, 1050, 687), ocr, 2.8
    )
    return journal_tabs(frame, words) is not None


def quest_panel(client, directory, state, *, retrack_escort=None):
    from azp.vision import mask_uid_image
    from .story import StoryAtPin, settle_quest_field
    from .vision import (
        labels, quest_ocr, story_skip_confirmation, story_skip_point, world_quest_marker,
    )

    ocr = quest_ocr()

    def observed_objective(title, tracker):
        known = known_field_goal(title, tracker) or quest_objective(title, tracker)
        if known:
            return known
        detail = state.get("journal_instructions", {}).get(title)
        if detail:
            return match_journal_hud_goal(detail["goal"], tracker)
        return None

    from .vision import interact_prompt

    def read_interact_prompt(frame, goal=None, *, at_pin=False):
        return interact_prompt(frame, ocr, goal or state.get("quest_tracker"), at_pin=at_pin)

    def rows():
        frame = client.frame()
        items = labels(frame, (0, 0, 1280, 695), ocr)
        if any("游戏退出" in t and "1020" in t for t, _ in items):
            raise CloudDisconnected("Official cloud session exited with 1020")
        if any("退出骑乘" in t for t,(x,y) in items if x>990 and 310<y<575):
            client.quest_landing_due = True
        return frame, items


    def label_text(text):
        m = re.fullmatch(r"[iI|!>»›\s]*(AUTO|SKIP)", text.rstrip(".。"), re.I)
        return m[1].upper() if m else text

    def named(items, names):
        points = [
            p for text, p in items if re.sub(r"^\[?[FJVT]\]?\s*", "", text) in names
        ]
        return points[0] if len(points) == 1 else None

    def click(point):
        client.click(tuple(v * 1.5 for v in point))
        time.sleep(1)

    def confirm_quest_travel(frame, items):
        map_source = state.get("quest_destination_map")
        map_words = (
            json.loads(Path(map_source).read_text("utf8"))
            if map_source and Path(map_source).is_file()
            else []
        )
        regions = {
            r["text"] for r in map_words if r["at"][0] > 925 and 65 < r["at"][1] < 105
        }

        def travel_question(text):
            text = re.sub(r"[^\u4e00-\u9fff]", "", text)
            if text == "是否传送至目标附近":
                return True
            return any(
                text == "当前并未身处" + region + "是否传送至附近" for region in regions
            )

        question = any(travel_question(t) for t, p in items)
        button = named(items, {"确认", "确定"})
        if not (question and button and named(items, {"取消"})):
            return None
        if pending_effects(state) or any(re.search("付费|购买|消耗|放弃|重置", t) for t, _ in items):
            raise RuntimeError("Unresolved quest input or unsafe travel prompt")
        _, _, proof = capture("quest-travel-confirmation", (frame, items))
        state["pending_quest_travel"] = dict(quest=state.get("selected_side_quest"), before=str(proof))
        atomic_json(directory / "state.json", state)
        click(button)
        client.wait(world, timeout=120)
        result = capture("quest-travel-arrival")
        state["confirmed_quest_travel"] = str(result[2])
        state.pop("pending_quest_travel")
        atomic_json(directory / "state.json", state)
        return result

    def category(items):
        return next((p for text, p in items if text.startswith("长路余音")), None)

    def page_tabs(frame, items):
        tabs = journal_tabs(frame, items)
        if tabs:
            return tabs
        plausible = any(
            (x < 145 and y < 68 and ("任" in t or "务" in t))
            or (
                280 < x < 1030
                and 635 < y < 678
                and t in ("星之旅谣", "偕绊任务", "长路余音")
            )
            for t, (x, y) in items
        )
        if not plausible:
            return None
        text = labels(frame, (0, 0, 175, 84), ocr, 2.8) + labels(
            frame, (245, 620, 1050, 687), ocr, 2.8
        )
        return journal_tabs(frame, text)

    def read_journal_goal(frame, words, title):
        instruction = journal_instruction(words, title)
        if instruction:
            return instruction
        headings = labels(frame, (480, 94, 1100, 143), ocr, 3)
        details = labels(frame, (490, 190, 1100, 246), ocr, 3)
        return journal_instruction(headings + details, title)

    def tracked_map(frame, words, title):
        return (
            title
            and map_title(frame)
            and any(t == "任务目标" for t, pt in words)
            and named(words, TRACK_OFF)
            and (
                any(t == title and x > 870 for t, (x, y) in words)
                or any(
                    t == title for t, _ in labels(frame, (880, 63, 1270, 175), ocr, 3)
                )
            )
        )

    def leave_map(frame, words):
        if map_title(frame):
            if any(t == "任务目标" for t, pt in words):
                client.key("esc")
                time.sleep(0.7)
                frame, words = rows()
            if map_title(frame):
                client.key("m")
                time.sleep(0.7)
            now_frame, now_words = rows()
            if not world(now_frame) and (
                category(now_words) or journal_tabs(now_frame, now_words)
            ):
                client.key("esc")
                time.sleep(0.7)
            client.wait(quest_field, timeout=12)

    def record_goal(objective, source):
        change = observe_goal(state, objective, source)
        reconcile_effects(state, objective["title"], objective["goal"], source)
        atomic_json(directory / "state.json", state)
        atomic_json(directory / "quest-objectives.json", state["witnessed_quest_steps"])
        if change:
            atomic_json(
                directory / "quest-transitions.json", state["quest_transitions"]
            )
            print(json.dumps(change, ensure_ascii=False), flush=True)
        return change

    def verify_title(title, receipt, source):
        verified = state.setdefault("verified_side_quests", {})
        if title in verified:
            return
        verified[title] = str(receipt)
        reconcile_effects(state, title, "已完成", source)
        atomic_json(directory / "quest-completions.json", verified)
        if any(
            r.get("run") == state["quest_run_id"] and r["title"] == title
            for r in state.get("witnessed_quest_steps", [])
        ):
            record_goal({"title": title, "step": None, "goal": "已完成"}, source)
        else:
            atomic_json(directory / "state.json", state)

    def capture(label, observed=None):
        frame, items = rows() if observed is None else observed
        if any("通行证ID" in t for t, _ in items):
            raise RuntimeError(
                "The cloud launcher is open; use --start to enter the game"
            )
        stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns()}"
        path = directory / (label + "-" + stamp + ".json")
        # Exclude account number in the bottom strip from OCR and mask image UID.
        atomic_json(path, [{"text": t, "at": p} for t, p in items])
        mask_uid_image(frame, str(path.with_suffix(".png")))
        if any(t in ("获得成就", "成就达成", "达成成就") for t, p in items):
            from .completion import achieved, save

            for hit in achieved(items):
                verify_title(hit["quest"], save(directory, hit, path), path)
        print(
            json.dumps(
                {"event": "quest_view", "view": label, "observation": str(path)},
                ensure_ascii=False,
            ),
            flush=True,
        )
        return frame, items, path

    def select_observed(label, reason, navigation=None):
        # The supervising agent can choose an OCR label on an unfamiliar quest
        # screen without receiving the image or competing for the input lock.
        frame, shown, observation = capture(label)
        if reason=="Current quest needs a world marker or an interaction":
            selected=state.get("selected_side_quest")
            if world_quest_marker(frame,shown,selected,world_ranges(shown)):
                return frame,shown,observation
        if story_skip_point(frame) or story_skip_confirmation(shown):
            return frame, shown, observation
        if label == "quest-story-choice" and handover_screen(shown, state.get("selected_side_quest")):
            return frame, shown, observation
        ticket = directory / "quest-observation.json"
        response = directory / "quest-selection.json"
        token = str(time.time_ns())
        field_review = label == "quest-field-review"
        evidence = {
            "token": token,
            "reason": reason,
            "observation": str(observation),
            "phase": "reading",
        }
        if field_review:
            if not world(frame):
                raise RuntimeError("No field HUD for the quest observation")
            interact = read_interact_prompt(frame)
            evidence.update(
                quest=state.get("selected_side_quest"),
                ranges=world_ranges(shown),
                prompt={
                    k: interact.get(k) for k in ("has_interact_f", "primary", "options")
                },
                actions=[
                    "observe",
                    "look_down",
                    "look_up",
                    "look_left",
                    "look_right",
                    "face_range",
                    "approach_range",
                    "interact",
                    "dismount",
                    "lower",
                    "rise",
                    "hold",
                ],
            )
            if navigation:
                from azur_navigation import minimap_position

                atlas, scale, proof = navigation
                fix = minimap_position(atlas, frame, proof.get("reference_px"))
                if fix is None:
                    fix = minimap_position(atlas, frame, None)
                if fix is not None:
                    evidence["target_distance_m"] = round(
                        math.dist(fix[0], proof["target_px"]) / scale, 2
                    )
        atomic_json(ticket, evidence)
        print(
            json.dumps(
                {"event": "quest_observation", "ticket": str(ticket), "reason": reason},
                ensure_ascii=False,
            ),
            flush=True,
        )
        deadline = time.monotonic() + 150
        next_observation = time.monotonic() + 1.4
        while time.monotonic() < deadline:
            client.check()
            if time.monotonic() >= next_observation:
                fresh, now_items = rows()
                if story_skip_point(fresh) or story_skip_confirmation(now_items):
                    result = capture("quest-known-story", (fresh, now_items))
                    atomic_json(
                        ticket,
                        dict(evidence, phase="known_story", result=str(result[2])),
                    )
                    return result
                next_observation = time.monotonic() + (3 if field_review else 1.4)
                old_controls = {label_text(t) for t, p in shown if p[1] < 90} & {
                    "AUTO",
                    "SKIP",
                }
                new_controls = {label_text(t) for t, p in now_items if p[1] < 90} & {
                    "AUTO",
                    "SKIP",
                }
                field_changed = False
                if field_review:
                    if not world(fresh):
                        field_changed = bool(new_controls)
                    else:
                        current_prompt = read_interact_prompt(fresh)
                        field_changed = (
                            not evidence["ranges"] and bool(world_ranges(now_items))
                        ) or (
                            not evidence["prompt"]["has_interact_f"]
                            and current_prompt.get("has_interact_f")
                        )
                if field_changed or (
                    not field_review
                    and (world(fresh) or (not old_controls and new_controls))
                ):
                    result = capture("quest-scene-advanced", (fresh, now_items))
                    atomic_json(
                        ticket,
                        dict(evidence, phase="advanced_by_game", result=str(result[2])),
                    )
                    return result
            if response.is_file():
                choice = json.loads(response.read_text("utf-8-sig"))
                if choice.get("token") == token:
                    name = choice.get("text")
                    action = choice.get("action", "select")
                    if action == "hold":
                        break
                    if action == "observe" or (
                        field_review
                        and action
                        in ("look_down", "look_up", "look_left", "look_right")
                    ):
                        fresh, now_items = rows()
                        if action != "observe":
                            from azp.vision import check_hud_state

                            hud = check_hud_state(fresh)
                            if (
                                not world(fresh)
                                or hud["in_combat"]
                                or hud["hazard_vignette"]
                            ):
                                raise RuntimeError(
                                    "The field is no longer clear for a camera check"
                                )
                            dx, dy = {
                                "look_down": (0, 160),
                                "look_up": (0, -160),
                                "look_left": (-240, 0),
                                "look_right": (240, 0),
                            }[action]
                            client.check()
                            if not client.backend.turn_camera(dx, dy, gw=client.window):
                                raise RuntimeError(
                                    "Quest camera observation was not delivered"
                                )
                            time.sleep(0.4)
                            fresh, now_items = rows()
                        result = capture(
                            "quest-view-after-observation", (fresh, now_items)
                        )
                        atomic_json(
                            ticket,
                            dict(
                                evidence,
                                phase="observed",
                                action=action,
                                result=str(result[2]),
                            ),
                        )
                        return result
                    if not isinstance(name, str) or cooking_action(name) or re.search(
                        "付费|充值|兑换|购买|消耗|删除|退出账号", name
                    ):
                        raise RuntimeError("Invalid quest label selection")
                    fresh, now_items = rows()
                    if field_review and action == "interact":
                        recent = read_interact_prompt(fresh)
                        if (
                            not world(fresh)
                            or observed_hud(fresh)["in_combat"]
                            or not recent.get("has_interact_f")
                            or not evidence["prompt"]["has_interact_f"]
                            or name != evidence["prompt"]["primary"]
                            or name != recent.get("primary")
                        ):
                            raise RuntimeError(
                                "Native quest interaction is no longer selected"
                            )
                        if not ready_for_field_action(client, fresh):
                            result = capture("quest-landed-before-field-review")
                            atomic_json(ticket, dict(evidence, phase="screen_changed", result=str(result[2])))
                            return result
                        title = state.get("selected_side_quest")
                        tracker = " ".join(t for t, (x,y) in now_items if x<320 and 108<y<302)
                        step = observed_objective(title, tracker)
                        if not step or not hud_confirms_quest(now_items, title, step[1], state.get("listed_side_quests", {})) or not quest_interaction(step[1], name):
                            raise RuntimeError("No matching quest objective on the current interaction frame")
                        send_quest_interaction(client, directory, state, title, step[1], name, observation)
                        time.sleep(0.8)
                        result = capture("quest-selection-result")
                        atomic_json(
                            ticket,
                            dict(
                                evidence,
                                phase="selected",
                                action=action,
                                text=name,
                                result=str(result[2]),
                            ),
                        )
                        return result
                    wanted = choice.get("at", [])
                    if len(wanted) != 2:
                        raise RuntimeError(
                            "A quest selection needs the observed position"
                        )

                    def eligible(values):
                        return [
                            p
                            for t, p in values
                            if label_text(t) == label_text(name)
                            and abs(p[0] - wanted[0]) < 16
                            and abs(p[1] - wanted[1]) < 10
                        ]

                    if len(eligible(shown)) != 1 or len(eligible(now_items)) != 1:
                        if (len(eligible(shown)) == 1 and field_review) or (
                            not field_review
                            and (
                                world(fresh)
                                or any(
                                    label_text(t) in {"AUTO", "SKIP"}
                                    for t, p in now_items
                                    if p[1] < 95
                                )
                            )
                        ):
                            result = capture(
                                "quest-screen-advanced", (fresh, now_items)
                            )
                            atomic_json(
                                ticket,
                                dict(
                                    evidence,
                                    phase="screen_changed",
                                    result=str(result[2]),
                                ),
                            )
                            return result
                        raise RuntimeError("The quest screen changed before selection")
                    point = eligible(now_items)[0]
                    if field_review:
                        from azp.vision import check_hud_state

                        hud = check_hud_state(fresh)
                        if (
                            not world(fresh)
                            or hud["in_combat"]
                            or hud["hazard_vignette"]
                        ):
                            raise RuntimeError(
                                "The field has entered combat or changed"
                            )
                        if action in ("face_range", "approach_range"):
                            if not any(
                                abs(x - point[0]) < 1 and abs(y - point[1]) < 1
                                for r, x, y in world_ranges(now_items)
                            ):
                                raise RuntimeError(
                                    "The selected label is not a world range"
                                )
                            dx = round((point[0] - 640) * 0.45)
                            if abs(dx) > 5 and not client.backend.turn_camera(
                                dx, 0, gw=client.window
                            ):
                                raise RuntimeError(
                                    "Quest camera input was not delivered"
                                )
                            if action == "approach_range":
                                client.check()
                                if not client.backend.hold_keys(
                                    ["w"], 0.6, gw=client.window
                                ):
                                    raise RuntimeError(
                                        "Quest approach input was not delivered"
                                    )
                        elif action == "dismount" and "退出骑乘" in name:
                            client.quest_landing_due = True
                            dismount(client)
                        elif (action, name) in (
                            ("lower", "降低高度"),
                            ("rise", "提升高度"),
                        ):
                            client.quest_landing_due = True
                            if action == "lower":
                                descend(client, 0.5)
                            elif not climb(client, 0.5):
                                raise QuestNavigationBlocked("Quest climb interrupted")
                        else:
                            raise RuntimeError(
                                "No matching field action for this label"
                            )
                        time.sleep(0.6)
                    elif action in ("select", "select_label", "click"):
                        if any(cooking_action(t) for t,_ in now_items):
                            raise RuntimeError("Quest selection cannot operate a cooking or production screen")
                        click(point)
                    else:
                        raise RuntimeError("Unsupported quest selection")
                    evidence = capture("quest-selection-result")
                    atomic_json(
                        ticket,
                        {
                            "token": token,
                            "phase": "selected",
                            "observation": str(observation),
                            "text": name,
                            "result": str(evidence[2]),
                        },
                    )
                    return evidence
            time.sleep(0.5)
        atomic_json(
            ticket,
            {
                "token": token,
                "phase": "held",
                "observation": str(observation),
                "reason": reason,
            },
        )
        if field_review and evidence["quest"]:
            t = evidence["quest"]
            observed = observed_objective(t, state.get("quest_tracker", ""))
            state.setdefault("quest_holds", {}).setdefault(t, []).append(
                {
                    "step": observed[0] if observed else None,
                    "goal": observed[1] if observed else state.get("quest_tracker"),
                    "evidence": str(observation),
                }
            )
        error = QuestNavigationBlocked if field_review and world(client.frame()) else RuntimeError
        raise error(reason + "; see " + str(observation))

    def note_completion(frame, words, title):
        from .completion import achieved, save

        for hit in achieved(words):
            _, _, source = capture("quest-achievement", (frame, words))
            path = save(directory, hit, source)
            verify_title(hit["quest"], path, source)
            if hit["quest"] == title:
                return True
        if not title:
            return False
        centered = centered_completion(words, title)
        if not centered and any(t == title and 490 < x < 790 and 47 < y < 86
                                for t, (x, y) in words):
            detail = labels(frame, (420, 40, 860, 118), ocr, 3)
            centered = centered_completion(detail, title)
            if centered:
                words = words + detail
        if not centered:
            # A small HUD announcement needs an independent journal check, since
            # the main and side quests share the left column.
            names = [
                p for t, p in words if t == title and p[0] < 320 and 135 < p[1] < 300
            ]
            if names and any(
                t in ("已完成", "任务完成", "任务已完成")
                and x < 320
                and any(abs(x - u) < 85 and 0 < y - v < 27 for u, v in names)
                for t, (x, y) in words
            ):
                _, _, p = capture("quest-hud-completion", (frame, words))
                state.setdefault("pending_quest_completions", {})[title] = str(p)
            return False
        _, _, p = capture("quest-completed", (frame, words))
        verify_title(title, p, p)
        return True

    def handover_screen(words, title):
        return (
            title
            and any(t == title and x > 900 and 100 < y < 160 for t, (x, y) in words)
            and any(t == "提交" and x > 900 and 575 < y < 655 for t, (x, y) in words)
        )

    def story_transition(frame, words, title):
        from azur_session_stages import quest_handover

        previous = None
        last_control = None
        skip_count = 0
        submitted = False
        unchanged_since = time.monotonic()
        deadline = unchanged_since + 120
        while time.monotonic() < deadline:
            if not world(frame) and any(cooking_action(t) or re.search("复苏|支付|充值|付费|购买|兑换|放弃任务|重置任务|影响结局|选择分支|不可逆", t) for t, _ in words):
                raise RuntimeError("Quest dialogue or delivery contains a protected choice")
            confirm = story_skip_confirmation(words)
            skip = None if confirm else story_skip_point(frame)
            if confirm or skip:
                kind = "confirm" if confirm else "skip"
                if kind != last_control:
                    if skip_count >= 12:
                        break
                    last_control = kind
                    skip_count += 1
                    _, _, proof = capture("quest-story-" + kind, (frame, words))
                    print(json.dumps({"event": "quest_story_" + kind, "evidence": str(proof)}), flush=True)
                    fresh, fresh_words = rows()
                    target = story_skip_confirmation(fresh_words) if confirm else story_skip_point(fresh)
                    if not target or math.dist(confirm or skip, target) > 10:
                        frame, words = fresh, fresh_words
                        last_control = None
                        continue
                    click(target)
                else:
                    time.sleep(0.25)
                frame, words = rows()
                continue
            last_control = None
            if quest_field(frame):
                if skip_count and title and not note_completion(frame, words, title):
                    # The named completion toast can trail the field by seconds.
                    # Observe without sending F or reopening the journal over it.
                    for _ in range(5):
                        time.sleep(.4)
                        fresh = client.frame()
                        banner = labels(fresh,(420,40,860,118),ocr,3)
                        if centered_completion(banner,title):
                            note_completion(fresh,banner,title)
                            break
                    frame, words = rows()
                    if not quest_field(frame):
                        continue
                break
            texts = [t for t, _ in words]
            note_completion(frame, words, title)
            if handover_screen(words, title):
                pending = state.get("pending_quest_interaction")
                if not pending or pending["quest"] != title:
                    raise RuntimeError("Unattributed material form requires review")
                def delivery(image, items):
                    detail = labels(image, (900, 510, 1235, 566), ocr, 3.5)
                    # One slot can appear in both the full and enlarged reading.
                    combined = items + [(t,p) for t,p in detail if not any(
                        t==s and math.dist(p,pt)<10 for s,pt in items)]
                    return quest_handover(combined, {title}, pending=pending)
                deliver = delivery(frame, words)
                if not deliver or submitted:
                    raise RuntimeError("Quest material form requires review before any further input")
                frame, words = rows()
                checked = delivery(frame, words)
                if not checked or math.dist(checked,deliver)>8:
                    raise RuntimeError("Quest material form changed before submission")
                if any(
                    row.get("quest") == title and row.get("status") == "pending"
                    for row in state.get("quest_handovers", [])
                ):
                    raise RuntimeError(
                        "A prior handover for this quest still needs reconciliation"
                    )
                _, _, proof = capture("quest-materials-ready", (frame, words))
                state.setdefault("quest_handovers", []).append(
                    {
                        "quest": title,
                        "before": str(proof),
                        "status": "pending",
                        "goal": pending["goal"],
                    }
                )
                atomic_json(directory / "state.json", state)
                click(deliver)
                submitted = True
                frame, words, after = capture("quest-materials-after")
                state["quest_handovers"][-1]["after"] = str(after)
                atomic_json(directory / "state.json", state)
                continue
            button = close_receipt_point(frame)
            if button:
                client.click(button)
                time.sleep(0.8)
                frame, words = rows()
                continue
            meaningful = [
                t
                for t, p in words
                if not (
                    p[1] < 40
                    and 515 < p[0] < 770
                    and ("ms" in t.lower() or "延迟" in t)
                )
            ]
            if any(s in t for t in texts for s in ("加载", "连接中")) or not meaningful:
                if time.monotonic() - unchanged_since > 90:
                    break
                time.sleep(0.5)
                frame, words = rows()
                continue
            advance = named(
                words, {"继续对话", "点击继续", "继续阅读", "下一句", "点击空白处继续"}
            )
            story_controls = any(
                label_text(t)
                in ("回顾", "剧情回顾", "自动播放", "自动", "跳过", "AUTO", "SKIP")
                for t, (x, y) in words
                if y < 150
            )
            lines = tuple(
                t
                for t, (x, y) in words
                if 95 < x < 1170 and 492 < y < 665 and len(t) > 2
            )
            choices = [
                t
                for t, (x, y) in words
                if 730 < x < 1225
                and 265 < y < 493
                and re.search(r"[\u4e00-\u9fff]{2}", t)
            ]
            if not choices and (advance or (story_controls and lines)):
                if lines == previous and time.monotonic() - unchanged_since > 5:
                    break
                if lines != previous:
                    unchanged_since = time.monotonic()
                    if advance:
                        click(advance)
                    else:
                        client.click((955, 945))
                        time.sleep(0.6)
                previous = lines
                frame, words = rows()
                continue
            frame, words, _ = select_observed(
                "quest-story-choice",
                "Quest story shows a choice or unfamiliar continuation",
            )
            previous = None
            unchanged_since = time.monotonic()
        if quest_field(frame) and title not in state.get("verified_side_quests", {}):
            note_completion(frame, words, title)
        return frame, words

    f, items, entry = capture("quest-entry")
    active = state.get("selected_side_quest")
    if state.get("pending_quest_travel"):
        raise RuntimeError("Previous quest travel still needs landing verification")
    if active and active not in state.get("verified_side_quests", {}) and note_completion(f, items, active):
        return "progress"
    if pending_effects(state) and quest_field(f):
        tracker = " ".join(t for t, (x, y) in items if x < 320 and 108 < y < 302)
        step = observed_objective(active, tracker)
        if step and hud_confirms_quest(items, active, step[1], state.get("listed_side_quests", {})):
            record_goal(dict(title=active, step=step[0], goal=step[1]), entry)
        if pending_effects(state):
            raise RuntimeError("No new goal confirming the original quest input; see " + str(entry))
    if handover_screen(items, active):
        if any(
            row.get("quest") == active and row.get("status") == "pending"
            for row in state.get("quest_handovers", [])
        ):
            raise RuntimeError(
                "A previous material submission is unresolved on the open handover form"
            )
        raise RuntimeError("Open material form on resume needs a fresh review")
    if named(items, {"取消"}) and named(items, {"确认", "确定"}):
        arrived = confirm_quest_travel(f, items)
        if arrived:
            f, items, p = arrived
            state["confirmed_quest_travel"] = str(p)
    if (
        any("关于爆爆鲨的来信" in t for t, pt in items)
        and any(t == "特修娅" for t, pt in items)
        and any("新装置" in t and "安装完毕" in t for t, pt in items)
    ):
        _, _, letter = capture("quest-invitation-letter", (f, items))
        state["invitation_letter"] = str(letter)
        client.key("esc")
        time.sleep(0.8)
        f, items, path = capture("quest-invitation-return")
        if world(f):
            tracker = " ".join(t for t, (x, y) in items if x < 320 and 108 < y < 302)
            title = "火与浪的协奏曲"
            confirmed = observed_objective(title, tracker)
            if confirmed and confirmed[1] == "前往贡多洛镇":
                state.setdefault("waiting_side_quests", {}).pop(title, None)
                state["selected_side_quest"] = title
                state["completed_pending_choice"] = {
                    "title": title,
                    "goal": confirmed[1],
                    "evidence": str(path),
                }
    if any("拖动调整时间" in t for t, pt in items):
        queued = state.get("waiting_side_quests", {})
        if len(queued) == 1:
            wait = next(iter(queued.values()))
            wait["clock_probe"] = advance_quest_time(
                client, ocr, directory, wait["objective"], already_clock=True
            )
            f, items = rows()
    selected = state.get("selected_side_quest")
    if (
        selected
        and (
            story_skip_point(f)
            or story_skip_confirmation(items)
            or (not world(f) and any(
                label_text(t) in {"AUTO", "SKIP", "回顾", "剧情回顾"} and y < 100
                for t, (x, y) in items
            ))
        )
    ):
        # An interrupted conversation can already be open when the worker reconnects.
        # Only credit the next goal after the quest title is visible in the field.
        f, items = story_transition(f, items, selected)
        if not quest_field(f):
            raise RuntimeError("The open conversation still needs a recognized control")
        f, items, _ = capture("quest-dialogue-return", (f, items))
        if pending_effects(state):
            return "progress"

    if pending_effects(state):
        raise RuntimeError("Unresolved quest input on an unexpected screen; see " + str(entry))

    def hud_titles(observed):
        return {
            t
            for t, (x, y) in observed
            if x < 350
            and 140 < y < 400
            and re.fullmatch(r"[\u4e00-\u9fff·]{3,18}", t)
            and not t.startswith(("前往", "寻找", "抵达", "敬请期待"))
        }

    if world(f):
        state["hud_quest_titles"] = sorted(hud_titles(items))
    elif not state.get("hud_quest_titles"):
        for previous in sorted(directory.glob("quest-entry-*.json"), reverse=True):
            rows_before = json.loads(previous.read_text("utf8"))
            if any(v["text"] == "L编队" for v in rows_before):
                state["hud_quest_titles"] = sorted(
                    hud_titles([(v["text"], v["at"]) for v in rows_before])
                )
                break

    def open_category(f, items):
        if map_title(f):
            leave_map(f, items)
            f, items = rows()
        if (
            sum(
                any(anchor in t for t, pt in items)
                for anchor in ("家园中枢", "星临图志", "星源之庭")
            )
            >= 2
        ):
            entry = journal_menu_entry(f)
            if entry:
                open_quest_journal(client, shortcut=entry, disengage=True)
            else:
                client.key("esc")
                client.wait(quest_field, timeout=12)
            f, items = rows()
        if category(items) is None and not page_tabs(f, items):
            if quest_field(f):
                from azur_cloud import ScreenTimeout
                try:
                    open_quest_journal(client, disengage=True)
                except ScreenTimeout:
                    # Re-observe the actual scene before taking the normal menu route.
                    pass
            f, items = rows()
            if category(items) is None and not page_tabs(f, items):
                if quest_field(f):
                    client.key("esc")
                    time.sleep(0.8)
                f, items = rows()
                shortcut = journal_menu_entry(f)
                if shortcut:
                    open_quest_journal(client, shortcut=shortcut, disengage=True)
                else:
                    button = named(items, {"任务", "任务手册", "任务列表"})
                    if button:
                        click(button)
                        client.wait(journal_open, timeout=12, description="verified quest journal")
                f, items, _ = capture("quest-menu")
        footer = page_tabs(f, items)
        known_tabs = state.setdefault("journal_tab_indices", {})
        if footer:
            known_tabs[footer[0]] = footer[1]
        if footer and footer[0] != "长路余音":
            tested = set()
            while footer and footer[0] != "长路余音":
                desired = known_tabs.get("长路余音")
                candidates = [
                    i
                    for i in range(len(footer[2]))
                    if i != footer[1] and (footer[0], len(footer[2]), i) not in tested
                ]
                if not candidates:
                    break
                index = desired if desired in candidates else candidates[0]
                tested.add((footer[0], len(footer[2]), index))
                prior = footer[0]
                click(footer[2][index])
                f, items, path = capture("quest-category")
                footer = page_tabs(f, items)
                if footer and footer[0] == prior:
                    time.sleep(0.8)
                    f, items = rows()
                    footer = page_tabs(f, items)
                if footer:
                    known_tabs[footer[0]] = footer[1]
                    state.setdefault("quest_categories_seen", []).append(footer[0])
                if category(items):
                    break
        tab = category(items) or (
            footer[2][footer[1]] if footer and footer[0] == "长路余音" else None
        )
        if tab is None:
            raise RuntimeError("Quest journal did not expose 长路余音; local OCR saved")
        if not footer or footer[0] != "长路余音":
            click(tab)
        return capture("side-quest-list")

    catalog_file = catalog("side-quest-index.json")
    names = (
        set(json.loads(catalog_file.read_text("utf8"))["quests"])
        if catalog_file.is_file()
        else set()
    )
    seen_in_hud = set(state.get("hud_quest_titles", []))
    waiting = state.setdefault("waiting_side_quests", {})
    account_titles = state.setdefault("listed_side_quests", {})
    observed_now = set()

    def entries(words):
        return journal_entries(words, names | seen_in_hud)

    def scan_pages(wanted=None):
        nonlocal f, items, path
        observed_now.clear()

        def page():
            if not category(items):
                raise RuntimeError("The side quest category is no longer selected")
            visible = entries(items)
            for name, _ in visible:
                account_titles.setdefault(name, str(path))
                observed_now.add(name)
            return {name for name, _ in visible}

        # A click on the track moves by a page. Once at the top, move the
        # thumb in short overlapping steps so a clipped row reappears in full.
        previous = page()
        if wanted in previous:
            return False
        visited_top = {frozenset(previous)}
        while True:
            click((457, 90))
            f, items, path = capture("quest-list-top")
            current = page()
            if wanted in current:
                return False
            if frozenset(current) in visited_top:
                break
            visited_top.add(frozenset(current))
        pages = [str(path)]
        covered = bool(current)
        for start in range(100, 580, 55):
            end = min(start + 55, 580)
            client.check()
            if not client.backend.drag(
                457 * 1.5,
                start * 1.5,
                457 * 1.5,
                end * 1.5,
                duration=0.7,
                gw=client.window,
            ):
                raise RuntimeError("Quest journal scrollbar drag was not delivered")
            time.sleep(0.6)
            f, items, path = capture("quest-list-page")
            previous, current = current, page()
            if wanted in current:
                return False
            covered = covered and bool(previous & current)
            if current != previous:
                pages.append(str(path))
        click((457, 580))
        f, items, path = capture("quest-list-bottom")
        bottom = page()
        covered = covered and len(pages) > 1 and bool(current & bottom)
        pages.append(str(path))
        state["journal_inventory"] = {
            "method": "scrollbar",
            "run": state["quest_run_id"],
            "current_titles": sorted(observed_now),
            "pages": pages,
            "overlapping_pages": covered,
        }
        atomic_json(
            directory / "quest-journal-inventory.json", state["journal_inventory"]
        )
        return covered

    pending_progress = state.get("completed_pending_choice")
    selected = state.get("selected_side_quest")
    prior = next(
        (
            v
            for v in reversed(state.get("witnessed_quest_steps", []))
            if v["title"] == selected
        ),
        None,
    )
    holds = state.get("quest_holds", {}).get(selected, [])
    if (
        not pending_progress
        and prior
        and selected not in state.get("waiting_side_quests", {})
        and selected not in state.get("verified_side_quests", {})
    ):
        if sum(held_at_goal(h, prior) for h in holds) < 2:
            pending_progress = prior
    tracker_text = " ".join(t for t, (x, y) in items if x < 320 and 108 < y < 302)
    visible_step = observed_objective(selected, tracker_text)
    refresh_map = state.pop("refresh_quest_map", False)
    resumed_field = (
        pending_progress
        and state.get("first_quest", selected) == selected
        and not refresh_map
        and visible_step
        and pending_progress.get("title") == selected
        and hud_confirms_quest(
            items, selected, visible_step[1], state.get("listed_side_quests", {})
        )
        and quest_field(f)
    )
    if any(
        (w.get("clock_probe") or {}).get("reader") != CLOCK_READER
        for w in state.get("waiting_side_quests", {}).values()
    ):
        resumed_field = False
    if resumed_field and selected not in state.get("deferred_this_pass", {}):
        waiting = state.setdefault("waiting_side_quests", {})
        state.pop("completed_pending_choice", None)
        f, items, path = capture("quest-resumed-field", (f, items))
    else:
        f, items, path = open_category(f, items)
        state["quest_panel_evidence"] = str(path)
        active_category = page_tabs(f, items)
        state["side_quests_verified"] = False
        total = side_quest_total([t for t, _ in items])
        if (
            total
            and total[0] == total[1]
            and active_category
            and active_category[0] == "长路余音"
        ):
            time.sleep(0.6)
            second_frame, again, path2 = capture("side-quest-total")
            second_category = page_tabs(second_frame, again)
            if (
                second_category
                and second_category[0] == "长路余音"
                and side_quest_total([t for t, _ in again]) == total
                and not pending_effects(state)
            ):
                state.update(
                    side_quests_verified=True,
                    quest_scope="category_counter",
                    unverified_prior_titles=sorted(set(account_titles) - set(state.get("verified_side_quests", {}))),
                    quest_counter=total,
                    quest_counter_proof=str(path2),
                )
                client.key("esc")
                return "finished"
        if total:
            state["quest_counter"] = total
        controls = TRACK_ON | TRACK_OFF
        visible = entries(items)
        if retrack_escort and not any(title==retrack_escort for title,_ in visible):
            scan_pages(retrack_escort)
            visible=entries(items)
            if not any(title==retrack_escort for title,_ in visible):
                raise RuntimeError("The requested escort is absent from the current task journal")
        pending = state.get("pending_quest_completions", {})
        scan_complete = False
        requested_visible = any(t == state.get("first_quest") for t, _ in visible)
        if visible and not retrack_escort and (
            pending or (not requested_visible and
                        state.get("journal_inventory", {}).get("run") != state["quest_run_id"])
        ):
            scan_complete = scan_pages()
            visible = entries(items)
        for t, p in visible:
            account_titles.setdefault(t, str(path))
        if pending and scan_complete:
            for name, toast in list(pending.items()):
                if name not in observed_now and name in account_titles:
                    verify_title(name, toast, toast)
                    state.setdefault("completion_journal_evidence", {})[name] = str(
                        path
                    )
                    atomic_json(
                        directory / "quest-completions.json",
                        state["verified_side_quests"],
                    )
                    pending.pop(name)
        if empty_journal_page(page_tabs(f, items), items, visible):
            client.key("esc")
            client.wait(quest_field, timeout=12)
            f, items, p = open_category(*rows())
            if not empty_journal_page(page_tabs(f, items), items, entries(items)):
                raise RuntimeError("The reopened side quest journal did not confirm an empty list")
            state["quest_empty_evidence"] = [str(path), str(p)]
            if pending_effects(state):
                raise RuntimeError("Empty journal with unresolved quest input; reconcile the original evidence")
            for name, toast in list(pending.items()):
                if name in account_titles:
                    verify_title(name, toast, toast)
                    state.setdefault("completion_journal_evidence", {})[name] = str(p)
                    pending.pop(name)
            state.update(
                side_quests_verified=True,
                quest_scope="current_journal_empty",
                unverified_prior_titles=sorted(set(account_titles) - set(state.get("verified_side_quests", {}))),
            )
            client.key("esc")
            return "finished"
        verified = state.get("verified_side_quests", {})
        # The game clock advances during other quests. Re-read the objective
        # when the journal is already open, without waiting on a wall clock.
        for t, point in (() if retrack_escort else visible):
            if t not in waiting or t in state.get("deferred_this_pass", {}):
                continue
            click(point)
            f, items, path = capture("quest-game-time-check")
            detail = " ".join(v for v, (x, y) in items if x > 480 and 190 < y < 245)
            instruction = read_journal_goal(f, items, t)
            current = observed_objective(t, detail)
            if current and not waiting_for_game_time(current[1]):
                waiting.pop(t)
            elif (
                current
                and (waiting[t].get("clock_probe") or {}).get("reader") != CLOCK_READER
            ):
                enable = named(items, TRACK_ON)
                if enable:
                    click(enable)
                    f, items, path = capture("quest-time-tracking")
                direct_clock = any("拖动调整时间" in v for v, pt in items)
                if tracked_map(f, items, t):
                    go = named(items, {"前往"})
                    if go:
                        click(go)
                        f, items = rows()
                        result = confirm_quest_travel(f, items)
                        if result:
                            f, items, path = result
                    if not world(f):
                        leave_map(f, items)
                elif not direct_clock and not world(f):
                    client.key("esc")
                    client.wait(quest_field, timeout=12)
                clock_goal = instruction["display"] if instruction else current[1]
                waiting[t]["clock_probe"] = advance_quest_time(
                    client, ocr, directory, clock_goal, already_clock=direct_clock
                )
                f, items, path = open_category(*rows())
                visible = entries(items)
                same = [pt for name, pt in visible if name == t]
                if len(same) == 1:
                    click(same[0])
                    f, items, path = capture("quest-clock-result")
                    refreshed = observed_objective(
                        t,
                        " ".join(v for v, (x, y) in items if x > 480 and 190 < y < 245),
                    )
                    if refreshed and not waiting_for_game_time(refreshed[1]):
                        waiting.pop(t, None)
            break
        holds = state.get("quest_holds", {})
        confirmed_inputs = {}

        def rank(title):
            history = holds.get(title, [])
            last = next(
                (
                    r
                    for r in reversed(state.get("witnessed_quest_steps", []))
                    if r["title"] == title
                ),
                {},
            )
            key = last.get("step") or last.get("goal")
            failures = sum(held_at_goal(h, last) for h in history)
            if failures and last.get("goal"):
                for event in reversed(history):
                    if not held_at_goal(event, last):
                        continue
                    old = Path(event["evidence"])
                    if not old.is_file() or str(old) in state.get(
                        "retried_prompt_evidence", []
                    ):
                        continue
                    seen_rows = json.loads(old.read_text("utf8"))
                    if any(
                        730 < r["at"][0] < 1040
                        and 337 < r["at"][1] < 462
                        and quest_interaction(last["goal"], r["text"])
                        for r in seen_rows
                    ):
                        failures = 0
                        confirmed_inputs[title] = str(old)
                        break
            route = list(quest_steps(title))
            progress = max(
                (
                    i / len(route)
                    for i, (k, g) in enumerate(route, 1)
                    if k == key or g == last.get("goal")
                ),
                default=0,
            )
            return (
                title != state.get("first_quest")
                if state.get("first_quest")
                else False,
                title != selected,
                failures >= 2,
                failures > 0,
                -progress,
                title not in seen_in_hud,
                len(route) or math.inf,
                failures,
            )

        available = [
            t
            for t in dict.fromkeys(
                [
                    *state.get("journal_inventory", {}).get("current_titles", []),
                    *(name for name, _ in visible),
                ]
            )
            if t not in waiting
            and t not in verified
            and t not in state.get("deferred_this_pass", {})
        ]
        if available:
            wanted = min(available, key=rank)
            if not any(t == wanted for t, p in visible):
                scan_pages(wanted)
                visible = entries(items)
        choices = [
            (t, p)
            for t, p in visible
            if t not in waiting
            and t not in verified
            and t not in state.get("deferred_this_pass", {})
        ]
        if retrack_escort:
            choices = [requested_escort_entry(choices, retrack_escort)]
        state.pop("selected_side_quest", None)
        if visible and not choices:
            candidates = [
                row
                for row in visible
                if row[0] in waiting
                and row[0] not in verified
                and row[0] not in state.get("deferred_this_pass", {})
            ]
            if candidates:
                first = min(candidates, key=lambda row: waiting[row[0]]["observed_at"])
                choices = [first]
            elif state.get("deferred_this_pass"):
                raise RuntimeError(
                    "No other recognized available side quest in this pass"
                )
        if choices:
            title, point = min(choices, key=lambda row: (rank(row[0]), row[1][1]))
            if title in confirmed_inputs:
                state.setdefault("retried_prompt_evidence", []).append(
                    confirmed_inputs[title]
                )
            if not (
                any(
                    title in text and x > 480 and 88 < y < 145 for text, (x, y) in items
                )
                and named(items, controls)
            ):
                click(point)
                f, items, path = capture("quest-details")
            state["selected_side_quest"] = title
            if state.get("first_quest") == title:
                state.pop("first_quest")
            detail = read_journal_goal(f, items, title)
            if detail:
                from azur_flight_scan import SCENES as FIELD_SCENES
                headers = [t for t,(x,y) in items if x>480 and 88<y<145 and title in t]
                regions = [key for key,scene in FIELD_SCENES.items() if any(scene.name in t for t in headers)]
                if len(regions)==1:
                    detail=dict(detail,map_id=regions[0])
                state.setdefault("journal_instructions", {})[title] = dict(
                    detail, evidence=str(path)
                )
            if retrack_escort and (not detail or not re.match(r"^(护送|跟随|押送).+",detail["goal"])):
                raise RuntimeError("The selected task no longer displays an escort instruction")
            atomic_json(directory / "state.json", state)
        if not named(items, controls):
            available = [
                (text, point)
                for text, point in items
                if text in ("进行中", "待接取", "可接取", "未完成", "未追踪")
                and point[0] < 690
            ]
            if available:
                _, point = min(
                    available, key=lambda item: (item[0] != "进行中", item[1][1])
                )
                click(point)
                _, items, path = capture("quest-details")
        accept = named(items, {"接取任务", "接受任务"})
        if accept:
            click(accept)
            _, items, path = capture("quest-accepted")
        target = named(items, TRACK_ON)
        if target:
            click(target)
            _, items, path = capture("quest-tracked")
            state["tracked_evidence"] = str(path)
        elif (
            not named(items, TRACK_OFF)
            and state.get("selected_side_quest") not in seen_in_hud
        ):
            f, items, path = select_observed(
                "quest-tracking-choice",
                "Recognized side quest panel needs a tracking or detail selection",
            )
            target = named(items, TRACK_ON)
            if target:
                click(target)
                f, items, path = capture("quest-tracked")
            elif not (quest_field(f) or named(items, TRACK_OFF)):
                raise RuntimeError(
                    "Tracking has not been verified after selecting the quest label"
                )
        # Act only on a world interaction whose name also appears in the tracked objective.
        f, items = rows()
        selected = state.get("selected_side_quest")
        detail = state.get("journal_instructions", {}).get(selected, {})
        if category(items) and named(items, TRACK_OFF) and detail.get("goal"):
            point = [
                pt
                for t, pt in items
                if pt[0] > 490 and 190 < pt[1] < 246 and detail["goal"] in t
            ]
            if len(point) == 1 and not waiting_for_game_time(detail["goal"]):
                click(point[0])
                f, items = rows()
        map_pair = None
        if tracked_map(f, items, selected):
            from azur_navigation import player_marker
            from azur_map import NAV

            go = named(items, {"前往"})
            if go:
                _, _, p = capture("quest-destination-map", (f, items))
                f, items, check = capture("quest-destination-map-check")
                if tracked_map(f, items, selected):
                    map_pair = (p, check)
                    go = named(items, {"前往"})
                    player = player_marker(f, NAV / "map-player-arrow.png")
                    if (
                        player
                        and math.dist(player, (f.width / 2, f.height / 2))
                        < f.width * 0.02
                    ):
                        go = None
                else:
                    go = None
                if go:
                    click(go)
                    f, items = rows()
                state["quest_destination_map"] = str(p)
                arrived = confirm_quest_travel(f, items)
                if arrived:
                    f, items, p = arrived
            if not quest_field(f):
                leave_map(f, items)
        elif map_title(f):
            leave_map(f, items)
        elif not quest_field(f) and category(items):
            client.key("esc")
            time.sleep(0.9)
        f, items, path = capture("quest-world")
        if not quest_field(f):
            raise RuntimeError(
                "Quest tracker did not return to a verified world HUD; see " + str(path)
            )
        if map_pair and detail.get("goal"):
            atomic_json(
                directory / "quest-marker-reference.json",
                {
                    "quest": selected,
                    "goal": detail["goal"],
                    "control_evidence": str(map_pair[0]),
                    "map_confirmation": str(map_pair[1]),
                    "world": str(path),
                    "target": None,
                },
            )
    selected = state.get("selected_side_quest")
    journal_goal = state.get("journal_instructions", {}).get(selected, {})
    window_checks = state.setdefault("quest_hour_windows", {})
    if (
        world(f)
        and journal_goal.get("hours")
        and not waiting_for_game_time(journal_goal["goal"])
        and (
            window_checks.get(selected, {}).get("goal") != journal_goal["display"]
            or window_checks.get(selected, {}).get("reader") != CLOCK_READER
        )
    ):
        window_checks[selected] = advance_quest_time(
            client, ocr, directory, journal_goal["display"]
        )
        f, items = rows()
        if not world(f) and any("家园中枢" in t for t, p in items):
            client.key("esc")
            f = client.wait(quest_field, timeout=12)
            f, items = rows()
    from azp.vision import check_hud_state
    from .navigation import (
        QUEST_TELEPORT_DISTANCE_M, descend_at_quest, finish_quest_landing, flight_climb_seconds,
    )

    def set_tracking(title, enabled):
        nonlocal f, items, path
        f, items, path = open_category(*rows())
        if not read_journal_goal(f, items, title):
            match = [pt for name, pt in entries(items) if name == title]
            if not match:
                scan_pages(title)
                match = [pt for name, pt in entries(items) if name == title]
            if len(match) != 1:
                raise RuntimeError(
                    "Could not identify the same journal entry: " + title
                )
            click(match[0])
            f, items = rows()
            if not read_journal_goal(f, items, title):
                raise RuntimeError(
                    "Journal selection could not be corroborated for " + title
                )
        frame, words = f, items
        positive = TRACK_ON
        negative = TRACK_OFF
        toggle = named(words, positive if enabled else negative)
        if toggle:
            click(toggle)
            frame, words = rows()
            if any(any(term in t for term in ("放弃任务","重置任务","重新开始任务")) for t,_ in words):
                raise RuntimeError("Native quest abandonment or reset confirmation: input stopped")
        if enabled and tracked_map(frame, words, title):
            _, _, p = capture("quest-tracking-on-map", (frame, words))
            state["quest_destination_map"] = str(p)
            time.sleep(0.35)
            second, second_words, paired = capture("quest-tracking-map-check")
            if tracked_map(second, second_words, title):
                state["quest_destination_check"] = str(paired)
            leave_map(frame, words)
        elif not world(frame):
            if not (
                category(words) and named(words, negative if enabled else positive)
            ):
                raise RuntimeError(
                    "Quest tracking switch did not yield a matching button"
                )
            client.key("esc")
            client.wait(quest_field, timeout=12)
        time.sleep(0.5)
        return capture("quest-tracking-on" if enabled else "quest-tracking-off")

    def reuse_proven_mark(title, step, frame, words):
        proof_file = directory / "quest-tracking-restored.json"
        if not proof_file.is_file():
            return None
        proof = json.loads(proof_file.read_text("utf8"))
        mark = proof.get("target")
        if not mark or proof.get("quest") != title:
            return None
        before_words = [
            (r["text"], r["at"])
            for r in json.loads(Path(proof["world"]).read_text("utf8"))
        ]
        old = observed_objective(
            title,
            " ".join(t for t, (x, y) in before_words if x < 320 and 108 < y < 302),
        )
        if not old or old[0] != step:
            return None
        candidates = [p for p in world_ranges(words) if abs(mark[0] - p[0]) <= 1]
        if len(candidates) != 1:
            return None
        transfers = [
            t
            for t in state.get("quest_transfers", [])
            if t["objective"] == title + "/" + str(step)
        ]
        if not transfers:
            return None
        from PIL import Image
        from azur_map import Atlas, NAV
        from azur_navigation import minimap_position
        from azur_flight_scan import SCENES

        key = transfers[-1]["map"]
        atlas = Atlas(NAV, key)
        with Image.open(Path(proof["world"]).with_suffix(".png")) as im:
            old_fix = minimap_position(
                atlas, im.convert("RGB"), transfers[-1]["position"]
            )
        if old_fix is None:
            return None
        new_fix = minimap_position(atlas, frame, old_fix[0])
        if new_fix is None:
            return None
        scene = SCENES[key]
        metres = (
            math.dist(old_fix[0], new_fix[0])
            * (scene.east - scene.west)
            / scene.atlas_size
        )
        if metres > 3:
            return None
        p = candidates[0]
        state["quest_marker_proof"] = {
            "quest": title,
            "step": step,
            "target": p,
            "reference": str(proof_file),
            "ref_distance_m": round(metres, 2),
            "registered_at": time.time(),
        }
        atomic_json(directory / "quest-marker-proof.json", state["quest_marker_proof"])
        print(
            json.dumps(
                {
                    "event": "quest_marker_registered",
                    "range": p[0],
                    "position_difference_m": round(metres, 2),
                }
            ),
            flush=True,
        )
        return p

    def identify_mark(title, step):
        off = []
        try:
            _, off_words, off_path = set_tracking(title, False)
            off = world_ranges(off_words)
        finally:
            on_frame, on_words, on_path = set_tracking(title, True)
        time.sleep(0.45)
        _, steady, steady_path = capture("quest-tracking-stable")
        on = world_ranges(on_words)
        added = added_quest_ranges(off, on, world_ranges(steady))
        target = min(added, key=lambda m: m[0]) if added else None
        proof = {
            "quest": title,
            "step": step,
            "off": off,
            "on": on,
            "target": target,
            "added": added,
            "evidence": [str(off_path), str(on_path), str(steady_path)],
        }
        state["quest_marker_proof"] = proof
        atomic_json(directory / "quest-marker-proof.json", proof)
        if state.get("quest_destination_map") and (
            target or state.get("quest_destination_check")
        ):
            goal = next(
                (g for key, g in quest_steps(title) if key == step or g == step),
                state.get("journal_instructions", {}).get(title, {}).get("goal"),
            )
            atomic_json(
                directory / "quest-marker-reference.json",
                dict(
                    proof,
                    world=str(on_path),
                    stable=str(steady_path),
                    goal=goal,
                    map_confirmation=state.get("quest_destination_check"),
                    control_evidence=state["quest_destination_map"],
                ),
            )
        print(
            json.dumps(
                {"event": "quest_marker_comparison", "target": target},
                ensure_ascii=False,
            ),
            flush=True,
        )
        return target, on_frame, on_words

    if retrack_escort:
        title=state.get("selected_side_quest")
        instruction=state.get("journal_instructions",{}).get(title,{})
        goal=instruction.get("goal","")
        if title!=retrack_escort or not re.match(r"^(护送|跟随|押送).+",goal):
            raise RuntimeError("Selected escort and current journal instruction do not match")
        history=state.setdefault("escort_retrack_history",[])
        event={"title":title,"goal":goal,"time":time.time(),"phase":"opening_journal"}
        history.append(event)
        atomic_json(directory/"state.json",state)
        _,_,off=set_tracking(title,False)
        event.update(phase="tracking_off_verified",off=str(off))
        atomic_json(directory/"state.json",state)
        after,shown,on=set_tracking(title,True)
        if not world(after) or not hud_confirms_quest(shown,title,goal,state.get("listed_side_quests",{})):
            raise RuntimeError("Retargeted escort was not confirmed on the field HUD")
        event.update(phase="tracking_on_verified",on=str(on))
        state.get("quest_navigation_progress",{}).pop(title,None)
        key=title+"/"+goal+"/"+str(instruction.get("map_id"))
        old=state.get("field_range_routes",{}).pop(key,None)
        if old:
            event["previous_range_route"]=old  # NPC position can change after a native retarget.
        state["refresh_quest_map"]=True
        atomic_json(directory/"state.json",state)
        return "escort_retracked"

    attempted_marker_flight = set()
    focus_adjusted = set()
    coarse_approach = None
    previous = None
    previous_forward_frame = None
    close_follow_since = None
    close_follow_steps = 0
    marker_turn_attempts = 0
    stalls = 0
    last_objective = None
    marker_id = None
    live_mark = None
    last_glyph_at = None
    compared = set()
    camera_searches = set()
    sonar_checked = set()
    descent_attempts = {}
    steered = 0
    combat_start = None
    registered_step = None
    registered = None
    approach = None
    checked_at_pin = set()
    checked_time_at_pin = set()
    travel_log = directory / (
        "quest-marker-path-" + time.strftime("%Y%m%d-%H%M%S") + ".jsonl"
    )
    while True:
        if story_skip_point(f) or story_skip_confirmation(items):
            f, items = story_transition(f, items, state.get("selected_side_quest"))
            if not quest_field(f):
                _, _, proof = capture("quest-story-not-cleared", (f, items))
                raise RuntimeError("Quest story did not return to the field; see " + str(proof))
        elif not quest_field(f):
            break
        if note_completion(f, items, state.get("selected_side_quest")):
            return "progress"
        tracker = " ".join(t for t, (x, y) in items if x < 320 and 108 < y < 302)
        state["quest_tracker"] = tracker
        selected = state.get("selected_side_quest")
        candidate = observed_objective(selected, tracker)
        title = (
            selected
            if hud_confirms_quest(
                items,
                selected,
                candidate[1] if candidate else None,
                state.get("listed_side_quests", {}),
            )
            else None
        )
        if selected and not title:
            time.sleep(0.5)
            f, items = rows()
            tracker = " ".join(t for t, (x, y) in items if x < 320 and 108 < y < 302)
            candidate = observed_objective(selected, tracker)
            if not hud_confirms_quest(
                items,
                selected,
                candidate[1] if candidate else None,
                state.get("listed_side_quests", {}),
            ):
                break
            title = selected
        objective = observed_objective(title, tracker)
        if title and objective is None:
            detail = labels(f, (30, 213, 360, 285), ocr, 3)
            tracker2 = " ".join(t for t, pt in detail)
            objective = observed_objective(title, tracker2)
            if objective is not None:
                tracker += " " + tracker2
                state["quest_tracker"] = tracker
            else:
                seen = next(
                    (
                        r
                        for r in reversed(state.get("witnessed_quest_steps", []))
                        if r["title"] == title
                    ),
                    None,
                )
                confirmed = last_objective or (
                    (seen["step"], seen["goal"]) if seen else None
                )
                if confirmed and len(confirmed[1]) >= 4:
                    prefix = confirmed[1][:-1]
                    if prefix in tracker + " " + tracker2 and {
                        g for key, g in quest_steps(title) if g.startswith(prefix)
                    } == {confirmed[1]}:
                        objective = confirmed
        if title and objective is None and not check_hud_state(f)["in_combat"]:
            # Tasks outside the optional catalog can change their instruction.
            # Re-read the selected journal entry and corroborate it on the field HUD.
            page, journal_rows, proof = open_category(f, items)
            instruction = read_journal_goal(page, journal_rows, title)
            if not instruction:
                matching_points = [
                    pt for t, pt in journal_entries(journal_rows, {title}) if t == title
                ]
                if len(matching_points) == 1:
                    click(matching_points[0])
                    page, journal_rows, proof = capture("quest-current-details")
                    instruction = read_journal_goal(page, journal_rows, title)
            client.key("esc")
            client.wait(quest_field, timeout=12)
            f, items = rows()
            if instruction:
                state.setdefault("journal_instructions", {})[title] = dict(
                    instruction, evidence=str(proof)
                )
                tracker = " ".join(
                    t for t, (x, y) in items if x < 320 and 108 < y < 302
                )
                objective = observed_objective(title, tracker)
            if not objective or not hud_confirms_quest(
                items, title, objective[1], state.get("listed_side_quests", {})
            ):
                raise RuntimeError(
                    "The selected journal instruction and field tracker could not be paired"
                )
        if title and (cooking_action(tracker) or (objective and cooking_action(objective[1]))):
            raise RuntimeError("Quest production needs manual preparation. Only dedicated Bobo cookie stages can cook")
        if title and objective:
            note_navigation_progress(state, title, objective[1])
        if objective and last_objective != objective:
            proof_key = {"title": title, "step": objective[0], "goal": objective[1]}
            _, _, source = capture("quest-objective", (f, items))
            changed = record_goal(proof_key, source)
            last_objective = objective
            if waiting_for_game_time(objective[1]):
                if (
                    title in waiting
                    and waiting[title].get("clock_probe", {}).get("reader")
                    == CLOCK_READER
                ):
                    raise RuntimeError(
                        "The quest is still waiting after the game's clock was checked"
                    )
                waiting[title] = {"observed_at": time.time(), "objective": objective[1]}
                return "progress"
            if changed:
                state["refresh_quest_map"] = True
                return "progress"
        hud = check_hud_state(f)
        if hud.get("is_flying"):
            client.quest_landing_due = True
        icon_marker = world_quest_marker(f, items, title, world_ranges(items), ocr=ocr)
        near_pin = (
            approach is not None
            and approach.distance_to_goal is not None
            and approach.distance_to_goal <= (10 if approach.searching else 3)
            and registered_step == (title, objective)
        ) or bool(icon_marker and icon_marker[0] <= 4)
        prompt = read_interact_prompt(f, objective[1] if objective else None, at_pin=near_pin)
        payload = str(prompt.get("primary", ""))
        if (objective and objective[1]=="买下书本" and payload=="购买书本"
                and prompt.get("has_interact_f") and near_pin):
            raise RuntimeError("Quest book purchase needs separate review. No purchase sent")
        if (title and objective and near_pin and not hud["in_combat"] and not hud.get("is_flying")
                and (title,objective) not in focus_adjusted):
            from .vision import focus_direction
            def focus(image):
                return focus_direction(labels(image,(683,336,1010,505),ocr,3),objective[1])
            direction = focus(f) if not quest_interaction(objective[1], payload, at_pin=True) else 0
            if direction:
                fresh, latest = rows()
                if (quest_field(fresh) and not observed_hud(fresh)["in_combat"]
                        and focus(fresh) == direction
                        and observed_objective(title, " ".join(t for t,(x,y) in latest
                                                  if x<320 and 108<y<302)) == objective
                        and hud_confirms_quest(latest,title,objective[1],state.get("listed_side_quests",{}))):
                    focus_adjusted.add((title,objective))
                    client.check()
                    client.backend.scroll(direction,1250,570,gw=client.window)
                    time.sleep(.55)
                    f,items=rows()
                    continue
        if (
            title
            and objective
            and not hud["in_combat"]
            and prompt.get("has_interact_f")
            and payload
            and quest_interaction(objective[1], payload, at_pin=near_pin)
        ):
            if not ready_for_field_action(client, f):
                f, items = rows()
                continue
            fresh, fresh_items = rows()
            if near_pin and icon_marker and icon_marker[0]<=4:
                latest_marker=world_quest_marker(fresh,fresh_items,title,world_ranges(fresh_items),ocr=ocr)
                if not latest_marker or latest_marker[0]>4:
                    raise QuestNavigationBlocked("The close quest marker changed before interaction")
            focused = read_interact_prompt(fresh, objective[1], at_pin=near_pin)
            fresh_tracker = " ".join(t for t, (x,y) in fresh_items if x<320 and 108<y<302)
            if (not quest_field(fresh) or observed_hud(fresh)["in_combat"] or not focused.get("has_interact_f")
                    or focused.get("primary") != payload or observed_objective(title, fresh_tracker) != objective
                    or not hud_confirms_quest(fresh_items, title, objective[1], state.get("listed_side_quests", {}))
                    or not ready_for_field_action(client, fresh)):
                raise RuntimeError("Quest prompt or objective changed before interaction")
            _, _, proof = capture("quest-before-interaction", (fresh, fresh_items))
            send_quest_interaction(client, directory, state, title, objective[1], payload, proof, at_pin=near_pin)
            time.sleep(1)
            f, items, p = capture("quest-interaction")
            state["quest_interaction_evidence"] = str(p)
            f, items = story_transition(f, items, title)
            if not quest_field(f):
                raise RuntimeError(
                    "Quest dialogue or transition still present; see " + str(p)
                )
            if title in state.get("verified_side_quests", {}) or pending_effects(state):
                return "progress"
            continue
        identity=(title,(objective[0] or objective[1]) if objective else tracker)
        if marker_id!=identity:
            marker_id=identity
            close_follow_steps=0
            close_follow_since=None
            live_mark=last_glyph_at=previous=None
            stalls=steered=0
        if icon_marker:
            live_mark=icon_marker
            last_glyph_at=time.monotonic()
        elif last_glyph_at is not None and time.monotonic()-last_glyph_at>12:
            live_mark=last_glyph_at=None
        marker = icon_marker or tracked_distance(items)
        following = bool(
            objective
            and objective[1].startswith(("跟随", "追上", "追逐", "护送", "押送"))
        )
        if following and title and not hud["in_combat"] and not hud.get("is_flying"):
            actor=re.sub(r"^(跟随|追上|追逐|护送|押送)|前进$","",objective[1])
            actors=[p for t,p in items if t==actor and (p[0]>320 or p[1]>310) and 65<p[1]<610]
            recent=state.get("quest_navigation_progress",{}).get(title,{})
            if len(actors)==1 and recent.get("goal")==objective[1] and recent.get("best_m") is not None and recent["best_m"]<=25:
                ax,ay=actors[0]
                # The blue waypoint and the walking actor can be on opposite
                # sides of the screen. Escort the named actor when both are visible.
                aligned=marker is not None and abs(marker[1]-ax)<70
                angle=quest_marker_turn(ax)
                if angle and not aligned:
                    client.check()
                    if not client.backend.turn_camera(angle,0,gw=client.window):
                        raise RuntimeError("Could not face the named escort actor")
                    f,items=rows()
                    continue
                if not aligned and not angle and close_follow_steps<4:
                    client.check()
                    if not client.backend.hold_keys(["w"],.45,gw=client.window):
                        raise RuntimeError("Named escort approach was not delivered")
                    close_follow_steps+=1
                    f,items=rows()
                    continue
        if following and title and not marker:
            # AZP's exploration scan is a normal Tab press. Keep the moving
            # actor tracked; the client's journal warns that retargeting moves NPCs.
            if objective not in sonar_checked:
                sonar_checked.add(objective)
                client.key("tab")
                time.sleep(0.65)
                f, items, _ = capture("quest-follow-scan")
                continue
            marks = world_ranges(items)
            actor = re.sub(r"^(跟随|追上|追逐|护送|押送)|前进$", "", objective[1])
            subject = [
                p
                for t, p in items
                if actor and actor in t and p[0] > 320 and 75 < p[1] < 600
            ]
            matched = [
                m
                for m in marks
                if any(abs(m[1] - p[0]) < 65 and abs(m[2] - p[1]) < 90 for p in subject)
            ]
            if len(matched) == 1:
                marker = matched[0][:2]
            elif len(subject)==1 and not hud["in_combat"] and not hud.get("is_flying"):
                # The distance can disappear behind the NPC model at close range.
                # A unique live actor name is sufficient for a camera check, never for F.
                x,_=subject[0]
                close_follow_since = close_follow_since or time.monotonic()
                if time.monotonic()-close_follow_since>=8:
                    raise QuestNavigationBlocked("Escort still visible without a quest marker")
                angle=quest_marker_turn(x)
                if angle:
                    client.check()
                    client.backend.turn_camera(angle,0,gw=client.window)
                    f,items=rows()
                    continue
                near=state.get("quest_navigation_progress",{}).get(title,{})
                if near.get("goal")==objective[1] and near.get("best_m") is not None and near["best_m"]<=6 and close_follow_steps<3:
                    client.check()
                    if not client.backend.hold_keys(["w"],.3,gw=client.window):
                        raise RuntimeError("Escort approach was not delivered")
                    close_follow_steps+=1
                    f,items=rows()
                    continue
                time.sleep(.35)
                f,items=rows()
                continue
        enemy = combat_subject(objective[1]) if objective else None
        rescue_combat = bool(
            objective
            and objective[1].startswith(("救下", "保护", "护送", "押送"))
            and hud["in_combat"]
        )
        if title and objective and approach and hud["in_combat"]:
            from .boss_retreat import incidental_boss, retreat

            boss = incidental_boss(f, items, hud, objective[1], protected=bool(enemy or rescue_combat))
            if boss:
                fresh, fresh_items, evidence = capture("quest-incidental-boss")
                if boss == incidental_boss(
                    fresh, fresh_items, check_hud_state(fresh), objective[1],
                    protected=bool(enemy or rescue_combat),
                ) and retreat(client, approach, directory, title, objective[1], boss, evidence):
                    registered_step = None
                    approach = None
                    f, items = rows()
                    continue
        if enemy or rescue_combat:
            target_visible = bool(
                enemy
                and any(
                    enemy in t and 320 < x < 1150 and 75 < y < 480
                    for t, (x, y) in items
                )
            )
            explicitly_hostile = objective[1].endswith("作战") or objective[
                1
            ].startswith(("击败", "打败"))
            fight = (
                hud["in_combat"] or (explicitly_hostile and target_visible)
            ) and not (hud["confirm_dialog"] or hud["loading"])
            if fight:
                if combat_start is None:
                    combat_start = time.monotonic()
                    _, _, p = capture("quest-battle-start")
                    state["quest_battle"] = {
                        "objective": objective[0],
                        "start": str(p),
                        "bursts": 0,
                    }
                if time.monotonic() - combat_start > 90:
                    _, _, p = capture("quest-battle-review")
                    raise RuntimeError(
                        "Quest battle still active after the observed combat interval; see "
                        + str(p)
                    )
                if ready_for_field_action(client, f):
                    for _ in range(3):
                        if not world(client.frame()):
                            break
                        client.click((960, 540))
                        time.sleep(0.18)
                    if hud["in_combat"] and world(client.frame()):
                        client.key("e")
                    state["quest_battle"]["bursts"] += 1
                f, items = rows()
                continue
        elif combat_start is not None:
            _, _, p = capture("quest-battle-exit")
            state["quest_battle"]["observed_after"] = str(p)
            combat_start = None
        if any(
            hud[k]
            for k in ("in_combat", "hazard_vignette", "loading", "confirm_dialog")
        ):
            break
        if title and objective:
            region=state.get("journal_instructions",{}).get(title,{}).get("map_id")
            key=title+"/"+objective[1]+"/"+str(region)
            route=state.get("field_range_routes",{}).get(key,{})
            if (route.get("coarse_finished") and not route.get("ground_handoff") and
                    hud.get("is_flying") and icon_marker and icon_marker[0]<=25):
                client.quest_landing_due=True
                if not finish_quest_landing(client,descent_attempts,(title,objective)):
                    raise QuestNavigationBlocked("Ground handoff after rendezvous transit was not verified")
                f,items,path=capture("quest-marker-on-foot")
                route["ground_handoff"]=str(path)
                state["quest_landing_evidence"]=str(path)
                continue
            if route.get("landing") and route.get("approach_xy") and not route.get("coarse_finished"):
                from .navigation import QuestApproach
                from azur_flight_scan import SCENES as FIELD_SCENES
                from azur_map import Atlas,NAV
                if coarse_approach is None or coarse_approach.proof["goal"]!=objective[1]:
                    scene=FIELD_SCENES[region]
                    info={"reference_px":route["landing"]["position"],"target_px":route["approach_xy"],
                          "title":title,"goal":objective[1]}
                    coarse_approach=QuestApproach((Atlas(NAV,region),scene.atlas_size/(scene.east-scene.west),info),
                                                  directory/"quest-range-approach.jsonl")
                    coarse_approach.travel_checked=True
                if not (icon_marker and icon_marker[0]<=18):
                    flight=bool(hud.get("is_flying"))
                    status=coarse_approach.advance(client,f,flight)
                    if status is NavigationResult.MOVING and (coarse_approach.distance_to_goal is None or coarse_approach.distance_to_goal>12):
                        f,items=rows()
                        continue
                # Range geometry is only a transit hint. Never publish 'at pin'
                # or send an interaction until the game supplies the actual goal.
                if hud.get("is_flying"):
                    client.quest_landing_due=True
                    if not finish_quest_landing(client,descent_attempts,(title,objective)):
                        raise QuestNavigationBlocked("Ground handoff after rendezvous transit was not verified")
                    f,items,path=capture("quest-marker-on-foot")
                    route["ground_handoff"]=str(path)
                    state["quest_landing_evidence"]=str(path)
                else:
                    f,items=rows()
                route["coarse_finished"]=True
                continue
        if title and objective and registered_step != (title, objective):
            from .navigation import QuestApproach, recorded_target

            registered_step = (title, objective)
            registered = recorded_target(
                directory, title, objective[1], state.get("quest_transfers", [])
            )
            approach = None
            if registered:
                trace = directory / (
                    "quest-map-approach-" + time.strftime("%Y%m%d-%H%M%S") + ".jsonl"
                )
                approach = QuestApproach(registered, trace)
                state["quest_map_approach"] = str(trace)
                print(
                    json.dumps(
                        {
                            "event": "registered_quest_pin",
                            "target": registered[2]["target_px"],
                            "range_m": registered[2]["projected_m"],
                            "trace": str(trace),
                        }
                    ),
                    flush=True,
                )
        if (
            approach
            and title
            and objective
            and (
                not marker
                or (
                    not following and (
                        marker[0] > 14 or hud.get("is_flying", False)
                    )
                )
                or (not approach.travel_checked and marker[0] > QUEST_TELEPORT_DISTANCE_M)
            )
            and registered_step == (title, objective)
        ):
            controls = "".join(
                t for t, (xx, yy) in items if xx > 990 and 310 < yy < 575
            )
            flying = bool(hud.get("is_flying") or ("退出骑乘" in controls and "高度" in controls))
            if flying:
                client.quest_landing_due = True
            use_marker = flying and icon_marker and not approach.via and not following
            if use_marker and quest_marker_turn(icon_marker[1]):
                note_navigation_progress(state, title, objective[1], icon_marker[0])
                marker_turn_attempts += 1
                if marker_turn_attempts >= 6:
                    raise QuestNavigationBlocked("Could not center the pinned quest icon")
                client.check()
                if not client.backend.turn_camera(
                    quest_marker_turn(icon_marker[1]), 0, gw=client.window
                ):
                    raise RuntimeError("Quest marker turn was not delivered")
                time.sleep(0.35)
                f, items = rows()
                continue
            marker_turn_attempts = 0
            status = approach.advance(client, f, flying, facing_marker=bool(use_marker))
            note_navigation_progress(state, title, objective[1], approach.distance_to_goal)
            journal_goal = state.get("journal_instructions", {}).get(title, {})
            if (
                approach.distance_to_goal is not None
                and approach.distance_to_goal < 15
                and journal_goal.get("hours")
                and journal_goal["goal"] == objective[1]
                and registered_step not in checked_time_at_pin
                and status in (NavigationResult.MOVING, NavigationResult.ARRIVED)
            ):
                if not ready_for_field_action(client, f):
                    f, items = rows()
                    continue
                checked_time_at_pin.add(registered_step)
                state.setdefault("arrival_clock_checks", {})[title] = (
                    advance_quest_time(client, ocr, directory, journal_goal["display"])
                )
                f, items = rows()
                continue
            if status is NavigationResult.TARGET_LOST and not marker:
                raise QuestNavigationBlocked("No registered position or quest marker")
            if status is NavigationResult.MOVING:
                time.sleep(0.45)
                f, items = rows()
                continue
            if status is NavigationResult.ENCOUNTER:
                raise QuestNavigationBlocked("Encounter interrupted the approach before arrival")
            if status in (NavigationResult.ABOVE_TARGET, NavigationResult.ARRIVED):
                if status is NavigationResult.ABOVE_TARGET:
                    action = descend_at_quest(client, descent_attempts, registered_step)
                    if action:
                        time.sleep(1.0)
                        f, items, _ = capture("quest-pin-" + action)
                        continue
                if not ready_for_field_action(client, f):
                    f, items = rows()
                    continue
                state["quest_at_pin"] = str(capture("quest-at-pin", (f, items))[2])
                if registered_step not in checked_at_pin and objective:
                    from azur_navigation import face_puzzle

                    checked_at_pin.add(registered_step)
                    client.check()
                    ground_search = any(
                        v in objective[1] for v in ("调查", "查看", "观察", "拾取")
                    )
                    if ground_search:
                        client.key("tab")
                        time.sleep(0.5)
                        f = client.frame()
                    pitch = 130 if ground_search or "上药" in objective[1] else 0
                    if pitch and not client.backend.turn_camera(
                        0, pitch, gw=client.window
                    ):
                        raise RuntimeError(
                            "Could not look at the ground near the quest pin"
                        )

                    def current_prompt(image):
                        result = read_interact_prompt(image, objective[1], at_pin=True)
                        return result["has_interact_f"] and quest_interaction(
                            objective[1], result["primary"], at_pin=True
                        )

                    try:
                        found_prompt = face_puzzle(
                            client, client.frame(), current_prompt, settle=settle_quest_field
                        )
                    except StoryAtPin as story:
                        f = story.frame
                        items = labels(f, (0, 0, 1280, 695), ocr)
                        continue
                    if found_prompt:
                        f, items, path = capture("quest-interaction-at-pin")
                        continue
                    if approach.inspect_area():
                        f, items, path = capture("quest-survey-near-pin")
                        continue
                    if pitch:
                        client.check()
                        client.backend.turn_camera(0, -pitch, gw=client.window)
                    f, items = rows()
                approach = None
            elif status in (NavigationResult.BLOCKED, NavigationResult.SEARCHED):
                approach = None
        if not marker:
            from azur_map import Atlas, NAV
            from azur_navigation import travel, travel_to_node, WaypointUnavailable

            maps = json.loads((NAV / "maps.json").read_text("utf-8-sig"))["Maps"]
            destination = quest_waypoint(tracker, maps)
            transfers = state.setdefault("quest_transfers", [])
            transfer_goal = (
                title + "/" + str(objective[0] or objective[1])
                if title and objective
                else tracker
            )
            if destination and not any(
                row["objective"] == transfer_goal
                and row.get("requested_node", row["node"]) == destination[1]["Name"]
                for row in transfers
            ):
                key, node = destination
                atlas = Atlas(NAV, key)
                try:
                    transfer = travel_to_node(client, atlas, node)
                except WaypointUnavailable:
                    field(client)
                    transfer = travel(
                        client,
                        atlas,
                        (node["LandingX"], node["LandingY"]),
                        exclude=node["Name"],
                    )
                transfer["requested_node"] = node["Name"]
                transfers.append({"objective": transfer_goal, "map": key, **transfer})
                atomic_json(directory / "quest-transfers.json", transfers)
                print(
                    json.dumps(
                        {
                            "event": "quest_transfer",
                            "node": transfer["node"],
                            "requested_node": node["Name"],
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
                field(client)
                time.sleep(0.8)
                f, items = rows()
                continue
            if live_mark:
                possible = [
                    m for m in world_ranges(items) if abs(m[0] - live_mark[0]) <= 15
                ]
                if len(possible) == 1:
                    live_mark = possible[0]
                    marker = live_mark[:2]
            if (
                not marker
                and title
                and not world_ranges(items)
                and identity not in camera_searches
            ):
                camera_searches.add(identity)
                for _ in range(4):
                    client.check()
                    if not client.backend.turn_camera(
                        520, 0, steps=15, gw=client.window
                    ):
                        raise RuntimeError("Camera sweep was not delivered")
                    time.sleep(0.4)
                    f, items = rows()
                    if not world(f) or world_ranges(items):
                        break
                if not world(f):
                    continue
                if world_quest_marker(f,items,title,world_ranges(items)):
                    continue  # Process the newly exposed named marker before asking for a selection.
            if not marker and title and not following and identity not in compared:
                compared.add(identity)
                live_mark = reuse_proven_mark(title, identity[1], f, items)
                if live_mark is None:
                    live_mark, f, items = identify_mark(title, identity[1])
                    if objective:
                        from .navigation import QuestApproach, recorded_target

                        registered = recorded_target(
                            directory,
                            title,
                            objective[1],
                            state.get("quest_transfers", []),
                        )
                        if registered:
                            trace = directory / (
                                "quest-map-approach-"
                                + time.strftime("%Y%m%d-%H%M%S")
                                + ".jsonl"
                            )
                            approach = QuestApproach(registered, trace)
                            registered_step = (title, objective)
                            state["quest_map_approach"] = str(trace)
                            print(
                                json.dumps(
                                    {
                                        "event": "registered_quest_pin",
                                        "target": registered[2]["target_px"],
                                        "basis": registered[2]["basis"],
                                        "trace": str(trace),
                                    }
                                ),
                                flush=True,
                            )
                            continue
                if live_mark:
                    marker = live_mark[:2]
            if not marker:
                if not title:
                    break
                f, items, path = select_observed(
                    "quest-field-review",
                    "Current quest needs a world marker or an interaction",
                    registered if registered_step == (title, objective) else None,
                )
                continue
        distance, x = marker
        rendezvous = bool(following and icon_marker and distance>25 and
                          not any(re.sub(r"^(跟随|追上|追逐|护送|押送)","",objective[1]) == t
                                  and 320<px<1150 and 75<py<600 for t,(px,py) in items))
        if title and objective:
            note_navigation_progress(state, title, objective[1], distance)
        with travel_log.open("a", encoding="utf8") as trace:
            trace.write(
                json.dumps(
                    {
                        "at": time.time(),
                        "title": title,
                        "objective": objective,
                        "range_m": distance,
                        "screen_x": round(x, 1),
                        "previous_forward_range_m": previous,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        state["last_quest_marker_path"] = str(travel_log)
        # A remote escort marker is a rendezvous, not an actor already walking
        # beside us. Only use the glyph matched to the selected journal title.
        if title and objective and icon_marker and not hud["in_combat"]:
            leg = (title, objective)
            region = state.get("journal_instructions",{}).get(title,{}).get("map_id")
            if region and distance>QUEST_TELEPORT_DISTANCE_M and not approach:
                from .navigation import observe_range_route
                routes=state.setdefault("field_range_routes",{})
                key=title+"/"+objective[1]+"/"+region
                route=routes.setdefault(key,{})
                if observe_range_route(client,f,region,route,distance):
                    atomic_json(directory/"state.json",state)
                    previous=None
                    f,items,path=capture("quest-range-waypoint")
                    continue
            if (leg not in attempted_marker_flight and not hud.get("is_flying") and
                    (distance > QUEST_TELEPORT_DISTANCE_M or rendezvous or (stalls >= 2 and distance > 12 and not following))):
                attempted_marker_flight.add(leg)
                if takeoff(client, f):
                    client.quest_landing_due = True
                    climb(client, 2.0)
                    previous = None
                    stalls = 0
                    f, items, path = capture("quest-marker-takeoff")
                    continue
        if title and objective and distance<=(25 if following else 9) and hud.get("is_flying") and not hud["in_combat"]:
            leg=(title,objective)
            client.quest_landing_due=True
            if not finish_quest_landing(client,descent_attempts,leg):
                raise QuestNavigationBlocked("Near quest marker: landing not verified")
            f, items, path=capture("quest-marker-on-foot")
            state["quest_landing_evidence"]=str(path)
            continue
        if distance < 4:
            if following:
                angle=quest_marker_turn(x)
                if angle:
                    client.check()
                    if not client.backend.turn_camera(angle,0,gw=client.window):
                        raise RuntimeError("Could not face the followed actor")
                    f,items=rows()
                    continue
                if distance>1 and close_follow_steps<3:
                    client.check()
                    if not client.backend.hold_keys(["w"],min(.35,distance/9),gw=client.window):
                        raise RuntimeError("Final escort step was not delivered")
                    close_follow_steps+=1
                    f,items=rows()
                    continue
                close_follow_since = close_follow_since or time.monotonic()
                if time.monotonic() - close_follow_since < 8:
                    time.sleep(0.35)
                    f, items = rows()
                    continue
                f, items, path = select_observed(
                    "quest-field-review",
                    "The followed actor is nearby; check its next movement or prompt",
                )
                close_follow_since = None
                continue
            controls = "".join(
                t for t, (xx, yy) in items if xx > 990 and 310 < yy < 575
            )
            if "退出骑乘" in controls and "高度" in controls:
                action = descend_at_quest(client, descent_attempts, (title, objective))
                if action:
                    time.sleep(1.0)
                    f, items, path = capture("quest-arrival-" + action)
                    continue
            if title and (distance <= 1 or (distance <= 3 and stalls >= 2)):
                if not ready_for_field_action(client, f):
                    f, items = rows()
                    continue
                f, items, path = select_observed(
                    "quest-field-review",
                    "Arrived at the range marker; inspect the current quest action",
                    registered if registered_step == (title, objective) else None,
                )
                continue
            if not title:
                break
        close_follow_since = None
        close_follow_steps = 0
        if previous is not None:
            moved_with_guide = False
            if following and previous_forward_frame is not None:
                from azur_navigation import minimap_translation

                shift = minimap_translation(previous_forward_frame, f)
                moved_with_guide = bool(
                    shift is not None
                    and math.hypot(*shift[0]) >= 1
                    and distance <= previous + 3
                )
            stalls = stalls + 1 if distance >= previous and not moved_with_guide else 0
            previous = None
            previous_forward_frame = None
            controls = "".join(
                t for t, (xx, yy) in items if xx > 990 and 310 < yy < 575
            )
            climb_seconds = (
                flight_climb_seconds(stalls)
                if (not following or rendezvous) and distance >= 4 and "退出骑乘" in controls and "高度" in controls
                else None
            )
            if climb_seconds is not None:
                if not climb(client, climb_seconds):
                    f, items = rows()
                    continue
                time.sleep(0.45)
                f, items, path = capture("quest-flight-recovery")
                continue
            from .navigation import ground_recovery
            if icon_marker and not following and ground_recovery(client, f, stalls, distance):
                previous = distance
                time.sleep(0.5)
                f, items, path = capture("quest-near-marker-step")
                continue
            if stalls >= 5:
                break
        client.check()
        turn = quest_marker_turn(x)
        if turn:
            steered += 1
            if steered > 5:
                break
            if not client.backend.turn_camera(
                turn, 0, gw=client.window
            ):
                raise RuntimeError("Quest marker turn did not arrive")
        else:
            steered = 0
            pulse = min(.85, distance/15) if distance > 10 else max(.12, (distance-1)/13)
            if icon_marker and hud.get("is_flying"):
                pulse = min(2.2, max(.16, (distance-5)/24))
            if not client.backend.hold_keys(["w"],pulse,gw=client.window):
                raise RuntimeError("Quest navigation key did not arrive")
            previous = distance
            previous_forward_frame = f if following else None
        time.sleep(0.35)
        f, items = rows()
    if not quest_field(f) and state.get("selected_side_quest"):
        f, items = story_transition(f, items, state["selected_side_quest"])
        if quest_field(f):
            _, _, p = capture("quest-returned-to-field")
            state["quest_transition_evidence"] = str(p)
            return "progress"
    _, _, p = capture("quest-unresolved")
    title = state.get("selected_side_quest")
    if title:
        state.setdefault("quest_holds", {}).setdefault(title, []).append(
            {
                "step": last_objective[0] if last_objective else None,
                "goal": last_objective[1]
                if last_objective
                else state.get("quest_tracker"),
                "evidence": str(p),
            }
        )
    error = QuestNavigationBlocked if quest_field(f) and title and last_objective else RuntimeError
    raise error("Tracked side quest needs an identifiable marker or action; see " + str(p))
