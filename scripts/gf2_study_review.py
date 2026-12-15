"""Keep the selected study order, quote and one-shot probe bound across stamina ticks."""
import io

from supervised_evidence import contained, need, stamp


def same_confirmation(old, fresh, xy, *, reviewing_balance=False):
    from PIL import Image, ImageChops
    with Image.open(io.BytesIO(old)) as a, Image.open(io.BytesIO(fresh)) as b:
        need(a.size == b.size == (1920,1080) and 1015 <= xy[0] <= 1410 and 915 <= xy[1] <= 962,
             "Unsupported study confirmation layout")
        a, b = a.convert("RGB"), b.convert("RGB")
        box = (200,150,1660,1000)
        need(a.crop(box).tobytes() == b.crop(box).tobytes(), "Study confirmation changed")
        if not reviewing_balance:
            # A translucent HUD introduces small brightness changes behind the digits.
            hud = (1615,22,1892,98)
            diff = ImageChops.difference(a.crop(hud), b.crop(hud))
            need(max(high for low, high in diff.getextrema()) <= 4, "Study balance changed")
        # Both the selected controls and the white label must still be visible.
        button = b.crop((1030,910,1400,968)).convert("L")
        low, high = button.getextrema()
        need(low < 90 and high > 190, "Missing study confirmation button")


def refresh_confirmation(root, prior, obs, now):
    from mumu_guest import proof
    need(prior and prior["status"] == "reserved" and not prior["history"],
         "Only the first unsubmitted study reservation may be refreshed")
    old = prior["before"]
    need(old["guest_identity"] == obs.get("guest_identity") and old["day"] == obs["day"]
         and old["binding"] == obs["binding"] and set(obs["screens"]) == {"primary"}
         and 0 < (now-stamp(old["at"])).total_seconds() <= 900,
         "Study review requires the original session and a fresh confirmation")
    original = proof(root, old["guest_proof"]["path"], "gf2", old["binding"], stamp(old["at"]))
    latch = contained(root, "state/guest-steps/" + original["integrity_sha256"] + ".json")
    need(latch.parent.is_dir() and not latch.exists(), "Study submission already recorded")
    new = obs["facts"]
    balance = new.get("stamina")
    need(type(balance) is int and old["facts"]["stamina"] <= balance <= old["facts"]["stamina"] + 4
         and {**old["facts"], "stamina":balance} == new, "Only natural recovery may change")
    first, latest = (rec["screens"]["primary"] for rec in (old, obs))
    need(stamp(latest["captured_at"]) > stamp(old["at"])
         and first["sha256"] == original["frame"]["sha256"], "Invalid study probe order")
    same_confirmation(contained(root, first["path"]).read_bytes(),
                      contained(root, latest["path"]).read_bytes(), new["confirm_xy"], reviewing_balance=True)
    obs["screens"] = {**old["screens"], "primary":latest}
