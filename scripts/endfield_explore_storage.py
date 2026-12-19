"""Free, individually verified bag-to-depot moves for a full exploration backpack."""

import math
import re
import time

from endfield_atlas import read
from endfield_explore import digest
from runner import now

# Pairs of matching material icons on an operator-reviewed, local bottom-page screenshot.
# Never use the whole bag as a source, or move devices and quickbar stacks.
MATERIALS = (
    ((802, 372), (538, 452)),
    ((872, 372), (193, 389)),
    ((941, 372), (676, 319)),
    ((802, 440), (193, 455)),
    ((1080, 303), (676, 455)),
    ((941, 236), (538, 389)),
    ((1010, 236), (608, 389)),
)
BAG = [(x, y) for y in (236, 303, 372, 440) for x in (802, 872, 941, 1010, 1080)]
DEPOT = [(x, y) for y in (250, 319, 389, 457) for x in (193, 262, 331, 400, 469, 538, 607, 676)]


def capacity(text):
    matches = re.findall(r"容量(\d{1,2})/40(?!\d)", re.sub(r"\s+", "", text))
    if len(matches) != 1 or int(matches[0]) > 40 or "背包" not in text:
        raise RuntimeError("Unknown backpack capacity")
    return int(matches[0])


def find_stack(frame, reference, pairs=MATERIALS):
    import numpy as np

    def sample(image, xy):
        x, y = xy
        return image[y - 22 : y + 11, x - 23 : x + 23, :3].astype(float)

    def matches(image, xy, original):
        x, y = xy
        if sample(image, xy).std() < 24:
            return False
        # Grid centers round differently between the two panels.
        return any(
            np.mean(np.abs(sample(image, (x + dx, y + dy)) - original)) < 11
            for dy in (0, -1, 1, -2, 2, -3, 3, -4, 4, -5, 5)
            for dx in (0, -1, 1)
        )

    for src, dest in pairs:
        icon, stock = sample(reference, src), sample(reference, dest)
        slots = [pt for pt in BAG if matches(frame, pt, icon)]
        shelves = [pt for pt in DEPOT if matches(frame, pt, stock)]
        if len(slots) == len(shelves) == 1:
            return slots[0], shelves[0]
    return None


def reviewed_pairs(extra):
    pairs = []
    for start, end in extra:
        if tuple(start) not in BAG or tuple(end) not in DEPOT:
            raise ValueError("Referenced slot is outside the material grid")
        pairs.append((tuple(start), tuple(end)))
    return pairs


def inspect_bag(game):
    text = game.observe("bag")
    if re.search("丢弃|销毁|出售|分解|消耗|扩容|购买|确认|是否", text):
        raise RuntimeError("Unexpected backpack prompt")
    try:
        used = capacity(text)
    except RuntimeError:
        numbers = re.findall(r"(?<!\d)(\d{1,2})/40(?!\d)", text)
        if "背包" not in text or len(numbers) != 1 or "容量" in text:
            raise
        crop = game.observe("capacity", snapshot=False)
        if not isinstance(crop, str) or not re.fullmatch(r"容量" + numbers[0] + r"/40", crop):
            raise
        used = capacity("背包" + crop)
    return used, ("一键存放" in text and ("武陵仓库" in text or "四号谷地仓库" in text))


def bag_toggle(game):
    game.check()
    if not game.wait(game.ctl.post_click_key(66), 5):
        raise RuntimeError("Bag transition unclear")
    time.sleep(1.4)


def store_here(game, book):
    if book.data.get("storage_pending"):
        raise RuntimeError("Unresolved transfer; do not repeat")
    import numpy as np
    from PIL import Image

    profile = read(book.directory / "materials.local.json")
    if profile.get("account") != game.owner or game.owner != book.data["account"]:
        raise RuntimeError("Storage reference account mismatch")
    references = []
    for record in [profile, *profile.get("additional", [])]:
        path = (game.root / record["image"]).resolve(strict=True)
        path.relative_to((game.root / "runs").resolve())
        if digest(path) != record["sha256"]:
            raise RuntimeError("Storage reference changed")
        with Image.open(path) as pic:
            if pic.size != (1280, 720):
                raise RuntimeError("Unknown storage layout")
            pairs = (
                MATERIALS if record is profile and "pairs" not in record else reviewed_pairs(record["pairs"])
            )
            references.append((np.asarray(pic.convert("RGB"))[:, :, ::-1], pairs))

    def detect():
        for ref, pairs in references:
            candidate = find_stack(game.frame, ref, pairs)
            if candidate:
                return candidate
        return None

    if inspect_bag(game) != (40, True):
        raise RuntimeError("Need a full bag and open local warehouse")
    game.check()
    if not game.wait(game.ctl.post_swipe(1121, 287, 1121, 477, 610), 6):
        raise RuntimeError("Scroll unconfirmed")
    time.sleep(1)
    used = 40
    while used > 33:
        if inspect_bag(game) != (used, True):
            raise RuntimeError("Bag state changed")
        pair = detect()
        if not pair:
            break
        if inspect_bag(game) != (used, True) or detect() != pair:
            raise RuntimeError("Inventory shifted before transfer")
        before = game.save("store-before")
        pending = {
            "at": now(),
            "before": str(before.relative_to(game.root)),
            "sha256": digest(before),
            "occupied": used,
            "slots": pair,
            "status": "submitting",
        }
        book.data["storage_pending"] = pending
        book.save()
        game.check()
        try:
            if not game.wait(game.ctl.post_key_down(16), 3):
                raise RuntimeError("Cannot hold Shift")
            time.sleep(0.25)
            game.check()
            if not game.wait(game.ctl.post_click(*pair[0]), 4):
                raise RuntimeError("Transfer unconfirmed")
            time.sleep(0.25)
        finally:
            game.ctl.post_key_up(16).wait()
        time.sleep(1.1)
        if inspect_bag(game) != (used - 1, True) or detect() == pair:
            raise RuntimeError("No proof of a single stack transfer")
        after = game.save("store-after")
        after_hash = digest(after)
        if after_hash == pending["sha256"]:
            raise RuntimeError("Transfer has no distinct result frame")
        book.data.setdefault("storage", []).append(
            {
                **pending,
                "status": "slot_freed",
                "remaining": used - 1,
                "after": str(after.relative_to(game.root)),
                "after_sha256": after_hash,
            }
        )
        del book.data["storage_pending"]
        book.save()
        used -= 1
    if used == 40:
        raise RuntimeError("No approved matching material on the current depot page")
    return used


def ensure_space(game, book, atlas):
    """Called at safe world checkpoints, never during a pending interaction."""
    if book.data.get("storage_pending"):
        raise RuntimeError("Inspect the unresolved free transfer before continuing")
    if not (book.directory / "materials.local.json").is_file():
        return False
    if not game.safe_world():
        raise RuntimeError("Cannot open bag in this scene")
    game.require_motion()
    from endfield_explore_cloud import position

    origin = position(game.current.location, atlas.planes)
    bag_toggle(game)
    used, depot = inspect_bag(game)
    game.save("bag-scan")
    if used < 40:
        bag_toggle(game)
        if not game.safe_world():
            raise RuntimeError("World not confirmed after inspecting bag")
        return False
    if not depot:
        bag_toggle(game)
        if not origin or not game.safe_world():
            raise RuntimeError("Full bag, location not confirmed")
        zone, xy = origin
        choices = sorted(
            (p for p in atlas.targets.values() if p.zone == zone and p.entry),
            key=lambda p: math.dist(p.xy, xy),
        )
        if not choices:
            raise RuntimeError("No depot on current map")
        a = choices[0]
        if not game.walk(a, [{"action": "NAVMESH", "target": list(a.xy), "target_deck_y": a.height}]):
            raise RuntimeError("Could not walk to the local depot")
        if not game.safe_world() or not game.arrived(a, game.current):
            raise RuntimeError("Depot not reached")
        bag_toggle(game)
    used = store_here(game, book)
    game.event("free_storage", occupied=used)
    bag_toggle(game)
    if not game.safe_world():
        raise RuntimeError("World not confirmed after storage")
    return True
