"""Escape incidental boss combat and keep its position out of quest routes."""

import heapq
import math
import re

from runner import atomic_json
from azur.state import read

LOG = "quest-boss-retreats.json"
AVOID_RADIUS_M = 34
NONCOMBAT = ("前往", "寻找", "调查", "询问", "尝试亲近", "查看", "观察", "收集",
             "拾取", "购买", "采集", "看望", "告知", "交谈", "与")
COMBAT = ("击败", "打败", "战斗", "作战", "讨伐", "消灭", "保护", "护送", "救下", "押送")


def incidental_boss(frame, items, hud, goal, *, protected=False):
    if (protected or not goal or not goal.startswith(NONCOMBAT)
            or any(word in goal for word in COMBAT)
            or not hud["in_combat"] or hud["confirm_dialog"] or hud["loading"]):
        return None
    # A sustained wide top-centre red bar and a level readout distinguish the
    # large boss HUD from ordinary enemies' floating names and health bars.
    import numpy as np
    w, h = frame.size
    a = np.asarray(frame.convert("RGB").crop((int(.327*w), int(.078*h),
                                               int(.62*w), int(.104*h))), dtype=int)
    if not a.size:
        return None
    red = (a[:, :, 0] > 130) & (a[:, :, 0] - a[:, :, 1] > 45) & (a[:, :, 0] - a[:, :, 2] > 30)
    if int(red.sum(axis=1).max()) < .32 * a.shape[1]:
        return None
    if not any(re.search(r"\bLv[.． ]*\d", t, re.I) and 320 < x < 450 and 48 < y < 88
               for t, (x, y) in items):
        return None
    names = [t.strip() for t, (x, y) in items if 445 < x < 835 and 20 < y < 61
             and re.search(r"[\u4e00-\u9fff]{2,}", t)]
    return names[0] if len(names) == 1 and names[0] not in goal else None


def _clear(a, b, hazards):
    dx, dy = b[0]-a[0], b[1]-a[1]
    norm = dx*dx + dy*dy
    for cx, cy, radius in hazards:
        p = max(0., min(1., ((cx-a[0])*dx + (cy-a[1])*dy) / norm)) if norm else 0.
        if math.hypot(a[0]+p*dx-cx, a[1]+p*dy-cy) < radius:
            return False
    return True


def avoiding_route(start, goal, hazards):
    """Return intermediate atlas points; None means there is no safe route."""
    if _clear(start, goal, hazards):
        return []
    points = [tuple(start), tuple(goal)]
    for x, y, r in hazards:
        points.extend((x + r*1.35*math.cos(i*math.tau/12),
                       y + r*1.35*math.sin(i*math.tau/12)) for i in range(12))
    queue, best = [(0., 0, [])], {0: 0.}
    while queue:
        cost, i, path = heapq.heappop(queue)
        if i == 1:
            return [list(points[j]) for j in path[:-1]]
        if cost > best.get(i, math.inf):
            continue
        for j, target in enumerate(points):
            new = cost + math.dist(points[i], target)
            if j != i and new < best.get(j, math.inf) and _clear(points[i], target, hazards):
                best[j] = new
                heapq.heappush(queue, (new, j, [*path, j]))
    return None


def hazards_for(directory, map_id):
    return [(*r["encounter_atlas_px"], r["radius_px"]) for r in read(directory / LOG, [])
            if r.get("map") == map_id and r.get("encounter_atlas_px") is not None]


def retreat(client, approach, directory, title, goal, boss, evidence):
    from azur_cloud import field, open_map_from_combat, stable_field
    from azur_navigation import position, travel

    atlas = approach.atlas
    path = directory / LOG
    rows = read(path, [])
    if rows and rows[-1].get("status") == "teleport_pending":
        raise RuntimeError("Previous boss retreat has an unverified landing")
    client.release()
    if not open_map_from_combat(client):
        return False
    loc, inliers = position(client, atlas)
    radius = AVOID_RADIUS_M * approach.scale
    row = {"map": atlas.map["Id"], "quest": title, "goal": goal, "boss": boss,
           "encounter_atlas_px": list(map(float, loc)), "radius_px": radius,
           "position_inliers": int(inliers), "evidence": str(evidence),
           "status": "teleport_pending"}
    if rows and rows[-1].get("status") == "landed" and rows[-1].get("quest") == title:
        old = rows[-1]
        if old.get("map") == row["map"] and math.dist(old["encounter_atlas_px"], loc) < radius:
            return False
    rows.append(row)
    atomic_json(path, rows)
    result = travel(client, atlas, loc, allowed_node=lambda n:
                    "星脉节点" in n["Name"] and
                    math.dist(loc, (n["LandingX"], n["LandingY"])) > radius)
    stable_field(client, field(client))
    row.update(status="landed", node=result["node"], landed_atlas_px=result["position"])
    atomic_json(path, rows)
    return True
