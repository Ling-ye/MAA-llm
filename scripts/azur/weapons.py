"""Rotate named weapon commissions by the shared game day, with one sealed claim."""
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from azur_cloud import ScreenTimeout, observed_hud, words
from project_paths import PROJECT, config_path
from runner import atomic_json, game_day
from .daily_tasks import daily_field
from .state import frame_file

STAGE = "weapon-dungeon"
LEGACY = "character-experience"
THRESHOLD = 200
MULTIPLIER = 3
BASE_COST = 40
TRIPLE_COST = BASE_COST * MULTIPLIER
CATEGORY = "武备获取"
V = ("V", "Ⅴ")


def policy():
    def load(path):
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return next(game for game in data["games"] if game["game"] == "azur").get("weapon_dungeon")

    # An older local schedule may contain only the retired XP policy.
    default = load(PROJECT / "config.example/scheduled-daily.json")
    current = load(config_path("scheduled-daily.json"))
    if current is None:
        current = default
    if (not isinstance(current, dict) or not isinstance(current.get("rotation"), list)
            or sorted(current["rotation"]) != sorted(default["rotation"])
            or not all(current.get(k) == v for k, v in default.items() if k not in ("rotation", "rotation_start"))
            or current["stage"] != STAGE or current["category"] != CATEGORY
            or current["tier"] != 5 or current["base_cost"] != BASE_COST
            or current["reward_multiplier"] != MULTIPLIER or current["stamina_threshold"] != THRESHOLD):
        raise ValueError("Invalid weapon commission rotation or safety limits")
    return current


def preview(day=None):
    config = policy()
    day = day or game_day()
    index = (date.fromisoformat(day) - date.fromisoformat(config["rotation_start"])).days
    return {**config, "game_day": day, "target": config["rotation"][index % len(config["rotation"])]}


HEADER = (0, 0, 390, 111)
STAMINA = (1630, 10, 1780, 84)
TITLE = (1430, 278, 1820, 362)
CATEGORY_TAB = (1160, 965, 1550, 1070)
CARDS = (45, 140, 1345, 935)
COMMISSION_CARD = (1120, 630, 1620, 840)
TIERS = (1390, 364, 1810, 417)
COST = (1372, 585, 1610, 640)
SINGLE = (1610, 752, 1880, 830)
BODY = (260, 115, 1870, 1050)
CENTER = (240, 12, 1680, 490)
BOTTOM = (240, 644, 1890, 1070)


def read(frame, region):
    return [("".join(row["text"].split()), tuple(row["center"]))
            for row in words(frame, region) if row["score"] >= .80]


def one(rows, labels):
    found = [point for label, point in rows if label in labels]
    return found[0] if len(found) == 1 else None


def label(frame, region, *names):
    return one(read(frame, region), names)


def stamina(frame):
    hits = [re.fullmatch(r"(\d{1,3})/300", text) for text, _ in read(frame, STAMINA)]
    values = [int(hit[1]) for hit in hits if hit and int(hit[1]) <= 300]
    return values[0] if len(values) == 1 else None


def commission(frame):
    return bool(label(frame, HEADER, "日常委托") and stamina(frame) is not None)


def title_matches(frame, name):
    return [text for text, _ in read(frame, TITLE) if not text.isascii()] == [name]


def open_weapon(client, frame, name, rotation):
    if title_matches(frame, name):
        return frame
    tab = label(frame, CATEGORY_TAB, CATEGORY)
    if not tab:
        raise RuntimeError("未识别武备获取入口")
    client.click(tab)

    def visible(image):
        return [(text, point) for text, point in read(image, CARDS) if text in rotation]

    frame = client.wait(lambda im: commission(im) and visible(im), description="武备获取副本列表")
    seen = set()
    for _ in rotation:
        if title_matches(frame, name):
            return frame
        cards = visible(frame)
        point = one(cards, (name,))
        if point:
            client.click((point[0], point[1] - 45))
            return client.wait(lambda im: commission(im) and title_matches(im, name), description=name)
        indices = tuple(sorted(rotation.index(text) for text, _ in cards))
        if not indices or indices in seen or indices[0] <= rotation.index(name) <= indices[-1]:
            break
        seen.add(indices)
        # Pan only within a recognized commission list. Never select a neighbour.
        start, end = (1000, 550) if rotation.index(name) > indices[-1] else (550, 1000)
        client.check()
        if not client.backend.drag(start, 550, end, 550, duration=.55, gw=client.window):
            raise RuntimeError("武备获取列表滑动未确认")
        frame = client.wait(lambda im: commission(im) and visible(im) and visible(im) != cards,
                            description="武备获取列表翻页")
    raise RuntimeError(f"未能唯一定位{name}，不换本")


def fifth_position(rows, *, allow_highlight=False):
    if any(text in ("VI", "Ⅵ", "6", "Ⅶ", "VII") for text, _ in rows):
        return None
    markers = [point for text, point in rows if text in V]
    if markers:
        return markers[0] if len(markers) == 1 and 1670 <= markers[0][0] <= 1770 else None
    # OCR may lose a highlighted V. The IV offset is for reading the ring only.
    fourth = one(rows, ("IV", "Ⅳ"))
    if allow_highlight and fourth and 1625 <= fourth[0] <= 1685:
        return (fourth[0]+66, fourth[1])
    return None


def tier_control(frame):
    return fifth_position(read(frame, TIERS))


def selected_five(frame, name):
    # The card moves when the list scrolls. Its numeral must belong to the
    # named card and agree with the selection ring on the difficulty bar.
    card = label(frame, CARDS, name)
    if not card:
        return False
    x, y = card
    if not label(frame, (x-55, y-395, x+55, y-295), *V):
        return False
    point = fifth_position(read(frame, TIERS), allow_highlight=True)
    if not point:
        return False
    from PIL import Image
    img = frame.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR)
    cx, cy = (round(v / 1.5) for v in point)
    ring = ((-5,-13),(5,-13),(-11,-9),(11,-9),(-14,-1),(13,-1),(-10,8),(10,8),(0,12))

    def edge(x, y):
        return any(min(rgb := img.getpixel((dx, dy))) > 150 and max(rgb)-min(rgb) > 10
                   for dx in range(x-1, x+2) for dy in range(y-1, y+2))

    return sum(edge(cx+x, cy+y) for x, y in ring) >= 7


@dataclass(frozen=True)
class Quote:
    tier: int
    stamina: int
    base_cost: int
    start: tuple


def stage_quote(frame, name):
    if not commission(frame) or not title_matches(frame, name) or not selected_five(frame, name):
        return None
    action = label(frame, SINGLE, "单人挑战")
    costs = [re.fullmatch(r"领取奖励需要消耗(?:原初之流)?(\d+)", text) for text, _ in read(frame, COST)]
    cost = [int(match[1]) for match in costs if match]
    available = stamina(frame)
    if action and cost == [BASE_COST] and available is not None:
        return Quote(5, available, cost[0], action)
    return None


def open_commission(client):
    frame = client.frame()
    if commission(frame):
        return frame
    if not (label(frame, HEADER, "委托") and label(frame, COMMISSION_CARD, "日常委托")):
        hud = observed_hud(frame)
        if not daily_field(frame) or any(hud.get(k) for k in ("in_combat", "loading", "confirm_dialog")):
            raise RuntimeError("Weapon commission requires a verified safe field or the commission menu")
        client.key("f4")
        frame = client.wait(lambda im: label(im, HEADER, "委托") and label(im, COMMISSION_CARD, "日常委托"),
                            timeout=12, description="日常委托 card")
    client.click(label(frame, COMMISSION_CARD, "日常委托"))
    return client.wait(commission, timeout=14, description="日常委托 and original stamina")


def leave_commission(client):
    for _ in range(2):
        frame = client.frame()
        if daily_field(frame):
            return
        if not (commission(frame) or label(frame, HEADER, "委托")):
            raise RuntimeError("Cannot verify a safe return from the commission menu")
        client.key("esc")
        client.wait(lambda im: not commission(im) if commission(frame) else daily_field(im), timeout=8,
                    description="safe return from commission panel")
    if not daily_field(client.frame()):
        raise RuntimeError("Commission menu did not close to the field")


def manual_triple_available(frame):
    """Fail closed until this live view proves hand-claim and selectable 3×."""
    lines={name for name,_ in read(frame,BODY)}
    manual={"手动领取", "手动领取奖励", "自动领取:关闭", "自动领取：关闭",
            "自动领奖:关闭", "自动领取奖励:关闭", "自动领取奖励：关闭"}
    auto={"自动领取中", "自动领取:开启", "自动领取：开启", "自动领取奖励:开启",
          "自动领取奖励：开启", "自动领奖:开启", "自动领奖：开启", "单倍自动领取", "1倍自动领取"}
    triple={"三倍奖励可领取", "3倍奖励可领取", "可三倍领取", "可3倍领取",
            "三倍领取可用", "3倍领取可用"}
    return bool(lines & manual and lines & triple and not lines & auto)


def settlement(frame):
    if not label(frame, CENTER, "挑战成功", "挑战胜利", "委托完成", "挑战完成"):
        return None
    rows = read(frame, BOTTOM)
    base = one(rows, ("领取奖励", "单倍领取", "1倍领取", "1倍奖励"))
    triple = one(rows, ("三倍领取", "3倍领取", "三倍领取奖励", "3倍领取奖励", "领取三倍奖励", "领取3倍奖励"))
    texts = {t for t, _ in rows}
    cost = str(TRIPLE_COST)
    if base and triple and texts & {cost, f"消耗{cost}", f"{cost}原初之流", f"消耗{cost}原初之流", f"原初之流×{cost}"}:
        return triple
    return None


def auto_state(frame):
    # Buttons containing bare 自动战斗/automatic labels do not establish current state.
    rows = read(frame, BODY)
    stopped = one(rows, ("开启自动战斗", "自动战斗：关闭", "自动战斗:关闭"))
    running = one(rows, ("自动战斗中", "关闭自动战斗", "自动战斗：开启", "自动战斗:开启"))
    if bool(stopped) == bool(running):
        return None
    return ("on", running) if running else ("off", stopped)


def mutation(frame):
    texts = {t.rstrip("！!。") for t, _ in read(frame, (80, 15, 1870, 1060))}
    event = r"(?:奇波(?:的)?)?(?:因子|基因)突变"
    yes = any(re.fullmatch(rf"(?:本次)?(?:已)?(?:发生|触发|检测到)?(?:了)?{event}|"
                           r"(?:奇波|[一-龥]{1,10}的)?因子(?:已)?发生了?突变|奇波突变|突变选择|选择突变", t)
              for t in texts)
    no = any(re.fullmatch(rf"(?:本次)?未(?:发生|触发){event}|(?:奇波)?因子未发生突变", t)
             for t in texts)
    return "unknown" if yes == no else "occurred" if yes else "not_occurred"


def result_loot(frame):
    texts = {t for t, _ in read(frame, BODY)}
    return bool(texts & {"获得奖励", "获得", "奖励领取成功", "领取成功"} and
                any(re.fullmatch(r"星识经验[×xX+]?1200", t) for t in texts))


def battle_start(frame, name):
    if label(frame, CENTER, name+"V", name+"Ⅴ") and label(
        frame, CENTER, "挑战准备", "队伍配置", "出战编队"
    ):
        return label(frame, BOTTOM, "开始挑战", "确认出战")
    return None


def legacy_spent(row):
    return (row.get("status") in {"verified", "pending", "unknown"} or
            any(row.get(key) for key in ("claims", "claim_intent", "claim_submitted")))


def recheckable_skip(root, day, row, legacy):
    """Only an intact, observed threshold skip can become due again today."""
    from runner import game_day
    from supervised_evidence import contained, stamp

    if (legacy_spent(legacy) or legacy_spent(row) or not row
            or row.get("input_sent") is not False or type(row.get("claims")) is not int
            or row["claims"] != 0 or row.get("mutation") != "not_applicable"
            or row.get("mutation_open") or row.get("intent") or row.get("do_not_repeat")
            or row.get("stage") != preview(day)["target"] or not checklist(row, day)["skipped"]):
        return False
    try:
        folder = contained(root, row["evidence"])
        return (folder.is_relative_to((root / "evidence/azur").resolve())
                and game_day(stamp(row["time"])) == day
                and contained(root, folder / "after.png").stat().st_size > 0
                and json.loads(contained(root, folder / "receipt.json").read_bytes()) == {"task": STAGE, **row})
    except (OSError, KeyError, TypeError, RuntimeError, ValueError):
        return False


def run_weapon(client, journal):
    journal.require_resolved(LEGACY)
    journal.require_resolved(STAGE)
    prior = journal.rows.get(STAGE, {})
    if prior.get("status") == "verified":
        return {**prior, "already_recorded": True}
    if legacy_spent(prior):
        raise RuntimeError("同日已有武备提交记录，不重复消耗")
    plan = preview()
    name = plan["target"]

    def check_day():
        if game_day() != plan["game_day"] or journal.path.stem != "daily-" + plan["game_day"]:
            raise RuntimeError("游戏日已变更，停止本轮操作")

    def skip(reason, available=None):
        return journal.save(STAGE, status="nothing_available" if reason == "stamina_not_over_200" else "limited",
                            stage=name, reason=reason, remaining_stamina=available,
                            claims=0, mutation="not_applicable")

    check_day()
    if legacy_spent(journal.rows.get(LEGACY, {})):
        return skip("legacy_claim")
    frame = open_commission(client)
    available = stamina(frame)
    if available is None:
        raise RuntimeError("原初之流未核实")
    if available <= THRESHOLD:
        outcome = journal.observe(STAGE, frame, status="nothing_available", stage=name,
                                  reason="stamina_not_over_200", remaining_stamina=available,
                                  claims=0, mutation="not_applicable", input_sent=False)
        leave_commission(client)
        return outcome
    try:
        frame = open_weapon(client, frame, name, plan["rotation"])
        if not selected_five(frame, name):
            point = tier_control(frame)
            if not point:
                raise RuntimeError(f"{name} 第五级锁定或未识别")
            client.click(point)
        frame = client.wait(lambda im: stage_quote(im, name), description=f"{name} 第五级选中和单倍消耗40")
        first = stage_quote(frame, name)
        latest = client.frame()
        quote = stage_quote(latest, name)
        if not quote or quote != first or quote.tier != 5 or quote.stamina <= THRESHOLD:
            raise RuntimeError(f"{name} 第五级、体力或报价复核不一致")
        if not manual_triple_available(latest):
            outcome = skip("manual_claim_and_triple_not_verified", quote.stamina)
            leave_commission(client)
            return outcome
    except RuntimeError as exc:
        if isinstance(exc, ScreenTimeout) or type(exc) is RuntimeError:
            skip(str(exc), available)
        raise

    def execute():
        directory = Path(journal.rows[STAGE]["evidence"])

        def checkpoint(**facts):
            record = journal.save(STAGE, **{**journal.rows[STAGE], **facts})
            atomic_json(directory / "receipt.json", {"task": STAGE, **record})

        checkpoint(stage=name, tier=quote.tier, stamina_before=quote.stamina, mutation="unknown")
        check_day()
        client.click(quote.start)
        scene = client.wait(lambda im: battle_start(im, name) or auto_state(im) or settlement(im),
                            timeout=70, description="weapon team preparation or identified auto battle")
        if battle_start(scene, name):
            step=battle_start(scene, name)
            current=client.frame()
            if battle_start(current, name)!=step or not manual_triple_available(current):
                raise RuntimeError("Preparation does not positively confirm manual claim and available triple rewards")
            check_day()
            client.click(step)
            scene = client.wait(lambda im: auto_state(im) or settlement(im), timeout=75,
                                description="weapon auto battle status")
        auto = auto_state(scene)
        if auto and auto[0] == "off":
            client.click(auto[1])
            scene = client.wait(lambda im: (auto_state(im) or (None,))[0] == "on",
                                timeout=15, description="game auto combat enabled")
            auto = auto_state(scene)
        if not auto or auto[0] != "on":
            raise RuntimeError("No positive in-game automatic combat evidence")
        frame_file(scene, directory / "auto.png")
        win = client.wait(settlement, timeout=240, description="victory and explicit 120-stamina triple claim")
        frame_file(win, directory / "victory.png")
        submit = settlement(win)
        if not submit or settlement(client.frame()) != submit:
            raise RuntimeError("Triple claim control changed; do not click or replay")
        check_day()
        checkpoint(claim_intent=True, reward_multiplier=MULTIPLIER)
        client.click(submit)
        checkpoint(claim_submitted=True)
        gene = "unknown"

        def observe(im):
            nonlocal gene
            detected = mutation(im)
            if detected != "unknown" and gene != "occurred" and detected != gene:
                gene = detected
                checkpoint(mutation=gene, mutation_open=gene == "occurred")
                frame_file(im, directory / "mutation.png")
            return gene != "unknown"

        def claimed(im):
            observe(im)
            if result_loot(im):
                return True
            remaining = stamina(im)
            return (remaining is not None and quote.stamina-TRIPLE_COST <= remaining <= quote.stamina-TRIPLE_COST+3
                    and commission(im) and title_matches(im, name))

        result = client.wait(claimed, timeout=30, description="武备三倍奖励或对应体力扣减")
        frame_file(result, directory / "claim-result.png")
        if gene == "unknown":
            try:
                client.wait(observe, timeout=8, description="领取后的奇波因子突变提示")
            except ScreenTimeout:
                pass
        mutation_open = gene == "occurred" and mutation(client.frame()) == "occurred"
        return {"status": "verified", "stage": name, "tier": quote.tier, "stamina_before": quote.stamina,
                "mutation_open": mutation_open,
                "remaining_stamina": stamina(result), "natural_stamina_cost": TRIPLE_COST, "claims": 1,
                "reward_multiplier": MULTIPLIER, "mutation": gene,
                "reward_screen_identified": result_loot(result)}, result

    from dot_daily import followup_intent
    event = followup_intent(journal.root, "azur", STAGE)
    if event and (event["quote"]["remaining"] != quote.stamina or event["step"]["target"] != name
                  or not recheckable_skip(journal.root, plan["game_day"], prior, journal.rows.get(LEGACY, {}))):
        raise RuntimeError("Recheck original weapon skip and fresh Dot quote before combat")
    outcome = journal.submit(STAGE, latest, execute, intent=event["intent_id"] if event else None)
    if not outcome["mutation_open"] and commission(client.frame()):
        leave_commission(client)
    return outcome


def checklist(row, day=None):
    """Validate the actual target and tier instead of inferring them from a successful callback."""
    name = preview(day)["target"]
    status = row.get("status")
    reason = row.get("reason")
    verified = (status == "verified" and row.get("stage") == name and row.get("tier") == 5
                and row.get("claims") == 1 and row.get("reward_multiplier") == MULTIPLIER
                and row.get("natural_stamina_cost") == TRIPLE_COST
                and type(row.get("stamina_before")) is int and row["stamina_before"] > THRESHOLD)
    skipped = (status == "nothing_available" and reason == "stamina_not_over_200"
               and type(row.get("remaining_stamina")) is int and 0 <= row["remaining_stamina"] <= THRESHOLD)
    if verified:
        progress = f"{name} 第五级，已核实三倍领取一次，消耗 {TRIPLE_COST}"
    elif skipped:
        progress = f"原初之流 {row['remaining_stamina']}/300，未超过 200，未开打"
    elif reason == "manual_claim_and_triple_not_verified":
        progress = "未核实手动领取及三倍可用状态，未开打"
    elif reason == "legacy_claim":
        progress = "同日已有旧版体力本记录，不重复消耗"
    elif status == "verified":
        progress = "回执与今日目标、第五级或三倍消耗不符"
    elif row.get("claim_submitted"):
        progress = "三倍领取已发起，结算仍待复核，不重复提交"
    elif row.get("claim_intent"):
        progress = "三倍领取发送状态不明，不重复提交"
    elif status in ("pending", "unknown"):
        progress = "本轮操作未结算，不重复提交"
    else:
        progress = reason or "本轮未确认完成"
    gene = row.get("mutation", "unknown")
    mutation_text = {"occurred": "已观察到奇波因子突变", "not_occurred": "游戏明确显示未发生",
                     "not_applicable": "未开打，不适用"}.get(gene, "未确认")
    return {"target": name, "progress": progress, "verified": verified, "skipped": skipped,
            "mutation_open": bool(row.get("mutation_open")),
            "mutation": mutation_text, "mutation_status": gene}
