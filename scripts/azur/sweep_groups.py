"""Optional map hints for route ordering only. No position or rarity is treated as observed."""

import json
import math

from azur_flight_scan import SCENES

CACHE = "survey-habitat-cells-d06f610.json"
SOURCE = (
    "https://github.com/CabbirdAP/Cabbird/blob/"
    "d06f610b83e343cd528b44a005b713c0d63d4605/plugins/RarityScan/assets/map-data.json"
)


def group_locations(records, key, cell):
    """Convert an optional user-provided public location list to local grid indices."""
    scene = SCENES[key]
    width = int((scene.east - scene.west) / cell)
    bins = {}
    for group in records:
        if group["worldId"] != int(key[:3]):
            continue
        for member in group["members"]:
            if member.get("boss"):
                continue
            x, _, z = member["position"]
            if not (
                math.isfinite(x)
                and math.isfinite(z)
                and scene.west <= x < scene.east
                and scene.south < z <= scene.north
            ):
                raise ValueError("Habitat coordinate outside selected map")
            index = int((scene.north - z) // cell) * width + int((x - scene.west) // cell)
            bins[index] = bins.get(index, 0) | (2 if member.get("night") else 1)
    return sorted(bins.items())


def hints(directory, key, cell):
    path = directory / CACHE
    if not path.is_file():
        return {}
    data = json.loads(path.read_text("utf-8-sig"))
    if data["source"] != SOURCE or data["cell_m"] != cell:
        raise ValueError("Mismatched optional survey hints")
    scene = SCENES[key]
    width = int((scene.east - scene.west) / cell)
    groups = {}
    for index, flags in data["grids"][key]:
        if (
            type(index) is not int
            or not 0 <= index < width**2
            or type(flags) is not int
            or flags not in (1, 2, 3)
        ):
            raise ValueError("Invalid survey group")
        groups[divmod(index, width)] = flags
    return groups


def boss_locations(directory, key, records):
    """Navigation exclusions, never instructions to fight or evidence of observation."""
    points = [(r["x"], r["y"]) for r in records if r["t"] == 6 and r["sub"] in (2, 3)]
    path = directory / "survey-avoid-d06f610.json"
    if path.exists():
        cache = json.loads(path.read_text("utf-8-sig"))
        if cache["source"] != SOURCE or cache["atlas_size"] != 8192:
            raise ValueError("Unexpected survey avoidance data")
        for x, y in cache["points"][key]:
            if not (0 <= x < 8192 and 0 <= y < 8192):
                raise ValueError("Invalid obstacle coordinate")
            if not any(math.dist((x, y), other) < 15 for other in points):
                points.append((x, y))
    return points
