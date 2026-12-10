"""Ordered daily capabilities. Bind actions and local policy once for each invocation."""

from dataclasses import dataclass
from functools import cache, partial
from typing import Callable


@dataclass(frozen=True)
class DailyStage:
    name: str
    run: Callable
    recover: Callable | None = None
    describe: Callable | None = None
    final_reward: bool = False


def catalog():
    # Game modules can import azur_cloud, which itself imports this package.
    from . import (
        daily_tasks as daily,
        experience,
        home_crops,
        home_food,
        home_production as production,
    )
    from . import daily_return, seed_priority, seeds, travelogue

    station_policies = cache(production.policies)

    def warehouse(client, frame):
        if not home_crops.warehouse(frame):
            return False
        home_crops.end_panel(client)
        return True

    def commission(client, frame):
        if not experience.commission(frame):
            return False
        experience.leave_commission(client)
        return True

    def close_station(key, client, frame, *, management_only=False):
        if management_only and not production.building_management(frame):
            return False
        plan = station_policies()[key]
        if not management_only and not (
            production.confirmed_building(frame, plan)
            or production.building_management(frame)
        ):
            return False
        production.close_producer(client, plan)
        return True

    def station(key):
        def describe():
            plan = station_policies()[key]
            return {
                "building": plan.building,
                "priority": list(plan.priority),
                "quantity": plan.quantity,
            }

        def run(client, journal):
            return production.produce_order(client, journal, station_policies()[key])

        return DailyStage(key, run, partial(close_station, key), describe)

    def reward(key):
        return DailyStage(
            key, lambda c, j: daily.activity(c, j, key), final_reward=True
        )

    stages = (
        DailyStage(
            experience.STAGE,
            experience.run_xp,
            commission,
            lambda: {
                "stage": experience.NAME,
                "training": "角色和灵子共用经验道具",
                "natural_stamina_above": experience.THRESHOLD,
                "multiplier": experience.MULTIPLIER,
                "maximum_claims_per_game_day": 1,
                "mutation": "occurred / not_occurred / unknown; no automatic mutation choice",
            },
        ),
        DailyStage(
            "harvest",
            daily.harvest,
            partial(close_station, production.MILL, management_only=True),
        ),
        DailyStage("home-crop-harvest", home_crops.crop_harvest),
        station(production.MILL),
        station(production.WORKSHOP),
        DailyStage("free-gift", daily.free_gift),
        DailyStage(
            "home-shop",
            seeds.buy_seeds,
            describe=lambda: "栗栗花小铺的所有可购种子，以可用家园硬币为限",
        ),
        DailyStage(
            "home-refill-seeds",
            home_crops.refill_seeds,
            warehouse,
            lambda: "补入已有种子，将一星云棉、月麻、普通金麦排到播种队首",
        ),
        DailyStage("home-seed-priority", seed_priority.prioritize_seeds, warehouse),
        DailyStage(
            "home-cook-bobo",
            home_food.cook_bobo,
            describe=lambda: {
                "recipe": "波波饼",
                "maximum_portions_per_game_day": home_food.COOK_LIMIT,
            },
        ),
        DailyStage(
            "home-feed-bobo",
            home_food.fill_bobo_trough,
            describe=lambda: "全部持有的波波饼；确认零库存不放、不用其他食物",
        ),
        reward("daily-activity"),
        reward("weekly-activity"),
        DailyStage("travelogue", travelogue.travelogue, final_reward=True),
        DailyStage(daily_return.STAGE, daily_return.finish, describe=daily_return.preview),
    )
    return {stage.name: stage for stage in stages}


def recover_field(client, stage):
    from .daily_tasks import daily_field, exit_to_field, home_hub_ready

    frame = client.frame()
    if daily_field(frame) or (stage.recover and stage.recover(client, frame)):
        return True
    if home_hub_ready(frame):
        exit_to_field(client)
        return True
    return False
