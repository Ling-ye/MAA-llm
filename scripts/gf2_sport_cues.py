"""Recognize a reviewed GF2 sport HUD. No device access, input or result inference."""
from PIL import ImageChops, ImageStat


def _green(pic, x, y):
    r, g, b = pic.getpixel((x, y))
    return g > 145 and g > r + 16 and g > b + 70


def _matches(pic, reference, roi, limit):
    delta = ImageChops.difference(pic.crop(roi), reference.crop(roi))
    return max(ImageStat.Stat(delta).mean) < limit


def _scoreboard(pic, reference):
    if any(p.size != (800, 450) or p.mode != "RGB" for p in (pic, reference)):
        return False
    # Scores, clocks and the animated background can change every frame.
    return (all(_green(pic, x, 32) for x in (252, 306, 510, 551))
            and _matches(pic, reference, (384, 17, 443, 52), 16))


def paired_controls(pic, reference):
    """Both pads and the sport icon must match the same operator-reviewed round."""
    if not _scoreboard(pic, reference) or not _matches(pic, reference, (311, 24, 359, 56), 16):
        return False
    for x in (94, 705):
        if sum(_green(pic, x+i, y) for i in range(-28,29,6) for y in range(340,381,7)) < 12:
            return False
        if not _matches(pic, reference, (x-18,342,x+18,379), 34):
            return False
    return True


def _recovery_blue(pic):
    count = 0
    for x in range(185,216,5):
        for y in range(213,226,4):
            r, g, b = pic.getpixel((x,y))
            count += b > 175 and b > g + 50 and g > r + 20
    return count >= 20


def bench_state(pic, ready, exhausted):
    """Identify the reviewed bench controls without inferring a score or a successful recovery."""
    if not _scoreboard(pic, ready) or not _matches(pic, ready, (311,24,359,56), 16):
        return None
    if paired_controls(pic, ready):
        return None if _recovery_blue(pic) else "ready"
    if not _scoreboard(pic, exhausted) or not _matches(pic, exhausted, (311,24,355,53), 14):
        return None
    # A pause also greys out the arrows. Require the blue recovery icon as well.
    for frame in (pic, exhausted):
        if not _recovery_blue(frame):
            return None
        for x in (94,705):
            if any(_green(frame,x+dx,350) for dx in (-20,0,20)):
                return None
    boxes = ((175,219,225,266),(60,338,127,379),(678,338,727,379))
    if all(_matches(pic, exhausted, roi, 14) for roi in boxes):
        return "exhausted"
    return None


def broadcast_side(pic, left, right):
    """A side is visible only when its turn tag and item icon agree."""
    matches = []
    for label, ref, x in (("left", left, 210), ("right", right, 605)):
        if not _scoreboard(pic, ref):
            continue
        if (all(_matches(pic, ref, roi, 19) for roi in
                ((100,14,148,72), (665,13,729,76), (454,17,508,49)))
                and _matches(pic, ref, (x-36,64,x+36,78), 17)
                and _matches(pic, ref, (676,337,735,382), 22)):
            matches.append(label)
    return matches[0] if len(matches) == 1 else None


def new_boxing_turn(pic, left, right, attempts):
    """Filter the observed side against the same match's already recorded item attempts."""
    if not isinstance(attempts, (tuple, list)) or len(attempts) >= 6:
        return None
    if any(side not in ("left", "right") for side in attempts):
        return None
    if any(first == second for first, second in zip(attempts, attempts[1:])):
        return None
    side = broadcast_side(pic, left, right)
    if not side or (attempts and attempts[-1] == side) or attempts.count(side) >= 3:
        return None
    return side
