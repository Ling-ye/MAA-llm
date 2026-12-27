"""Reviewed Arknights guest navigation for one existing friend. No arbitrary taps."""
from io import BytesIO
import time

from supervised_evidence import Blocked, contained, need, save, seal, sha, stamp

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


def same_first_friend(old, new):
    # Avatars animate. Compare the name, discriminator and remark without saving identity data.
    from PIL import ImageChops
    box = (586, 181, 994, 275)
    a, b = (im.convert("RGB").crop(box) for im in (old, new))
    low, high = a.convert("L").getextrema()
    return high - low >= 60 and ImageChops.difference(a, b).getbbox() is None


def check_recovery(root, previous, obs):
    """Only a stopped card opening can resume. Never replay a visit or overwrite its latch."""
    from mumu_guest import load
    facts = obs["facts"]
    need(previous and previous["status"] == "unknown" and not previous.get("history")
         and previous["before"]["binding"] == obs["binding"]
         and previous["integrity_sha256"] == facts.get("reviewed_receipt_sha256")
         and facts.get("navigation_only_reviewed") is True
         and facts.get("visit_task_zero_of_one") is True
         and "daily" in obs["screens"]
         and all(stamp(s["captured_at"]) > stamp(previous["finished_at"]) for s in obs["screens"].values()),
         "Review the original interrupted navigation, fresh home and uncompleted visit task")
    prefix = f"ark-{obs['day']}-friend-"
    directory = root / "state/guest-steps"
    card = directory / (prefix + "friends.json")
    need(set(directory.glob(prefix + "*.json")) == {card}, "List, visit or recovery exists")
    row = load(card)
    need(row == seal(row) and row["stage"] == "friends" and row["status"] == "captured_unverified"
         and all(row["identity"].get(k) == v for k,v in obs["binding"].items())
         and stamp(previous["before"]["at"]) <= stamp(row["submitted_at"]) < stamp(previous["finished_at"]),
         "Original card navigation is unresolved")
    after = load(contained(root, row["after_probe"]))
    image = contained(root, after["frame"]["path"]).read_bytes()
    need(after == seal(after) and after["identity"] == row["identity"]
         and sha(image) == after["frame"]["sha256"]
         and destination(screen_masks(image))[0] == "list", "Expected the personal card after opening friends")
    home = contained(root, obs["screens"]["primary"]["path"]).read_bytes()
    need(destination(screen_masks(home))[0] == "friends", "Expected home before resuming")


def check_no_input_recovery(root, previous, obs):
    """A stopped pre-click reservation with no irreversible stage latch may be rebound.

    The operator must review the original reservation, all input paths and the exact
    zero-of-one task row; preserve its entire history on the new reservation.
    """
    facts = obs["facts"]
    need(previous and previous.get("status")=="reserved" and previous==seal(previous)
         and not previous.get("history") and previous.get("game")=="arknights"
         and previous.get("item")=="friend-visit" and previous.get("period")==obs["day"]
         and previous["before"]["binding"]==obs["binding"]
         and previous["integrity_sha256"]==facts.get("reviewed_receipt_sha256")
         and facts.get("reviewed_no_other_input") is True
         and facts.get("visit_task_zero_of_one") is True
         and obs.get("guest_proof") and obs.get("guest_identity") and "daily" in obs["screens"]
         and all(stamp(v["captured_at"])>stamp(previous["before"]["at"]) for v in obs["screens"].values()),
         "Fresh full home and original zero-input reservation/visit task required")
    prior=previous["before"]["screens"]["primary"]
    need(sha(contained(root,prior["path"]).read_bytes())==prior["sha256"],"Original home evidence changed")
    latches=root / "state/guest-steps"
    need(not any(latches.glob(f"ark-{obs['day']}-friend-*")), "Original input may have been submitted")
    home=contained(root,obs["screens"]["primary"]["path"]).read_bytes()
    need(destination(screen_masks(home))[0]=="friends", "Expected current reviewed home")


def submit_once(guest, name, point, current, path, row):
    from mumu_guest import record_frame
    save(path, row, exclusive=True)
    sent = None
    try:
        guest.adb("shell", "input", "tap", *map(str, point))
        sent = True
        time.sleep(5 if name == "visit" else 2)
        for attempt in range(4):
            try:
                after = guest.capture()
                break
            except Blocked as exc:
                if "flat or blank" not in str(exc) or attempt == 3:
                    raise
                time.sleep(1)
        need(after[0] == current, "Guest changed following input")
        result = record_frame(guest.root, after)
        save(path, dict(row, status="captured_unverified", after_probe=result["probe"]))
        if name == "visit":
            return dict(result, stage=name, visit_submitted=True, status="input_sent_effect_unverified",
                        game_action_performed=True)
        next_stage = {"friends": "list", "list": "visit"}[name]
        try:
            reached = destination(screen_masks(after[1]))[0] == next_stage
        except ValueError:
            reached = False
        return dict(result, stage=name, visit_submitted=False, next_stage=next_stage if reached else None,
                    status="navigation_verified" if reached else "navigation_review_required",
                    game_action_performed=True)
    except Exception as exc:
        # The command may have reached Android. Keep the original latch even on a capture failure.
        return dict(stage=name, visit_submitted=sent if name == "visit" else False,
                    status="unknown_after_submission", do_not_retry=True,
                    game_action_performed=sent, reason=str(exc))


def checked_step(guest, receipt, authorize, *, expected=None):
    from mumu_daily import game_day, load_record
    from mumu_guest import guard_replay, load, proof, stop, utcnow
    from runner import game_lock
    from scheduled_daily import inventories
    root = guest.root
    need(guest.game == "arknights" and guest.cfg["vm_index"] == 0, "Dedicated Arknights guest required")
    authorize(guest.game)
    with game_lock(root, "arknights"):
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
        need(expected == name, "Explicit friend stage does not match the reviewed screen")
        directory = root/"state/guest-steps"
        directory.mkdir(exist_ok=True)
        def latch(stage):
            # Recovery may need to reopen the card after a restart. The visit latch is always shared.
            prefix = "resume-" if record.get("history") and stage == "friends" else ""
            return directory/f"ark-{day}-friend-{prefix}{stage}.json"
        order = ("friends","list","visit")
        need(not any(latch(s).exists() for s in order[order.index(name):]),
             "This stage or a later action already exists. Inspect without replay.")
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
            from PIL import Image
            with Image.open(BytesIO(frame)) as old, Image.open(BytesIO(pixels)) as new:
                need(same_first_friend(old, new), "First friend changed")
        stop(root)
        need(game_day(utcnow()) == day and guest.identity() == current, "Guest changed before input")
        proof(root, receipt, guest.game, guest.cfg, utcnow())
        row = dict(stage=name, identity=current, status="reserved_no_replay",
                   submitted_at=utcnow().isoformat(), probe_sha256=original["integrity_sha256"])
        return submit_once(guest, name, point, current, latch(name), row)
