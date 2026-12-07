"""Public Kibo markers and screen-to-map registration using AzurAssistant's AZMF index."""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import struct
from functools import cache


from project_paths import PROJECT


SOURCES = Path(os.environ.get("AZUR_SOURCES", PROJECT / "tools/sources"))
NAV = SOURCES / "AzurAssistant/AzurAssistant/assets/navigation"
MARKERS = Path(os.environ.get("AZUR_MAP_DATA", PROJECT/"tools/azur-map"))
SCENES = {"100000": 100, "101000": 101, "200000": 200}


def walking_waypoints(start, target, walks):
    """Join the village's recorded footpath at the nearest segment; keep its corners."""
    route = [point for leg in walks for point in leg]

    def project(point):
        options = []
        for i, (a, b) in enumerate(zip(route, route[1:])):
            dx, dy = b[0] - a[0], b[1] - a[1]
            length2 = dx * dx + dy * dy
            if not length2:
                continue
            t = min(
                1.0,
                max(0.0, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / length2),
            )
            foot = (a[0] + t * dx, a[1] + t * dy)
            options.append((math.dist(point, foot), i + t, foot))
        return min(options)

    _, first, a = project(start)
    _, last, b = project(target)
    middle = [p for i, p in enumerate(route) if min(first, last) < i < max(first, last)]
    if first > last:
        middle.reverse()
    # A route may return to the same street after an optional chest or interior.
    points = [a, *middle, b]
    result = []
    i = 0
    while i < len(points):
        p = points[i]
        if (
            math.dist(start if not result else result[-1], p) > 12
            and math.dist(p, target) > 12
        ):
            result.append(p)
        i = max(j for j in range(i, len(points)) if math.dist(p, points[j]) < 12) + 1
    return result


def arrow_colors(rgb):
    import numpy as np

    r, g, b = rgb.astype(np.int16).transpose(2, 0, 1)
    outline = (
        (r >= 100)
        & (r <= 220)
        & (g >= 65)
        & (g <= 180)
        & (b <= 145)
        & (r - g >= 20)
        & (r - g <= 90)
        & (g - b >= 15)
        & (g - b <= 80)
    )
    gold = (r >= 220) & (g >= 145) & (r - g >= 5) & (g - b >= 55)
    return outline.astype(np.uint8) * 255, gold.astype(np.uint8) * 255


@cache
def arrow_templates(sprite):
    import cv2
    import numpy as np
    from PIL import Image

    with Image.open(sprite) as image:
        edge, fill = arrow_colors(np.asarray(image.convert("RGB")))
    contours, _ = cv2.findContours(edge, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    mask = np.zeros_like(edge)
    cv2.fillConvexPoly(mask, cv2.convexHull(max(contours, key=cv2.contourArea)), 255)
    mask = cv2.dilate(mask, np.ones((3, 3), np.uint8))
    templates = []
    for angle in range(0, 360, 10):
        matrix = cv2.getRotationMatrix2D((24, 24), angle, 1)
        rot = lambda plane: cv2.warpAffine(plane, matrix, (49, 49))
        templates.append((rot(edge), rot(fill), rot(mask)))
    return templates


def player_marker(image, sprite):
    """Find the rotating ochre arrow even when a small map clamps the viewport."""
    import cv2
    import numpy as np
    from PIL import Image

    frame = image.convert("RGB").resize((1920, 1080), Image.Resampling.BILINEAR)
    edge, gold = arrow_colors(np.asarray(frame))
    contours, _ = cv2.findContours(gold, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if not (
            30 < x < 1840
            and 95 < y < 960
            and 7 <= w <= 48
            and 7 <= h <= 48
            and 28 <= cv2.contourArea(contour) <= 1000
        ):
            continue
        x, y = x + w // 2 - 32, y + h // 2 - 32
        patch = edge[y : y + 65, x : x + 65]
        if patch.shape != (65, 65):
            continue
        best = 0
        center = None
        for ref, color, area in arrow_templates(sprite):
            scores = cv2.matchTemplate(patch, ref, cv2.TM_CCORR_NORMED, mask=area)
            scores[~np.isfinite(scores) | (scores > 1.001)] = 0
            _, score, _, at = cv2.minMaxLoc(scores)
            if score < 0.42 or score <= best:
                continue
            ax, ay = x + at[0], y + at[1]
            actual = gold[ay : ay + 49, ax : ax + 49]
            fill_score = cv2.matchTemplate(
                actual, color, cv2.TM_CCORR_NORMED, mask=area
            )[0, 0]
            if fill_score <= 1.001 and (
                score >= 0.63 and fill_score >= 0.79 or fill_score >= 0.88
            ):
                best, center = score, (ax + 24, ay + 24)
        if center is not None:
            if not any(math.dist(center, p) < 6 for p in candidates):
                candidates.append(center)
    if len(candidates) != 1:
        return None
    x, y = candidates[0]
    return x * image.width / 1920, y * image.height / 1080


@cache
def minimap_templates(sprite):
    import cv2
    import numpy as np
    from PIL import Image

    with Image.open(sprite) as asset:
        alpha = asset.convert("RGBA").getchannel("A")
        alpha = np.asarray(alpha.crop(alpha.getbbox()))
    return [
        np.pad(cv2.resize(alpha, (round(h * alpha.shape[1] / alpha.shape[0]), h)), 2)
        for h in (14, 15, 16, 17, 18)
    ]


def visible_puzzle_symbols(image, sprite):
    """Return native screen coordinates. Edge-pinned icons have no metric map position."""
    import cv2
    import numpy as np
    from PIL import Image

    normalized = image.convert("L").resize((1280, 720), Image.Resampling.BILINEAR)
    left, top, cx, cy = 36, 22, 95, 81
    patch = np.asarray(normalized.crop((left, top, 155, 141)))
    proposals = []
    for template in minimap_templates(sprite):
        scores = cv2.matchTemplate(patch, template, cv2.TM_CCOEFF_NORMED)
        peaks = (scores == cv2.dilate(scores, np.ones((7, 7), np.uint8))) & (
            scores > 0.72
        )
        for y, x in zip(*np.where(peaks)):
            sx, sy = x + left + template.shape[1] / 2, y + top + template.shape[0] / 2
            if math.hypot(sx - cx, sy - cy) <= 48:
                proposals.append((float(scores[y, x]), sx, sy))
    unique = []
    for _, x, y in sorted(proposals, reverse=True):
        if all(math.hypot(x - ox, y - oy) > 6 for ox, oy in unique):
            unique.append((x, y))
    return [(x * image.width / 1280, y * image.height / 720) for x, y in unique]


@cache
def field_marker_templates(sprite):
    import cv2
    import numpy as np
    from PIL import Image

    with Image.open(sprite) as source:
        alpha = source.convert("RGBA").getchannel("A")
        shape = np.asarray(alpha.crop(alpha.getbbox()))
    return [
        np.pad(cv2.resize(shape, (round(h * shape.shape[1] / shape.shape[0]), h)), 3)
        for h in (9, 11, 13, 15)
    ]


def world_puzzle_marker(image, sprite):
    """Find a single Kibo glyph suspended on a vertical pointer in the world HUD."""
    import cv2
    import numpy as np
    from PIL import Image

    frame = np.asarray(image.convert("L").resize((1280, 720), Image.Resampling.BILINEAR))
    gray = frame.astype(np.int16)
    matches = []
    for ref in field_marker_templates(sprite):
        scores = cv2.matchTemplate(frame[65:610, 60:1220], ref, cv2.TM_CCOEFF_NORMED)
        peaks = (scores > 0.75) & (scores == cv2.dilate(scores, np.ones((7, 7), np.uint8)))
        for v, u in zip(*np.where(peaks)):
            x = int(u + ref.shape[1] // 2 + 60)
            y = int(v + ref.shape[0] // 2 + 65)
            if gray[y-5:y+5, x-5:x+5].max() < 208:
                continue
            strip = gray[y+13:y+30]
            # Real pointers have a narrow bright stem, even against moving foliage.
            for column in range(x-2, x+3):
                edges = np.maximum(strip[:, column-3], strip[:, column+3])
                if np.count_nonzero(strip[:, column] - edges > 14) >= 14:
                    if all(math.dist((x, y), p) > 6 for p in matches):
                        matches.append((x, y))
                    break
    return matches[0] if len(matches) == 1 else None


def read_markers(directory, map_id):
    rows = json.loads(
        (Path(directory) / f"markers_{SCENES[map_id]}.json").read_text("utf-8-sig")
    )
    return kibo_markers(rows, map_id)


def kibo_markers(rows, map_id):
    if not isinstance(rows, list):
        raise ValueError("Expected an array of public map markers")
    result = []
    seen = set()
    size = 2048 if map_id == "200000" else 8192
    for row in rows:
        if (row["t"], row["sub"]) != (7, 2):
            continue
        if type(row["id"]) is not int or row["id"] < 0 or not isinstance(row["n"], str):
            raise ValueError("Invalid public Kibo marker identity")
        key = f"{map_id}/{row['id']}"
        if key in seen or not all(
            isinstance(row[c], (float, int)) and 0 <= row[c] < size for c in ("x", "y")
        ):
            raise ValueError(f"Invalid marker {key}")
        seen.add(key)
        result.append({"id": key, "kind": row["n"], "x": row["x"], "y": row["y"]})
    return result


class Atlas:
    """Read the versioned feature layout in AzurAssistant/Vision/MapImageMatcher.cs."""

    def __init__(self, asset_dir, map_id):
        import cv2
        import numpy as np

        directory = Path(asset_dir)
        catalog = json.loads((directory / "maps.json").read_text("utf-8-sig"))
        self.map = next(m for m in catalog["Maps"] if m["Id"] == map_id)
        data = (directory / self.map["FeatureFile"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != self.map["FeatureSha256"].lower():
            raise ValueError("Map features do not match the AzurAssistant map catalog")
        magic, version, count, factor = struct.unpack_from("<4siid", data)
        if (magic, version) != (b"AZMF", 1) or len(data) != 20 + count * 520:
            raise ValueError("Unsupported AZMF map features")
        xy = np.frombuffer(data, "<f4", count * 2, 20).reshape(count, 2)
        self.points = xy * factor + (factor - 1) / 2
        self.descriptors = np.frombuffer(
            data, "<f4", count * 128, 20 + count * 8
        ).reshape(count, 128)
        self._index()

    @classmethod
    def from_overview(cls, image, map_id, atlas_size):
        """Build the same pixel-space matcher for a community map without an AZMF file."""
        import cv2
        import numpy as np

        obj = cls.__new__(cls)
        obj.map = {"Id": map_id}
        keys, obj.descriptors = cv2.SIFT_create(30000, contrastThreshold=0.012).detectAndCompute(
            np.asarray(image.convert("L")), None)
        if obj.descriptors is None:
            raise ValueError("No features on the home map")
        scale = atlas_size / image.width
        obj.points = np.float32([k.pt for k in keys]) * scale + (scale - 1) / 2
        obj._index()
        return obj

    def _index(self):
        import cv2
        self.matcher = cv2.FlannBasedMatcher(
            dict(algorithm=1, trees=4), dict(checks=96)
        )
        self.matcher.add([self.descriptors])
        self.matcher.train()
        self.sift = cv2.SIFT_create(4000, contrastThreshold=0.012)

    def match(self, image, crop=None, circular=False, near=None):
        """Return an affine transform from original frame pixels to atlas pixels, or None."""
        import cv2
        import numpy as np

        gray = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2GRAY)
        height, width = gray.shape
        left, top, right, bottom = crop or (0, 0, width, height)
        patch = gray[top:bottom, left:right]
        zoom = 1.7 if circular else 1.0
        mask = None
        if circular:
            patch = cv2.resize(patch, None, fx=zoom, fy=zoom)
            mask = np.zeros(patch.shape, np.uint8)
            center = (patch.shape[1] // 2, patch.shape[0] // 2)
            cv2.circle(mask, center, min(center) - 3, 255, -1)
            cv2.circle(mask, center, max(5, min(center) // 7), 0, -1)
        keys, descriptors = self.sift.detectAndCompute(patch, mask)
        if descriptors is None:
            return None
        points = self.points
        if near is None:
            pairs = self.matcher.knnMatch(descriptors, k=2)
        else:
            local = (np.abs(self.points - near) < 360).all(axis=1)
            if local.sum() < 8:
                return None
            points = self.points[local]
            pairs = cv2.BFMatcher().knnMatch(descriptors, self.descriptors[local], k=2)
        good = {}
        ratio = 0.84 if near is not None else 0.78
        for pair in pairs:
            if len(pair) == 2 and pair[0].distance < ratio * pair[1].distance:
                best = pair[0]
                if (
                    best.trainIdx not in good
                    or best.distance < good[best.trainIdx].distance
                ):
                    good[best.trainIdx] = best
        if len(good) < 8:
            return None
        screen = np.float32([keys[m.queryIdx].pt for m in good.values()]) / zoom + (
            left,
            top,
        )
        reference = points[[m.trainIdx for m in good.values()]]
        transform, inliers = cv2.estimateAffinePartial2D(
            screen, reference, method=cv2.RANSAC, ransacReprojThreshold=6
        )
        if transform is None:
            return None
        fit = inliers.ravel().astype(bool)
        if fit.sum() < 8 or fit.mean() < 0.35:
            return None
        span = np.ptp(screen[fit], axis=0)
        if (span < np.array((right - left, bottom - top)) * 0.18).any():
            return None
        if abs(math.degrees(math.atan2(transform[1, 0], transform[0, 0]))) > 7:
            return None
        return transform, int(fit.sum())
