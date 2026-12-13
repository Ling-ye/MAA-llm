"""Attribute quest progress, interactions and completion to their own evidence."""

from functools import cache
import json
import re
import time

from runner import atomic_json
from .resources import catalog


def centered_completion(rows, title):
    """The small top banner has decorative lines on both sides of 已完成."""
    if not title:
        return False
    clean = str.maketrans("", "", "「」『』，,")
    names = [(x, y) for text, (x, y) in rows
             if text.translate(clean) == title.translate(clean) and 490 < x < 790 and 47 < y < 86]
    if len(names) == 1:
        tx, ty = names[0]
        if any(abs(x - tx) < 45 and 15 < y - ty < 45
               and re.fullmatch(r"[-—一]*已完成[-—一]*", text)
               for text, (x, y) in rows):
            return True
    marks = [pt for text, pt in rows if text in ("任务完成", "支线任务完成", "任务已完成")]
    return any(text == title and x > 320 and
               any(abs(x - u) < 235 and abs(y - v) < 105 for u, v in marks)
               for text, (x, y) in rows)


def empty_journal_page(tabs, rows, entries):
    """An empty list is evidence about this category, not any individual reward."""
    messages = {"暂无该类型的任务", "暂无任务", "当前暂无任务", "所有任务已完成", "暂无未完成任务"}
    return bool(tabs and tabs[0] == "长路余音" and not entries
                and any(text in messages and 465 < x < 815 and 280 < y < 430
                        for text, (x, y) in rows)
                and not any(130 < x < 471 and 68 < y < 575 for _, (x, y) in rows))


def pending_effects(state):
    return bool(state.get("pending_quest_interaction") or state.get("pending_quest_travel")
                or any(row.get("status") == "pending" for row in state.get("quest_handovers", [])))


def waypoint_observer(path, state):
    """Persist each waypoint submission and its verified landing, including retreat routes."""
    def record(node, position=None):
        if position is None:
            if pending_effects(state):
                raise RuntimeError("Cannot travel with an unresolved quest input")
            state["pending_quest_travel"] = {
                "quest": state.get("selected_side_quest"), "node": node, "at": time.time(),
            }
        else:
            pending = state.get("pending_quest_travel", {})
            if pending.get("node") != node:
                raise RuntimeError("Unexpected quest landing")
            state.setdefault("quest_landings", []).append(dict(pending, position=position))
            state.pop("pending_quest_travel")
        atomic_json(path, state)
    return record


def reconcile_effects(state, title, goal, source):
    """Only a new objective on this quest or its named completion can settle F and delivery."""
    def advanced(row):
        return row.get("quest") == title and (goal == "已完成" or
                                              (row.get("goal") and row["goal"] != goal))

    pending = state.get("pending_quest_interaction")
    if pending and advanced(pending):
        state.setdefault("quest_interactions", []).append(
            dict(pending, after_goal=goal, after_evidence=str(source)))
        state.pop("pending_quest_interaction")
    for row in state.get("quest_handovers", []):
        if row.get("status") == "pending" and advanced(row):
            row.update(status="verified", after_goal=goal, after_evidence=str(source))


def observe_goal(state, objective, evidence):
    history = state.setdefault("witnessed_quest_steps", [])
    run = state["quest_run_id"]
    previous = next(
        (
            entry
            for entry in reversed(history)
            if entry.get("run") == run and entry["title"] == objective["title"]
        ),
        None,
    )
    if previous and previous["goal"] == objective["goal"]:
        return None
    current = dict(objective, evidence=str(evidence), at=time.time(), run=run)
    history.append(current)
    if not previous:
        return None
    change = {
        "event": "quest_advanced",
        "title": current["title"],
        "run": run,
        "before": previous["goal"],
        "after": current["goal"],
        "before_evidence": previous["evidence"],
        "after_evidence": current["evidence"],
    }
    state.setdefault("quest_transitions", []).append(change)
    return change


@cache
def achievements():
    path = catalog("side-quest-achievements.json")
    return json.loads(path.read_text("utf8"))["achievements"] if path.is_file() else {}


def achieved(rows):
    headers = [pt for text, pt in rows if text in ("获得成就", "成就达成", "达成成就")]
    return [
        dict(achievements()[text], achievement=text)
        for text, (x, y) in rows
        if text in achievements()
        and any(abs(x - hx) < 190 and 4 < y - hy < 55 for hx, hy in headers)
    ]


def save(directory, record, source):
    path = directory / ("verified-quest-" + str(record["quest_id"]) + ".json")
    if not path.exists():
        atomic_json(
            path,
            dict(
                record,
                status="verified",
                evidence=str(source),
                basis="account_achievement_banner",
            ),
        )
    return str(path)
