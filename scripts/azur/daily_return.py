"""Return to the named Sprout Valley boss and leave the current map at its highest unlocked tier."""

import json
import math

from azur_cloud import field, map_title, stable_field, world
from azur_map import Atlas, MARKERS, NAV
from azur_navigation import minimap_position, position, travel_to_node
from .map_difficulty import highest_level

STAGE = "return-morphole"
VALLEY = "100000"
BOSS = "森彩灵蝶"
LANDING_TOLERANCE = 35  # Same atlas pixels as a registered valley waypoint receipt.


def preview():
    return {"map": "新芽山谷", "destination": BOSS, "world_level": "当前地图最高已解锁"}


def boss_node():
    rows = json.loads((MARKERS / "markers_100.json").read_text("utf-8-sig"))
    matches = [
        r for r in rows if r.get("n") == BOSS and (r.get("t"), r.get("sub")) == (6, 2)
    ]
    if len(matches) != 1:
        raise ValueError("Expected one 森彩灵蝶 boss pin in Sprout Valley")
    x, y = matches[0]["x"], matches[0]["y"]
    # Boss teleports land outside the fight. Require the named drawer and a player
    # fix within the boss area (80 game metres at the valley atlas scale).
    return {
        "Name": BOSS,
        "X": x,
        "Y": y,
        "LandingX": x,
        "LandingY": y,
        "ArrivalRadius": 312,
    }


def finish(client, journal):
    journal.require_resolved(STAGE)
    node = boss_node()
    atlas = Atlas(NAV, VALLEY)
    frame = client.frame()
    if not world(frame) and not map_title(frame):
        from .daily_tasks import daily_field

        if not daily_field(frame):
            raise RuntimeError("Cannot start the daily return from this screen")
        from azp.world_ops import exit_home_ranch

        exit_home_ranch()
        frame = client.wait(world, description="outdoor HUD after leaving home")
    # A scheduled close may immediately follow a completed full daily. Reuse its
    # landing only when today's receipt and the current field minimap both agree.
    old = journal.rows.get(STAGE, {})
    prior_landing = old.get("landing", {})
    previous_position = prior_landing.get("position")
    fix = None
    if (
        old.get("status") in ("arrived", "level_verified", "verified")
        and prior_landing.get("node") == BOSS
        and previous_position
        and world(frame)
    ):
        fix = minimap_position(atlas, frame, near=previous_position)
    if fix is not None and math.dist(fix[0], previous_position) <= LANDING_TOLERANCE:
        landing = prior_landing
    else:

        def before_teleport():
            journal.save(STAGE, status="pending", phase="teleport", destination=BOSS)

        landing = travel_to_node(
            client, atlas, node, named_pin=True, before_submit=before_teleport
        )
    journal.save(STAGE, status="arrived", landing=landing)

    def before_apply(title):
        journal.save(
            STAGE,
            status="pending",
            phase="apply_difficulty",
            landing=landing,
            target=title,
        )

    before, highest = highest_level(client, atlas, before_apply)
    journal.save(
        STAGE, status="level_verified", landing=landing, highest_unlocked=highest
    )
    final, _ = position(client, atlas, end_species_tracking=True)
    if math.dist(final, landing["position"]) > LANDING_TOLERANCE:
        raise RuntimeError("Player is no longer at the 森彩灵蝶 boss teleport")
    stable_field(client, field(client))
    return journal.save(
        STAGE,
        status="verified",
        map=VALLEY,
        landing=landing,
        position=final,
        previous_difficulty=before,
        highest_unlocked=highest,
    )
