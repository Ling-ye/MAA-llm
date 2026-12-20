"""Persistent one-time exploration. No Maa imports or desktop access during preview."""

from __future__ import annotations

from collections import Counter
import datetime as dt
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import uuid

from endfield_atlas import Atlas, ATLOS, read
from maa_source import PINS, verify
from project_paths import runtime_root
from runner import atomic_json, now

DONE = {"verified", "already"}
HELD = {"submitting", "unknown", "partial", "moving"}
CN = dt.timezone(dt.timedelta(hours=8))


def state_dir(root):
    return root / "state/endfield-exploration"


def stop(root, *, resuming=False):
    marker = state_dir(root) / "STOP"
    if (root / "STOP").exists():
        raise RuntimeError("STOP: global pause")
    if marker.exists() and not (
        resuming and marker.is_file() and marker.read_bytes() == b"exploration-paused"
    ):
        raise RuntimeError("STOP: exploration paused")


def handoff_time(when):
    local = when.astimezone(CN)
    return local.hour == 4 and local.minute >= 45


def daily_complete(root, day):
    path = root / "state/scheduled-daily" / (day + ".json")
    if not path.is_file():
        return False
    data = read(path)
    results = data.get("results", {})
    return (
        data.get("game_day") == day
        and not data.get("active")
        and not data.get("selected")
        and data.get("cloud_pair") != "in_progress"
        and set(results) == {"arknights", "gf2", "endfield", "azur"}
        and all(row.get("reported") is True for row in results.values())
    )


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


MAP_COUNTERS = ("醚质", "储藏箱", "维修灵感点", "协议采录桩", "装备制造模板", "塔晶")


def expected_counts(rows):
    totals = Counter("储藏箱" if p.kind.endswith("宝箱") else p.kind for p in rows)
    return [(kind, totals[kind]) for kind in MAP_COUNTERS if totals[kind]]


def read_counters(rows, values):
    # Only attribute a slot if the complete ordered strip matches independent map totals.
    expected = expected_counts(rows)
    if len(expected) != len(values):
        return []
    counters = []
    for (kind, total), text in zip(expected, values):
        match = re.fullmatch(r"(\d{1,3})/(\d{1,3})", text.replace(" ", ""))
        if not match or int(match[2]) != total or int(match[1]) > total:
            return []
        counters.append(f"{kind}{match[1]}/{total}")
    return counters


def progress_counts(text):
    """Read only unambiguous named counters, never infer individual points from totals."""
    pairs = {}
    for label, number, total in re.findall(
        r"(调查点|储藏箱|醚质|塔晶|维修灵感点|协议采录桩|装备制造模板)[：:]?(\d+)/(\d+)", "".join(text)
    ):
        value = [int(number), int(total)]
        if value[0] > value[1] or not value[1] or (label in pairs and pairs[label] != value):
            return {}
        pairs[label] = value
    return pairs


def gaps(survey):
    after = survey.get("after", {})
    if not after.get("area_confirmed"):
        return {}
    return {kind: total - done for kind, (done, total) in progress_counts(after.get("progress", [])).items()}


def complete_counters(targets, survey):
    """Every mapped floor needs its own complete end-of-visit counter strip."""
    latest = survey.get("after", {})
    zones = {p.zone for p in targets}
    if not latest.get("area_confirmed") or latest.get("zone") not in zones:
        return False
    proofs = {**survey.get("zones", {}), latest["zone"]: latest}
    for zone in zones:
        proof = proofs.get(zone, {})
        if not zone or not proof.get("area_confirmed") or proof.get("zone") != zone:
            return False
        expected = {k: [n, n] for k, n in expected_counts(p for p in targets if p.zone == zone)}
        if not expected or progress_counts(proof.get("progress", [])) != expected:
            return False
    return True


def pickup_increment(before, after, p):
    if (
        not before.get("area_confirmed")
        or not after.get("area_confirmed")
        or before.get("zone") != p.zone
        or after.get("zone") != p.zone
    ):
        return False
    first, last = (progress_counts(v.get("progress", [])).get(p.kind) for v in (before, after))
    return bool(first and last and last[0] == first[0] + 1 and first[1] == last[1])


def account_id(text):
    matches = re.findall(r"(?<!\d)\d{8,12}(?!\d)", text.replace(" ", ""))
    if len(matches) != 1:
        raise ValueError("No unique Endfield identity on the current frame")
    return sha256(("endfield/explore/" + matches[0]).encode()).hexdigest()


class Journal:
    def __init__(self, root):
        self.root = root
        self.directory = state_dir(root)
        self.path = self.directory / "survey.json"
        self.data = (
            read(self.path)
            if self.path.is_file()
            else {"source": ATLOS, "maa": PINS["endfield"][2], "points": {}, "areas": {}}
        )
        if self.data["source"] != ATLOS or self.data["maa"] != PINS["endfield"][2]:
            raise ValueError("Review map/source changes before resuming")
        self.points = self.data["points"]

    def save(self):
        self.data["updated"] = now()
        atomic_json(self.path, self.data)

    def bind(self, identity):
        if self.data.get("account", identity) != identity:
            raise ValueError("Account changed; existing progress retained")
        self.data["account"] = identity
        self.save()

    def record(self, point, status, reason, images=(), *, reviewed_puzzle=None):
        old = self.points.get(point.key, {})
        if old.get("status") in DONE:
            raise ValueError("Cannot replay a settled or unresolved interaction")
        if old.get("status") == "unknown":
            if (
                not reviewed_puzzle
                or reviewed_puzzle != old.get("receipt")
                or self.audit()
                or point.kind != "电路拼图"
                or old["kind"] != point.kind
                or status != "verified"
                or len(images) < 3
                or len(set(images)) != len(images)
                or not old["images"]
                or not reason.strip()
            ):
                raise ValueError("Cannot replay a settled or unresolved interaction")
            original = self.root / old["images"][-1][0]
            stamps = [file.stat().st_mtime_ns for file in [original, *images]]
            if any(a >= b for a, b in zip(stamps, stamps[1:])):
                raise ValueError("Puzzle review needs subsequent ordered result frames")
            images = [original, *images]
        proofs = []
        for path in images:
            path = path.resolve(strict=True)
            path.relative_to((self.root / "runs").resolve())
            proofs.append([str(path.relative_to(self.root.resolve())), digest(path)])
        if status in DONE and (len(proofs) < 2 or proofs[0][1] == proofs[-1][1]):
            raise ValueError("Distinct before/after images are required")
        row = {
            "time": now(),
            "point": point.key,
            "kind": point.kind,
            "status": status,
            "reason": reason,
            "images": proofs,
            "prior": old.get("receipt"),
        }
        name = uuid.uuid4().hex + ".json"
        atomic_json(self.directory / "attempts" / name, row)
        self.points[point.key] = {**row, "receipt": name}
        self.save()

    def audit(self):
        errors = []
        for key, slots in self.data.get("fragments", {}).items():
            for slot, proof in slots.items():
                try:
                    if proof["status"] == "submitting" and self.points[key]["status"] in HELD:
                        continue
                    if (
                        slot not in {"0", "1", "2"}
                        or proof["status"] != "prompt_cleared"
                        or len(proof["images"]) != 2
                        or proof["images"][0][1] == proof["images"][1][1]
                    ):
                        raise ValueError("Invalid fragment receipt")
                    for name, hashed in proof["images"]:
                        file = (self.root / name).resolve(strict=True)
                        file.relative_to((self.root / "runs").resolve())
                        if digest(file) != hashed:
                            raise ValueError("Fragment evidence changed")
                except (KeyError, OSError, TypeError, ValueError) as exc:
                    errors.append([key + "/" + slot, str(exc)])
        moves = self.data.get("storage", [])
        for index, move in enumerate(moves):
            try:
                if (
                    move["status"] != "slot_freed"
                    or move["sha256"] == move["after_sha256"]
                    or not 1 <= move["occupied"] <= 40
                    or move.get("remaining") != move["occupied"] - 1
                ):
                    raise ValueError("Unverified depot transfer")
                for field, hashed in (("before", "sha256"), ("after", "after_sha256")):
                    file = (self.root / move[field]).resolve(strict=True)
                    file.relative_to((self.root / "runs").resolve())
                    if digest(file) != move[hashed]:
                        raise ValueError("Depot evidence changed")
            except (KeyError, OSError, TypeError, ValueError) as exc:
                errors.append(["storage/" + str(index), str(exc)])
        for area, survey in self.data["areas"].items():
            proofs = [survey[k] for k in ("before", "after") if k in survey]
            for proof in [*proofs, *survey.get("zones", {}).values()]:
                try:
                    file = (self.root / proof["image"]).resolve(strict=True)
                    file.relative_to((self.root / "runs").resolve())
                    if digest(file) != proof["sha256"]:
                        raise ValueError("map evidence changed")
                except (KeyError, OSError, ValueError, TypeError) as exc:
                    errors.append([area, str(exc)])
        for key, row in self.points.items():
            try:
                name = row["receipt"]
                if not re.fullmatch("[0-9a-f]{32}[.]json", name):
                    raise ValueError("receipt name")
                if read(self.directory / "attempts" / name) != {
                    k: v for k, v in row.items() if k != "receipt"
                }:
                    raise ValueError("receipt changed")
                if row["point"] != key or (row["status"] in DONE and len(row["images"]) < 2):
                    raise ValueError("incomplete evidence")
                for name, hashed in row["images"]:
                    path = (self.root / name).resolve(strict=True)
                    path.relative_to((self.root / "runs").resolve())
                    if digest(path) != hashed:
                        raise ValueError("evidence changed")
            except (OSError, KeyError, ValueError) as exc:
                errors.append([key, str(exc)])
        return errors

    def eligible(self, p, revisit=False):
        status = self.points.get(p.key, {}).get("status")
        return p.kind != "传送点" and (
            not status or (revisit and status in {"miss", "blocked", "unreachable"})
        )

    def report(self, atlas, region=None):
        areas = {}
        for area in atlas.select(region):
            targets = [p for p in atlas.areas[area] if p.kind != "传送点"]
            counts = Counter(self.points.get(p.key, {}).get("status", "pending") for p in targets)
            survey = self.data["areas"].get(area, {})
            remaining = gaps(survey)
            areas[area] = {
                "name": atlas.names[area],
                "total": len(targets),
                "counts": dict(counts),
                "survey": survey,
                "remaining": remaining,
                "excluded": atlas.excluded[area],
                "complete": bool(
                    targets
                    and complete_counters(targets, survey)
                    and not atlas.excluded[area]
                    and set(counts) <= DONE
                ),
            }
        pending = bool(self.data.get("storage_pending"))
        return {
            "status": "paused"
            if (self.directory / "STOP").exists() or (self.root / "STOP").exists()
            else "survey",
            "storage": {"recorded_moves": len(self.data.get("storage", [])), "pending": pending},
            "areas": areas,
            "unresolved": [k for k, r in self.points.items() if r["status"] in HELD],
            "verified_complete": not pending
            and bool(areas)
            and all(a["complete"] for a in areas.values())
            and not self.audit(),
        }


def plan_route(p, anchor=None):
    steps = []
    if anchor:
        if anchor.area != p.area or anchor.zone != p.zone or not anchor.entry:
            raise ValueError("Wrong teleport")
        steps.append(("teleport", anchor.entry))

    # Moving through a trigger can collect a reward. Reserve this point before moving.
    def move(xy, deck=None):
        target = {"action": "NAVMESH", "target": list(xy), "required": True}
        if deck is not None:
            target["target_deck_y"] = deck
        return target

    path = [move(xy) for xy in p.unlock]
    path.append(move(p.xy, p.height))
    if p.kind in ("引路蝴蝶", "醚质"):
        for i, xy in enumerate(p.path):
            if math.dist(xy, path[-1]["target"]) >= 1:
                path.append(move(xy, p.decks[i] if p.decks else None))
    steps.append(("walk", path))
    return steps


def nearest(points, pos, prioritise=False):
    def rank(p):
        nearby = math.dist(p.xy, pos)
        penalty = 1000 if p.kind in {"木箱", "压力板", "侵蚀核心", "待回收物品", "能量淤积点"} else 0
        return (penalty, 0 if prioritise and p.kind == "宝箱" else 1, nearby, p.key)

    return min(points, key=rank)


def receipt(kind, before, after):
    """A positive result must be new and specific to this interaction."""
    if after.cost or after.danger:
        return None
    if after.result == before.result or not after.result:
        return None
    if "已开启" in after.result and "储藏箱" in after.result and "宝箱" in kind:
        return "already", "储藏箱已开启"
    if kind in ("醚质", "塔晶", "装备制造模板", "协议采录桩", "维修灵感点"):
        if re.search(
            kind + r".{0,8}(?:\+|×|x|\d+\s*/|已收集|已激活)|(?:获得|收集|获取).{0,6}" + kind, after.result
        ):
            return "verified", kind + "收集提示"
    elif kind == "情报档案":
        if re.search(r"(?:新增|获得|收录|解锁).{0,6}(?:档案|情报)|(?:档案|情报).{0,5}已收录", after.result):
            return "verified", "新增情报"
    elif kind == "电路拼图":
        if re.search("修复成功|拼图已完成|修复完成", after.result):
            return "verified", "修复成功"
    elif kind.endswith("淤积点"):
        if re.search("挑战成功|淤积点已清除|净化完成", after.result):
            return "verified", "挑战完成"
    elif "宝箱" in kind or kind in {"调查点", "木箱", "待回收物品"}:
        if (
            before.intent(kind) == "interact"
            and after.intent(kind) != "interact"
            and re.search(
                "获得物品|获得道具|获得以下|开启成功|获得奖励|调查完成|回收成功|嵌晶玉[×x+]?\\d+",
                after.result,
            )
        ):
            return "verified", "互动后奖励"
    elif re.search("机关已激活|挑战成功|解除封锁|激活成功|侵蚀已清除", after.result):
        return "verified", "机关状态变化"
    return None


def linked_chest(p, rows):
    if p.kind != "暂存能量淤积点":
        return None
    matches = [
        t
        for t in rows
        if t.kind == "宝箱"
        and t.zone == p.zone
        and t.area == p.area
        and math.dist(t.xy, p.xy) < 1.5
        and abs(t.height - p.height) < 2
    ]
    return matches[0] if len(matches) == 1 else None


def fragments_observed(p, book):
    slots = book.data.get("fragments", {}).get(p.key, {})
    return (
        p.kind == "机关宝箱"
        and len(p.unlock) == 3
        and len(slots) == 3
        and all(
            slots.get(str(i), {}).get("status") == "prompt_cleared" and slots[str(i)].get("target") == list(t)
            for i, t in enumerate(p.unlock)
        )
    )


def hazard_prompt(game, p, view, action):
    return (
        view.world
        and not (view.danger or view.cost or view.combat or view.puzzle or view.in_map)
        and game.arrived(p, view)
        and view.prompts == [action]
        and not re.search(
            "任务接取|接受任务|接取任务|接受委托|接取委托|确认提交|是否接受|是否接取", view.dialog
        )
    )


def box_reward(text):
    return "获得" in text and bool(re.search(r"(?:衍质源石|折金票|嵌晶玉)[×xX+]\d+", text))


def open_chest(game, book, box, front, cleared=None):
    book.record(box, "submitting", "已核实唯一同位宝箱", [front])
    game.send_once(box, "打开", cleared=cleared)
    proof = []
    for path, text in game.reward_frames():
        if box_reward(text) and (not proof or digest(proof[0]) != digest(path)):
            proof.append(path)
        if len(proof) == 2:
            break
    after = game.inspect(box)
    if (
        len(proof) == 2
        and after.world
        and not (after.danger or after.cost or after.combat or after.prompts)
        and game.arrived(box, after)
    ):
        book.record(box, "verified", "打开后两帧获得物品提示", [front, *proof])
        return proof
    book.record(box, "partial", "已尝试开箱，奖励待核实，禁止重发", [front, *proof, game.save("hold")])
    return []


def reward_site_clear(game, box, v):
    return (
        v.world
        and not (v.combat or v.danger or v.cost or v.puzzle or v.in_map)
        and game.arrived(box, v)
        and not re.search("接取|接受任务|提交|交付|请选择|是否|购买|已领取|获得", v.dialog)
    )


def finish_hazard(game, book, p, box, proofs, v):
    """Continue only the post-combat half. Never submit the incident again."""
    if (
        book.points.get(p.key, {}).get("status") not in {"submitting", "partial"}
        or not book.eligible(box)
        or linked_chest(p, game.atlas.areas[p.area]) != box
    ):
        return "held"
    if not v.prompts and reward_site_clear(game, box, v):
        v = game.chest_side(box, v)
    if not hazard_prompt(game, box, v, "打开") or not game.chest_ready(box, v):
        book.record(p, "partial", "战后未核实同位箱与唯一打开提示，禁止重发", [*proofs, game.save("hold")])
        return "held"
    front = game.save("chest")
    if "获得" in game.observe("loot", snapshot=False):
        book.record(p, "partial", "先前奖励还在显示，未开箱", [*proofs, front])
        return "held"
    proof = open_chest(game, book, box, front, p)
    if proof:
        book.record(p, "verified", "暂存能量淤积点战斗结束且同点奖励已领取", [*proofs, front, *proof])
        return "done"
    book.record(p, "partial", "战后宝箱待核实，禁止重发", [*proofs, front])
    return "held"


def clear_hazard(game, book, p, box, view):
    import time

    if not book.eligible(box) or not hazard_prompt(game, p, view, "处理险情"):
        return "miss"
    before = game.save("hazard")
    book.record(p, "submitting", "处理险情，保留战斗和奖励回执", [before])
    game.send_once(p, "处理险情")
    battle = None
    for _ in range(6):
        time.sleep(0.8)
        v = game.inspect(p)
        if v.danger or v.cost or re.search("接取任务|接受任务|任务接取|接取委托|确认提交", v.dialog):
            break
        if v.combat and "暂存能量淤积点" in v.dialog:
            battle = game.save("incident")
            game.fight()
            time.sleep(2)
            v = game.inspect(p)
            break
        if not v.world:
            break
    if battle and v.world and not (v.combat or v.danger or v.cost or v.prompts or v.puzzle or v.in_map):
        if not re.search("接取|接受任务|提交|交付|请选择", v.dialog):
            game.walk(box, plan_route(box)[0][1])
            v = game.inspect(box)
            for _ in range(2):
                if (
                    not game.arrived(box, v)
                    or v.prompts
                    or v.combat
                    or v.cost
                    or v.danger
                    or v.puzzle
                    or v.in_map
                ):
                    break
                time.sleep(0.5)
                v = game.inspect(box)
    if not battle:
        book.record(p, "partial", "未核实险情战斗，禁止重新激活", [before, game.save("hold")])
        return "held"
    return finish_hazard(game, book, p, box, [before, battle], v)


def guide_pairs(rows):
    boxes = {p.uid: p for p in rows if p.kind == "宝箱"}
    links = {}
    for p in rows:
        box = boxes.get(p.leads_to)
        if p.kind == "引路蝴蝶" and box and box.area == p.area and box.zone == p.zone:
            links[p.key] = box
    counts = Counter(box.key for box in links.values())
    return {key: box for key, box in links.items() if counts[box.key] == 1}


def follow_guide(game, book, guide, box, anchor):
    if (
        guide_pairs([guide, box]).get(guide.key) != box
        or not guide.path
        or not book.eligible(guide, True)
        or not book.eligible(box, True)
    ):
        return "miss"
    start = game.save("guide-start")
    book.record(guide, "moving", "沿蝴蝶路径前往关联宝箱", [start])
    outcome = visit(game, book, box, anchor, via=guide)
    chest = book.points[box.key]
    if outcome == "done" and chest["status"] in DONE:
        book.record(
            guide,
            "already",
            "关联宝箱已核实，不另计奖励 " + box.key,
            [start, book.root / chest["images"][-1][0]],
        )
    elif outcome == "held":
        book.record(guide, "blocked", "需先核实关联宝箱 " + box.key, [start, game.save("guide-hold")])
    else:
        book.record(guide, "miss", "关联宝箱尚未核实 " + box.key, [start, game.save("guide-end")])
    return outcome


def visit(game, book, p, anchor=None, *, via=None):
    before = game.inspect(p)
    start = game.save("before")
    if before.danger or before.cost:
        raise RuntimeError("Unexpected screen before starting a point")
    book.record(p, "moving", "前往点位", [start])
    steps = plan_route(via or p, anchor)
    if p.kind == "醚质" and p.path and max(math.dist(xy, p.xy) for xy in p.path) < 5:
        # A small loop can be the object's idle animation. Scan at the actual marker first.
        steps[-1] = ("walk", steps[-1][1][:1])
    if via:
        trail = steps[-1][1]
        if math.dist(trail[-1]["target"], p.xy) > 1:
            trail.extend(plan_route(p)[0][1])
    if anchor and not game.teleport(anchor):
        book.record(p, "unreachable", "传送未核实", [start, game.save("teleport")])
        return "lost"
    if anchor:
        survey = book.data["areas"].setdefault(p.area, {})
        if "before" not in survey and not game.map_progress(p.area, book, "before"):
            book.record(p, "blocked", "无法核实区域统计或返回大世界", [start])
            return "lost"
        before = game.inspect(p)
        start = game.save("landing")
    if before.danger or before.cost:
        raise RuntimeError("Conflicting scene before movement")
    if not game.walk(p, steps[-1][1]):
        view = game.inspect(p)
        if not view.world and not view.combat and not view.cost and not view.danger and not view.in_map:
            if "脱离卡死" in view.dialog:
                if game.cancel_stuck(view):
                    book.record(
                        p, "unreachable", "已取消脱离卡死，重新选择路线", [start, game.save("recovered")]
                    )
                    return "lost"
                book.record(p, "blocked", "卡死警告未解除，保留现场", [start, game.save("stuck-hold")])
                return "held"
            if game.observe("dialogue")[0] == "next":
                scene, _ = game.advance_lines()
                if scene == "world":
                    view = game.inspect(p)
                else:
                    book.record(
                        p, "blocked", "对话需要选择或确认，保留现场", [start, game.save("dialogue-hold")]
                    )
                    return "held"
        if view.combat:
            game.fight()
            view = game.inspect(p)
        if (
            view.world
            and not view.danger
            and not view.cost
            and not view.combat
            and view.location
            and not game.arrived(p, view)
            and not receipt(p.kind, before, view)
            and not re.search("获得|已收集|已领取|接受任务|接取任务|接取委托", view.dialog)
        ):
            book.record(p, "unreachable", "路线终结但停在远处，未发送互动", [start, game.save("unreachable")])
            return "miss"
        if (
            not view.world
            or view.danger
            or view.cost
            or view.combat
            or view.in_map
            or view.puzzle
            or re.search("接取任务|接受任务|接取委托|确认提交", view.dialog)
        ):
            book.record(p, "partial", "途中状态改变，需核对", [start, game.save("partial")])
            return "held"
        if not view.location or not game.arrived(p, view):
            if receipt(p.kind, before, view) or re.search("获得|已收集|已领取", view.dialog):
                book.record(p, "partial", "途中出现奖励，保留现场核对", [start, game.save("partial")])
                return "held"
            book.record(p, "unreachable", "寻路未抵达", [start, game.save("unreachable")])
            return "miss"
    else:
        view = game.inspect(p)
    if view.combat:
        game.fight()
        view = game.inspect(p)
        if (
            p.kind in {"宝箱", "暂存能量淤积点", "机关宝箱", "惊喜宝箱"}
            and view.world
            and not view.prompts
            and not view.combat
            and not view.danger
            and not view.cost
            and not re.search("提交|任务接取|接取任务|接取委托|接受任务", view.dialog)
        ):
            # Fighting a guard may move us away from the chest. Do not retrigger its puzzle.
            pos = game.current_position()
            if pos and pos[0] == p.zone and 2.6 < math.dist(pos[1], p.xy) <= 55:
                game.walk(p, plan_route(p)[0][1][-1:])
                view = game.inspect(p)
    if not via and not view.prompts and not receipt(p.kind, before, view):
        view = game.final_approach(p, view)
    verdict = receipt(p.kind, before, view)
    if verdict and p.kind in ("醚质", "塔晶"):
        book.record(p, *verdict, [start, game.save("pickup")])
        return "done"
    if re.search("接受任务|任务接取|接取任务|接取委托|确认提交|是否接受|是否接取", view.dialog):
        book.record(p, "blocked", "任务或提交提示，暂停核对", [start, game.save("hold")])
        return "held"
    if view.intent(p.kind) == "cost" or p.kind == "能量淤积点":
        book.record(p, "blocked", "消耗或重度挑战未排除", [start, game.save("cost")])
        return "held" if view.cost else "blocked"
    if not game.arrived(p, view):
        book.record(p, "miss", "所在层或终点未确认", [start, game.save("location")])
        return "miss"
    if p.kind == "塔晶" and view.prompts == ["收集"]:
        view = game.reveal_crystal(p, view)
        if not game.collectible_crystal(p, view):
            book.record(p, "miss", "未能同时核实晶体和唯一收集提示", [start, game.save("occluded")])
            return "held" if view.cost or view.danger or not view.world or view.combat else "miss"
    if p.kind in ("醚质", "塔晶") and not view.combat and game.can_scan(p, view):
        return game.scan_pickup(p, book)
    if not view.prompts and view.world and not (view.danger or view.combat or view.cost):
        # The interaction prompt can appear after movement has reported arrival.
        view = game.inspect(p)
    if p.kind == "宝箱" and not via and not view.prompts and reward_site_clear(game, p, view):
        view = game.chest_side(p, view)
    for _ in range(3):
        if (
            view.danger
            or view.prompts
            or not view.world
            or view.cost
            or view.combat
            or not game.arrived(p, view)
        ):
            break
        view = game.turn_and_scan(p)
    if (
        view.danger
        or view.cost
        or view.combat
        or not game.arrived(p, view)
        or re.search("接受任务|接取任务|接取委托|确认提交|是否接受|是否接取", view.dialog)
    ):
        book.record(p, "blocked", "到达后场景或目标变化，未发送互动", [start, game.save("hold")])
        return "held"
    if (
        p.kind in {"宝箱", "机关宝箱", "惊喜宝箱"}
        and hazard_prompt(game, p, view, "打开")
        and game.unique_chest(p, view)
        and game.chest_ready(p, view)
    ):
        front = game.save("chest")
        if "获得" not in game.observe("loot", snapshot=False):
            return "done" if open_chest(game, book, p, front) else "held"
    if p.kind == "暂存能量淤积点" and hazard_prompt(game, p, view, "处理险情"):
        box = linked_chest(p, game.atlas.areas[p.area])
        if box and book.eligible(box):
            return clear_hazard(game, book, p, box, view)
    at = game.save("arrival")
    if view.intent(p.kind) != "interact" or view.danger or not view.world:
        reason = "需要消耗或建设" if view.cost else "未识别唯一免费互动，保留局部画面"
        book.record(p, "blocked" if view.cost else "miss", reason, [start, at])
        game.assistance(p)
        return "held" if view.cost or view.danger or not view.world else "miss"
    if p.kind == "电路拼图":
        fresh = game.inspect(p)
        if not hazard_prompt(game, p, fresh, view.prompts[0]) or fresh.intent(p.kind) != "interact":
            book.record(p, "miss", "修复提示发生变化，未按互动键", [at, game.save("changed")])
            return "held" if fresh.cost or fresh.danger or not fresh.world or fresh.combat else "miss"
    book.record(p, "submitting", "已预约单次互动", [start, at])
    proofs = [at]
    try:
        if p.kind == "电路拼图":
            verified, stages = game.solve_circuit(p, view.prompts[0])
            proofs.extend(stages)
            proofs.append(game.save("circuit-result"))
            if verified:
                book.record(p, "verified", "全部模块顺序修复并核实两帧奖励", proofs)
                return "done"
            book.record(p, "unknown", "电路模块或奖励未核实，禁止重复提交", proofs)
            game.assistance(p)
            return "held"
        after = game.interact(p, view)
        end = game.save("result")
        verdict = receipt(p.kind, view, after)
        if verdict:
            book.record(p, *verdict, [at, end])
            return "done"
        game.assistance(p)
        book.record(p, "unknown", "已互动，未核实目标结果，禁止重发", [at, end])
        return "held"
    except Exception:
        if book.points[p.key]["status"] == "submitting":
            book.record(p, "unknown", "互动中断，先核对原记录", proofs)
        raise


def landing_history(root, targets):
    """Use recent repeatable landing positions for route previews only."""
    entries = {a.entry: a for a in targets if a.entry.startswith("SceneEnterWorld")}
    samples = {}
    logs = sorted(
        (root / "runs").glob("endfield-explore-*/events.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    for path in logs[:300]:
        anchor = None
        try:
            with path.open(encoding="utf8") as stream:
                for line in stream:
                    event = json.loads(line)
                    action, entry = event.get("action"), event.get("entry")
                    if action == "terminal" and entry in entries and event.get("ok") is True:
                        anchor = entries[entry]
                    elif action == "task" and entry != "ExploreRead":
                        anchor = None
                    elif (
                        anchor
                        and action == "scene"
                        and event.get("world")
                        and not event.get("combat")
                        and event.get("position")
                    ):
                        zone, xy = event["position"]
                        recent = samples.setdefault(anchor.key, [])
                        if (
                            zone == anchor.zone
                            and len(recent) < 3
                            and len(xy) == 2
                            and math.dist(anchor.xy, xy) < 18
                        ):
                            recent.append(tuple(xy))
                        anchor = None
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return {
        key: points[0]
        for key, points in samples.items()
        if len(points) >= 2 and all(math.dist(points[0], xy) <= 1.8 for xy in points[1:])
    }


def previous_entry(book, p):
    """Match the failed attempt's own teleport, never an earlier point in the same log."""
    row = book.points.get(p.key, {})
    if row.get("status") != "unreachable" or not row.get("images") or not row.get("prior"):
        return None
    try:
        prior = row["prior"]
        if not re.fullmatch("[0-9a-f]{32}[.]json", prior):
            return None
        start = read(book.directory / "attempts" / prior)
        if start["point"] != p.key or start["status"] != "moving":
            return None
        run = (book.root / row["images"][0][0]).resolve().parent
        log = (run / "events.jsonl").resolve()
        log.relative_to((book.root / "runs").resolve())
        entries = []
        for line in log.read_text(encoding="utf8").splitlines():
            event = json.loads(line)
            name = event.get("entry", "")
            if (
                event.get("action") == "task"
                and name.startswith("SceneEnterWorld")
                and start["time"] <= event["time"] <= row["time"]
            ):
                entries.append(name)
        return entries[0] if len(entries) == 1 else None
    except (ValueError, TypeError, KeyError, OSError, AttributeError):
        return None


def choose_entry(options, routes, previous):
    """Prefer another confirmed route after a failure, but never an unbounded detour."""
    if not routes:
        return options[0]
    best = min(routes)
    alternatives = [r for r in routes if r[2].entry != previous and r[0] <= min(220, best[0] * 1.6 + 45)]
    if previous and best[2].entry == previous and alternatives:
        return min(alternatives)[2]
    return best[2]


def route_anchors(p, anchors):
    options = [a for a in anchors if a.zone == p.zone]
    # The lake island route can repeatedly drop the character in water when leaving the island.
    if len(options) > 1:
        options = [
            a
            for a in options
            if not (a.entry == "SceneEnterWorldWulingMarkerStoneLakeIslet" and math.dist(a.xy, p.xy) > 45)
        ]
    return sorted(options, key=lambda a: math.dist(a.xy, p.xy) + 3 * abs(a.height - p.height))


def nearby_pickups(pending, anchors, game=None):
    """Prioritize a few short approaches per zone without discarding the rest of the survey."""
    quick = []
    for p in pending:
        if p.kind not in ("醚质", "塔晶") or p.path:
            continue
        candidates = route_anchors(p, anchors)
        if not candidates:
            continue
        t = candidates[0]
        cost = math.dist(t.xy, p.xy) + 3 * abs(t.height - p.height)
        if cost <= 65:
            quick.append((cost, p.key, p))
    chosen = []
    for _, _, p in sorted(quick)[:6]:
        if game is not None:
            a = route_anchors(p, anchors)[0]
            length = game.preview(p, plan_route(p)[0][1], getattr(game, "landings", {}).get(a.key, a.xy))
            if length is None or length > 100:
                continue
        chosen.append(p)
        if len(chosen) == 2:
            break
    return chosen


def visible_misses(book, atlas, areas):
    """Choose only unclaimed stationary orbs still visible after the last free scan."""
    from endfield_explore_cloud import visible_aurylene

    candidates = {}
    for key, row in book.points.items():
        if row["status"] != "miss" or row["kind"] != "醚质" or key in book.data.get("pickup_rechecks", {}):
            continue
        p = atlas.targets.get(key)
        if not p or p.area not in areas or p.kind != "醚质" or p.path:
            continue
        for file, sha in row["images"]:
            path = (book.root / file).resolve()
            path.relative_to((book.root / "runs").resolve())
            if not path.name.startswith("scan-end-") or digest(path) != sha:
                continue
            import numpy as np
            from PIL import Image

            with Image.open(path) as im:
                if im.size == (1280, 720) and visible_aurylene(np.asarray(im.convert("RGB"))[:, :, ::-1]):
                    candidates.setdefault(p.area, []).append(p)
    return candidates


def sweep(game, book, atlas, region=None, limit=None, revisit=False, *, hazards_only=False, point=None):
    count = 0
    areas = atlas.select(region)
    passes = [(area, False) for area in areas]
    rechecks = {}
    if len(areas) > 1 and not any((revisit, point, limit, hazards_only)):
        rechecks = visible_misses(book, atlas, areas)
        passes = [(area, True) for area in dict.fromkeys([*rechecks, *areas])] + passes
    for area, short in passes:
        if handoff_time(dt.datetime.now(CN)):
            return "yield_daily"
        rows = atlas.areas[area]
        links = guide_pairs(rows)
        linked = {box.key for box in links.values()}
        pending = [
            p
            for p in rows
            if book.eligible(p, revisit)
            and p.key not in linked
            and (p.key not in links or (p.path and book.eligible(links[p.key], True)))
        ]
        if point:
            pending = [p for p in pending if point in (p.key, links.get(p.key, p).key)]
        if hazards_only:
            pending = [p for p in pending if (box := linked_chest(p, rows)) and book.eligible(box)]
        anchors = [p for p in rows if p.entry]
        if short:
            pending = rechecks.get(area, []) + nearby_pickups(pending, anchors, game)
        if not pending:
            continue
        survey = book.data["areas"].setdefault(area, {})
        if not anchors:
            survey["reason"] = "缺少已校准传送点"
            book.save()
            continue
        game.check()
        # Start with a surface anchor before visiting unverified interior entrances.
        pos = next((a.xy for a in anchors if a.entry.startswith("SceneEnter")), anchors[0].xy)
        current_zone = None
        misses = Counter()
        deferred = set()
        outcome = None
        while pending:
            game.check()
            if handoff_time(dt.datetime.now(CN)):
                return "yield_daily"
            if limit and count >= limit:
                break
            if (book.directory / "materials.local.json").is_file():
                from endfield_explore_storage import ensure_space

                if ensure_space(game, book, atlas):
                    current_zone = None
            pool = [t for t in pending if t.zone == current_zone] if current_zone else []
            if not pool:
                pool = [t for t in pending if not t.zone.startswith("Indie")] or pending
            # Briefly favour other mechanics after repeated misses. Never remove unseen points.
            pool = [t for t in pool if t.kind not in deferred] or pool
            hazards = [t for t in pool if (box := linked_chest(t, rows)) and book.eligible(box)]
            p = pool[0] if short else nearest(hazards or pool, pos, prioritise=count == 0)
            pending.remove(p)
            options = route_anchors(
                p, [a for a in anchors if a.key not in getattr(game, "locked_anchors", ())]
            )
            if not options:
                book.record(p, "unreachable", "当前分层尚无可校验入口")
                continue
            anchor = options[0]
            use_anchor = current_zone != p.zone or math.dist(p.xy, pos) > math.dist(p.xy, anchor.xy) + 70
            if (
                use_anchor
                and len(options) > 1
                and (
                    math.dist(p.xy, anchor.xy) > 85
                    or book.points.get(p.key, {}).get("status") == "unreachable"
                )
                and not p.zone.startswith("Indie")
            ):
                path = plan_route(p)[0][1][:1]
                routes = [
                    (length, a.key, a)
                    for a in options[:3]
                    if (length := game.preview(p, path, getattr(game, "landings", {}).get(a.key, a.xy)))
                    is not None
                ]
                anchor = choose_entry(options, routes, previous_entry(book, p))
            # Bag checks and route previews can straddle the handoff minute.
            if handoff_time(dt.datetime.now(CN)):
                return "yield_daily"
            if p in rechecks.get(area, []):
                if book.points[p.key]["status"] != "miss":
                    continue
                book.data.setdefault("pickup_rechecks", {})[p.key] = book.points[p.key]["receipt"]
                book.save()
            if p.key in links:
                outcome = follow_guide(game, book, p, links[p.key], anchor if use_anchor else None)
            else:
                outcome = visit(game, book, p, anchor if use_anchor else None)
            print(json.dumps({"point": p.key, "outcome": outcome, "time": now()}), flush=True)
            pending = [
                t
                for t in pending
                if book.eligible(t, revisit)
                or (t in rechecks.get(area, []) and t.key not in book.data.get("pickup_rechecks", {}))
            ]
            count += 1
            survey.update(last=p.key, checked=now())
            book.save()
            if outcome == "held":
                return "unknown" if book.points[p.key]["status"] in HELD else "blocked"
            if outcome == "lost":
                survey["reason"] = "未核实传送落点，保留区域"
                book.save()
                if not game.safe_world():
                    return "blocked"
                if use_anchor and anchor.key in getattr(game, "locked_anchors", ()):
                    survey["reason"] = "传送点未激活，改选其他入口"
                    book.save()
                    current_zone = None
                    if len(options) > 1 and p.key not in links and p not in rechecks.get(area, []):
                        pending.insert(0, p)
                    continue
                break
            if not game.safe_world():
                return "blocked"
            if outcome == "miss":
                misses[p.kind] += 1
            else:
                misses[p.kind] = 0
                deferred.discard(p.kind)
            current_zone = p.zone if outcome != "miss" else None
            pos = links.get(p.key, p).xy
            if outcome == "miss" and book.points.get(p.key, {}).get("status") == "unreachable":
                current_zone = None
            elif outcome == "miss" and hasattr(game, "current_position"):
                actual = game.current_position()
                if actual and actual[0] == p.zone:
                    current_zone, pos = actual
            if misses[p.kind] >= 3:
                survey.setdefault("review_kinds", [])
                if p.kind not in survey["review_kinds"]:
                    survey["review_kinds"].append(p.kind)
                deferred.add(p.kind)
                book.save()
                misses[p.kind] = 0
        if handoff_time(dt.datetime.now(CN)):
            return "yield_daily"
        if (
            "before" in survey
            and outcome not in (None, "lost")
            and not game.map_progress(area, book, "after")
        ):
            return "blocked"
        if limit and count >= limit:
            return "sampled"
    return "partial"


def dispatch(args):
    if args.action == "explore-plan":
        return Atlas(verify("endfield")).summary(args.region)
    if args.action in {"explore-status", "explore-audit"}:
        book = Journal(runtime_root())
        atlas = Atlas(verify("endfield"))
        report = book.report(atlas, args.region)
        if args.action == "explore-audit":
            report["evidence_errors"] = book.audit()
            if report["evidence_errors"]:
                report["status"] = "failed"
        return report
    if not args.execute:
        raise ValueError("Exploration requires --execute")
    if args.limit is not None and args.limit < 1:
        raise ValueError("Positive point limit required")
    if args.action == "explore-pause":
        from endfield_cloud import shared_root

        path = state_dir(shared_root()) / "STOP"
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf8") as f:
                f.write("exploration-paused")
        except FileExistsError:
            pass
        return {"status": "pause_requested", "game_action_performed": False}
    from endfield_explore_cloud import run

    return run(args)


def supervise(argv=None):
    """While yielding, no CloudWeb worker, session handle or daily lock remains open."""
    import argparse
    import subprocess
    import sys

    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["run", "resume"])
    parser.add_argument("--region")
    parser.add_argument(
        "--after-daily", action="store_true", help="Wait for the current recorded handoff before resuming"
    )
    parser.add_argument("--locked", action="store_true")
    parser.add_argument("--revisit", action="store_true")
    parser.add_argument("--hazards-only", action="store_true")
    parser.add_argument("--execute", action="store_true", required=True)
    args = parser.parse_args(argv)
    from endfield_cloud import shared_root
    from runner import exclusive_lock, game_day

    root = shared_root()
    command = [
        sys.executable,
        "-B",
        "-X",
        "utf8",
        str(Path(__file__).with_name("endfield_cloud.py")),
        "explore-" + args.action,
        "--execute",
        "--workflow-output",
    ]
    if args.region:
        command.extend(["--region", args.region])
    if args.locked:
        command.append("--locked")
    if args.revisit:
        command.append("--revisit")
    if args.hazards_only:
        command.append("--hazards-only")
    with exclusive_lock(state_dir(root) / "supervisor.lock"):
        handoff = Journal(root).data.get("handoff", {})
        if args.after_daily:
            if (
                handoff.get("status") != "yield_daily"
                or handoff.get("closed") is not True
                or not handoff.get("day")
                or handoff["day"] > game_day()
            ):
                raise RuntimeError("No verified daily handoff")
            wait_daily(root, handoff["day"])
        while True:
            proc = subprocess.run(command, capture_output=True, text=True, encoding="utf8", errors="replace")
            print(proc.stdout, flush=True)
            if proc.returncode:
                print(proc.stderr[-1800:], file=sys.stderr)
                return proc.returncode
            result = next(
                (
                    json.loads(line.split("=", 1)[1])
                    for line in proc.stdout.splitlines()
                    if line.startswith("MAA_WORKFLOW_RESULT=")
                ),
                None,
            )
            if not result:
                return 2
            if result["status"] != "yield_daily":
                return 0
            if result.get("closed") is not True:
                raise RuntimeError("Cloud session not confirmed closed for daily handoff")
            command[5] = "explore-run"
            wait_daily(root, result["day"])


def wait_daily(root, day):
    import time
    from runner import game_day
    from scheduled_daily import inventories

    print(json.dumps({"status": "waiting_daily", "day": day, "time": now()}), flush=True)
    while True:
        stop(root)
        current = game_day()
        if current < day:
            raise RuntimeError("Game clock moved backwards during daily handoff")
        if current > day:
            day = current
            print(json.dumps({"status": "waiting_daily", "day": day, "time": now()}), flush=True)
        if (
            daily_complete(root, day)
            and not handoff_time(dt.datetime.now(CN))
            and not inventories()
            and game_day() == day
        ):
            stop(root)
            print(json.dumps({"status": "daily_released", "day": day, "time": now()}), flush=True)
            return
        time.sleep(30)


if __name__ == "__main__":
    raise SystemExit(supervise())
