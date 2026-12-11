"""Public valley spawn records. Keep downloaded map data in the existing asset cache."""

from collections import defaultdict
from functools import cache
import heapq
import json
import math

from project_paths import local_config_dir

from azur_flight_scan import SCENES
from azur_map import MARKERS
from prepare_azur_assets import asset
from .farm_combat import FAMILIES

PETS = dict(
    zip((500043, 500044, 500045, 500185, 500573, 500574, 500575, 500360), FAMILIES)
)
DEX_URL = "https://promiliadex.com/map-data/100.json"
DEX_SHA = "5c260e1a11954bdf54c34bf2836002071ede10a00839c15a46aa501990e5edf1"
OLD_URL = "https://ap-map.csxylic.com/data/markers_100.json"
OLD_SHA = "89d21c83d65871f780018825e0a64ad7b30ce84c8644d441923040fed198f8e9"


def locations(data, old):
    scene = SCENES["100000"]
    if data["scene"]["id"] != 100 or data["difficulties"][0]["id"] != 1:
        raise ValueError("Expected Sprout Valley and difficulty I")
    catalog = [PETS.get(row["id"]) for row in data["kibos"]]
    sites = {}
    bosses = []

    def add(source, key, coords, names, levels=None):
        wx, wz, height = coords
        if not names:
            return
        x, y = scene.atlas_xy(wx, wz)
        if not all(map(math.isfinite, (x, y, height))) or not (
            0 <= x < 8192 and 0 <= y < 8192
        ):
            raise ValueError("Valley spawn outside the atlas")
        site = sites.setdefault(
            tuple(coords),
            {
                "id": f"{source}-{key}",
                "x": x,
                "y": y,
                "wx": wx,
                "wz": wz,
                "height": height,
                "species": [],
                "records": [],
                "levels": {},
                "cave": False,
            },
        )
        site["records"].append(f"{source}-{key}")
        for name in names:
            if name not in site["species"]:
                site["species"].append(name)
            if levels:
                site["levels"][name] = levels
        # Bat colonies can be on another terrain layer. Require onsite proof to clear one.
        site["cave"] |= any(name in FAMILIES[4:] for name in names)

    for r in data["b"]:
        for idx, _ in r[8]:
            if catalog[idx]:
                bosses.append(
                    {
                        "id": r[0],
                        "name": catalog[idx],
                        "xy": scene.atlas_xy(r[1], r[2]),
                        "level": r[10][0],
                        "height": r[3],
                    }
                )
    for r in data["k"]:
        names = [catalog[i] for i, count in r[7] if catalog[i] and count > 0]
        if names and r[8][0]:
            add("spawn", r[0], r[1:4], names, r[8][0])
    for r in data["r"]:
        if catalog[r[5]]:
            add("roaming", r[0], r[1:4], [catalog[r[5]]])
    for r in old:
        if (r["t"], r["sub"]) == (5, 3) and r["n"] in FAMILIES:
            if any(
                b["name"] == r["n"] and math.dist(b["xy"], (r["x"], r["y"])) < 1
                for b in bosses
            ):
                continue
            add("habitat", r["id"], [r["wx"], r["wz"], r["wy"]], [r["n"]])
    for site in sites.values():
        site["boss_levels"] = {b["name"]: b["level"] for b in bosses}
        # The low bat colonies share a floor with the native 常青之庭 boss transfer.
        # Its drawer is useful for travel, never as an attack target or cave receipt.
        entrances = [b for b in bosses if b["name"]=="怯影之翼" and site["cave"]
                     and abs(site["height"]-b["height"])<=3
                     and math.dist(b["xy"],(site["x"],site["y"]))<=390]
        if len(entrances)==1:
            gate=entrances[0];x,y=gate["xy"]
            site["cave_entry"]={"Name":gate["name"],"X":x,"Y":y,"LandingX":x,"LandingY":y,"ArrivalRadius":312}
        site["bosses"] = [
            b for b in bosses if math.dist(b["xy"], (site["x"], site["y"])) <= 160
        ]
    if set(n for site in sites.values() for n in site["species"]) != set(FAMILIES):
        raise ValueError("Incomplete valley farm species catalog")
    return list(sites.values())


@cache
def terrain_anchors():
    data = json.loads((MARKERS / "farm-valley.json").read_bytes())
    # Public object positions provide possible ground steps, never proof of a connected cave.
    points = {
        tuple(row[1:4]) for kind in ("g", "k", "r", "c", "t") for row in data[kind]
    }
    return points, [tuple(row[1:4]) for row in data["t"]]


def ground_detour(landing, site):
    points, nodes = terrain_anchors()
    scene = SCENES["100000"]

    def project(p):
        return scene.atlas_xy(*p[:2])

    start = min(nodes, key=lambda p: math.dist(project(p), landing))
    if math.dist(project(start), landing) > 60:
        return []
    finish = (site["wx"], site["wz"], site["height"])
    # Walk toward the destination through gradual elevation changes. A physical
    # wall or an incorrect layer is still detected by the ordinary onsite checks.
    stride = 65

    def cell(p):
        return math.floor(p[0] / stride), math.floor(p[1] / stride)

    grid = defaultdict(list)
    for point in points | {finish}:
        grid[cell(point)].append(point)
    best, previous = {start: 0}, {}
    queue = [(0, start)]
    while queue:
        cost, point = heapq.heappop(queue)
        if point == finish:
            chain = []
            while point != start:
                chain.append(point)
                point = previous[point]
            return [
                {"id": site["id"] + "/approach", "x": project(p)[0], "y": project(p)[1]}
                for p in reversed(chain[1:])
            ]
        if cost != best[point]:
            continue
        x, z = cell(point)
        for cx in range(x - 1, x + 2):
            for cz in range(z - 1, z + 2):
                for candidate in grid.get((cx, cz), ()):
                    length = math.dist(point[:2], candidate[:2])
                    climb = abs(point[2] - candidate[2])
                    if length > stride or climb > min(10, 1 + 0.45 * length):
                        continue
                    distance = cost + length + 3 * climb
                    if distance < best.get(candidate, math.inf):
                        best[candidate] = distance
                        previous[candidate] = point
                        heapq.heappush(queue, (distance, candidate))
    return []


def load_sites(*, download=False):
    if not download and not all(
        (MARKERS / name).is_file() for name in ("farm-valley.json", "markers_100.json")
    ):
        raise FileNotFoundError(
            "Prepare the valley route with: python scripts/azur_workflow.py farm --download-map"
        )
    asset(
        MARKERS,
        "farm-valley.json",
        DEX_URL,
        DEX_SHA,
        download,
        referer="https://promiliadex.com/",
    )
    asset(
        MARKERS,
        "markers_100.json",
        OLD_URL,
        OLD_SHA,
        download,
        referer="https://ap-map.csxylic.com/",
    )
    data, old = (
        json.loads((MARKERS / name).read_bytes())
        for name in ("farm-valley.json", "markers_100.json")
    )
    sites = locations(data, old)
    paths = local_config_dir() / "azur-farm-routes.json"
    if paths.is_file():
        verified = json.loads(paths.read_text("utf-8-sig"))
        for s in sites:
            route = verified.get(s["id"])
            if route:
                s["via"] = [
                    {"id": f"{s['id']}/via-{i}", "x": x, "y": y}
                    for i, (x, y) in enumerate(route["via"])
                ]
                if not all(0 <= p["x"] < 8192 and 0 <= p["y"] < 8192 for p in s["via"]):
                    raise ValueError("Farm route waypoint outside Sprout Valley")
                s["landmark"] = route.get("landmark")
    return sites
