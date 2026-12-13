"""Preview the scheduled native ProtocolSpace options without starting a game."""
from datetime import date
import json

from maa_source import checkout, definition
from project_paths import config_path
from runner import game_day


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
