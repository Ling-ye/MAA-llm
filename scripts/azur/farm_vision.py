"""Find neutral level badges before reading species names in their local regions."""

from functools import lru_cache

from project_paths import runtime_root


@lru_cache(maxsize=4)
def template(path, stamp):
    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        return np.asarray(im.convert("L"))


def badge_path():
    return runtime_root() / "config/azur/farm-neutral-badge.png"


def save_learned(path, data):
    # Shared runtime volumes need not support hard links. The farm holds its game lock.
    from tempfile import NamedTemporaryFile
    import os

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = f.name
            f.write(data)
        if not path.exists():
            os.replace(tmp, path)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def learn_badge(frame, rows, targets):
    from PIL import Image
    from io import BytesIO

    path = badge_path()
    if path.exists():
        return
    import math

    for t in targets:
        if t.level is None:
            continue
        labels = [
            r
            for r in rows
            if "lv" in r["text"].lower()
            and r["score"] > 0.93
            and abs(r["center"][0] - t.x) < 70
            and 12 < t.y - r["center"][1] < 80
        ]
        if not labels:
            continue
        r = min(labels, key=lambda r: math.dist(r["center"], (t.x, t.y)))
        _, top, right, bottom = r["box"]
        h = (bottom - top) / 1.5
        if not 20 <= h <= 36:
            continue
        cx = right / 1.5 + 0.82 * h
        cy = (top + bottom) / 3
        half = 0.71 * h
        im = frame.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR)
        patch = im.crop(
            tuple(round(v) for v in (cx - half, cy - half, cx + half, cy + half))
        )
        import numpy as np

        rgb = np.asarray(patch, dtype=int)
        red, green, blue = rgb.transpose(2, 0, 1)
        if ((blue - red > 50) & (green - red > 25) & (green > 95)).mean() < 0.06:
            continue
        buf = BytesIO()
        patch.save(buf, format="PNG")
        save_learned(path, buf.getvalue())
        return


def level_regions(frame):
    """A badge is only a search hint. Every proposed name and level still needs OCR."""
    path = badge_path()
    if not path.is_file():
        return None
    import cv2
    import numpy as np

    ref = template(str(path), path.stat().st_mtime_ns)
    rgb = np.asarray(frame.convert("RGB").resize((1280, 720)))
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    mask = cv2.morphologyEx(
        cv2.inRange(hsv, (78, 65, 102), (111, 255, 255)),
        cv2.MORPH_CLOSE,
        np.ones((3, 3), np.uint8),
    )
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    candidates = []
    for contour in cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(contour)
        if not (
            7 <= w <= 57
            and 7 <= h <= 57
            and 0.68 < w / h < 1.5
            and 120 < x < 1150
            and 16 < y < 640
        ):
            continue
        if x > 1104 and (y < 310 or y > 396):
            continue
        patch = hsv[y : y + h, x : x + w]
        v, s = patch[:, :, 2], patch[:, :, 1]
        yy, xx = np.ogrid[:h, :w]
        r = ((yy - h * 0.5) / h) ** 2 + ((xx - w * 0.5) / w) ** 2
        inner = r < 0.12
        if ((v > 155) & (s < 75) & inner).sum() < 0.07 * inner.sum() or (
            (v < 148) & inner
        ).sum() < 0.12 * inner.sum():
            continue
        cx, cy = x + w // 2, y + h // 2
        rad = round(max(w, h) * 1.55)
        x0, y0 = max(0, cx - rad), max(0, cy - rad)
        region = gray[y0 : cy + rad, x0 : cx + rad]
        best = (0, 0, 0, 0)
        for size in (10, 12, 14, 16, 18, 20, 23, 26, 29, 32, 36, 40, 44, 49, 54):
            if not max(w, h) * 0.53 <= size <= max(w, h) * 1.9 or size >= min(
                region.shape
            ):
                continue
            tile = cv2.resize(ref, (size, size), interpolation=cv2.INTER_AREA)
            _, score, _, (u, vv) = cv2.minMaxLoc(
                cv2.matchTemplate(region, tile, cv2.TM_CCOEFF_NORMED)
            )
            if score > best[0]:
                best = (score, x0 + u + size / 2, y0 + vv + size / 2, size)
        if best[0] >= 0.56:
            candidates.append(best)
    kept = []
    for score, x, y, size in sorted(candidates, reverse=True):
        if all(
            (x - u) ** 2 + (y - v) ** 2 > (0.7 * max(size, s)) ** 2 for u, v, s in kept
        ):
            kept.append((x, y, size))
    return [
        tuple(
            round(v * 1.5)
            for v in (x - 4.9 * s, y - 0.70 * s, x + 0.63 * s, y + 1.65 * s)
        )
        for x, y, s in kept
    ]


def read_level_rows(frame, regions):
    """Recognize both text lines for all candidate badges in one local ONNX batch."""
    if not regions:
        return []
    import cv2
    import numpy as np
    from azp.ocr_engine import get_ocr
    from azur_cloud import words

    recognizer = getattr(get_ocr(), "text_rec", None)
    if recognizer is None:
        return [r for region in regions for r in words(frame, region)]
    im = cv2.cvtColor(
        np.asarray(frame.convert("RGB").resize((1920, 1080))), cv2.COLOR_RGB2BGR
    )
    crops, boxes = [], []
    for x0, y0, x1, y1 in regions:
        scale = (x1 - x0) / 5.53
        x, y = x0 + 4.9 * scale, y0 + 0.7 * scale
        for left, top, right, base in (
            (x - 3.25 * scale, y - 0.47 * scale, x - 0.46 * scale, y + 0.46 * scale),
            (x - 3.2 * scale, y + 0.30 * scale, x + 0.86 * scale, y + 1.31 * scale),
        ):
            left, top = max(0, round(left)), max(0, round(top))
            right, base = min(1920, round(right)), min(1080, round(base))
            if right > left and base > top:
                crops.append(im[top:base, left:right])
                boxes.append((left, top, right, base))
    if not crops:
        return []
    results, _ = recognizer(crops)
    return [
        {
            "text": result[0],
            "score": float(result[1]),
            "box": b,
            "center": ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2),
        }
        for result, b in zip(results, boxes)
        if result[0] and result[1] >= 0.65
    ]
