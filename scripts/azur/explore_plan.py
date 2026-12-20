"""Offline catalogue, evidence rules and work selection for the two large fields."""
from collections import Counter
from math import dist, isfinite
import re

from azur_map import MARKERS, SCENES
from .state import read

MAPS = ("100000", "101000")
REGIONS = {"100000": 5, "101000": 4}
COUNTERS = {"puzzle": "kibo_puzzles", "challenge": "exploration_challenges",
            "wumi": "wumi", "star": "star_melodies"}
KINDS = {(3, 1): "chest", (7, 1): "challenge", (7, 2): "puzzle", (7, 3): "wumi",
         (4, 1): "star", (4, 2): "star", (9, 6): "photo", (9, 5): "book",
         (1, 1): "node", (1, 2): "node", (6, 1): "boss", (6, 2): "boss", (6, 3): "boss"}
UNRESOLVED = {"unknown", "pending", "pending_verification", "unconfirmed_cast"}
PRIORITY = {k: i for i, k in enumerate(("chest", "puzzle", "challenge", "wumi", "star",
                                       "node", "photo", "book", "boss"))}


def catalog(map_id, path=MARKERS):
    from azur_kibo import guide_markers
    if map_id not in MAPS:
        raise ValueError("Only the valley and city are exploration targets")
    rows = read(path / f"markers_{SCENES[map_id]}.json", None)
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"Missing exploration catalogue for {map_id}. Run prepare first")
    points = []
    for r in rows:
        task = KINDS.get((r["t"], r["sub"]))
        if not task:
            continue
        if type(r["id"]) is not int or r["id"] < 0:
            raise ValueError("Invalid site ID")
        points.append(dict(task=task, kind=r["n"], id=f"{map_id}/{r['id']}", x=r["x"], y=r["y"]))
    points.extend(dict(p, task="puzzle") for p in guide_markers(map_id))
    seen = set()
    for p in points:
        # A city star and its associated mechanism can have the same public ID.
        identity = (p["task"], p["id"])
        if (identity in seen or not isinstance(p["kind"], str) or not p["kind"]
                or not all(type(p[c]) in (int, float) and isfinite(p[c]) and 0 <= p[c] < 8192
                           for c in ("x", "y"))):
            raise ValueError(f"Invalid or duplicate site {p['id']}")
        seen.add(identity)
    return points


def xy(point):
    return point["x"], point["y"]


def key(point, day):
    prefix = "chest/" + day if point["task"] == "chest" else point["task"]
    return prefix + "/" + point["id"]


def prior_puzzles(root):
    folder = root / "state/azur-kibo"
    history = read(folder / "survey.json", {})
    for path in folder.glob("[0-9]*-*.json"):
        row = read(path, {})
        if row.get("candidate"):
            history[row["candidate"]] = row
    return history


def unresolved_world(rows):
    return [k for k, r in rows.items() if r.get("status") in UNRESOLVED
            and any("/" + m + "/" in k for m in MAPS)]


def candidates(points, day, world, puzzles, visited, full=(), *, deferred_kind=None):
    # Two sources can refer to one mechanism. Never try a second alias of a
    # submitted site. Too-close neighbours remain gaps unless the panel settles it.
    guarded = [p for p in points if p["task"] == "puzzle"
               and puzzles.get(p["id"], {}).get("status") in UNRESOLVED | {"verified", "observed_no_increment"}]
    for point in points:
        task = point["task"]
        if task == "challenge" and deferred_kind is not None and point["kind"] == deferred_kind:
            continue
        k = key(point, day)
        row = puzzles.get(point["id"], {}) if task == "puzzle" else world.get(k, {})
        if task in full or k in visited or row.get("status") in UNRESOLVED | {"verified"}:
            continue
        if task == "chest" and any(old.endswith("/" + point["id"]) and old.startswith("chest/")
                                   and value.get("status") in UNRESOLVED for old,value in world.items()):
            continue
        if task == "puzzle":
            if any(other["id"] != point["id"] and dist(xy(point), xy(other)) <= 18
                   and ("page" in other) != ("page" in point) for other in guarded):
                continue
            if row.get("status") == "observed_no_increment":
                attempted = [row.get("element"), *row.get("earlier_elements", [])]
                if not point.get("element") or point["element"] in attempted:
                    continue
        yield point


def nearest(points, loc):
    # Prefer short detours to loot and mechanisms. Boss fights are a last resort.
    return min(points, key=lambda p: (p["task"] == "boss",
                dist(loc, xy(p)) + PRIORITY[p["task"]] * 16, p["id"]), default=None)


def map_puzzle_markers(frame, atlas):
    """Project bright adventure-map glyphs onto the same atlas as public sites."""
    import cv2
    import numpy as np
    from azur_map import minimap_templates
    from azur_navigation import map_fit
    from azur_cloud import map_title
    fit = map_fit(atlas,frame) if map_title(frame) else None
    if fit is None:
        return []
    grey = np.asarray(frame.convert("L").resize((1280,720)))
    hits = []
    for tile in minimap_templates(MARKERS/"tex_icon_mapnode_qibo.webp"):
        h,w = tile.shape
        score = cv2.matchTemplate(grey,tile,cv2.TM_CCOEFF_NORMED)
        peaks = (score>.72) & (score==cv2.dilate(score,np.ones((9,9),np.uint8)))
        for y,x in zip(*np.where(peaks)):
            if not (130 <= x <= 1150 and 125 <= y <= 610):
                continue
            crop = grey[y:y+h,x:x+w]
            if np.count_nonzero(crop>219)<45 or crop.max()<244:
                continue
            pos = fit[0] @ [(x+w/2)*frame.width/1280,(y+h/2)*frame.height/720,1]
            hits.append((float(score[y,x]),pos.tolist()))
    pins = []
    for _,pos in sorted(hits,reverse=True):
        if all(dist(pos,pin)>12 for pin in pins):
            pins.append(pos)
    return pins


def pinned_puzzle(points, pins, loc):
    """Only adjust the destination, never the site ID or its completion evidence."""
    matches = []
    for pin in pins:
        options = [(dist(xy(p),pin),p) for p in points if p["task"]=="puzzle"]
        options.sort(key=lambda pair:pair[0])
        if not options or options[0][0]>45 or (len(options)>1 and options[1][0]-options[0][0]<10):
            continue
        matches.append(dict(options[0][1], x=pin[0], y=pin[1]))
    return nearest(matches,loc)


def new_puzzle(map_id, pin, points, history):
    x,y = (int(round(float(v))) for v in pin)
    if not (0 <= x < 8192 and 0 <= y < 8192):
        return None
    if any(p["task"]=="puzzle" and dist(xy(p),(x,y))<=50 for p in points):
        return None
    prefix = map_id+"/live-"
    for site in history:
        if site.startswith(prefix) and re.fullmatch(r"\d+-\d+",site[len(prefix):]):
            if dist(tuple(map(int,site[len(prefix):].split("-"))),(x,y)) <= 24:
                return None
    return {"id":prefix+str(x)+"-"+str(y),"kind":"现场解谜机关","task":"puzzle","x":x,"y":y}


def confirmed_map_site(client, atlas, points, choices, loc, history):
    """Prefer a still-visible marker. Do not let a second name replay a tried site."""
    first = map_puzzle_markers(client.frame(),atlas)
    if not first:
        return None
    second = map_puzzle_markers(client.frame(),atlas)
    pins = [p for p in first if sum(dist(p,q)<6 for q in second)==1]
    mapped = pinned_puzzle(points,pins,loc)
    options = []
    if mapped and any(p["id"]==mapped["id"] and p["task"]=="puzzle" for p in choices):
        options.append(mapped)
    for pin in pins:
        site = new_puzzle(atlas.map["Id"],pin,points,history)
        if site:
            options.append(site)
    return nearest(options,loc)


def ratio(value):
    return (isinstance(value, dict) and type(value.get("total")) is int
            and type(value.get("completed")) is int and 0 <= value["completed"] <= value["total"]
            and value["total"] > 0)


def increment(before, after, task):
    field = COUNTERS[task]
    a, b = before.get(field), after.get(field)
    return bool(before.get("region") and before["region"] == after.get("region")
                and ratio(a) and ratio(b) and a["total"] == b["total"]
                and b["completed"] == a["completed"] + 1)


def progress_text(labels):
    """Read only a labelled map exploration value. Level 10 alone isn't proof."""
    text = "".join(labels).replace(" ", "").replace("％", "%")
    hit = re.search(r"(?:地图探索度|探索度|探索等级|地图等级)[：:]?(?:等级|Lv\.?)?(\d{1,3})(?:[./](\d+))?(%|级|MAX|已满级|满级)?", text, re.I)
    if not hit:
        return None
    value, other, suffix = hit.groups()
    full = (suffix == "%" and "/" not in hit[0] and int(value) == 100 and not int(other or 0)
            or suffix is not None and suffix.upper() in {"MAX", "满级", "已满级"})
    return {"text": hit[0], "full": full}


def completed_categories(map_id, regions):
    if len(regions) != REGIONS[map_id]:
        return set()
    return {kind for kind, field in COUNTERS.items()
            if all(ratio(r.get(field)) and r[field]["completed"] == r[field]["total"]
                   for r in regions.values())}


def map_full(map_id, regions):
    return (len(regions) == REGIONS[map_id]
            and all((r.get("progress") or {}).get("full") is True for r in regions.values()))


def counts(points):
    return dict(Counter("guide" if "page" in p else p["task"] for p in points))


def checkpoint(root, day, map_id, code):
    return root / "state/azur/explore" / day / (map_id + "-" + code + ".json")
