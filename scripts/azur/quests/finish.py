"""Journal-only recheck and safe exit. Never retarget or replay a quest here."""

import time

from runner import atomic_json, game_day
from azur_session_stages import journal_entries, journal_tabs
from ..daily_tasks import activity_recovery_surface
from ..handoff import close_daily_idle
from ..state import Journal, frame_file, read
from .completion import empty_journal_page, pending_effects
from .vision import labels, quest_ocr


def require_idle_ledger(state):
    if pending_effects(state) or state.get("completed_pending_choice") or state.get("pending_quest_completions"):
        raise ValueError("Reconcile quest inputs and choices before journal-only inspection or close")


def verify_empty(client, directory, state):
    """Use only J, journal footer tabs and Esc, even when new quests appear."""
    from .panel import open_quest_journal

    require_idle_ledger(state)
    ocr = quest_ocr()
    evidence = []
    for _ in range(2):
        if activity_recovery_surface(client.frame()) != "field":
            raise RuntimeError("Quest recheck requires an idle field")
        page = open_quest_journal(client)
        visited = set()
        while True:
            footer = (labels(page, (0, 0, 175, 84), ocr, 2.8)
                      + labels(page, (245, 620, 1050, 687), ocr, 2.8))
            tabs = journal_tabs(page, footer)
            if not tabs:
                raise RuntimeError("Journal footer is not readable")
            name, selected, points = tabs
            if name == "长路余音":
                break
            if selected in visited:
                raise RuntimeError("Journal tab did not change")
            visited.add(selected)
            choices = set(range(len(points))) - visited
            if not choices:
                raise RuntimeError("No visible side quest tab")
            index = state.get("journal_tab_indices", {}).get("长路余音")
            point = points[index if index in choices else min(choices)]
            client.click(tuple(v * 1.5 for v in point))
            time.sleep(1.3)
            page = client.frame()
        rows = labels(page, (0, 0, 1280, 695), ocr)
        path = directory / f"side-quest-recheck-{time.time_ns()}.png"
        frame_file(page, path)
        evidence.append(str(path))
        if not empty_journal_page(tabs, rows, journal_entries(rows, state.get("listed_side_quests", {}))):
            return {"status": "needs_visual_review", "reason": "journal_not_empty_or_unclear", "evidence": evidence}
        client.key("esc")
        client.wait(lambda f: activity_recovery_surface(f) == "field", timeout=15)
    return {"status": "finished", "scope": "current_journal_empty", "evidence": evidence}


def finish_report(client, directory, state, report, close):
    if close and report["status"] == "finished":
        require_idle_ledger(state)
        client.wait(lambda f: activity_recovery_surface(f) == "field", timeout=15)
        if read(directory / "state.json", {}) != state:
            raise RuntimeError("Quest ledger changed before close")
        closed = close_daily_idle(client, Journal("daily-" + game_day()))
        report["window"] = closed
        if closed["status"] != "closed":
            report["status"] = "partial"
    atomic_json(directory / "last-quest-finish.json", report)
    return report
