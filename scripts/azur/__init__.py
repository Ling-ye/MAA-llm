"""Cloud Azur Promilia workflows. Importing the package is offline."""

DAILY_WORK = ("character-experience", "harvest", "home-crop-harvest", "home-mill", "home-workshop",
              "free-gift", "home-shop", "home-refill-seeds",
              "home-seed-priority", "home-cook-bobo", "home-feed-bobo")
DAILY_FINAL_REWARDS = ("daily-activity", "weekly-activity", "travelogue")
DAILY = DAILY_WORK + DAILY_FINAL_REWARDS
WORLD = ("chest", "puzzle", "challenge", "wumi", "egg", "rare")


def plan():
    return {"game": "azur", "transport": "cloud", "entry": "scripts/azur_workflow.py",
            "daily": list(DAILY), "final_reward_checks": list(DAILY_FINAL_REWARDS), "world": list(WORLD),
            "experience": {"stage":"结晶萃取","training":"角色和灵子共用经验道具",
                           "natural_stamina_above":200,"multiplier":3,"maximum_claims_per_game_day":1,
                           "mutation":"occurred / not_occurred / unknown; no automatic mutation choice"},
            "home_production": {"mill_priority":["派派粉","红茄酱","玉米粉","面粉"], "mill_total":400,
                                "workshop_goods":"灵角摆饰", "workshop_total":400,
                                "collection_scopes":["building","ranch","crop"]},
            "farm": "explicit Sprout Valley butterfly/bat loop; close on the first special Kibo icon inside the minimap",
            "home_shop": "栗栗花小铺的所有可购种子，以可用家园硬币为限",
            "home_refill": "补入已有种子，将一星云棉、月麻、普通金麦排到播种队首",
            "home_food": {"recipe":"波波饼", "maximum_portions_per_game_day":200,
                          "feed":"全部持有的波波饼；确认零库存不放、不用其他食物"},
            "rare_sighting": "stop inputs, preserve frame and player map position, await operator"}
