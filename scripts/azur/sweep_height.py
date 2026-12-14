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


def probe(client, *, attempts=9):
    """Release Ctrl before checking motion. Holding it against a slope shakes the camera."""
    from azur_flight_height import stationary_terrain_patches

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
    for i in range(attempts):
        interrupted = False
        duration = 0.78 if streak else (1.55 if not i else 0.9 if i < 3 else 1.9)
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
        # Require a fresh, changing image as well as stable scene features.
        if (
            not interrupted
            and after.tobytes() != before.tobytes()
            and (surface_pair(before, after) or stationary_terrain_patches(before, after))
        ):
            streak += 1
        else:
            streak = 0
        before = after
        if streak >= 2:
            break
    return after, dict(
        event="height_check",
        stable_pairs=streak,
        probes=i + 1,
        elapsed_s=round(time.monotonic() - started, 2),
    )
