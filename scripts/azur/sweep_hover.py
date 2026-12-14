"""Stop a latched flight without opening a menu, landing or continuing navigation."""
import math
import time

from azur_navigation import minimap_translation
from .takeoff import mount_mode


def stop_and_verify(hit, capture, brake, *, sleep=time.sleep):
    # The caller has already released every held key. A brief reverse tap
    # cancels cruise on clients where releasing forward alone is insufficient.
    if mount_mode(hit) != "flying":
        return {"status":"flight_unconfirmed","brakes":0}
    brake()
    taps = 1
    offsets = []
    still = 0
    sleep(.36)
    previous = capture()
    if mount_mode(previous) != "flying":
        return {"status":"flight_unconfirmed","brakes":taps}
    for _ in range(6):
        sleep(.38)
        current = capture()
        if mount_mode(current) != "flying":
            break
        change = minimap_translation(previous,current)
        fresh = previous.tobytes() != current.tobytes()
        previous = current
        if change is None or not fresh:
            still = 0
            continue
        delta = math.hypot(*change[0])
        offsets.append(round(delta,2))
        still = still+1 if delta < .8 else 0
        if still >= 3:
            return {"status":"hover_confirmed","brakes":taps,"motion_px":offsets}
        if taps==1 and len(offsets)>=2 and min(offsets[-2:])>1.8:
            brake()
            taps += 1
            sleep(.36)
            previous = capture()
            if mount_mode(previous) != "flying":
                break
    return {"status":"unconfirmed","brakes":taps,"motion_px":offsets}
