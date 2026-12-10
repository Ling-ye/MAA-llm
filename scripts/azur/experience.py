"""Same-day, one-triplet XP commission using exact CloudShell UI evidence."""
import re
from dataclasses import dataclass

from azur_cloud import ScreenTimeout, observed_hud, words
from .daily_tasks import daily_field
from .state import frame_file
from runner import atomic_json

STAGE = "character-experience"
NAME = "结晶萃取"
THRESHOLD = 200
MULTIPLIER = 3
FULL = (5, 4, 3, 2, 1)
ROMANS = dict(zip(("V", "IV", "III", "II", "I"), FULL))
ROMANS.update(dict(zip("ⅤⅣⅢⅡⅠ", FULL)))

HEADER = (0, 0, 390, 111)
STAMINA = (1630, 10, 1780, 84)
TITLE = (1430, 278, 1820, 362)
CRYSTAL_CARD = (492, 658, 743, 744)
COMMISSION_CARD = (1120, 630, 1620, 840)
TIERS = (1390, 364, 1810, 417)
COST = (1372, 585, 1610, 640)
SINGLE = (1610, 752, 1880, 830)
BODY = (260, 115, 1870, 1050)
CENTER = (240, 12, 1680, 490)
BOTTOM = (240, 644, 1890, 1070)
LOCK_STENCIL = (
    "....####....", "...##..##...", "...#....#...", "...#.##.#...",
    "...##..##...", ".##.####.#..", "..#.##..##.#", ".####..####.",
    ".####..####.", ".####..####.", ".#.##..##.#.", "..#.####.#..",
    "...##..##...", ".....##.....",
)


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


def locked_six(frame):
    """Positive padlock silhouette in the known last slot, not OCR absence."""
    from PIL import Image
    base = frame.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR)
    for x in range(1178, 1181):
        for y in range(252, 255):
            patch = base.crop((x, y, x+12, y+14))
            actual = [min(pixel) > 170 for pixel in patch.getdata()]
            model = [token == "#" for row in LOCK_STENCIL for token in row]
            positives = sum(a and b for a, b in zip(actual, model))
            if positives >= 37 and positives / sum(a or b for a, b in zip(actual, model)) >= .66:
                return True
    return False


def tier_control(frame):
    # Current recorded client: I–V plus a distinct locked sixth slot. An
    # unfamiliar/updated ladder must not result in a lower-tier submission.
    if not locked_six(frame):
        return None
    hits = [point for name, point in read(frame, TIERS)
            if ROMANS.get(name) == 5 and 1695 <= point[0] <= 1730]
    return hits[0] if len(hits) == 1 else (1710, 390) if selected_five(frame) else None


def selected_five(frame):
    from PIL import Image
    img = frame.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR)
    # In the selected state the right panel numeral often disappears from
    # OCR; corroborate the ring geometry with the large left card numeral.
    points = ((1135,247),(1145,247),(1129,251),(1151,251),
              (1126,259),(1153,259),(1130,268),(1150,268),(1140,272))
    def edge(x, y):
        return any(min(rgb:=img.getpixel((dx,dy)))>150 and max(rgb)-min(rgb)>10
                   for dx in range(x-1,x+2) for dy in range(y-1,y+2))
    return (sum(edge(x,y) for x,y in points)>=7
            and bool(label(frame,(556,344,658,392),"V","Ⅴ")))


@dataclass(frozen=True)
class Quote:
    tier: int
    stamina: int
    base_cost: int
    start: tuple


def stage_quote(frame):
    if not commission(frame) or not label(frame, TITLE, NAME) or not tier_control(frame) or not selected_five(frame):
        return None
    action = label(frame, SINGLE, "单人挑战")
    costs = [re.fullmatch(r"领取奖励需要消耗(?:原初之流)?(\d+)", text) for text, _ in read(frame, COST)]
    cost = [int(match[1]) for match in costs if match]
    if action and cost == [30]:
        return Quote(5, stamina(frame), cost[0], action)
    return None


def open_commission(client):
    frame = client.frame()
    if commission(frame):
        return frame
    if not (label(frame, HEADER, "委托") and label(frame, COMMISSION_CARD, "日常委托")):
        hud = observed_hud(frame)
        if not daily_field(frame) or any(hud.get(k) for k in ("in_combat", "loading", "confirm_dialog")):
            raise RuntimeError("XP requires a verified safe field or the commission menu")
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
          "单倍自动领取", "1倍自动领取"}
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
    if base and triple and texts & {"90", "消耗90", "90原初之流", "消耗90原初之流", "原初之流×90"}:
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
    texts = {t for t, _ in read(frame, BODY)}
    yes = texts & {"基因突变", "奇波突变", "发生基因突变", "已触发基因突变", "检测到基因突变", "突变选择", "选择突变"}
    no = texts & {"未发生基因突变", "未触发基因突变", "本次未发生基因突变", "无可用突变次数"}
    return "unknown" if bool(yes) == bool(no) else "occurred" if yes else "not_occurred"


def result_loot(frame):
    texts = {t for t, _ in read(frame, BODY)}
    return bool(texts & {"获得奖励", "获得", "奖励领取成功", "领取成功"} and
                any(re.fullmatch(r"(纯澈|清透|微光)的星脉结晶(?:[×xX]\d+)?", t) for t in texts))


def battle_start(frame):
    # Only a positively identified named preparation with a dedicated start
    # button. It must not match generic confirmations or auto-repeat prompts.
    if label(frame, CENTER, NAME, NAME + "V", NAME + "Ⅴ") and label(
        frame, CENTER, "挑战准备", "队伍配置", "出战编队"
    ):
        return label(frame, BOTTOM, "开始挑战", "确认出战")
    return None


def run_xp(client, journal):
    journal.require_resolved(STAGE)
    prior = journal.rows.get(STAGE, {})
    if prior.get("status") == "verified":
        return {**prior, "already_recorded": True}
    frame = open_commission(client)
    available = stamina(frame)
    if available <= THRESHOLD:
        outcome = {"status":"nothing_available", "remaining_stamina": available,
                   "reason":"stamina_not_over_200", "claims":0, "mutation":"not_applicable"}
        journal.save(STAGE, **outcome)
        leave_commission(client)
        return outcome
    if not label(frame, TITLE, NAME):
        card = label(frame, CRYSTAL_CARD, NAME)
        if not card:
            raise RuntimeError("Exact character/Lingzi XP commission card not recognized")
        # Card caption on the bottom border is not a reliable hit target.
        client.click((card[0]+14, card[1]-45))
        frame = client.wait(lambda im: commission(im) and label(im, TITLE, NAME),
                            description="结晶萃取 details")
    target = tier_control(frame)
    if not target:
        raise RuntimeError("Highest unlocked tier not established; no challenge submitted")
    if not selected_five(frame):
        client.click(target)
    frame = client.wait(stage_quote, description="结晶萃取 V, rightmost lock, 30-cost challenge")
    first = stage_quote(frame)
    latest = client.frame()
    quote = stage_quote(latest)
    if quote != first or quote.stamina <= THRESHOLD or quote.stamina < quote.base_cost * MULTIPLIER:
        raise RuntimeError("XP quote changed or natural stamina no longer eligible")
    if not manual_triple_available(latest):
        outcome={"status":"limited","reason":"manual_claim_and_triple_not_verified",
                 "remaining_stamina":quote.stamina,"claims":0,"mutation":"not_applicable"}
        journal.save(STAGE,**outcome)
        leave_commission(client)
        return outcome

    def execute():
        directory = journal.rows[STAGE]["evidence"]
        from pathlib import Path
        directory = Path(directory)
        def checkpoint(**facts):
            record = journal.save(STAGE, **{**journal.rows[STAGE], **facts})
            atomic_json(directory / "receipt.json", {"task": STAGE, **record})
        checkpoint(stage=NAME, tier=quote.tier, stamina_before=quote.stamina, mutation="unknown")
        client.click(quote.start)
        scene = client.wait(lambda im: battle_start(im) or auto_state(im) or settlement(im),
                            timeout=70, description="XP team preparation or identified auto battle")
        if battle_start(scene):
            step=battle_start(scene)
            current=client.frame()
            if battle_start(current)!=step or not manual_triple_available(current):
                raise RuntimeError("Preparation does not positively confirm manual claim and available triple rewards")
            client.click(step)
            scene = client.wait(lambda im: auto_state(im) or settlement(im), timeout=75,
                                description="XP auto battle status")
        auto = auto_state(scene)
        if auto and auto[0] == "off":
            client.click(auto[1])
            scene = client.wait(lambda im: (auto_state(im) or (None,))[0] == "on",
                                timeout=15, description="game auto combat enabled")
            auto = auto_state(scene)
        if not auto or auto[0] != "on":
            raise RuntimeError("No positive in-game automatic combat evidence")
        frame_file(scene, directory / "auto.png")
        win = client.wait(settlement, timeout=240, description="victory and explicit 90-stamina triple claim")
        frame_file(win, directory / "victory.png")
        submit = settlement(win)
        if settlement(client.frame()) != submit:
            raise RuntimeError("Triple claim control changed; do not click or replay")
        checkpoint(claim_intent=True, reward_multiplier=MULTIPLIER)
        client.click(submit)
        checkpoint(claim_submitted=True)
        limit = quote.base_cost * MULTIPLIER
        result = client.wait(
            lambda im: mutation(im) == "occurred" or result_loot(im)
                        or (commission(im) and stamina(im) <= quote.stamina - limit + 3),
            timeout=30, description="triple XP reward, mutation or stamina deduction")
        frame_file(result, directory / "claim-result.png")
        gene = mutation(result)
        loot = result_loot(result)
        remaining = stamina(result)
        if gene == "unknown":
            # Mutation overlays can be delayed until immediately after the reward.
            # Observe without sending a second click or navigating away.
            try:
                later = client.wait(lambda im: mutation(im)!="unknown",timeout=5,
                                    description="explicit post-claim mutation disposition")
            except ScreenTimeout:
                pass
            else:
                gene = mutation(later)
                frame_file(later, directory / "mutation.png")
        if not loot and not (remaining is not None and quote.stamina-limit <= remaining <= quote.stamina-limit+3):
            # A mutation popup may require the player to choose; do not touch it,
            # replay the claim or treat the pending charge as settled.
            checkpoint(mutation=gene)
            raise RuntimeError("Mutation displayed or reward unclear; claim must be reviewed, not replayed")
        return {"status":"verified", "stage":NAME, "tier":quote.tier, "stamina_before":quote.stamina,
                "remaining_stamina":remaining, "natural_stamina_cost":limit, "claims":1,
                "reward_multiplier":MULTIPLIER, "mutation":gene, "reward_screen_identified":loot,
                "mutation_note":"no explicit mutation outcome was visible" if gene=="unknown" else None}, result

    outcome = journal.submit(STAGE, latest, execute)
    # Do not close a mutation choice or an unfamiliar reward overlay.
    if commission(client.frame()):
        leave_commission(client)
    return outcome



def checklist(row):
    """Presentation never treats no pop-up, a pending charge, or a skip as no mutation."""
    status = row.get("status")
    mutation = {
        "occurred":"已观察到基因突变", "not_occurred":"游戏明确显示未发生",
        "unknown":"未确认（不能据未看到弹窗判断未发生）", "not_applicable":"未开打，不适用",
    }.get(row.get("mutation"), "未确认")
    if status == "verified" and row.get("claims") == 1 and row.get("reward_multiplier") == 3:
        progress = f"结晶萃取 {row.get('tier', 5)} 档，已核实三倍领取一次（角色／灵子共用）"
    elif status == "nothing_available" and row.get("reason") == "stamina_not_over_200":
        progress = f"原初之流 {row['remaining_stamina']}/300，未超过 200，未开打"
    elif row.get("reason") == "manual_claim_and_triple_not_verified":
        progress = "未核实手动领取及三倍可用状态，未开打"
    elif row.get("claim_submitted"):
        progress = "三倍领取已发起，结算仍待复核，不重复提交"
    elif row.get("claim_intent"):
        progress = "三倍领取发送状态不明，不重复提交"
    elif status in ("pending", "unknown"):
        progress = "本轮操作未结算，不重复提交"
    else:
        progress = "本轮未确认完成"
    return {"experience":progress,"mutation":mutation}
