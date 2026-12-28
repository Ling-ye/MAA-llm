"""Reconcile a supervised cake popup dismissal from archived guest evidence only."""
import argparse
from pathlib import Path

from mumu_guest import load, stop, utcnow
from project_paths import runtime_root, require_execution
from runner import game_day, game_lock
from supervised_evidence import contained, need, save, seal, sha, stamp, verify_record_evidence

ITEM = "tea-cake-earned"


def review_path(root, day):
    return contained(root, f"state/gf2-reviews/{day}/cake.json")


def checked(path):
    row = load(path)
    need(row == seal(row), "Changed supervised receipt")
    return row


def validate_chain(row, latch, last, step, result, probes):
    before = row["before"]
    orig, post, reward, latest, final = probes
    key = orig["integrity_sha256"]
    need(row["status"] == "reserved" and row["game"] == "gf2" and row["item"] == ITEM
         and before["maa_version"] == "v2.8.6" and before["facts"]["price"] == 0
         and before["screens"]["primary"]["sha256"] == orig["frame"]["sha256"]
         and all(p["identity"] == before["guest_identity"] for p in probes), "Different cake guest")
    need(latch["status"] == "reserved_no_replay" and latch["game"] == "gf2"
         and latch["action"] == "tap" and latch["item"] == ITEM and latch["probe_sha256"] == key
         and last == seal(dict(latch, status="captured_unverified", after_probe=last["after_probe"])),
         "Missing original cake submission")
    times = [stamp(p["captured_at"]) for p in probes]
    need(times[0] <= stamp(before["at"]) <= stamp(latch["submitted_at"]) < times[1]
         and times[1] < times[2] < times[3] < times[4] and (times[4]-times[0]).total_seconds() <= 300
         and game_day(times[0]) == row["period"] == game_day(times[-1]), "Invalid cake timeline")
    need(step["status"] == "reserved_no_replay" and step["action"] == "inspect-return-from-tea-loot"
         and 810 <= step["xy"][0] <= 1110 and 908 <= step["xy"][1] <= 982
         and result["status"] == "input_sent_effect_unverified"
         and reward["frame"]["sha256"] == latest["frame"]["sha256"], "Not a stable cake popup")


def build(root, row, reward, now):
    from daily_vision import guest_frame
    from daily_coverage import verify_reward
    from gf2_coverage import cake
    from gf2_calendar import check_event_reward

    before = row["before"]
    check_event_reward(ITEM, before["facts"], stamp(before["at"]))
    folder = contained(root, "state/guest-steps")
    step_file = folder / ("supervised-" + Path(reward).stem + ".json")
    step, result = checked(step_file), checked(step_file.with_suffix(".result"))
    last = checked(folder / "gf2-last.json")
    need(step["probe"] == reward, "Wrong popup")
    refs = [before["guest_proof"]["path"], last["after_probe"], reward, step["latest"], result["probe"]]
    docs = [guest_frame(root, ref, "gf2", now, archive=True) for ref in refs]
    key = docs[0][0]["integrity_sha256"]
    latch_file = folder / (key + ".json")
    need(not (folder / (key + "-dismiss.json")).exists(), "Use original native dismissal")
    validate_chain(row, checked(latch_file), last, step, result, [d for d, _ in docs])
    earned = verify_reward(root, "gf2", "cake", refs[::2], now)["earned"]
    need(earned == before["facts"]["earned"] and cake(docs[0][1])["balance"] == before["facts"]["cake_before"],
         "Cake reservation and observed balance differ")
    files = [step_file, step_file.with_suffix(".result"), latch_file]
    for ref, (doc, _) in zip(refs, docs):
        files.extend([contained(root, ref), contained(root, doc["frame"]["path"])])
    return dict(original=row["integrity_sha256"], status="reviewed_effect", earned=earned,
                last_input=last, evidence=[dict(path=p.relative_to(root).as_posix(), sha256=sha(p.read_bytes()))
                                           for p in files])


def reviewed(root, row):
    path = review_path(root, row["period"])
    if not path.is_file():
        return False
    review = checked(path)
    need(review["original"] == row["integrity_sha256"] and review["status"] == "reviewed_effect"
         and review["earned"] == row["before"]["facts"]["earned"] > 0 and len(review["evidence"]) == 13
         and review["last_input"] == seal(review["last_input"]) and review["last_input"]["item"] == ITEM,
         "Invalid cake review")
    verify_record_evidence(root, review)
    return True


if __name__ == "__main__":
    from mumu_daily import load_record
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reward", required=True)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    root = runtime_root()
    with game_lock(root, "gf2"):
        now = utcnow()
        row = load_record(root, "gf2", ITEM, now)
        need(row and row["status"] == "reserved", "Need the original pending cake order")
        review = build(root, row, args.reward, now)
        if args.record:
            require_execution("gf2")
            stop(root)
            need(game_day(utcnow()) == row["period"], "Day changed")
            path = review_path(root, row["period"])
            path.parent.mkdir(parents=True, exist_ok=True)
            save(path, review, exclusive=True)
        print("observed cake gain", review["earned"], "review recorded", args.record)
