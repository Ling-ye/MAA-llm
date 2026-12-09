"""Prepare a manual egg checklist offline. No game, network or input hooks."""
import argparse
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENES = {"100": "新芽山谷", "101": "弗利斯城邦"}
ROUTE_VIDEO = "https://www.bilibili.com/video/BV1uW1xzQEvY/"
CENTRAL_ANCHOR = 1010003


def distance(a, b):
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


def route(anchor, candidates):
    remaining = {p["id"]: p for p in candidates}
    if len(remaining) != len(candidates):
        raise ValueError("Duplicate candidate ID")
    chain = [anchor]
    while remaining:
        nxt = min(remaining.values(), key=lambda p: (distance(chain[-1], p), p["id"]))
        chain.append(remaining.pop(nxt["id"]))
    # An open route: do not make the player return to the starting node.
    while True:
        improved = False
        for left in range(1, len(chain) - 1):
            for right in range(left + 1, len(chain)):
                old = distance(chain[left - 1], chain[left])
                new = distance(chain[left - 1], chain[right])
                if right + 1 < len(chain):
                    old += distance(chain[right], chain[right + 1])
                    new += distance(chain[left], chain[right + 1])
                if new + 1e-8 < old:
                    chain[left:right + 1] = reversed(chain[left:right + 1])
                    improved = True
        if not improved:
            return chain[1:]


def plan(markers, scene, unlocked, limit=None):
    anchors = [p for p in markers if (p["t"], p["sub"]) == (1, 1)
               and p["id"] in unlocked and (scene != "101" or p["id"] != CENTRAL_ANCHOR)]
    if not anchors or {p["id"] for p in anchors} != set(unlocked):
        raise ValueError("Pass only confirmed same-map outdoor 星脉节点 IDs; central town is excluded")
    groups = {p["id"]: [] for p in anchors}
    candidates = [p for p in markers if (p["t"], p["sub"]) == (5, 1)]
    if len({p["id"] for p in candidates}) != len(candidates):
        raise ValueError("Duplicate candidate ID")
    for point in candidates:
        anchor = min(anchors, key=lambda p: (distance(point, p), p["id"]))
        groups[anchor["id"]].append(point)
    output = []
    for anchor in sorted(anchors, key=lambda p: p["id"]):
        local = sorted(groups[anchor["id"]], key=lambda p: (distance(anchor, p), p["id"]))
        output.append((anchor, route(anchor, local[:limit]), len(local)))
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--map", choices=SCENES, required=True)
    p.add_argument("--anchor", type=int, required=True, action="append",
                   help="Repeat for each confirmed unlocked outdoor node")
    p.add_argument("--limit-per-anchor", type=int, default=5)
    args = p.parse_args()
    if args.limit_per_anchor < 1:
        p.error("--limit-per-anchor must be positive")
    source = ROOT / "tools" / "azur-map" / f"markers_{args.map}.json"
    try:
        groups = plan(json.loads(source.read_text(encoding="utf-8-sig")), args.map, args.anchor,
                      args.limit_per_anchor)
    except (OSError, ValueError) as e:
        p.error(str(e))
    print(f"# {SCENES[args.map]} · 奇波蛋手动巡查\n")
    print(f"视频参考：{ROUTE_VIDEO}。下表来自本地地图索引，不是视频逐点转录。\n")
    print("先核对星脉已解锁及路线可达；地图 X/Y 是参考图像坐标，不是屏幕坐标。")
    print("点位、直线顺序和刷新均未实机验收；实机禁止骑乘、无法起飞或地形不通时，记录实际受阻原因。")
    print("记录日期与结果；只凭获得提示或背包变化记已拾取，不进行孵化。\n")
    for anchor, points, count in groups:
        print(f"## {anchor['n']}（{anchor['id']}） · 分组 {count} 个候选\n")
        print("|顺序|巢穴 ID|图册 X / Y|结果|")
        print("|---|---|---|---|")
        for i, row in enumerate(points, 1):
            print(f"|{i}|{row['id']}|{row['x']:.1f} / {row['y']:.1f}|未到场|")
        print(f"\n未列入本段：{count-len(points)} 个。\n")


if __name__ == "__main__":
    main()
