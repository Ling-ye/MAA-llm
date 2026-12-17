"""Time-limited supervised Arknights event. Public defaults never grant permission."""
import datetime as dt
import json

from project_paths import config_path

START = "2026-12-16T04:00:00+08:00"
END = "2026-12-26T03:59:00+08:00"
EVENT = "未许之地复刻"


def rerun_plan(now=None, profile=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    if profile is None:
        path = config_path("ark-rerun.json")
        profile = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    if not isinstance(profile, dict) or profile.get("enabled") is not True:
        return {"status": "disabled"}
    if profile.get("event") != EVENT or profile.get("stage") != "UR-6":
        return {"status": "unsupported"}
    if not dt.datetime.fromisoformat(START) <= now < dt.datetime.fromisoformat(END):
        return {"status": "outside_battle_window"}
    return {"status": "review_required", "event": EVENT, "stage": "UR-6",
            "material": "聚酸酯组", "battle_starts_at": START, "battle_ends_at": END,
            "sanity_per_run": 21, "item": "sanity-event-stage", "natural_only": True,
            "mode": "native-auto-deploy", "refill_or_retry": False}


def check_scheduled_batch(facts, now):
    plan = rerun_plan(now)
    keys = ("event", "stage", "battle_starts_at", "battle_ends_at", "sanity_per_run", "mode")
    if plan["status"] != "review_required" or any(facts.get(k) != plan[k] for k in keys):
        raise ValueError("Scheduled rerun closed, disabled or mismatched")
    if facts.get("refill_or_retry") is not False:
        raise ValueError("Natural sanity only")
    limit = facts.get("reviewed_batch_limit")
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("Review the current in-game batch limit")
    if facts["planned_runs"] != min(limit, facts["natural_sanity_before"] // plan["sanity_per_run"]):
        raise ValueError("Review the natural sanity and batch size")
