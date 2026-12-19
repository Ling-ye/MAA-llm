"""Read local Atlos shards and project exploration targets into MaaEnd map space."""

from collections import Counter
from dataclasses import dataclass
import gzip
import json
import math
from pathlib import Path
import re
import struct

from maa_source import definition, git

ATLOS = "89d4b82398dc99613fe693f4f2ed9177cd39bcdf"
CLASSES = {
    "aurylene": "醚质",
    "talosite": "塔晶",
    "delta_bot": "电路拼图",
    "cratelocked": "机关宝箱",
    "cratesurprise": "惊喜宝箱",
    "crate_i": "宝箱",
    "crate_ii": "宝箱",
    "crate_iii": "宝箱",
    "protocol_dl": "协议采录桩",
    "protocol_dl_ii": "协议采录桩",
    "temporary_energy_alluvium": "暂存能量淤积点",
    "energy_alluvium": "能量淤积点",
    "gear_template": "装备制造模板",
    "repair_logic": "维修灵感点",
    "aero_salvage": "待回收物品",
    "guiding_butterflies": "引路蝴蝶",
    "pressure_plate": "压力板",
    "blight_core": "侵蚀核心",
    "wooden_box": "木箱",
    "rift_pillars_brace": "镇桩台裂隙",
}
PROFILES = {"WL_10": "WL10", "WL_16": "WL4"}
INTERIORS = {"WL_2": ("WL3", "indie_dg005"), "WL_4": ("WL2", "indie_dg007"), "WL_16": ("WL4", "indie_dg016")}
BASE = {
    "map01base": "ValleyIV_Base",
    "map02base": "Wuling_Base",
    "indie_dg005": "IndieDg005Base",
    "indie_dg007": "IndieDg007Base",
    "indie_dg016": "IndieDg016Base",
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def kind_of(code, types):
    if code in CLASSES:
        return CLASSES[code]
    category = types.get(code, {}).get("category", {})
    if category.get("sub") == "archives":
        return "情报档案"
    if code.endswith(("_package", "_auto_vender", "_instrument_safe")) or "_nodule_" in code:
        return "调查点"
    return None


@dataclass(frozen=True)
class Target:
    area: str
    uid: str
    kind: str
    xy: tuple
    height: float
    tier: int
    zone: str
    entry: str = ""
    path: tuple = ()
    unlock: tuple = ()
    leads_to: str = ""
    decks: tuple = ()

    @property
    def key(self):
        return f"{self.area}/{self.uid}"


def nav_planes(path):
    # Read only the zone table of the pinned BNAV pack, never load the game DLLs.
    with gzip.open(path, "rb") as stream:
        raw = stream.read(65536)
    if raw[:4] != b"BNAV" or struct.unpack_from("<H", raw, 4)[0] < 5:
        raise ValueError("Unexpected BaseNav pack")
    count = struct.unpack_from("<I", raw, 8)[0]
    start = raw.index(b"BGEO", 64)
    if raw[start + 8 : start + 20] != raw[12:24]:
        raise ValueError("BaseNav geometry mismatch")
    pos = start + struct.unpack_from("<Q", raw, start + 64)[0]
    planes = {}
    for _ in range(count):
        length = struct.unpack_from("<I", raw, pos + 4)[0]
        name = raw[pos + 48 : pos + 48 + length].decode()
        planes[name] = struct.unpack_from("<4f", raw, pos + 28)
        pos += 48 + length
    return planes


def transforms(folder):
    data = {}
    for name in ("outdoorMapTransforms.ts", "locatorTransform.ts"):
        source = (folder / name).read_text(encoding="utf8")
        for key, fields in re.findall(r"\b(VL|WL\d*):\s*\{([^{}]+)\}", source):
            values = dict(re.findall(r"(scaleX|offsetX|scaleZ|offsetZ):\s*(-?[\d.]+)", fields))
            data[key] = tuple(float(values[k]) for k in ("scaleX", "offsetX", "scaleZ", "offsetZ"))
    return data


def project(pos, transform, plane):
    # Atlos stores map Z first. Y is world height, never a horizontal map axis.
    z, x = pos
    ax, bx, az, bz = transform
    sx, tx, sy, ty = plane
    xy = (round((x - bx) / ax * sx + tx, 3), round(ty - (z - bz) / az * sy, 3))
    if not all(math.isfinite(c) and 0 <= c < 8192 for c in xy):
        raise ValueError("Unmapped coordinate")
    return xy


def anchors(src):
    folder = src / "assets/resource/pipeline"
    nodes = definition(folder / "SceneManager/SceneTeleportAnchor.json")
    entries = definition(folder / "Interface/SceneTeleportAnchor.json")
    result = {}
    for entry, node in entries.items():
        key = node.get("anchor", {}).get("__ScenePrivateMapTeleportPickAnchor")
        obj = nodes.get(key, {}).get("custom_recognition_param", {})
        if entry.startswith("SceneEnterWorld") and obj.get("icon") == "TeleportAnchor":
            result.setdefault(obj["zone"] + "_Base", []).append((tuple(obj["at"]), entry))
    return result


def relations(path):
    paths, unlocks, destinations = {}, {}, {}
    for row in read(path) if path.is_file() else ():
        typ, uid = row[0], str(row[1])
        if typ == "u":
            unlocks[uid] = row[3]
        elif typ == "r":
            destinations[uid] = str(row[2])
        elif typ == "b":
            # Newer shards include ordered game-space segments. A branch starts
            # back at its centre, so a flat list of planar endpoints skips it.
            if len(row) > 5 and row[5] and row[5][1]:
                route = []
                for _, start, end in row[5][1]:
                    if not route or math.dist(route[-1], start) > 0.1:
                        route.append(tuple(start))
                    route.append(tuple(end))
                paths[uid] = route
                continue
            path = []
            for stage in row[4]:
                if stage[0] == 2:
                    path.extend(p for segment in stage[1] for p in segment)
                else:
                    if stage[0] == 1:
                        path.append(stage[2])
                        for member in stage[1]:
                            path.extend((member, stage[2]))
                    else:
                        path.extend(stage[1])
            paths[uid] = path
        elif typ == "t":
            # Some indoor 2D trails are expressed in the outdoor projection.
            # Use their own scene's XYZ samples; an out-of-range trail must not hide the marker.
            if len(row) > 4 and row[4] and row[4][0].startswith("indie_dg"):
                paths[uid] = [tuple(xyz) for xyz in row[4][1]]
            else:
                paths[uid] = row[2]
    return paths, unlocks, destinations


def normalize(raw):
    if isinstance(raw, list):
        uid, z, x, y, tier, code = raw
    else:
        uid, code = raw["id"], raw["type"]
        z, x, y = (list(raw["pos"]) + [0])[:3] if "pos" in raw else (raw["z"], raw["x"], raw["y"])
        tier = raw.get("tier", 0)
    if not re.fullmatch(r"[\w-]+", str(uid)) or not all(math.isfinite(v) for v in (z, x, y)):
        raise ValueError("Invalid marker")
    return str(uid), (z, x), y, tier, code


class Atlas:
    def __init__(self, src, checkout=None):
        checkout = checkout or src.parent / "Atlos"
        if (
            git("rev-parse", "HEAD", cwd=checkout) != ATLOS
            or Path(git("rev-parse", "--show-toplevel", cwd=checkout)).resolve() != checkout.resolve()
            or git("--no-optional-locks", "status", "--porcelain", "--", "talos/src", cwd=checkout)
        ):
            raise ValueError("Expected clean, pinned Atlos sources")
        root = checkout / "talos/src"
        marker = root / "data/marker"
        types = read(marker / "type.json")
        overrides = {str(x["id"]): x for x in read(marker / "manual/overrides.json")}
        self.planes = nav_planes(src / "assets/resource/model/map/navmesh/base.nav.gz")
        coeff = transforms(root / "services/endfield")
        entries = anchors(src)
        self.names, self.areas, self.targets, self.excluded = {}, {}, {}, Counter()
        names = read(root / "locale/data/region/zh-CN.json")
        for region, base in (("VL", "map01base"), ("WL", "map02base")):
            for area in read(root / f"data/map/subregionData/{region}.json"):
                code = area["id"]
                self.names[code] = names[region]["sub"][area["name"]]["name"]
                paths, unlocks, destinations = relations(marker / f"behavior/data/{code}.json")
                rows = []
                for raw in read(marker / f"data/{code}.json"):
                    uid, pos, height, tier, typ = normalize(raw)
                    patch = overrides.get(uid, {})
                    if patch.get("op") == "delete" or not typ:
                        continue
                    pos = patch.get("pos", pos)
                    kind = "传送点" if typ == "tp_point" else kind_of(typ, types)
                    if not kind:
                        continue
                    profile, layer = PROFILES.get(code, region), base
                    if code == "WL_16" or (code == "WL_9" and uid.startswith("463")):
                        profile, layer = INTERIORS["WL_16"]
                    elif (code == "WL_2" and uid.startswith("256")) or (
                        code == "WL_4" and uid.startswith("262")
                    ):
                        profile, layer = INTERIORS[code]
                    zone = BASE[layer]

                    def convert(p, profile=profile, layer=layer):
                        if len(p) == 3:
                            x, _, z = p
                            sx, tx, sy, ty = self.planes[layer]
                            return round(x * sx + tx, 3), round(ty - z * sy, 3)
                        return project(p, coeff[profile], self.planes[layer])

                    try:
                        xy = convert(pos)
                        samples = paths.get(uid, ())
                        route = tuple(convert(p) for p in samples)
                        decks = tuple(p[1] if len(p) == 3 else None for p in samples)
                        keys = tuple(convert(p) for p in unlocks.get(uid, ()))
                    except ValueError:
                        self.excluded[code] += 1
                        continue
                    entry = ""
                    if kind == "传送点":
                        close = [e for pt, e in entries.get(zone, ()) if math.dist(pt, xy) <= 1]
                        if len(close) == 1:
                            entry = close[0]
                        elif zone.startswith("IndieDg"):
                            entry = "ExploreIndoorAnchor"
                    point = Target(
                        code,
                        uid,
                        kind,
                        xy,
                        height,
                        tier,
                        zone,
                        entry,
                        route,
                        keys,
                        destinations.get(uid, ""),
                        decks,
                    )
                    if point.key in self.targets:
                        raise ValueError("Ambiguous point " + point.key)
                    rows.append(point)
                    self.targets[point.key] = point
                self.areas[code] = rows

    def select(self, region=None):
        areas = [
            a
            for a in self.areas
            if not region or region in (a, self.names[a], a[:2], "武陵" if a.startswith("WL") else "四号谷地")
        ]
        if not areas:
            raise ValueError("No such exploration area")
        return sorted(areas, key=lambda a: (a != "WL_10", -len({p.kind for p in self.areas[a]})))

    def summary(self, region=None):
        result = {}
        for area in self.select(region):
            rows = self.areas[area]
            counts = Counter(p.kind for p in rows if p.kind != "传送点")
            result[area] = dict(
                name=self.names[area],
                targets=sum(counts.values()),
                kinds=dict(counts),
                anchors=sum(p.entry.startswith("SceneEnter") for p in rows),
                indoor_candidates=sum(p.entry == "ExploreIndoorAnchor" for p in rows),
                excluded=self.excluded[area],
            )
        return {"atlos": ATLOS, "areas": result, "game_action_performed": False}
