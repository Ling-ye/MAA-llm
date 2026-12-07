"""Attribute a live achievement banner to its explicitly named side quest."""

from functools import cache
import json
import time

from runner import atomic_json
from .resources import catalog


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
