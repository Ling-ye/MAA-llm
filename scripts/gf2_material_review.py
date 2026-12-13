"""Review an expired daily KF-1-5 reservation without changing the original journal."""
import argparse
import datetime as dt

from gf2_zero_stamina import daily_material_scope, scope_key, key_format
from supervised_evidence import contained, need, save, seal, sha, stamp, verify_record_evidence
from runner import exclusive_lock, read_json


def review_path(root, item):
    need(key_format(item), "Invalid activity key")
    return contained(root, "state/mumu/gf2/activities/" + item + ".no-submit.json")


def validate(root, item, now, original, data):
    from mumu_daily import game_day, PACKAGES, VERSIONS
    need(original["status"] == "unknown" and original["game"] == "gf2" and original["item"] == item
         and original == seal(original) and data == seal(data)
         and data["original"] == original["integrity_sha256"], "Review binding changed")
    before = original["before"]
    facts = before["facts"]
    day = before["day"]
    scope = daily_material_scope(day)
    identity = before["guest_identity"]
    need(scope_key(scope) == item and facts["activity_scope"] == scope and day < game_day(now)
         and game_day(stamp(before["at"])) == day and game_day(stamp(original["finished_at"])) == day
         and before["package"] == identity["package"] == PACKAGES["gf2"]
         and before["maa_version"] == VERSIONS["gf2"] and identity["game"] == "gf2",
         "Only a prior game day's exact material attempt may be reviewed")
    need("game_action_performed=false" in original.get("reason", "")
         and data["confirmation_still_open"] is True and data["cancelled_without_sweep"] is True
         and type(data["remaining"]) is int and 1 <= data["remaining"] <= 6
         and facts["quota_remaining"] == data["remaining"] == facts["selected_runs"],
         "No explicit pre-submission failure or unchanged ticket evidence")
    latch = contained(root, f"state/guest-steps/gf2-{day}-{item}.json")
    need(not latch.exists(), "A native material submission already exists")
    verify_record_evidence(root, data)
    times = []
    hashes = {before["screens"]["primary"]["sha256"]}
    for ref in (data["confirmation"], data["returned"]):
        path = contained(root, ref["path"])
        need(path.parent == contained(root, "evidence/guest") and path.suffix == ".json",
             "Use an original guest probe")
        probe = read_json(path)
        need(probe == seal(probe) and probe["identity"] == identity and probe["transport"] == "mumu-adb"
             and probe["frame"]["sha256"] not in hashes,
             "Different guest or reused pre-submission evidence")
        need("navigation_anchor" not in probe and
             contained(root, probe["frame"]["path"]) == path.with_suffix(".png"),
             "Expected a full-frame guest screenshot paired with the probe")
        hashes.add(probe["frame"]["sha256"])
        verify_record_evidence(root, probe)
        times.append(stamp(probe["captured_at"]))
    need(stamp(before["at"]) < times[0] <= stamp(original["finished_at"]) < times[1] <= now
         and times[1] - stamp(before["at"]) < dt.timedelta(minutes=5)
         and game_day(times[1]) == day, "Probe chronology mismatch")


def resolved(root, item, now, record):
    if not record or record["status"] != "unknown" or not key_format(item):
        return False
    # A legacy event-wide key can never be cleared by a daily review.
    scope = record.get("before", {}).get("facts", {}).get("activity_scope", {})
    if "game_day" not in scope or scope_key(scope) != item:
        return False
    path = review_path(root, item)
    if not path.is_file():
        return False
    validate(root, item, now, record, read_json(path))
    return True


def main():
    from mumu_daily import load_record
    from project_paths import runtime_root, require_execution
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--item", required=True)
    p.add_argument("--confirmation", required=True)
    p.add_argument("--returned", required=True)
    p.add_argument("--remaining", required=True, type=int)
    p.add_argument("--reviewed-no-submit", action="store_true", required=True)
    p.add_argument("--record", action="store_true")
    a = p.parse_args()
    root = runtime_root()
    def ref(name):
        path = contained(root, name)
        return {"path": name, "sha256": sha(path.read_bytes())}
    with exclusive_lock(root / "state/pipeline.lock"):
        now = dt.datetime.now(dt.timezone.utc)
        original = load_record(root, "gf2", a.item, now)
        data = seal({"original": original["integrity_sha256"], "confirmation": ref(a.confirmation),
                     "returned": ref(a.returned), "remaining": a.remaining, "confirmation_still_open": True,
                     "cancelled_without_sweep": True, "reviewed_at": now.isoformat()})
        validate(root, a.item, now, original, data)
        if a.record:
            require_execution("gf2")
            need(not (root/"STOP").exists(), "STOP exists")
            save(review_path(root, a.item), data, exclusive=True)
        print("recorded_no_submission" if a.record else "preview_no_submission")


if __name__ == "__main__":
    main()
