"""Independent Azur Promilia module. All commands except an explicit run/asset download are offline."""
import argparse
import json
from pathlib import Path
import sys

from azur import DAILY, WORLD, plan
from azur.state import Journal, status
from azur_map import SCENES
from project_paths import runtime_root
from runner import game_day


def run_daily(client, stages, *, startup=None):
    from azur.daily_tasks import harvest, activity, free_gift, daily_field, home_hub_ready, exit_to_field, stow_companion_for_daily
    from azur.seeds import buy_seeds
    from azur.home_crops import crop_harvest, refill_seeds, warehouse, end_panel
    from azur.home_food import cook_bobo, fill_bobo_trough
    from azur.seed_priority import prioritize_seeds
    from azur.travelogue import travelogue
    from azur.experience import STAGE as XP, commission, leave_commission, run_xp
    from azur import home_production as production
    from azur.session import Sighting
    from azur_cloud import CloudDisconnected, InputPaused
    journal = Journal("daily-" + game_day())
    results = {}
    halted = None
    if startup is not None:
        if any(r.get("status") in {"pending", "unknown"} for r in journal.rows.values()):
            startup["stow_companion"] = {"status": "skipped", "reason": "earlier_transaction_unresolved",
                                       "input_sent": False}
        else:
            startup["stow_companion"] = stow_companion_for_daily(client)
    for stage in stages:
        if halted:
            results[stage] = {"status":"skipped", "reason":halted}
            continue
        action = {"harvest":harvest,"home-crop-harvest":crop_harvest,"free-gift":free_gift,"home-shop":buy_seeds,
                  "home-refill-seeds":refill_seeds,"home-cook-bobo":cook_bobo,
                  "home-seed-priority":prioritize_seeds, "home-feed-bobo":fill_bobo_trough,
                  "travelogue":travelogue, XP:run_xp,
                  production.MILL:lambda c,j:production.produce(c,j,production.MILL),
                  production.WORKSHOP:lambda c,j:production.produce(c,j,production.WORKSHOP)}.get(stage)
        if any(r.get("status") in {"pending","unknown"} for r in journal.rows.values()):
            halted = "An earlier daily transaction is unresolved; no new input"
            results[stage] = {"status":"skipped", "reason":halted}
            continue
        try:
            results[stage] = action(client, journal) if action else activity(client, journal, stage)
        except (InputPaused, Sighting, CloudDisconnected):
            raise
        except (OSError, RuntimeError, ValueError) as exc:
            saved = journal.rows.get(stage,{})
            results[stage] = {**saved, "status":"partial" if saved else "blocked",
                              "reason":str(exc)}
            if any(r.get("status") in {"pending","unknown"} for r in journal.rows.values()):
                halted = "Previous daily submission is unresolved; rewards not attempted"
            else:
                seen = client.frame()
                if not daily_field(seen):
                    in_warehouse = stage in ("home-refill-seeds", "home-seed-priority") and warehouse(seen)
                    in_xp_menu = stage == XP and commission(seen)
                    producer = production.policies()[stage] if stage in (production.MILL,production.WORKSHOP) else None
                    in_producer = producer and (production.confirmed_building(seen,producer)
                                                or production.building_management(seen))
                    on_harvest_panel = stage == "harvest" and production.building_management(seen)
                    if in_warehouse or in_xp_menu or in_producer or on_harvest_panel or home_hub_ready(seen):
                        try:
                            if in_producer or on_harvest_panel:
                                production.close_producer(client,producer or production.policies()[production.MILL])
                            elif in_xp_menu:
                                leave_commission(client)
                            elif in_warehouse:
                                end_panel(client)
                            else:
                                exit_to_field(client)
                        except (InputPaused, Sighting, CloudDisconnected):
                            raise
                        except (OSError, RuntimeError, ValueError):
                            halted = "Verified home hub could not return to the field"
                    else:
                        halted = "No verified world or home field after the failed stage"
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("plan")
    sub.add_parser("status")
    submit_queue = sub.add_parser("record-home-queue",help="offline: certify a reviewed native 4x100 queued order")
    submit_queue.add_argument("--stage", choices=("home-mill","home-workshop"), required=True)
    submit_queue.add_argument("--before",type=Path,required=True)
    submit_queue.add_argument("--after",type=Path,required=True)
    submit_queue.add_argument("--execute",action="store_true",help="Write audited queue; no game input")
    sub.add_parser("rare-alerts", help="list unsent marked sightings without opening CloudShell")
    review = sub.add_parser("review-rare-alert", help="record a visual review or a successful chat delivery")
    review.add_argument("--id", required=True)
    review.add_argument("--decision", choices=("confirmed", "rejected", "delivered"), required=True)
    review.add_argument("--label")
    review.add_argument("--message-id")
    close = sub.add_parser("close-after-share", help="call only after the sighting image was shown to the operator")
    close.add_argument("--id", required=True, help="id from the sighting receipt")
    close.add_argument("--execute", action="store_true")
    recover_harvest = sub.add_parser("reconcile-building-harvest",help="offline: verify original pending harvest plus return frame")
    recover_harvest.add_argument("--after",type=Path,required=True)
    recover_harvest.add_argument("--execute",action="store_true",help="Record audit only; no game input")
    assets = sub.add_parser("prepare", help="verify external assets")
    assets.add_argument("--download", action="store_true")
    daily = sub.add_parser("daily")
    daily.add_argument("--stage", choices=DAILY)
    daily.add_argument("--while-exploration-paused", action="store_true",
                       help="honor general STOP and run only daily stages alongside an explicit exploration-only pause")
    world = sub.add_parser("world")
    world.add_argument("--stage", choices=WORLD,
                       help="default: chest, puzzle, challenge, wumi and egg with rare detection throughout")
    world.add_argument("--map", choices=SCENES)
    world.add_argument("--id", type=int, help="one community chest, challenge or Wumi site")
    world.add_argument("--limit", type=int, help="max new sites or rare waypoints for a single task and map")
    world.add_argument("--close-on-finish", action="store_true",
                       help="rare patrol: close on a normal finish; a sighting waits for screenshot delivery")
    farm = sub.add_parser("farm", help="Sprout Valley ordinary butterflies and bats")
    farm.add_argument("--under-exploration-pause", action="store_true", help="run only this farm while retaining the earlier exploration-only STOP")
    farm.add_argument("--download-map", action="store_true", help="prepare public spawn data for offline use")
    for command in (daily, world, farm):
        command.add_argument("--start", action="store_true", help="start or reuse CloudShell and enter the world")
        command.add_argument("--execute", action="store_true", help="allow the selected cloud stage to send input")
    args = parser.parse_args(argv)
    if args.action == "plan":
        return plan(), 0
    if args.action == "status":
        return status(runtime_root()), 0
    if args.action == "record-home-queue":
        from azur.home_production import record_home_queue
        return record_home_queue(runtime_root(),args.stage,args.before,args.after,args.execute),0
    if args.action == "reconcile-building-harvest":
        from azur.home_production import reconcile_building_harvest
        return reconcile_building_harvest(runtime_root(),args.after,args.execute),0
    if args.action == "rare-alerts":
        from azur.rare_alerts import alerts
        return {"alerts": alerts(runtime_root())}, 0
    if args.action == "review-rare-alert":
        from azur.rare_alerts import review
        return review(runtime_root(), args.id, args.decision, args.label, args.message_id), 0
    if args.action == "close-after-share":
        from azur.handoff import close_after_share
        result = close_after_share(runtime_root(), args.id, args.execute)
        return result, 0 if result["status"] in ("preview", "closed") else 2
    if args.action == "prepare":
        from azur.assets import prepare
        from azur.seeds import prepare_home
        from azur_flight_scan import guide_file, map_icon_file
        from prepare_azur_assets import prepare as navigation
        report = navigation(args.download)
        prepare_home(args.download)
        guide_file(args.download)
        map_icon_file(args.download)
        return {**report, **prepare(args.download)}, 0
    if args.action == "farm":
        from azur.farm import MAP, RESPAWN_SECONDS, ordered, run
        from azur.farm_map import load_sites
        from azur.farm_combat import FAMILIES
        if args.download_map and args.execute:
            parser.error("Prepare the farm map separately from --execute")
        root = runtime_root()
        sites = load_sites(download=args.download_map)
        if args.download_map:
            from azur.farm_tracking import pet_file
            for species in FAMILIES:
                pet_file(species,True)
        if not args.execute:
            route = ordered(sites, (sites[0]["x"], sites[0]["y"]))
            return {"mode":"preview", "map":MAP, "species":FAMILIES, "sites":len(route),
                    "route":route, "tracking":"探索度 → 星结奇波 → 追踪", "wait_seconds":RESPAWN_SECONDS, "input_sent":False}, 0
        from azur.session import connect
        from azur.farm_watch import FarmSighting
        from azur_cloud import InputPaused
        try:
            with connect(True, start=args.start, farm=True, farm_under_exploration_pause=args.under_exploration_pause) as client:
                report = run(client, root, sites)
                return report, 2
        except FarmSighting as exc:
            return {"status":"paused", "sighting":exc.event}, 3
        except InputPaused as exc:
            return {"status":"paused", "reason":exc.reason}, 3
    is_world = args.action == "world"
    stages = [args.stage] if args.stage else list(WORLD[:-1] if is_world else DAILY)
    maps = [args.map] if is_world and args.map else list(SCENES)
    if is_world:
        if args.close_on_finish and args.stage != "rare":
            parser.error("--close-on-finish applies to the dedicated rare patrol")
        if args.id is not None and (args.id < 0 or not args.map or args.stage not in ("chest", "challenge", "wumi")):
            parser.error("--id needs one map and a chest, challenge or wumi stage")
        if args.limit is not None and (args.limit < 1 or not args.map or not args.stage or args.stage == "puzzle"):
            parser.error("--limit needs a positive count, one map and a non-puzzle stage")
    if not args.execute:
        result = {"game": "azur", "mode": "preview", "stages": stages, "input_sent": False,
                  "start_requested": args.start}
        if is_world:
            result.update(maps=maps, site=args.id, limit=args.limit, rare_detection=True)
            if args.stage == "rare":
                from azur_flight_scan import SPACING_M
                result["lane_spacing_m"] = SPACING_M
                result["close_on_finish"] = args.close_on_finish
        return result, 0
    from azur.session import connect, Sighting
    from azur_cloud import InputPaused
    try:
        closing = None
        startup = None
        with connect(is_world, start=args.start,
                     verify_patrol_area=is_world and args.stage == "rare",
                     allow_daily_under_exploration_pause=getattr(args, "while_exploration_paused", False)) as client:
            if is_world:
                from azur.world import explore
                results = {}
                for map_id in maps:
                    for stage in stages:
                        results[f"{map_id}/{stage}"] = explore(client, map_id, stage, args.id, args.limit)
                        if results[f"{map_id}/{stage}"].get("interrupted"):
                            return {"status": "partial", "stages": results}, 2
                if args.close_on_finish:
                    from azur.handoff import close_finished_patrol
                    closing = close_finished_patrol(runtime_root(), client)
            else:
                if getattr(client, "sightings", None) is not None:
                    client.sightings.stage = "daily"
                startup = {}
                results = run_daily(client, stages, startup=startup)
        ok = all(r["status"] in ("verified", "nothing_available", "scanned", "route_traversed", "skipped_busy")
                 for r in results.values())
        ok = ok and (closing is None or closing["status"] == "closed")
        report = {"status": "finished" if ok else "partial", "stages": results}
        if startup is not None:
            report["startup"] = startup
            from azur.experience import STAGE, checklist
            if STAGE in results:
                report["experience_checklist"] = checklist(results[STAGE])
            from azur.home_production import home_checklist
            if any(step in results for step in ("harvest","home-crop-harvest","home-mill","home-workshop")):
                report["home_checklist"] = home_checklist(results)
        if closing is not None:
            report["window_close"] = closing
        return report, 0 if ok else 2
    except Sighting:
        return {"status": "paused", "sighting": status(runtime_root())["latest_sighting"]}, 3
    except InputPaused as exc:
        return {"status": "paused", "reason": exc.reason}, 3


if __name__ == "__main__":
    try:
        report, code = main()
    except (ImportError, KeyError, OSError, ValueError, RuntimeError) as exc:
        report, code = {"status": "blocked", "reason": str(exc)}, 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(code)
