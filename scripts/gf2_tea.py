"""Bind the free red-date tea to its reviewed dialog, not the animated background."""
from io import BytesIO
from pathlib import Path

from supervised_evidence import contained, need, seal, sha, stamp


def check_legacy_step(root, path, step, day, digest):
    from mumu_daily import period
    from mumu_guest import load
    need(step == seal(step) and step.get("status") == "reserved_no_replay"
         and step.get("action") == "tap" and step.get("item") in ("tea","cooking")
         and path.stem != digest, "Unknown or conflicting supervised submission")
    probes = []
    for name in ("probe", "latest"):
        ref = contained(root, step[name])
        need(ref.parent == root/"evidence/guest" and ref.suffix == ".json", "Invalid supervised probe")
        doc = load(ref)
        need(doc == seal(doc) and doc["identity"]["game"] == "gf2"
             and doc["transport"] == "mumu-adb", "Invalid supervised probe identity")
        probes.append(doc)
    first, latest = probes
    need(first["integrity_sha256"] == path.stem and first["identity"] == latest["identity"]
         and stamp(first["captured_at"]) <= stamp(latest["captured_at"])
         and all(period("tea", stamp(p["captured_at"])) < day for p in probes),
         "Current or unbound supervised input; do not replay")


def same_dialog(reference, current):
    from PIL import Image
    with Image.open(BytesIO(reference)) as a, Image.open(BytesIO(current)) as b:
        need(a.size == b.size == (1920, 1080), "Unsupported tea layout")
        a, b = a.convert("RGB"), b.convert("RGB")
        # Include title, recipe, allowance, both buttons and the selected Lv4 card.
        for box in ((395,185,1525,895), (55,171,226,389)):
            need(a.crop(box).tobytes() == b.crop(box).tobytes(), "Tea dialog or selection changed")
        text = b.crop((765,460,1155,560))
        need(sum(r > 205 and r > g + 55 and g > blue + 20 for r,g,blue in
                 (text.get_flattened_data() if hasattr(text,"get_flattened_data") else text.getdata())) > 200,
             "Missing highlighted tea and allowance")
        button = b.crop((1190,785,1300,840)).convert("L")
        lo, hi = button.getextrema()
        need(lo < 90 and hi > 200, "Missing tea confirmation label")


def original_proof(root, before):
    from mumu_daily import specific_review
    from mumu_guest import proof
    specific_review("tea", "reserve", before, None)
    original = proof(root, before["guest_proof"]["path"], "gf2", before["binding"], stamp(before["at"]))
    need(original["identity"] == before["guest_identity"] and not original.get("navigation_anchor")
         and original["frame"]["sha256"] == before["screens"]["primary"]["sha256"],
         "Original tea proof mismatch")
    return original


def check_confirmation(root, before, expected, image, xy, now):
    from mumu_daily import period
    original = original_proof(root, before)
    need(list(xy) == before["facts"].get("confirm_xy") and len(xy) == 2
         and 1200 <= xy[0] <= 1280 and 790 <= xy[1] <= 835,
         "Only the reserved tea confirmation is allowed")
    need(not expected.get("navigation_anchor") and expected["identity"] == original["identity"]
         and stamp(expected["captured_at"]) >= stamp(original["captured_at"])
         and 0 <= (now - stamp(before["at"])).total_seconds() <= 300
         and period("tea", now) == period("tea", stamp(before["at"])),
         "Need fresh tea confirmation on the same guest and period")
    reference = contained(root, original["frame"]["path"]).read_bytes()
    reviewed = contained(root, expected["frame"]["path"]).read_bytes()
    need(sha(reference) == original["frame"]["sha256"] and sha(reviewed) == expected["frame"]["sha256"],
         "Tea proof changed")
    same_dialog(reference, reviewed)
    same_dialog(reference, image)
    return original


def cancelled_before_input(root, prior, cancel_path, now):
    """Review one supervised close, retaining the original reservation and all its evidence."""
    from mumu_daily import period
    from mumu_guest import guard_replay, load, proof
    from gf2_prewar import check_journal
    need(prior and prior["status"] == "reserved" and not prior.get("history")
         and prior["period"] == period("tea", now), "Need the original pending tea reservation")
    guard_replay(root)
    old = prior["before"]
    origin = original_proof(root, old)
    steps = contained(root, "state/guest-steps")
    need(not (steps/(origin["integrity_sha256"]+".json")).exists(), "Original probe already submitted")
    path = contained(root, cancel_path)
    need(path.parent == steps and path.suffix == ".json" and path.name.startswith("supervised-"),
         "Expected a supervised cancellation in the guest journal")
    cancel = load(path)
    result = load(path.with_suffix(".result"))
    need(path == steps / ("supervised-" + Path(cancel["probe"]).stem + ".json")
         and seal(cancel) == cancel and seal(result) == result
         and cancel["action"] == "cancel-tea" and cancel["status"] == "reserved_no_replay"
         and 1440 <= cancel["xy"][0] <= 1495 and 207 <= cancel["xy"][1] <= 259
         and len(cancel["xy"]) == 2 and result["status"] == "input_sent_effect_unverified",
         "Missing supervised tea cancellation or result")
    reference = contained(root, origin["frame"]["path"]).read_bytes()
    previous = stamp(old["at"])
    evidence = []
    for ref in (cancel["probe"], cancel["latest"], result["probe"]):
        doc = contained(root, ref)
        when = stamp(load(doc)["captured_at"])
        frame = proof(root, ref, "gf2", old["binding"], when)
        need(not frame.get("navigation_anchor") and previous < when <= now and (when - previous).total_seconds() <= 120
             and frame["identity"] == origin["identity"] and period("tea", when) == prior["period"],
             "Cancellation evidence out of sequence or guest changed")
        raw = contained(root, frame["frame"]["path"]).read_bytes()
        if ref != result["probe"]:
            same_dialog(reference, raw)
        else:
            from PIL import Image
            with Image.open(BytesIO(raw)) as page:
                button = page.convert("RGB").crop((1350,958,1850,1018))
                pixels = button.get_flattened_data() if hasattr(button,"get_flattened_data") else button.getdata()
                need(page.size == (1920,1080) and sum(r > 200 and g > 160 and b < 120 for r,g,b in pixels) > 15000,
                     "Tea production page did not return after cancellation")
        evidence.append(frame["frame"])
        previous = when
    check_journal(root, prior["period"], origin["integrity_sha256"], item="tea")
    for f in (path, path.with_suffix(".result")):
        evidence.append({"path": f.relative_to(root).as_posix(), "sha256": sha(f.read_bytes())})
    return evidence
