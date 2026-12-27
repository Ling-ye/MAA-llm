"""Reconcile only the three supervised daily claims rejected before input.

An old unknown is not removed. Its durable input journal and exact guest proof
must establish that no action was armed, and the original stays in history.
"""
import re
from supervised_evidence import contained, need, seal, sha, stamp, save, verify_record_evidence

ITEMS = frozenset(("daily-free-box", "dispatch-production", "squad-daily-supply"))


def check_no_input(root, old, now):
    from mumu_daily import game_day, VERSIONS, PACKAGES
    from mumu_guest import proof, load, guard_replay
    from gf2_tea import check_legacy_step
    from gf2_native import journal_root
    item, day = old["item"], old["period"]
    need(item in ITEMS and old["game"] == "gf2" and old["status"] == "unknown"
         and old == seal(old) and not old.get("history") and day == game_day(now),
         "Not a first same-day rejected daily reservation")
    reason = old.get("reason", "").lower()
    need("pre-input" in reason and "no click sent" in reason and "no replay" in reason or
         "pre-input" in reason and "no click sent" in reason and item == "dispatch-production",
         "Original record does not explicitly document rejection before input")
    b = old["before"]
    need(b["day"] == day and b["maa_version"] == VERSIONS["gf2"] and
         b["package"] == PACKAGES["gf2"] and stamp(b["at"]) <= stamp(old["finished_at"]) <= now,
         "Original reservation identity or time changed")
    ref = contained(root, b["guest_proof"]["path"])
    doc = proof(root, b["guest_proof"]["path"], "gf2", b["binding"], stamp(b["at"]))
    need(sha(ref.read_bytes()) == b["guest_proof"]["sha256"] and
         doc["identity"] == b["guest_identity"] and not doc.get("navigation_anchor") and
         doc["frame"]["sha256"] == b["screens"]["primary"]["sha256"], "Original probe mismatch")
    verify_record_evidence(root, old)
    digest = doc["integrity_sha256"]
    folder = contained(root, "state/guest-steps")
    need(folder.is_dir(), "Missing original gesture journal")
    need(not (folder/f"gf2-{day}-{item}.json").exists() and
         not (journal_root(root)/day/f"{item}.json").exists() and
         not (journal_root(root)/day/f"{item}-evidence").exists(), "Source or native submission exists")
    current = []
    for path in folder.glob("*.json"):
        if not re.fullmatch(r"[0-9a-f]{64}", path.stem):
            continue
        r = load(path)
        if "probe_sha256" not in r:
            check_legacy_step(root, path, r, day, digest)
            continue
        need(r == seal(r) and r["probe_sha256"] == path.stem,
             "Damaged original gesture journal")
        if r["game"] == "gf2" and game_day(stamp(r["submitted_at"])) == day:
            need(r.get("item") != item and path.stem != digest, "Item submission exists; do not replay")
            current.append(r)
    need(current and any(stamp(r["submitted_at"]) > stamp(old["finished_at"]) for r in current),
         "Missing same-day independent navigation after rejection")
    guard_replay(root)
    return doc


def reconcile(root, old, ref, now, guest):
    from mumu_guest import proof, stop, record_frame
    from gf2_anniversary import home_verified
    original = check_no_input(root, old, now)
    current = proof(root, ref, "gf2", old["before"]["binding"], now)
    need(current["identity"] == original["identity"] == guest.identity() and not current.get("navigation_anchor") and
         stamp(current["captured_at"]) > stamp(old["finished_at"]), "Need fresh original guest proof")
    a = contained(root, current["frame"]["path"]).read_bytes()
    observed = guest.capture()
    need(observed[0] == current["identity"] and home_verified(a) and home_verified(observed[1]),
         "Need two unobstructed original guest home frames")
    stop(root)
    path = contained(root, ref)
    second = record_frame(root, observed)
    second_path = contained(root, second["probe"])
    return {"schema":1,"game":"gf2","item":old["item"],"period":old["period"],
            "status":"reviewed_no_submission","history":[old],"reviewed_at":observed[2].isoformat(),
            "reconciliation":[{"path":path.relative_to(root).as_posix(),"sha256":sha(path.read_bytes())},
                              {"path":second_path.relative_to(root).as_posix(),"sha256":sha(second_path.read_bytes())}]}


def valid_review(root, record):
    need(record["game"] == "gf2" and record["item"] in ITEMS and len(record["history"]) == 1,
         "Invalid zero-input review")
    old=record["history"][0]
    need(old == seal(old) and old["status"]=="unknown" and old["item"]==record["item"] and
         old["period"]==record["period"] and not old.get("history") and
         stamp(old["finished_at"]) < stamp(record["reviewed_at"]), "Invalid original no-input reservation")
    from mumu_guest import load
    verify_record_evidence(root, record)
    need(len(record["reconciliation"]) == 2, "Need both original home reviews")
    at = stamp(old["finished_at"])
    for ref in record["reconciliation"]:
        doc = load(contained(root, ref["path"]))
        seen = stamp(doc["captured_at"])
        need(doc == seal(doc) and at < seen <= stamp(record["reviewed_at"])
             and doc["identity"] == old["before"]["guest_identity"] and not doc.get("navigation_anchor")
             and doc["transport"] == "mumu-adb" and sha(contained(root, doc["frame"]["path"]).read_bytes()) == doc["frame"]["sha256"],
             "Reconciliation screenshot or guest changed")
        at = seen
    return True
