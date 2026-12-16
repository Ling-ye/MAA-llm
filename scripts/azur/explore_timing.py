"""Timing games. Use the cloud window for all frames, clicks and key releases."""
from functools import cache
import importlib.util
import sys
import time

from prepare_azur_assets import asset, RAW
from .assets import directory

REV = "1930500d7376abdfa5b92f367baa2ec80b8b1dc2"
HASH = "736405b8a4cca8da550b44271b851161355aa2824593ae60c8b004c003e9db21"


def rhythm_file(download=False):
    folder = directory("ok-ap") / "exploration" / REV
    asset(folder, "rhythm_detector.py", f"{RAW}/longer-sausage/ok-ap/{REV}/src/image/rhythm_detector.py",
          HASH, download)
    return folder / "rhythm_detector.py"


@cache
def rhythm_module():
    spec = importlib.util.spec_from_file_location("azur_pinned_rhythm", rhythm_file())
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def song(client):
    import numpy as np
    detector = rhythm_module().RhythmDetector()
    previous, held = {}, set()
    end, hits, blanks = time.monotonic()+240, 0, 0
    last = 0.
    try:
        while time.monotonic() < end:
            frame = np.asarray(client.frame().convert("RGB"))[:,:,::-1].copy()
            now = time.monotonic()
            if not detector.is_active(frame):
                client.release()
                held.clear()
                blanks += 1
                if blanks > (2 if hits else 25):
                    return
                continue
            blanks = 0
            notes = detector.detect(frame)
            current = {}
            wanted = set()
            for note in notes:
                if note.color in current:
                    continue
                current[note.color] = note.head
                old = previous.get(note.color)
                crossed = old is not None and 0 < old-note.head < 170 and old > 599 >= note.head >= 530
                if crossed or (note.long and note.head <= 599 <= note.tail and held.intersection(note.keys)):
                    wanted.update(note.keys)
            previous = current
            for k in held-wanted:
                if not client.backend.key_up(k,gw=client.window):
                    raise RuntimeError("Release of a rhythm key failed")
            held.intersection_update(wanted)
            if wanted-held and now-last >= .06:
                for k in sorted(wanted-held):
                    if not client.backend.key_down(k,gw=client.window):
                        raise RuntimeError("Rhythm input failed")
                    held.add(k)
                last = now
                hits += 1
    finally:
        client.release()


def lock_parts(frame):
    """Separate narrow vertical bands from the moving horizontal key."""
    import cv2
    import numpy as np
    img = np.asarray(frame.convert("RGB").resize((1920,1080)))
    hsv = cv2.cvtColor(img[215:885,1209:1349],cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv,(0,0,190),(180,80,255))
    mask = cv2.morphologyEx(mask,cv2.MORPH_OPEN,np.ones((3,3),np.uint8))

    def boxes(roi):
        return cv2.connectedComponentsWithStats(roi)[2][1:]
    bands = [(1305+int(x+w//2),215+int(y),int(h)) for x,y,w,h,a in boxes(mask[:,96:])
             if x>0 and x+w<44 and a>=300 and 7<=w<=30 and 30<=h<=175 and h>=2*w
             and 30<=y<=625-h]
    keys = [215+int(y+h//2) for x,y,w,h,a in boxes(mask[:,:96])
            if a>=95 and 24<=w<=75 and 7<=h<=32 and w>=1.6*h]
    return sorted(bands), keys[0] if len(keys)==1 else None


def unlock(client):
    end = time.monotonic()+35
    prev, bands, used = [], [], set()
    while time.monotonic() < end:
        found, y = lock_parts(client.frame())
        if not bands:
            if found and len(found)==len(prev) and all(
                    all(abs(i-j)<=3 for i,j in zip(a,b)) for a,b in zip(found,prev)):
                bands = found
            prev = found
            continue
        if y is None:
            continue
        for x,top,height in bands:
            if top in used or not top+6 <= y <= top+height-6:
                continue
            # A changed layout, an overlay or a missed time window cancels this click.
            fresh, pos = lock_parts(client.frame())
            if (pos is not None and top+3 <= pos <= top+height-3
                    and any(abs(t-top)<4 and abs(h-height)<4 for _,t,h in fresh)):
                client.click((x,top+height//2))
                used.add(top)
            break
        if len(used)==len(bands):
            return
