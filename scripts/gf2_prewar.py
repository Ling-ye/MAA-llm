"""Reviewed GF2 prewar supply. A rejected frame is not a submitted tap."""
import io
import json
import re

from supervised_evidence import Blocked, contained, need, save, seal, stamp


def check_recovery(root, prior, obs):
    from mumu_guest import proof
    need(prior and prior["status"] == "unknown" and not prior.get("history")
         and obs["facts"].get("reviewed_preinput_rejection") is True,
         "Review the original pre-input rejection; no repeated recovery")
    old = prior["before"]
    need(old["binding"] == obs["binding"] and old["day"] == obs["day"]
         and old["maa_version"] == obs["maa_version"]
         and stamp(obs["screens"]["primary"]["captured_at"]) > stamp(prior["finished_at"]),
         "Need a later same-day frame on the original instance")
    original = proof(root, old["guest_proof"]["path"], "gf2", old["binding"], stamp(old["at"]))
    need(original["identity"] == old["guest_identity"] and
         original["frame"]["sha256"] == old["screens"]["primary"]["sha256"],
         "Original prewar proof mismatch")
    need(old["facts"].get("slot", obs["facts"]["slot"]) == obs["facts"]["slot"],
         "Prewar slot changed")
    check_journal(root, old["day"], original["integrity_sha256"])


def check_journal(root, day, digest, *, item="prewar-signin"):
    from mumu_daily import period
    directory = contained(root, "state/guest-steps")
    need(directory.is_dir(), "Missing guest input journal")
    # A durable probe-specific file is written before ADB, even if the last
    # navigation record is overwritten by subsequent actions.
    seen = False
    for path in directory.glob("*.json"):
        if not re.fullmatch(r"[0-9a-f]{64}", path.stem):
            continue
        step = json.loads(path.read_bytes())
        if item == "tea" and "probe_sha256" not in step:
            # Early supervised taps are keyed by the sealed probe itself.
            from gf2_tea import check_legacy_step
            check_legacy_step(root, path, step, day, digest)
            continue
        need(step.get("probe_sha256") == path.stem and seal(step) == step,
             "Damaged guest submission journal")
        if step["game"] == "gf2" and period(item, stamp(step["submitted_at"])) == day:
            seen = True
            need(step["item"] != item and path.stem != digest,
                 "Tea submission exists; do not replay" if item == "tea" else "Prewar submission exists; do not replay")
    need(seen, "Missing current guest history")


def rejection_path(root, digest):
    need(re.fullmatch(r"[0-9a-f]{64}", digest), "Invalid prewar digest")
    return contained(root, f"state/guest-steps/prewar-rejected-{digest}.json")


def check_before_input(root, expected, reviewed, live, xy):
    digest = expected["integrity_sha256"]
    rejected = rejection_path(root, digest)
    need(not rejected.exists(), "Prewar frame was rejected; review before recovery")
    try:
        check_row(reviewed, live, xy)
    except Blocked:
        # Written before any submission latch. Never release a real or ambiguous tap.
        save(rejected, {"status": "prewar_rejected_before_input", "probe": digest}, exclusive=True)
        raise


def rejected_without_input(root, rec):
    if rec.get("status") != "unknown" or rec.get("item") != "prewar-signin":
        return False
    old = rec["before"]
    if not old.get("guest_proof") or "confirm_xy" not in old["facts"]:
        return False
    proof = json.loads(contained(root, old["guest_proof"]["path"]).read_bytes())
    digest = proof["integrity_sha256"]
    path = rejection_path(root, digest)
    if not path.is_file():
        return False
    need(seal(proof) == proof and proof["identity"] == old["guest_identity"]
         and proof["frame"]["sha256"] == old["screens"]["primary"]["sha256"]
         and json.loads(path.read_bytes()) == seal({"status":"prewar_rejected_before_input", "probe":digest}),
         "Invalid prewar rejection")
    check_journal(root, old["day"], digest)
    return True


def check_row(reviewed, live, xy):
    from PIL import Image, ImageChops
    x, y = xy
    need(1640 <= x <= 1810 and 190 <= y <= 865, "Outside the reviewed reward column")
    with Image.open(io.BytesIO(reviewed)) as a, Image.open(io.BytesIO(live)) as b:
        need(a.size == b.size == (1920, 1080), "Unexpected prewar resolution")
        a, b = a.convert("RGB"), b.convert("RGB")
        # Check the entire selected row and the activity list. Animated
        # scenery in the centre does not identify the item being claimed.
        for box in ((95, 145, 460, 915), (1150, y-49, 1840, y+49)):
            diff = ImageChops.difference(a.crop(box), b.crop(box))
            need(max(high for low, high in diff.getextrema()) <= 12, "Prewar row or menu changed")
        button = b.crop((x-55, y-16, x+55, y+16))
        pixels = list(button.get_flattened_data() if hasattr(button, "get_flattened_data") else button.getdata())
        need(sum(r > 110 and r > 1.5*g and r > 1.5*blue for r,g,blue in pixels) > 1700
             and sum(min(pixel) > 210 for pixel in pixels) > 65,
             "Need a visible red prewar claim button with bright text")
