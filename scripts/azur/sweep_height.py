"""Local ground-following observations. A descent response is not an altimeter."""

import time

from .takeoff import mount_mode


def surface_pair(before, after):
    """A small lateral drift on sloping ground is compatible with a settled vertical probe."""
    import cv2
    import numpy as np

    def plane(frame):
        a = np.asarray(frame.convert("L").resize((1280, 720)), dtype=np.float32)
        return cv2.GaussianBlur(a, (15, 15), 4)

    a, b = plane(before), plane(after)
    votes = []
    for x in (142, 825):
        matches = 0
        for y in (230, 325, 420, 505):
            patch = a[y : y + 62, x + 25 : x + 275]
            if patch.std() < 3:
                continue
            field = b[y - 18 : y + 80, x + 7 : x + 293]
            result = cv2.matchTemplate(field, patch, cv2.TM_CCOEFF_NORMED)
            _, score, _, (dx, dy) = cv2.minMaxLoc(result)
            if score >= 0.92 and abs(dx - 18) <= 12 and abs(dy - 18) <= 3:
                matches += 1
        votes.append(matches)
    return min(votes) >= 2


def terrain_tiles(before, after):
    """Find a common displacement across independent textured patches on both sides."""
    import cv2
    import numpy as np

    if before.size != after.size:
        return "occluded"
    a, b = (
        cv2.GaussianBlur(np.asarray(im.convert("L").resize((1280, 720))), (5, 5), 1.2)
        for im in (before, after)
    )
    # Keep the HUD, rider and skyline outside the search. A swaying branch can
    # spoil an entire wide strip even when the ground between branches is fixed.
    offsets = []
    for side, left in enumerate((205, 818)):
        for x in range(left, left + 240, 80):
            for y in (302, 380, 458, 536):
                tile = a[y : y + 52, x : x + 64]
                if tile.std() < 5:
                    continue
                field = b[y - 24 : y + 76, x - 18 : x + 82]
                similarity = cv2.matchTemplate(field, tile, cv2.TM_CCOEFF_NORMED)
                _, score, _, (u, v) = cv2.minMaxLoc(similarity)
                if score < 0.93:
                    continue
                # A repeated pattern or a single straight edge cannot localize a tile.
                similarity[max(0, v - 3) : v + 4, max(0, u - 3) : u + 4] = -1
                if similarity.max() > score - 0.025:
                    continue
                offsets.append((side, x, y, u - 18, v - 24))
    if len(offsets) < 6:
        return "occluded"
    dx, dy = np.median(np.array(offsets)[:, 3:], axis=0)
    if abs(dy) > 3:
        return "vertical"
    if abs(dx) > 12:
        return "drift"
    votes = [
        o
        for o in offsets
        if abs(o[3] - dx) <= 3 and abs(o[4] - dy) <= 2 and abs(o[3]) <= 12 and abs(o[4]) <= 3
    ]
    if 3 * len(votes) < 2 * len(offsets):
        return "mixed"
    for side in (0, 1):
        group = [o for o in votes if o[0] == side]
        if (
            len(group) < 3
            or len({o[1] for o in group}) < 2
            or len({o[2] for o in group}) < 2
            or not any(o[2] >= 458 for o in group)
        ):
            return "occluded"
    return "tiles"


def classify_pair(before, after):
    from azur_flight_height import stationary_terrain_patches

    if before.tobytes() == after.tobytes():
        return "frozen"
    if surface_pair(before, after) or stationary_terrain_patches(before, after):
        return "legacy"
    return terrain_tiles(before, after)


def stable_tracks(before, after, settled):
    """Follow the same corners through the descent and a second released frame."""
    import cv2
    import numpy as np

    frames = [np.asarray(im.convert("L").resize((1280, 720))) for im in (before, after, settled)]
    a, b, c = frames
    if np.array_equal(a, b) or np.array_equal(b, c) or np.array_equal(a, c):
        return False
    for left in (206, 817):
        mask = np.zeros_like(a)
        mask[315:585, left : left + 245] = 255
        p = cv2.goodFeaturesToTrack(a, 60, 0.02, 16, mask=mask)
        if p is None or len(p) < 10:
            return False
        q, ok, e = cv2.calcOpticalFlowPyrLK(a, b, p, None)
        r, valid, f = cv2.calcOpticalFlowPyrLK(b, c, q, None)
        back, reverse, _ = cv2.calcOpticalFlowPyrLK(c, a, r, None)
        reliable = (ok & valid & reverse).ravel().astype(bool)
        reliable &= (e.ravel() < 9) & (f.ravel() < 9) & (np.linalg.norm((back - p)[:, 0], axis=1) < 1)
        delta = (q - p)[:, 0]
        stationary = reliable & (abs(delta[:, 0]) <= 10) & (abs(delta[:, 1]) <= 2)
        stationary &= (abs((r - p)[:, 0, 1]) <= 2) & (np.linalg.norm((r - q)[:, 0], axis=1) < 2)
        points = p[stationary, 0]
        if (
            len(points) < 10
            or len(points) < 0.7 * reliable.sum()
            or len(points) < 0.35 * len(p)
            or np.ptp(points[:, 0]) < 90
            or np.ptp(points[:, 1]) < 100
            or points[:, 1].max() < 490
        ):
            return False
    return True


def probe(client, *, attempts=9):
    """Count at most one settled pair per independent descent command."""

    interrupted = False

    def read():
        nonlocal interrupted
        frame = client.frame()
        if mount_mode(frame) != "flying":
            client.release()
            interrupted = True
            from azur_cloud import observed_hud

            count = 0
            for _ in range(6):
                hud = observed_hud(frame)
                if any(hud[k] for k in ("in_combat", "confirm_dialog", "hazard_vignette", "loading")):
                    break
                time.sleep(0.25)
                frame = client.frame()
                count = count + 1 if mount_mode(frame) == "flying" else 0
                if count == 2:
                    return frame
            raise RuntimeError("No safe flight HUD during altitude check")
        return frame

    client.release()
    time.sleep(0.45)
    before = read()
    started = time.monotonic()
    streak = 0
    probes = 0
    outcomes = []
    for i in range(attempts):
        if i and streak + attempts - i < 2:
            break
        probes += 1
        interrupted = False
        # Recover the previous 1.45 s clearance first. Shorter following
        # pulses reduce sliding against a slope during the two confirmations.
        duration = 0.78 if streak else (2.10 if not i else 0.90 if i < 3 else 1.9)
        if not client.backend.key_down("ctrl", gw=client.window):
            raise RuntimeError("Descent key was not delivered")
        try:
            until = time.monotonic() + duration
            while time.monotonic() < until:
                read()
                if interrupted:
                    break
        finally:
            client.release()
        time.sleep(0.85)
        after = read()
        result = "interrupted" if interrupted else classify_pair(before, after)
        if result in ("occluded", "mixed"):
            time.sleep(0.22)
            settled = read()
            if interrupted:
                result = "interrupted"
            elif stable_tracks(before, after, settled):
                result = "tracks"
            after = settled
        outcomes.append(result)
        if result in ("legacy", "tiles", "tracks"):
            streak += 1
        else:
            streak = 0
        before = after
        if streak >= 2:
            break
    return after, dict(
        event="height_check",
        stable_pairs=streak,
        probes=probes,
        pairs=outcomes,
        elapsed_s=round(time.monotonic() - started, 2),
    )
