"""Recover one dorm reward attempt whose native trace proves no click."""

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from maa_source import PINS
from supervised_evidence import (
    contained,
    need,
    save,
    seal,
    sha,
    stamp,
    verify_record_evidence,
)

CHINA = timezone(timedelta(hours=8))
ENTRY = "DotGF2Guarded"
DORM_NODE = "DotGF2dorm"
EVENT = re.compile(
    r"^\[([^]]+)\]\[[^]]+\]\[Px(\d+)\].*?\[msg=([^]]+)\] \[details=(\{.*\})\]"
)


def failed_dorm_trace(lines, reserved_at):
    """Return a unique complete recognition-only task near the original reservation."""
    batches = {}
    earliest = reserved_at.astimezone(CHINA)
    latest = earliest + timedelta(seconds=15)
    for line in lines:
        if "[msg=" not in line:
            continue
        match = EVENT.search(line)
        if not match:
            continue
        when = datetime.strptime(match[1], "%Y-%m-%d %H:%M:%S.%f").replace(tzinfo=CHINA)
        if when < earliest or when > latest:
            continue
        data = json.loads(match[4])
        event = match[3]
        if "task_id" in data:
            key = (int(match[2]), data["task_id"])
            batches.setdefault(key, []).append((event, data, line.rstrip()))
    candidates = []
    for (pid, task_id), events in batches.items():
        names = [name for name, _, _ in events]
        terminal = [
            (event, row) for event, row, _ in events if event.startswith("Tasker.Task.")
        ]
        if not any(
            event == "Node.Recognition.Failed" and row.get("name") == DORM_NODE
            for event, row, _ in events
        ):
            continue
        if (
            type(task_id) is not int
            or task_id <= 0
            or names[0] != "Tasker.Task.Starting"
            or names[-1] != "Tasker.Task.Failed"
            or [event for event, _ in terminal]
            != ["Tasker.Task.Starting", "Tasker.Task.Failed"]
            or terminal[0][1].get("entry") != ENTRY
            or terminal[1][1] != terminal[0][1]
        ):
            return None
        actions = [
            (event, row.get("name"), row.get("action_details", {}).get("action"))
            for event, row, _ in events
            if event.startswith("Node.Action.")
        ]
        if actions != [
            ("Node.Action.Starting", ENTRY, None),
            ("Node.Action.Succeeded", ENTRY, "DoNothing"),
        ]:
            return None
        candidates.append((pid, task_id, [line for _, _, line in events]))
    return candidates[0] if len(candidates) == 1 else None


def same_dorm_guest(original, current):
    """An unchanged dedicated guest can reboot after a proven zero-click attempt."""
    return all(
        original.get(key) is not None and original[key] == current.get(key)
        for key in ("game", "package", "serial", "vm_index")
    )


def original_failed_reward(root, path, original):
    return (
        path.name == "dorm-guarded.json"
        and seal(original) == original
        and original.get("phase") == "dorm"
        and original.get("game_day") == path.parent.name
        and original.get("source_commit") == PINS["gf2"][2]
        and original.get("status") == "effect_unverified"
        and original.get("do_not_retry") is True
        and original.get("reason") == "MaaFramework task failed"
        and original.get("game_action_performed") is None
        and not original.get("task_id")
        and original.get("before", {}).get("state") == "ready"
        and contained(root, original["before_image"]["path"]).parent
        == path.parent / "dorm-guarded-evidence"
    )


def verified_dorm_no_submission(root, path, original):
    sidecar = path.with_name("dorm-no-submit.json")
    if path.name != "dorm-guarded.json" or not sidecar.is_file():
        return False
    record = json.loads(sidecar.read_text("utf8"))
    need(
        original_failed_reward(root, path, original)
        and seal(record) == record
        and record.get("status") == "verified_dorm_no_submission"
        and record.get("original_sha256") == sha(path.read_bytes()),
        "Invalid dorm no-submission recovery",
    )
    verify_record_evidence(root, original)
    verify_record_evidence(root, record)
    trace = contained(root, record["trace"]["path"])
    need(
        trace == path.parent / "dorm-guarded-evidence" / "native-no-submit.log",
        "Dorm trace must be kept with the original attempt",
    )
    verified = failed_dorm_trace(
        trace.read_text("utf8").splitlines(),
        stamp(original["before_image"]["captured_at"]),
    )
    need(
        verified is not None
        and verified[:2] == (record["process_id"], record["task_id"]),
        "Dorm trace does not establish a zero-click task",
    )
    return True


def recover_dorm_no_submission(root, path, *, execute=False):
    """Seal local native evidence without connecting to or acting on a guest."""
    root, path = Path(root).resolve(), Path(path).resolve()
    original = json.loads(path.read_text("utf8"))
    need(
        original_failed_reward(root, path, original),
        "No exact failed dorm reward attempt",
    )
    verify_record_evidence(root, original)
    if verified_dorm_no_submission(root, path, original):
        return json.loads(path.with_name("dorm-no-submit.json").read_text("utf8"))
    source = root / "cache/gf2-native/debug/maafw.log"
    with source.open(encoding="utf8", errors="replace") as lines:
        proof = failed_dorm_trace(lines, stamp(original["before_image"]["captured_at"]))
    need(
        proof is not None,
        "Original complete native dorm trace does not prove zero clicks",
    )
    pid, task_id, events = proof
    result = {
        "status": "verified_dorm_no_submission"
        if execute
        else "preview_dorm_no_submission",
        "game_action_performed": False,
        "process_id": pid,
        "task_id": task_id,
        "original_sha256": sha(path.read_bytes()),
    }
    if execute:
        trace = path.parent / "dorm-guarded-evidence" / "native-no-submit.log"
        payload = ("\n".join(events) + "\n").encode("utf8")
        if trace.exists():
            need(trace.read_bytes() == payload, "Existing dorm recovery trace differs")
        else:
            with trace.open("xb") as file:
                file.write(payload)
        result["trace"] = {
            "path": trace.relative_to(root).as_posix(),
            "sha256": sha(payload),
        }
        save(path.with_name("dorm-no-submit.json"), result, exclusive=True)
    return result
