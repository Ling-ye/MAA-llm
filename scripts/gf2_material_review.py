"""Audit failed material reservations without changing their original journals."""
import argparse
import datetime as dt
import json
import re

from gf2_zero_stamina import daily_material_scope, destiny_scope, scope_key, key_format
from supervised_evidence import contained, need, save, seal, sha, stamp, verify_record_evidence
from runner import exclusive_lock, read_json


def review_path(root, item):
    need(key_format(item), "Invalid activity key")
    return contained(root, "state/mumu/gf2/activities/" + item + ".no-submit.json")


def failed_recognition(log, sent, observed, units):
    """Require one complete native task, failing recognition before the click node runs."""
    cn = dt.timezone(dt.timedelta(hours=8))
    events = []
    workers = set()
    specs = []
    for line in log.splitlines():
        match = re.match(r"^\[([0-9 .:-]+)\]\[\w+\]\[Px(\d+)\]", line)
        if not match:
            continue
        when = dt.datetime.fromisoformat(match[1]).replace(tzinfo=cn)
        if not sent <= when <= observed:
            continue
        if "[MaaTaskerPostTask]" in line and "[entry=DotGF2Guarded]" in line and "[pipeline_override=" in line:
            specs.append(json.JSONDecoder().raw_decode(line.split("[pipeline_override=",1)[1])[0])
            workers.add(match[2])
        if "!!!OnEventNotify!!!" not in line:
            continue
        msg = line.split("[msg=",1)[1].split("]",1)[0]
        detail = json.JSONDecoder().raw_decode(line.split("[details=",1)[1])[0]
        if msg.startswith("Controller.") and "click" in line.lower():
            raise ValueError("controller click in task window")
        if detail.get("entry") == "DotGF2Guarded" or detail.get("name") in ("DotGF2Guarded","SubmitReviewedDailyItem"):
            events.append((msg,detail))
            workers.add(match[2])
    need(len(workers) == len(specs) == 1 and len(events) >= 5, "Missing or ambiguous native trace")
    target = specs[0]["SubmitReviewedDailyItem"]
    expected = ["^自律准备$","^自律作战次数$",f"^{units}$","^消耗$",f"^{units}$","^取消$","^确认$"]
    need(specs[0]["DotGF2Guarded"]["next"] == ["SubmitReviewedDailyItem"] and target["action"] == "Click"
         and [node["expected"][0] for node in target["all_of"]] == expected, "Unrelated material task")
    tasks = [(msg,d) for msg,d in events if msg.startswith("Tasker.Task.")]
    need([m for m,_ in tasks] == ["Tasker.Task.Starting","Tasker.Task.Failed"]
         and tasks[0][1] == tasks[1][1] and {d["task_id"] for _,d in events} == {tasks[0][1]["task_id"]},
         "Missing native failure or task mismatch")
    actions = [(m,d) for m,d in events if m.startswith("Node.Action.")]
    need([m for m,_ in actions] == ["Node.Action.Starting","Node.Action.Succeeded"]
         and all(d["name"] == "DotGF2Guarded" for _,d in actions)
         and actions[1][1]["action_details"]["action"] == "DoNothing", "Action not excluded")
    checks = [m for m,d in events if d.get("name") == "SubmitReviewedDailyItem"]
    need(checks and checks == ["Node.Recognition.Starting","Node.Recognition.Failed"] * (len(checks)//2)
         and any(m == "Node.PipelineNode.Failed" for m,_ in events), "Not an exclusive recognition failure")


def validate(root, item, now, original, data):
    from mumu_daily import game_day, PACKAGES, VERSIONS
    need(original["status"] == "unknown" and original["game"] == "gf2" and original["item"] == item
         and original == seal(original) and data == seal(data)
         and data["original"] == original["integrity_sha256"], "Review binding changed")
    before = original["before"]
    facts = before["facts"]
    day = before["day"]
    native = facts["activity_scope"] == destiny_scope(day)
    scope = destiny_scope(day) if native else daily_material_scope(day)
    identity = before["guest_identity"]
    need(scope_key(scope) == item and facts["activity_scope"] == scope and (native or day < game_day(now))
         and game_day(stamp(before["at"])) == day and game_day(stamp(original["finished_at"])) == day
         and before["package"] == identity["package"] == PACKAGES["gf2"]
         and before["maa_version"] == VERSIONS["gf2"] and identity["game"] == "gf2",
         "Not an eligible material review")
    need((native or "game_action_performed=false" in original.get("reason", ""))
         and data["confirmation_still_open"] is True and data["cancelled_without_sweep"] is True
         and type(data["remaining"]) is int and 1 <= data["remaining"] <= 6
         and facts["quota_remaining"] == data["remaining"] == facts["selected_runs"],
         "No explicit pre-submission failure or unchanged ticket evidence")
    latch = contained(root, f"state/guest-steps/gf2-{day}-{item}.json")
    if not native:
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
    if native:
        verify_record_evidence(root, original)
        source = read_json(latch)
        primary = read_json(contained(root,before["guest_proof"]["path"]))
        need(source == seal(source) and data.get("latch") == source["integrity_sha256"] and
             source["status"] == "reserved_no_replay" and source["action"] == "source-material-sweep"
             and source["game"] == "gf2" and source["item"] == item and
             source["probe_sha256"] == primary["integrity_sha256"] and primary == seal(primary)
             and primary["identity"] == identity and primary["frame"]["sha256"] == before["screens"]["primary"]["sha256"]
             and stamp(before["at"]) <= stamp(source["submitted_at"]) < times[0], "Native latch changed")
        trace = contained(root, data["trace"]["path"])
        need(trace == contained(root,f"evidence/guest/{item}-native.log") and data.get("reviewed_native_failure") is True,
             "Native failure log required")
        failed_recognition(trace.read_text(encoding="utf8"),stamp(source["submitted_at"]),times[0],data["remaining"])


def recovery_file(root, item):
    return review_path(root, item).with_name(item + ".lf-recovery.json")


def check_lf_recovery(root, item, now, original, obs):
    from mumu_daily import game_day
    day = game_day(now)
    need(item == scope_key(destiny_scope(day)) and original and not original.get("lf_original")
         and not recovery_file(root, item).exists() and resolved(root, item, now, original),
         "Require today's single LF recognition-only failure and unused recovery")
    old = original["before"]
    facts = obs["facts"]
    need(facts.get("reviewed_no_submit_sha256") == original["integrity_sha256"]
         and facts.get("explicit_recovery_authorized") is True
         and facts["activity_scope"] == old["facts"]["activity_scope"]
         and obs["binding"] == old["binding"] and obs.get("guest_identity")
         and facts["quota_remaining"] == facts["selected_runs"] == old["facts"]["quota_remaining"],
         "Review the original LF ticket count, binding and current authorization")
    need({"primary", "quota", "balance"} <= obs["screens"].keys()
         and all(stamp(original["finished_at"]) < stamp(s["captured_at"]) <= now
                 for s in obs["screens"].values()), "Fresh LF review required")
    need(not contained(root, f"state/guest-steps/gf2-{day}-{item}-lf-recovery.json").exists(),
         "LF recovery action already exists")


def resolved(root, item, now, record):
    if not record or record.get("lf_original") or record["status"] != "unknown" or not key_format(item):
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
    p.add_argument("--reviewed-native-failure", action="store_true",
                   help="LF only: require the archived pre-click failure trace and original latch")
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
        if a.reviewed_native_failure:
            day = original["before"]["day"]
            need(a.item == scope_key(destiny_scope(day)), "Not an LF receipt")
            latch = read_json(contained(root, f"state/guest-steps/gf2-{day}-{a.item}.json"))
            data = seal({**data,"reviewed_native_failure":True,"latch":latch["integrity_sha256"],
                         "trace":ref(f"evidence/guest/{a.item}-native.log")})
        validate(root, a.item, now, original, data)
        if a.record:
            require_execution("gf2")
            need(not (root/"STOP").exists(), "STOP exists")
            save(review_path(root, a.item), data, exclusive=True)
        print("recorded_no_submission" if a.record else "preview_no_submission")


if __name__ == "__main__":
    main()
