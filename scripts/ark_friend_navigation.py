"""Reviewed Arknights guest navigation for one existing friend. No arbitrary taps."""
from io import BytesIO
import time

from supervised_evidence import contained, need, save, seal, sha, stamp

# Only the visible text/icon masks, never a player's name, portrait or ID.
HOME = "a2ad71153259292ce70965bf2ace326264e4181a1a24a72feed21e66afa4172c"
LIST = "aad7c1b73a99027ec668beb92fc46e944c059c42f4381fa78a5a169df75d2eec"
ACTIVE = "7497c453dd027f196eb4509bd3c5c66046cbfeaacd52e59aa0ef271038faafad"
BASE = "3d5aa4eb91a014f0649aa734015653da2e4452d9cee7dd2d8782140f8213ce32"


def screen_masks(image):
    from PIL import Image
    with Image.open(BytesIO(image)) as im:
        need(im.size == (1920, 1080), "Unsupported Arknights layout")
        rgb = im.convert("RGB")
    def mask(box, predicate):
        piece = rgb.crop(box)
        data = piece.get_flattened_data() if hasattr(piece, "get_flattened_data") else piece.getdata()
        return sha(bytes(predicate(*p) for p in data))
    return (mask((542,831,637,885), lambda r,g,b: b-r>95 and b>193 and g<186),
            mask((140,300,295,361), lambda r,g,b: min(r,g,b)>222),
            mask((1600,239,1658,285), lambda r,g,b: min(r,g,b)>245))


def destination(masks):
    home, tab, base = masks
    if home == HOME and tab not in (LIST, ACTIVE):
        return "friends", (605, 864)
    if home != HOME and tab == LIST:
        return "list", (210, 332)
    if home != HOME and tab == ACTIVE and base == BASE:
        return "visit", (1629, 262)
    raise ValueError("Unrecognized theme, overlay or friend control. No input.")


def checked_step(guest, receipt, authorize):
    from mumu_daily import game_day, load_record
    from mumu_guest import guard_replay, load, proof, record_frame, stop, utcnow
    from runner import exclusive_lock
    from scheduled_daily import inventories
    root = guest.root
    need(guest.game == "arknights" and guest.cfg["vm_index"] == 0, "Dedicated Arknights guest required")
    authorize(guest.game)
    with exclusive_lock(root/"state/pipeline.lock"):
        stop(root)
        guard_replay(root)
        now = utcnow()
        day = game_day(now)
        record = load_record(root, guest.game, "friend-visit", now)
        need(record and record["status"] == "reserved", "Reserve friend-visit on the reviewed home first")
        before = record["before"]
        need(all(before["binding"][k] == guest.cfg[k] for k in ("serial","vm_index"))
             and before["day"] == day, "Changed guest binding or day")
        need(not any(r["game"] == "worker" or r["name"] == "maa" for r in inventories()),
             "Another controller is active")
        original = proof(root, receipt, guest.game, guest.cfg, now)
        need("navigation_anchor" not in original, "Review the entire friend page")
        frame = contained(root, original["frame"]["path"]).read_bytes()
        name, point = destination(screen_masks(frame))
        directory = root/"state/guest-steps"
        directory.mkdir(exist_ok=True)
        def latch(stage):
            return directory/f"ark-{day}-friend-{stage}.json"
        order = ("friends","list","visit")
        if name == "friends":
            need(before["screens"]["primary"]["sha256"] == original["frame"]["sha256"],
                 "Use the exact home probe used to reserve the visit")
        for previous in order[:order.index(name)]:
            row = load(latch(previous))
            need(seal(row) == row and row["identity"] == original["identity"]
                 and row["stage"] == previous and row["status"] == "captured_unverified"
                 and stamp(row["submitted_at"]) < stamp(original["captured_at"]),
                 "Prior guest navigation is unresolved")
        current, pixels, _, _ = guest.capture()
        need(current == original["identity"] and sha(frame) == original["frame"]["sha256"]
             and destination(screen_masks(pixels)) == (name, point), "Friend page changed")
        if name == "visit":
            from PIL import Image, ImageChops, ImageStat
            with Image.open(BytesIO(frame)) as old, Image.open(BytesIO(pixels)) as new:
                box = (386,166,908,327)
                delta = ImageChops.difference(old.convert("RGB").crop(box), new.convert("RGB").crop(box))
                need(max(ImageStat.Stat(delta).mean) < 2, "First friend changed")
        stop(root)
        need(game_day(utcnow()) == day and guest.identity() == current, "Guest changed before input")
        proof(root, receipt, guest.game, guest.cfg, utcnow())
        row = dict(stage=name, identity=current, status="reserved_no_replay",
                   submitted_at=utcnow().isoformat(), probe_sha256=original["integrity_sha256"])
        save(latch(name),row,exclusive=True)
        guest.adb("shell","input","tap",*map(str,point))
        time.sleep(5 if name == "visit" else 2)
        after = guest.capture()
        need(after[0] == current, "Guest changed following input")
        result = record_frame(root,after)
        save(latch(name),dict(row,status="captured_unverified",after_probe=result["probe"]))
        return dict(result,stage=name,status="input_sent_effect_unverified",game_action_performed=True)
