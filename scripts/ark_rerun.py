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
            "repeat_until_low": profile.get("repeat_until_low") is True,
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


def check_balance(start, finish, elapsed):
    from supervised_evidence import integer, need

    gained = finish.get("natural_recovery", 0)
    after = finish.get("sanity_after")
    need(integer(after) and integer(gained) and 0 <= elapsed and gained <= 1 + int(elapsed // 360)
         and after == start["natural_sanity_before"] - finish["observed_sanity_spent"] + gained,
         "Review measured remaining sanity and natural recovery before another batch")


def begin_batch(previous, obs, now):
    """A new review must reference the last sealed settlement, even after a restart."""
    from supervised_evidence import need, stamp

    facts = obs["facts"]
    enabled = facts.get("scheduled_rerun") is True and rerun_plan(now).get("repeat_until_low") is True
    need(enabled or "prior_batch" not in facts, "Continuous UR-6 is not enabled")
    if not enabled:
        return False
    need(all(stamp(s["captured_at"]) >= dt.datetime.fromisoformat(START) for s in obs["screens"].values()),
         "Battle window evidence predates opening")
    if not previous:
        need("prior_batch" not in facts, "Unexpected prior batch")
        return True
    need(previous["status"] == "verified" and previous.get("continuous") is True and
         previous["integrity_sha256"] == facts.get("prior_batch"), "Need last verified UR-6 receipt")
    batch_summary(previous)
    old, end = previous["before"], previous["after"]
    need(old["binding"] == obs["binding"] and old["facts"]["stage"] == "UR-6" and
         old["facts"].get("scheduled_rerun") is True and old["day"] == obs["day"],
         "Wrong previous UR-6 reservation")
    remaining = end["facts"]["sanity_after"]
    fresh = stamp(obs["screens"]["primary"]["captured_at"])
    gap = (fresh - stamp(end["screens"]["primary"]["captured_at"])).total_seconds()
    need(remaining >= 21 and gap >= 0 and
         all(stamp(end["at"]) < stamp(s["captured_at"]) for s in obs["screens"].values()) and
         0 <= facts["natural_sanity_before"] - remaining <= 1 + int(gap // 360),
         "Previous balance exhausted, changed or stale")
    return True


def batch_summary(record):
    from supervised_evidence import need, seal, stamp

    total = count = spent = 0
    row = record
    while row:
        need(row["status"] == "verified" and row.get("continuous") is True and row == seal(row)
             and row["period"] == record["period"] and row["item"] == "sanity-event-stage"
             and row["game"] == "arknights", "Invalid UR-6 batch")
        start, end = row["before"]["facts"], row["after"]["facts"]
        need(start["stage"] == end["stage"] == "UR-6" and start.get("scheduled_rerun") is True
             and end["completed_runs"] == start["planned_runs"] and
             end["observed_sanity_spent"] == 21 * end["completed_runs"], "Unexpected stage or cost")
        elapsed = stamp(row["after"]["screens"]["primary"]["captured_at"]) - stamp(row["before"]["at"])
        check_balance(start, end, elapsed.total_seconds())
        count += 1
        total += end["completed_runs"]
        spent += end["observed_sanity_spent"]
        history = row["history"]
        need(len(history) <= 1 and start.get("prior_batch") ==
             (history[0]["integrity_sha256"] if history else None), "Broken batch chain")
        row = history[0] if history else None
    after = record["after"]["facts"]["sanity_after"]
    return dict(stage="UR-6", batches=count, completed_runs=total, observed_sanity_spent=spent,
                sanity_after=after, exhausted=after < 21, last_batch=record["integrity_sha256"])
