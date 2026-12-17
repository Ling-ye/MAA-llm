"""Read-only CN event reminders. No authorization or game input."""
from datetime import datetime, timedelta, timezone

CN = timezone(timedelta(hours=8))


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
    if datetime(2026, 12, 15, 12, tzinfo=CN) <= now < datetime(2027, 1, 26, 9, tzinfo=CN):
        signins.extend(["庆典特别馈赠", "欢聚乐章", "前线召集令"])
        if now < datetime(2027, 1, 1, 5, tzinfo=CN):
            signins.append("回响计划")
        if now < datetime(2027, 1, 5, 9, tzinfo=CN):
            signins.append("荣光议程")
            modes.append("同行预演，按莉丝贝特、针、威玛西娜、埃芙各自的首通勾核对")
        if now < datetime(2027, 1, 25, 5, tzinfo=CN):
            modes.append("危区探遗，深度不超过 3 时复核索米的关怀每日补给")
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
            modes.append("霁色协约免费档")
        if datetime(2026, 12, 17, 5, tzinfo=CN) <= now < datetime(2027, 1, 4, 5, tzinfo=CN):
            modes.append("拓界征途个人委托")
    if datetime(2026, 12, 15, 9, tzinfo=CN) <= now < datetime(2026, 12, 21, 5, tzinfo=CN):
        exchange.append("直播重连世界海（仅兑换）")
    return {
        "as_of": now.isoformat(timespec="minutes"),
        "signins": signins, "check_availability": modes, "exchange": exchange,
        "shop_checks": shop_checks(),
        "before_cycle": ["现场核对活动页和订单缺额", "调度储备和自然恢复空间",
                         "短效缓存密钥按最早到期复查，建议提前 48 小时预警。核实单枚恢复量、可用空间和当场自律报价",
                         "确认标准同调的次数上限，避免消耗全部挤占活动体力"],
        "after_cycle": ["确认返回和分项结算", "邮件、每日订单及各档奖励", "实兵演习 2、4、6 档与逸趣导算",
                        "活动任务和里程碑", "日周月限购库存、币种和余额"],
        "automatic_input": False,
    }
