"""CN anniversary mode planning. This module never controls the guest."""
import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from supervised_evidence import Blocked, integer, need

CN = timezone(timedelta(hours=8))
START = datetime(2026, 12, 15, 12, tzinfo=CN)
END = datetime(2027, 1, 26, 9, tzinfo=CN)
CHALLENGE = datetime(2026, 12, 22, 5, tzinfo=CN)
S_SCORE = {("拓荒期1", "十字区"): 2000, ("拓荒期1", "红石区"): 2600}
PHASES = (
    (datetime(2026, 12, 17, 5, tzinfo=CN), "邀约期"),
    (datetime(2026, 12, 19, 5, tzinfo=CN), "拓荒期1"),
    (datetime(2026, 12, 24, 5, tzinfo=CN), "休整期"),
    (datetime(2026, 12, 25, 5, tzinfo=CN), "拓荒期2"),
    (datetime(2026, 12, 30, 5, tzinfo=CN), "征讨期"),
    (datetime(2027, 1, 2, 5, tzinfo=CN), "公示期"),
    (datetime(2027, 1, 4, 5, tzinfo=CN), None),
)


def frontier_phase(now):
    for (start, phase), (end, _) in zip(PHASES, PHASES[1:]):
        if start <= now < end:
            return phase, end
    return None, None


def review_modes(now):
    if not START <= now < END:
        return {}
    local = now.astimezone(CN)
    plan = {
        "automatic_input": False, "reset_gap": local.hour == 4,
        "destiny": {
            "hero": "先记原开关，检查红色英雄地图的 LA、LZ 节点和战斗结果，结束恢复原设置",
            "challenge_from": CHALLENGE.isoformat(timespec="minutes"),
            "challenge": "核对独立挑战入口、LT 关卡及奠基纪行" if now >= CHALLENGE else "等待开放",
            "review": "剧情与挑战共用进度百分比。逐关核实，不能按百分比猜测缺关。",
        },
        "sports": {
            "arena": ["拳击", "卧推", "跑步"],
            "broadcast_checks": 1 + sum(local >= datetime(2026, 12, day, 5, tzinfo=CN) for day in (19, 21)),
            "athlete_checks": [name for day, name in ((21, "塞蕾娜"), (23, "索菲亚"))
                               if local >= datetime(2026, 12, day, 5, tzinfo=CN)],
            "review": "查首训、各对手参赛和获胜，第二场转播另核索米挑战。不同场次和有效触发次数分别领奖",
        },
    }
    phase, until = frontier_phase(now)
    if phase:
        plan["frontier"] = {
            "phase": phase, "until_exclusive": until.isoformat(timespec="minutes"),
            "check_exploration": phase.startswith("拓荒期") and local.hour != 4,
            "check_suppression": phase == "征讨期" and local.hour != 4,
            "review": "复核个人事务、地区议事、个人经验、开拓目标与势力排名，保留班组势力",
        }
    return plan


def influence_target(eligible, marked):
    """Only an unambiguous, currently eligible region can be recommended."""
    need(isinstance(eligible, list) and isinstance(marked, list)
         and all(isinstance(x, str) and x.strip() == x and x for x in eligible + marked),
         "Review region labels on the current page")
    if marked:
        return marked[0] if len(marked) == 1 and marked[0] in eligible else None
    return eligible[0] if len(eligible) == 1 else None


def sport_progress(played, won, broadcasts, triggers):
    need(all(integer(n) for n in (played, won, broadcasts, triggers)) and won <= played,
         "Review results, distinct broadcasts and actual triggers")
    return {"played": played, "won": won, "remaining_broadcasts": max(0, 3 - broadcasts),
            "triggers": triggers, "remaining_to_three": max(0, 3 - triggers),
            "remaining_to_five": max(0, 5 - triggers)}


def encounter_preview(unit, enemy, supplies, elite, quick, withdrawing):
    """Apply the game's retreat warning first, including when a trap has fired."""
    need(integer(unit, 1) and integer(enemy, 1) and integer(supplies)
         and all(type(x) is bool for x in (elite, quick, withdrawing)), "Review encounter preview")
    if not supplies or withdrawing or 2*unit < enemy:
        return "撤回路线，先补给、换队或绕行"
    if elite and not quick:
        return "让人形小队同时驻守所有相邻点，或诱敌进入我方陷阱，再查快速战斗条件"
    return "复核快速战斗对阵页的效能、胜负和补给预览，若显示失败则回撤" if quick else "复核实际战斗与编队"


def assess(mode, facts, now):
    """Compute gaps from operator readings, never issue a claim or a completion receipt."""
    plan = review_modes(now)
    need(mode in plan and mode in ("frontier", "destiny", "sports"), "Outside the event window")
    result = {"game": "gf2", "mode": mode, "game_action_performed": False, "review_only": True}
    if mode == "frontier":
        phase = plan[mode]["phase"]
        need(facts["phase"] == phase, "Phase changed; review the map again")
        if plan[mode]["check_exploration"]:
            score, digs = facts["score"], facts["excavations"]
            need(integer(score) and integer(digs) and type(facts["settled"]) is bool,
                 "Use current exploration score and excavation count")
            result.update(remaining_excavations=max(0, 2-digs), settlement_pending=not facts["settled"])
            threshold = S_SCORE.get((phase, facts["region"]))
            if threshold is not None:
                result["remaining_to_s"] = max(0, threshold-score)
            if "encounter" in facts:
                need(not facts["settled"] and isinstance(facts["encounter"], dict),
                     "Do not advise movement in a settled map")
                result["encounter_review"] = encounter_preview(**facts["encounter"])
        if plan[mode]["check_exploration"] or plan[mode]["check_suppression"]:
            result["region_to_review"] = None
            if facts.get("already_invested") is False and facts.get("settled") is True:
                result["region_to_review"] = influence_target(facts["eligible"], facts["marked"])
        result["check_suppression"] = plan[mode]["check_suppression"]
    elif mode == "sports":
        need(facts["sport"] in plan[mode]["arena"], "Review the current sport")
        result.update(sport_progress(facts["played"], facts["won"], facts["broadcasts"], facts["triggers"]))
        result["check_broadcasts"] = plan[mode]["broadcast_checks"]
        result["athlete_checks"] = plan[mode]["athlete_checks"]
        result["opponent_gate"] = "核实已挑战索米" if result["check_broadcasts"] >= 2 and facts["broadcasts"] < 2 else None
    else:
        need(type(facts["original_hero"]) is bool and type(facts["current_hero"]) is bool
             and isinstance(facts["stages"], dict), "Review mode and same-stage markers")
        result["restore_switch"] = facts["original_hero"] != facts["current_hero"]
        result["check_challenge"] = not plan["reset_gap"] and now >= CHALLENGE and facts.get("challenge_open") is True
        result["stage_review"] = []
        result["hold"] = []
        for stage, status in facts["stages"].items():
            need(re.fullmatch(r"L(?:A-1-[1-7]|Z-1-[1-6]|T-1-[1-5])", stage) and status in
                 ("cleared", "unattempted", "failed", "unknown", "locked"), "Review stage and result")
            if status == "cleared":
                continue
            visible = result["check_challenge"] if stage.startswith("LT-") else facts["current_hero"]
            if status != "unattempted" or plan["reset_gap"] or not visible:
                result["hold"].append(stage)
            else:
                result["stage_review"].append(stage)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("frontier", "destiny", "sports"))
    parser.add_argument("--review", type=Path, required=True)
    args = parser.parse_args()
    try:
        data = json.loads(args.review.read_text(encoding="utf-8-sig"))
        print(json.dumps(assess(args.mode, data, datetime.now(CN)), ensure_ascii=False, indent=2))
    except (Blocked, KeyError, ValueError, TypeError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
