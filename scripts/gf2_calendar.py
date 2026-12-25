"""Read-only CN event reminders. No authorization or game input."""
from datetime import datetime, timedelta, timezone
from gf2_modes import review_modes
from gf2_periodic import CHECKS

CN = timezone(timedelta(hours=8))
RELIC_SUPPLY = "relic-daily-supply"
ANNIVERSARY_START = datetime(2026, 12, 15, 12, tzinfo=CN)
ANNIVERSARY_END = datetime(2027, 1, 26, 9, tzinfo=CN)


def relic_open(now):
    return datetime(2026, 12, 15, 12, tzinfo=CN) <= now < datetime(2027, 1, 25, 5, tzinfo=CN)


def shop_checks():
    # Reset labels belong to individual offers, even within the same store.
    return {
        "daily": ["商城每日补给箱，仅限显示免费的一份"],
        "weekly": [
            "周周乐免费档",
            "调度商店先查访问许可、增域存量条 T4/T3/T2，再查萨狄斯金、战场报告和解析图纸",
            "家具定向调整查转录导体序三至序五",
            "讯段交易查基原信息核，先核实当月访问许可还差多少",
            "声望商店查火控校准芯片、泛用链式键，兼顾限定专访许可",
        ],
        "monthly": ["讯段交易查访问许可", "家具定向调整查基原信息核、全能秘方及新装许可"],
        "limited": ["荣誉商行、声望限定商品和当期活动兑换，按货架剩余限购复核"],
        "review": "仅在获准范围内核对免费代币、限购周期、余量与总价。每笔复核到账和余额，不买付费或随机商品。",
    }


def review_plan(now=None):
    now = now or datetime.now(CN)
    if now.tzinfo is None:
        raise ValueError("GF2 review needs an aware timestamp")
    now = now.astimezone(CN)
    signins, modes, exchange = [], [], []
    if datetime(2026, 12, 15, 12, tzinfo=CN) <= now < datetime(2027, 2, 1, 5, tzinfo=CN):
        exchange.append("天命终轨")
    if datetime(2026, 12, 15, 12, tzinfo=CN) <= now < datetime(2027, 1, 29, 5, tzinfo=CN):
        modes.append("巧思茶歇（先核任务期与领奖期）")
        if now < datetime(2027, 1, 26, 5, tzinfo=CN):
            modes.extend(["茶歇时光与资深猎人，核对每 60 点进度",
                          "活动层寻宝 30 份，回看其他途径",
                          "每日订单、今日要务、扩编实练和运动奖励"])
    if ANNIVERSARY_START <= now < ANNIVERSARY_END:
        signins.extend(["庆典特别馈赠", "欢聚乐章", "前线召集令"])
        if now < datetime(2027, 1, 1, 5, tzinfo=CN):
            signins.append("回响计划")
        if now < datetime(2027, 1, 5, 9, tzinfo=CN):
            signins.append("荣光议程")
            modes.append("同行预演，按莉丝贝特、针、威玛西娜、埃芙各自的首通勾核对")
        if relic_open(now):
            modes.append("危区探遗，深度不超过 3 时复核索米的关怀每日补给")
            modes.append("深境回响，探遗深度至少 5 时检查突破目标、撤离评级与筹码兑换")
        if now < datetime(2026, 12, 21, 5, tzinfo=CN):
            modes.append("裂变·补给作战和心智勘测，分别核实今日加成次数")
        if now >= datetime(2026, 12, 21, 5, tzinfo=CN):
            signins.append("庆典补给")
        modes.extend(["天命终轨剧情、英雄及独立挑战", "枷锁券库存与 LF 物资首通", "奠基纪行", "燃力运动"])
        if now >= datetime(2026, 12, 19, 5, tzinfo=CN):
            modes.append("运动转播站第二场开放状态")
        if now >= datetime(2026, 12, 21, 5, tzinfo=CN):
            modes.append("运动转播站第三场开放状态")
        if now >= datetime(2027, 1, 5, 9, tzinfo=CN):
            modes.append("维护后复查下篇、迭代回廊和妄想大冒险的实际开放时间")
        if now < datetime(2026, 12, 28, 5, tzinfo=CN):
            signins.append("霁色协约")
            modes.append("霁色协约免费档")
            modes.append("霁色协约按累计登录天数查上排每一格，前几天也可能漏领，保留下排进阶激励")
        if datetime(2026, 12, 17, 5, tzinfo=CN) <= now < datetime(2027, 1, 4, 5, tzinfo=CN):
            modes.append("拓界征途个人委托")
            modes.append("拓界征途查拓荒、征讨和阶段奖励，不代班组选择势力")
            modes.append("拓界征途进入事项的开拓目标页，按势力影响力每 20% 查奖励，个人经验另算")
    if datetime(2026, 12, 15, 9, tzinfo=CN) <= now < datetime(2026, 12, 21, 5, tzinfo=CN):
        exchange.append("直播重连世界海（仅兑换）")
    return {
        "as_of": now.isoformat(timespec="minutes"),
        "signins": signins, "check_availability": modes, "exchange": exchange,
        "reward_checks": reward_checks(signins, now),
        "mode_review": review_modes(now),
        "periodic_checks": {key: title for key, (title, _) in CHECKS.items()},
        "shop_checks": shop_checks(),
        "optional_claims": [RELIC_SUPPLY] if relic_open(now) and now.hour != 4 else [],
        "before_cycle": ["现场核对活动页和订单缺额", "调度储备和自然恢复空间",
                         "短效缓存密钥按最早到期复查，建议提前 48 小时预警。核实单枚恢复量、可用空间和当场自律报价",
                         "确认标准同调的次数上限，避免消耗全部挤占活动体力"],
        "after_cycle": ["确认返回和分项结算", "邮件、每日订单及各档奖励", "实兵演习 2、4、6 档与逸趣导算",
                        "活动任务和里程碑", "日周月限购库存、币种和余额"],
        "automatic_input": False,
    }


# Only individual, already-earned free rewards on the reviewed event pages.
FREE_EVENTS = {
    "tea-cake-earned": ("巧思茶歇", "获取蛋糕", None),
    "frontline-login": ("前线召集令", "每日签到", 10),
    "frontline-checkins": ("前线召集令", "签到统计", 100),
    "frontline-simulation": ("前线召集令", "模拟作战", 20),
    "frontline-stamina": ("前线召集令", "情报拼图120", 30),
    "frontline-supply": ("前线召集令", "补给作战", 20),
    "frontline-puzzle": ("前线召集令", "情报拼图900", 120),
    "frontline-600": ("前线召集令", "600档", None),
    "glory-signin": ("荣光议程", "专访许可", None),
}


# These pages can be reviewed after a manual claim. They have no input controls.
ONE_TIME_REWARDS = {
    "frontline-800": ("前线召集令", "800档"),
    "frontline-1000": ("前线召集令", "1000档"),
    "celebration-gift": ("庆典特别馈赠", "专访许可和访问许可各10张"),
    "celebration-supply": ("庆典补给", "星眷庆典专访许可10张"),
    "reunion-poster": ("欢聚乐章", "雪中夜想曲纪念海报"),
}
DAILY_OBSERVATIONS = {
    "tea-treasure": ("巧思茶歇", "寻宝时间"),
    "agreement-free": ("霁色协约", "免费档"),
}
OBSERVE_ONLY = {**DAILY_OBSERVATIONS, **ONE_TIME_REWARDS}
ONCE = {"frontline-600", "frontline-puzzle", "frontline-checkins", *ONE_TIME_REWARDS}
SIGNIN_SLOTS = {"glory-signin": 7, "echo-plan-signin": 12}
EVENT_ITEMS = {*FREE_EVENTS, *OBSERVE_ONLY, RELIC_SUPPLY, "echo-plan-signin"}


def reward_checks(signins, now):
    checks = []
    events = dict(DAILY_OBSERVATIONS)
    events.update({key: value[:2] for key, value in FREE_EVENTS.items()})
    events.update(ONE_TIME_REWARDS)
    events["echo-plan-signin"] = ("回响计划", "当日签到")
    if relic_open(now):
        events[RELIC_SUPPLY] = ("危区探遗", "索米的关怀每日补给")
    for key, (title, objective) in events.items():
        if key in ("tea-cake-earned", "tea-treasure"):
            if not ANNIVERSARY_START <= now < datetime(2027, 1, 26, 5, tzinfo=CN):
                continue
        elif key != RELIC_SUPPLY and title not in signins:
            continue
        checks.append({"id": key, "event": title, "objective": objective,
                       "scope": "event" if key in ONCE else "daily",
                       "observe_only": key in OBSERVE_ONLY})
    return checks


def event_review(plan, rows):
    by_id = {row["id"]: row for row in rows}
    checks = []
    for check in plan["reward_checks"]:
        row = by_id.get(check["id"], {})
        entry = {**check, "status": row.get("status", "unreviewed"), "period": row.get("period")}
        if "reason" in row:
            entry["reason"] = row["reason"]
        checks.append(entry)
    reset_gap = datetime.fromisoformat(plan["as_of"]).hour == 4
    pending = {c["id"] for c in checks if not reset_gap and c["status"] in ("unreviewed", "observed_ineligible")}
    order = ("celebration-supply", "celebration-gift", "reunion-poster", *SIGNIN_SLOTS,
             "agreement-free", RELIC_SUPPLY, "frontline-login")
    return {"rewards": checks, "check_availability": plan["check_availability"],
            "mode_review": plan["mode_review"],
            "before_cycle_review": [key for key in order if key in pending],
            "after_cycle_review": [c["id"] for c in checks if c["id"] in pending and c["id"] not in order],
            "exchange": plan["exchange"], "automatic_input": False,
            "reset_gap": reset_gap}


def check_open(item, now):
    from supervised_evidence import need
    check = next((c for c in review_plan(now)["reward_checks"] if c["id"] == item), None)
    need(check and now.astimezone(CN).hour != 4, "Event closed or near daily reset")
    return check


def check_observation(item, facts, now, outcome):
    from supervised_evidence import integer, need
    check = check_open(item, now)
    need((item in OBSERVE_ONLY or item in SIGNIN_SLOTS)
         and facts.get("event") == check["event"] and facts.get("objective") == check["objective"]
         and integer(facts.get("price")) and facts["price"] == 0 and "confirm_xy" not in facts,
         "Review the active free reward page")
    if outcome == "ineligible":
        need(item in ("frontline-800", "frontline-1000") and integer(facts.get("points"))
             and facts["points"] < int(item.split("-")[1]) and facts.get("locked_visible") is True
             and not facts.get("claimed_mark_visible"), "Review locked chest and insufficient points")
        return
    need(outcome == "already_done" and facts.get("claimed_mark_visible") is True and not facts.get("locked_visible"),
         "Review the visible claimed mark")
    if item in SIGNIN_SLOTS:
        need(integer(facts.get("slot"), 1) and facts["slot"] <= SIGNIN_SLOTS[item]
             and facts.get("current_day_slot") is True, "Review today's exact claimed sign-in slot")
    if item == "tea-treasure":
        need(facts.get("page") == "其他途径" and facts.get("progress") == "30/30",
             "Review all treasure rewards on the other sources page")
    if item == "agreement-free":
        days, slots = facts.get("login_days"), facts.get("free_slots")
        need(integer(days, 1) and facts.get("free_row_only") is True and isinstance(slots, list)
             and all(integer(s, 1) for s in slots) and slots == list(range(1, min(days, 7) + 1)),
             "Review every unlocked free slot, including earlier days")
    if item.startswith("frontline-"):
        need(integer(facts.get("points"), int(item.split("-")[1])), "Insufficient points for this chest")


def check_event_reward(item, facts, now):
    from supervised_evidence import integer, need
    title, objective, points = FREE_EVENTS[item]
    check_open(item, now)
    need(facts.get("event") == title
         and facts.get("objective") == objective and facts.get("price") == 0
         and integer(facts["price"]) and facts.get("current_free_reward") is True,
         "Review today's exact free event reward")
    if item == "tea-cake-earned":
        need(integer(facts.get("cake_before")) and facts.get("confirm_xy") == [1662,995]
             and facts.get("claimable_task_points_only") is True and integer(facts.get("earned"),1),
             "Review only claimable cake task rewards, no support or exchange")
    elif item == "frontline-600":
        need(integer(facts.get("points_before"),600) and facts.get("confirm_xy") == [782,922]
             and facts.get("unclaimed_chest") is True, "Only the highlighted 600-point chest")
    elif points is not None:
        need(integer(facts.get("points_before")) and facts.get("gain") == points
             and facts.get("confirm_xy") == [1130,290], "Only the completed first event row")
    else:
        slot = facts.get("slot")
        need(integer(slot,1) and slot <= 7 and facts.get("confirm_xy") == [684+(slot-1)*178,662],
             "Review the active glory slot")


def check_event_frame(item, original, live, xy):
    import io
    from PIL import Image, ImageChops, ImageStat
    from supervised_evidence import need
    with Image.open(io.BytesIO(original)) as a, Image.open(io.BytesIO(live)) as b:
        need(a.size == b.size == (1920,1080), "Unknown event screen")
        x,y = xy
        if item == "tea-cake-earned":
            boxes = [(810,155,1253,202),(850,328,1824,493),(850,570,1824,737),
                     (1718,37,1868,82),(1548,971,1778,1017)]
        elif item == "frontline-600":
            boxes = [(50,140,253,193),(42,857,278,965),(745,868,843,969)]
        elif item == "glory-signin":
            boxes = [(96,441,530,530),(1465,180,1830,275),(x-69,560,x+69,831),
                     (x-38,498,x+38,544),(x-30,828,x+30,864)]
        else:
            boxes = [(50,140,253,193),(85,230,1280,358),(42,857,278,965)]
            r,g,blue = b.convert("RGB").getpixel((x-73,y))
            need(r>110 and r>1.5*max(g,blue), "No red claim control")
        for box in boxes:
            if box == (42,857,278,965) or (item == "glory-signin" and box[1] in (498,828)):
                # Glowing edges behind the slot number and moving backdrop behind the tally.
                left, right = (im.crop(box).convert("L") for im in (a,b))
                need(ImageChops.difference(left, right).getextrema()[1] <= 18,
                     "Event points changed")
                continue
            first, second = (im.crop(box).convert("RGB") for im in (a,b))
            diff = ImageChops.difference(first, second)
            need(max(ImageStat.Stat(diff).mean)<1.0 and
                 sum(diff.convert("L").histogram()[36:]) < first.width*first.height*0.001,
                 "Event, reward or balance changed")
