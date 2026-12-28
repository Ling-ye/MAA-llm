"""Resolve the original seven-day ProtocolSpace rotation for MaaEnd CloudWeb."""
from datetime import date
import json

from maa_source import checkout, definition
from project_paths import config_path
from runner import game_day


TARGETS = ("OperatorEXP", "SkillUp", "T-Creds", "WeaponEXP", "Promotions", "WeaponTune", "T-Creds")
LABELS = dict(zip(TARGETS, ("干员经验", "技能提升", "钱币收集", "武器经验", "干员进阶", "武器进阶", "钱币收集")))


def target(day):
    return TARGETS[date.fromisoformat(day).weekday()]


def title_check(reward):
    if reward == "T-Creds":
        return [784,53,240,50], r"^金币之祝$"
    return [21,9,338,45], r"协议空间[·.・]?" + LABELS[reward] + "$"


def options(day):
    from project_paths import PROJECT
    definitions = definition(checkout("endfield") / "assets/tasks/ProtocolSpace.json")["option"]
    plan = definition(config_path("endfield-weekly.json"))
    chosen = select(plan, definitions, day)
    baseline = select(definition(PROJECT / "config.example/endfield-weekly.json"), definitions, day)
    if chosen != baseline or chosen[chosen["ProtocolSpaceTab"]] != target(day):
        raise ValueError("Review changes to the authorized weekly stage or reward selection")
    return chosen


def select(plan, definitions, day):
    days = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    weekday = "ProtocolSpaceSchedule" + days[date.fromisoformat(day).weekday()]
    rows = [r["option"] for r in plan["tasks"] if r["name"] == "ProtocolSpace"
            and r["option"]["ProtocolSpaceSchedule"] == [weekday]]
    if len(rows) != 1 or plan["controller"] != "CloudWeb":
        raise ValueError("One CloudWeb task per weekday is required")
    opts = rows[0]
    fixed = definition(config_path("endfield-cloud-currency.json"))
    for key in ("ProtocolSpaceMode", "ProtocolSpaceObtainMode", "ProtocolSpaceUseSpMedication",
                "ProtocolSpaceSuccessCount", "ProtocolSpaceFailedCount", "ProtocolSpaceLevel"):
        if opts[key] != fixed[key]:
            raise ValueError(key)
    for key, choice in opts.items():
        choices = {case["name"] for case in definitions[key]["cases"]}
        if (choice[0] if key == "ProtocolSpaceSchedule" else choice) not in choices:
            raise ValueError(key)
    return opts


if __name__ == "__main__":
    defs = definition(checkout("endfield") / "assets/tasks/ProtocolSpace.json")["option"]
    plan = definition(config_path("endfield-weekly.json"))
    print(json.dumps(select(plan, defs, game_day()), indent=2))
