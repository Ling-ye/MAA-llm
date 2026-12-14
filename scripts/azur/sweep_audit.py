"""Offline cross-check of credited flight and switch timing. No cloud client or image upload."""

from collections import Counter
import json
import math
from itertools import islice
from statistics import median


def replay(survey, rows):
    """Check each disk by testing its four corners, independent of the live rasterizer."""
    import numpy as np
    from .sweep import CELL, RADIUS, radius_for_fix

    missing = survey.required.copy()
    counts = Counter()
    anchor = None
    timings = []
    for row in rows:
        event = row["event"]
        counts[event] += 1
        if event in ("climb", "obstacle", "clearance"):
            anchor = None
        if event == "height_check":
            anchor = row if row["stable_pairs"] >= 2 else None
        if event != "sample":
            continue
        if survey.low and (not anchor or row.get("surface", {}).get("xy") != anchor["xy"]):
            counts["excluded_unconfirmed"] += 1
            continue
        if (
            row["map"] != survey.key
            or row["flying"] is not True
            or row["from"] == row["to"]
            or row["from"] not in (1, 2, 3)
            or row["to"] not in (1, 2, 3)
            or row["inliers"] < 8
        ):
            raise ValueError("Observation not attributable to an airborne switch")
        gap = row.get("interval_s")
        if gap is not None:
            if not math.isfinite(gap) or gap <= 0:
                raise ValueError("Invalid switch interval")
            timings.append(gap)
        x, y = (v / survey.scale for v in row["xy"])
        if not (0 <= x <= survey.width and 0 <= y <= survey.width):
            raise ValueError("Fix outside this map")
        left, top = max(0, int((x - RADIUS) // CELL)), max(0, int((y - RADIUS) // CELL))
        right, bottom = int((x + RADIUS) // CELL) + 1, int((y + RADIUS) // CELL) + 1
        patch = missing[top:bottom, left:right]
        ry, rx = np.nonzero(patch)
        if not len(rx):
            continue
        dx, dy = (left + rx) * CELL - x, (top + ry) * CELL - y
        reach = radius_for_fix(row, survey.scale)
        inside = np.logical_and.reduce(
            [(dx + u) ** 2 + (dy + v) ** 2 <= reach**2 for u in (0, CELL) for v in (0, CELL)]
        )
        patch[ry[inside], rx[inside]] = False
    timings.sort()
    return {
        "identical_coverage": bool(
            np.array_equal(missing, survey.open)
            and counts["sample"] - counts["excluded_unconfirmed"] == survey.samples
            and counts["excluded_unconfirmed"] == survey.unresolved_samples
        ),
        "different_cells": int(np.count_nonzero(missing != survey.open)),
        "remaining": int(missing.sum()),
        "events": dict(counts),
        "interval_count": len(timings),
        "median_s": round(median(timings), 3) if timings else None,
        "p90_s": timings[math.ceil(0.90 * len(timings)) - 1] if timings else None,
        "over_2s": sum(g > 2 for g in timings),
    }


def audit(surveys):
    result = {}
    for key, s in surveys.items():
        if s.track.exists():
            with s.track.open(encoding="utf8") as stream:
                # Use the same prefix when the active worker appends new observations.
                evidence = replay(s, (json.loads(line) for line in islice(stream, s.record_count)))
        else:
            evidence = replay(s, ())
        result[key] = {**s.summary(), **evidence}
    return result
