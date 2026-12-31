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


def running_controls(pic, reference):
    """Running uses orange foot pads, independent of the green bench arrows."""
    if not _scoreboard(pic, reference):
        return False
    for frame in (reference,pic):
        for x in (94,705):
            orange=white=0
            for dx in range(-26,27,2):
                for dy in range(-24,25,2):
                    r,g,b=frame.getpixel((x+dx,360+dy))
                    orange+=int(r>190 and 62<g<225 and b<100 and r-g>23)
                    white+=int(min(r,g,b)>211)
            # A press lights the pad and swaps the stance of the two white feet.
            if orange<400 or not 85<=white<=215:
                return False
            if min(frame.getpixel((x,360)))<206:
                return False
    return _matches(pic,reference,(316,21,364,56),16)


def bench_next_side(pic, ready, previous=None):
    """Balance the two arc meters. Grey pads, other events and recovery suspend lifting."""
    if (previous not in (None,"left","right") or not paired_controls(pic,ready)
            or any(_recovery_blue(pic,x) for x in (200,600))):
        return None
    def fill(x):
        meter=pic.crop((x-76,255,x+76,320))
        return sum(n for n,(r,g,b) in meter.getcolors(meter.width*meter.height)
                   if g>101 and g-r>15 and g-b>60)
    difference=fill(94)-fill(705)
    if abs(difference)>105:
        return "left" if difference<0 else "right"
    return "right" if previous=="left" else "left"


def _recovery_blue(pic, x_center=200):
    count = 0
    for x in range(x_center-15,x_center+16,5):
        for y in range(213,226,4):
            r, g, b = pic.getpixel((x,y))
            count += b > 175 and b > g + 50 and g > r + 20
    return count >= 20


def bench_recovery_side(pic, ready, recovery):
    """Find the arm button only during a verified pause with both arrows grey."""
    if not _scoreboard(pic,ready) or not _scoreboard(recovery,ready) or not _matches(pic,ready,(311,24,355,53),16):
        return None
    for x in (94,705):
        if any(_green(pic,x+dx,350) for dx in (-20,0,20)):
            return None
        if not _matches(pic,recovery,(x-18,343,x+18,378),18):
            return None
    sides=[x for x in (200,600) if _recovery_blue(pic,x)]
    if len(sides)!=1:
        return None
    x=sides[0]
    ref=[i for i in (200,600) if _recovery_blue(recovery,i)]
    if len(ref)!=1:
        return None
    def icon(frame,c):
        return frame.crop((c-24,220,c+24,263))
    if max(ImageStat.Stat(ImageChops.difference(icon(pic,x),icon(recovery,ref[0]))).mean)>36:
        return None
    return "left" if x==200 else "right"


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
