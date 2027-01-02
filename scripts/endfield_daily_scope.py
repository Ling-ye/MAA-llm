"""Private selections for CloudWeb daily capabilities, disabled in public profiles."""
import json

from project_paths import config_path


def enabled(key):
    path = config_path("endfield-daily-scope.json")
    if not path.is_file():
        return False
    profile = json.loads(path.read_text("utf-8-sig"))
    return profile.get(key) is True


def growth_options(source):
    """Materialize the pinned client's Any + all targets + seed extraction choices."""
    from maa_source import definition
    options = definition(source/"assets/tasks/DijiangRewards.json")["option"]
    targets = {}
    for case in options["SelectToGrowItems"]["cases"]:
        entries = case["pipeline_override"]["GrowthChamberSelectTarget"]["attach"]
        if len(entries) != 1 or targets.keys() & entries.keys():
            raise ValueError("Unrecognized growth target")
        targets.update(entries)
    if len(targets) != 18 or any(not isinstance(v,list) or not v or not v[0] for v in targets.values()):
        raise ValueError("Review the pinned growth target list")
    return {
        "GrowthChamberMain": {"enabled": True},
        "GrowthChamberGrow": {"enabled": True},
        "GrowthChamberGrowAgain": {"enabled": False},
        "GrowthChamberFakeTrue": {"enabled": True},
        "GrowthChamberSelectTarget": {"attach": targets},
        "GrowthChamberFindTargetBySeed": {"enabled": True},
        "GrowthChamberFindTargetByPlant": {"enabled": True},
        "GrowthChamberSeedExtract": {"enabled": True},
        "GrowthChamberGrowExit": {"enabled": False},
    }
