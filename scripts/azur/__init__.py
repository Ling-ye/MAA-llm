"""Cloud Azur Promilia workflows. Importing the package is offline."""

from .daily_stages import catalog


# Keep the public stage tuples available without loading game modules when
# azur_cloud imports azur.providers during its own initialization.
def __getattr__(name):
    if name in {"DAILY", "DAILY_WORK", "DAILY_FINAL_REWARDS"}:
        stages = catalog()
        return tuple(
            k
            for k, v in stages.items()
            if v.automatic and (name == "DAILY" or v.final_reward == (name == "DAILY_FINAL_REWARDS"))
        )
    raise AttributeError(name)


WORLD = ("chest", "puzzle", "challenge", "wumi", "egg", "rare")


def plan():
    stages = catalog()
    mill = stages["home-mill"].describe()
    workshop = stages["home-workshop"].describe()
    return {
        "game": "azur",
        "transport": "cloud",
        "entry": "scripts/azur_workflow.py",
        "full_exploration": {"args": ["world", "--full-explore"], "maps": ["100000", "101000"]},
        "daily": [name for name, stage in stages.items() if stage.automatic],
        "final_reward_checks": [k for k, v in stages.items() if v.final_reward],
        "world": list(WORLD),
        "weapon_dungeon": stages["weapon-dungeon"].describe(),
        "home_production": {
            "mill_priority": mill["priority"],
            "mill_total": mill["quantity"],
            "workshop_goods": workshop["priority"][0],
            "workshop_total": workshop["quantity"],
            "collection_scopes": ["building", "ranch", "crop"],
        },
        "farm": "explicit Sprout Valley butterfly/bat loop; close on the first special Kibo icon inside the minimap",
        "home_shop": stages["home-shop"].describe(),
        "home_refill": stages["home-refill-seeds"].describe(),
        "home_food": {
            "cook_only_if_selected": stages["home-cook-bobo"].describe(),
            "feed": stages["home-feed-bobo"].describe(),
        },
        "rare_sighting": "stop inputs, preserve frame and player map position, await operator",
    }
