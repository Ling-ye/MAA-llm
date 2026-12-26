"""Independent Azur Promilia module. All commands except an explicit run/asset download are offline."""
import argparse
import json
from pathlib import Path
import sys

from azur import DAILY, WORLD, plan
from azur.daily_stages import catalog, recover_field
from azur.state import Journal, status, refill_review, unresolved_keys
from azur_map import SCENES
from project_paths import runtime_root
from runner import game_day


ACTIVITY_REWARDS = ("daily-activity", "weekly-activity")
# Known isolated transaction: already-submitted one-click reseeding. Do not
# generalize this exception to unknown purchases, battles or reward claims.
SEPARATE_ACTIVITY_PENDING = frozenset({"home-refill-seeds"})
SEED_INDEPENDENT = frozenset({
    "weapon-dungeon", "harvest", "home-crop-harvest", "home-mill", "home-workshop",
    "free-gift", "home-refill-seeds", "home-seed-priority", "home-feed-bobo",
    "travelogue", *ACTIVITY_REWARDS,
})


def seed_recovery_ready(client, stage):
    from azur.daily_tasks import activity_recovery_surface
    from azur.seeds import shop_open, empty_shelf

    def surface(frame):
        if shop_open(frame):
            if stage in ("home-shop","home-shop-review") and empty_shelf(frame):
                return "shop"
            return None
        page = activity_recovery_surface(frame)
        return page if page == "field" or stage in ACTIVITY_REWARDS else None

    first = surface(client.frame())
    return bool(first and surface(client.frame()) == first)


def unresolved_daily(journal):
    return unresolved_keys(journal.rows)


def run_daily(client, stages, *, startup=None, definitions=None, activity_only=False):
    from azur.daily_tasks import activity_recovery_ready, stow_companion_for_daily
    from azur.session import Sighting
    from azur_cloud import CloudDisconnected, InputPaused
    if activity_only and tuple(stages) != ACTIVITY_REWARDS:
        raise ValueError("Activity recovery only accepts the fixed daily and weekly reward stages")
    definitions = catalog() if definitions is None else definitions
    selected = [definitions[name] for name in stages]
    journal = Journal("daily-" + game_day())
    results = {}
    halted = None  # Hard stop for unverified surfaces after a failed navigation.
    shop_blocked = False
    if any(row.get("mutation_open") for row in journal.rows.values()):
        halted = "奇波因子突变界面待处理，保留现场"
    if startup is not None:
        if halted or activity_only or unresolved_daily(journal) or stages==["home-shop-review"]:
            startup["stow_companion"] = {
                "status": "skipped",
                "reason": "activity_only" if activity_only else "earlier_transaction_unresolved",
                "input_sent": False,
            }
        else:
            startup["stow_companion"] = stow_companion_for_daily(client)
    for capability in selected:
        stage = capability.name
        pending = unresolved_daily(journal)
        prior_pending = pending
        seed_only = bool(pending) and all(
            k=="home-shop" or (k.startswith("seed/") and len(k.split("/")) >= 4)
            for k in pending)
        separate_seed = (seed_only and (stage in SEED_INDEPENDENT or stage in ("home-shop","home-shop-review"))
                         or shop_blocked and not pending and stage in SEED_INDEPENDENT)
        recover_activity = stage in ACTIVITY_REWARDS and (activity_only or bool(pending))
        shop_after_refill = stage == "home-shop" and pending == {"home-refill-seeds"}
        independent_home = stage in ("home-workshop", "home-feed-bobo") and pending == {"home-refill-seeds"}
        if halted or (pending and not (separate_seed or shop_after_refill or independent_home or
                recover_activity and pending <= SEPARATE_ACTIVITY_PENDING)):
            results[stage] = {
                **(journal.rows[stage] if stage in pending else {}),
                "status": "skipped",
                "reason": halted or "An earlier daily transaction is unresolved; no new input",
            }
            continue
        try:
            if separate_seed:
                if stage in ("home-shop","home-shop-review"):
                    from azur.seeds import seed_route
                    route = seed_route(journal)
                    if route["strategy"] == "pause_purchases":
                        results[stage] = {"status":"skipped","reason":route["reason"],"input_sent":False}
                        continue
                if not seed_recovery_ready(client, stage):
                    results[stage] = {"status":"blocked","reason":"Unsettled seed shop or unsafe recovery page",
                                      "input_sent":False}
                    continue
            if independent_home:
                from azur.daily_tasks import activity_recovery_surface
                if not all(activity_recovery_surface(client.frame()) == "field" for _ in range(2)):
                    results[stage] = {"status":"blocked","reason":f"{stage} needs a stable field outside the seed warehouse"}
                    continue
            if shop_after_refill:
                from azur.daily_tasks import activity_recovery_surface
                from azur.seeds import shop_open
                def shop_surface(frame):
                    return "shop" if shop_open(frame) else activity_recovery_surface(frame)
                surface = shop_surface(client.frame())
                if surface not in ("field", "shop") or shop_surface(client.frame()) != surface:
                    results[stage] = {"status":"blocked","reason":"Seed purchase needs a stable field or seed shop outside the pending warehouse"}
                    continue
            if recover_activity and not separate_seed and not activity_recovery_ready(client):
                halted = "Activity recovery needs a stable safe field or a verified activity tab; no input sent"
                results[stage] = {"status": "blocked", "reason": halted}
                continue
            results[stage] = capability.run(client, journal)
            if stage=="home-shop" and results[stage]["status"]=="blocked":
                shop_blocked = True
            if stage=="home-shop" and results[stage]["status"]=="partial" and not results[stage].get("shelf_closed"):
                halted="Seed shelf unresolved. Do not navigate into the warehouse from a basket."
            if results[stage].get("mutation_open"):
                halted = "奇波因子突变界面待处理，保留现场"
        except (InputPaused, Sighting, CloudDisconnected):
            raise
        except (OSError, RuntimeError, ValueError) as exc:
            saved = journal.rows.get(stage, {})
            results[stage] = {**saved, "status": "partial" if saved else "blocked",
                              "reason": str(exc)}
            pending = unresolved_daily(journal)
            if pending:
                if any(k.startswith("seed/") for k in pending - prior_pending):
                    halted = "New seed transaction unresolved. Review the original order and page."
                # Preserve pending receipts. Independent actions have their own page gate.
                continue
            if recover_activity:
                halted = "Activity navigation did not settle; no further input"
                continue
            try:
                if not recover_field(client, capability):
                    halted = "No verified world or home field after the failed stage"
            except (InputPaused, Sighting, CloudDisconnected):
                raise
            except (OSError, RuntimeError, ValueError):
                halted = "Verified home hub could not return to the field"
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
    dining = sub.add_parser("reconcile-dining", help="Review a pending transfer on the already open dining page")
    dining.add_argument("--execute", action="store_true", help="Capture two frames and save partial evidence only")
    dining.add_argument("--while-exploration-paused", action="store_true")
    recover_shop = sub.add_parser("reconcile-seed-shelf",help="offline: recheck the original full shelf scan")
    recover_shop.add_argument("--execute",action="store_true",help="Store audited coverage only; no game input")
    assets = sub.add_parser("prepare", help="verify external assets")
    assets.add_argument("--exploration", action="store_true", help="include the pinned rhythm detector")
    assets.add_argument("--download", action="store_true")
    daily = sub.add_parser("daily")
    daily.add_argument("--login-only", action="store_true", help="enter the daily session without playing any stage")
    daily.add_argument("--stage", choices=tuple(catalog()), action="append", help="select daily stages in order; repeat to compose")
    daily.add_argument("--finish-activity", action="store_true",
                       help="recheck daily and weekly rewards after selected home stages")
    daily.add_argument("--activity-only-recovery", action="store_true",
                       help="only check and claim daily/weekly activity in an existing safe game view")
    daily.add_argument("--close-on-finish", action="store_true",
                       help="close the bound daily window after the final boss return and verified difficulty")
    daily.add_argument("--close-window-only", action="store_true",
                       help="close just the bound daily window from an idle field after the last stage")
    daily.add_argument("--while-exploration-paused", action="store_true",
                       help="honor general STOP and run only daily stages alongside an explicit exploration-only pause")
    world = sub.add_parser("world")
    world.add_argument("--full-explore", action="store_true",
                       help="resume two-map exploration, including nearby chests and puzzles")
    world.add_argument("--defer-challenge", metavar="MAP/ID",
                       help="retain a reviewed unresolved challenge and skip its kind in full exploration")
    world.add_argument("--locked-trial", action="store_true",
                       help="verify a locked cloud session and one chest and puzzle before a full run")
    world.add_argument("--stage", choices=WORLD,
                       help="default: chest, puzzle, challenge, wumi and egg with rare detection throughout")
    world.add_argument("--map", choices=SCENES)
    world.add_argument("--dual-scan", action="store_true", help="160 m flying survey of both large maps")
    world.add_argument("--trial-seconds", type=int, help="stop at a safe flight checkpoint after the given duration")
    world.add_argument("--reroute-extra-seconds", type=int, default=0,
                       help="extend a timed dual scan only until a terrain reroute is observed")
    world.add_argument("--today", action="store_true", help="use today's separate flight ledger, resuming within this game day")
    world.add_argument("--audit-flight",action="store_true",help="offline replay of both flight tracks")
    world.add_argument("--events-only",action="store_true",help="retain routine telemetry locally")
    world.add_argument("--flat-history",action="store_true",help="read the old horizontal survey only")
    world.add_argument("--city-first", action="store_true", help="visit the city map first on a dual scan")
    world.add_argument("--resume-airborne", action="store_true",
                       help="attach to this visually reviewed airborne team with empty companion slots")
    world.add_argument("--under-exploration-pause", action="store_true",
                       help="separately authorized dual survey alongside a dated puzzle pause")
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
        from azur.activity_status import activity_checks
        result = status(runtime_root())
        result["activity_checks"] = activity_checks(result["daily"])
        from azur.weapons import STAGE, checklist
        if STAGE in result["daily"]:
            result["weapon_checklist"] = checklist(result["daily"][STAGE], result["game_day"])
        return result, 0
    if args.action == "record-home-queue":
        from azur.home_production import record_home_queue
        return record_home_queue(runtime_root(),args.stage,args.before,args.after,args.execute),0
    if args.action == "reconcile-dining":
        from azur.home_food import FEED_KEY
        if not args.execute:
            prior = Journal("daily-" + game_day()).rows.get(FEED_KEY, {})
            return {"mode": "preview", "status": prior.get("status", "not_recorded"),
                    "input_sent": False, "requires_open_dining_page": True}, 0
        from azur.bobo_table import review_dining
        from azur.session import connect
        with connect(False, start=False, allow_daily_under_exploration_pause=args.while_exploration_paused) as client:
            journal = Journal("daily-" + game_day())
            if unresolved_daily(journal) != {FEED_KEY} or journal.rows[FEED_KEY]["status"] != "pending":
                raise ValueError("Only a single pending dining order may be reviewed")
            result = review_dining(journal, client.frame(), client.frame(), execute=True)
            return {**result, "input_sent": False}, 2
    if args.action == "reconcile-seed-shelf":
        import os
        from runner import exclusive_lock
        from azur.seeds import reconcile_shelf
        fork=Path(os.environ.get("AZP_ROOT",""))
        if not fork.is_absolute() or not (fork/"azp/ocr_engine.py").is_file():
            raise ValueError("Set AZP_ROOT to the installed OCR provider")
        sys.path.insert(0,str(fork))
        root=runtime_root()
        with exclusive_lock(root/"state/azur-kibo.lock"):
            return reconcile_shelf(Journal("daily-"+game_day(),root),execute=args.execute),0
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
        if args.exploration:
            from azur.explore_timing import rhythm_file, REV
            rhythm_file(args.download)
            report["rhythm_detector"] = REV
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
    definitions = None if is_world else catalog()
    if is_world:
        if args.defer_challenge is not None and (not args.full_explore or args.locked_trial):
            parser.error("--defer-challenge requires regular --full-explore")
        if args.locked_trial and not args.full_explore:
            parser.error("--locked-trial requires --full-explore")
        if args.full_explore:
            if (args.stage or args.map or args.id is not None or args.dual_scan or args.city_first
                    or args.resume_airborne or args.under_exploration_pause or args.audit_flight
                    or args.events_only or args.flat_history or args.today or args.trial_seconds is not None
                    or args.reroute_extra_seconds or args.close_on_finish
                    or (args.limit is not None and args.limit < 1)):
                parser.error("--full-explore has its own two-map route, use only --start, --limit, --locked-trial and --execute")
            from azur.exploration import run
            return run(args)
        if args.reroute_extra_seconds and (args.trial_seconds is None or args.reroute_extra_seconds < 0):
            parser.error("--reroute-extra-seconds requires a timed survey and a non-negative value")
        if (args.city_first or args.resume_airborne or args.under_exploration_pause or args.audit_flight
                or args.events_only or args.flat_history or args.today or args.trial_seconds is not None) and not args.dual_scan:
            parser.error("These survey options require --dual-scan")
        if args.dual_scan:
            if args.trial_seconds is not None and args.trial_seconds <= 0:
                parser.error("--trial-seconds must be positive")
            if args.today and args.flat_history:
                parser.error("Today's new survey uses ground following only")
            if args.flat_history and args.execute:
                parser.error("Historical horizontal survey is read-only")
            if args.audit_flight and (args.execute or args.start or args.resume_airborne):
                parser.error("Flight audit never runs a game session")
            if args.resume_airborne and args.start:
                parser.error("--resume-airborne requires the existing reviewed window")
            if args.stage != "rare" or args.map or args.id is not None or args.limit is not None or args.close_on_finish:
                parser.error("Use world --stage rare --dual-scan without a single-map limit or close request")
            from azur.sweep import run
            return run(args)
        stages = [args.stage] if args.stage else list(WORLD[:-1])
    else:
        from azur.daily_return import STAGE as FINAL_RETURN
        if args.stage and "home-shop-review" in args.stage and (
                args.stage != ["home-shop-review"] or args.finish_activity or args.close_on_finish):
            parser.error("Inspect the seed shelf separately from purchases, rewards and boss return")
        if args.close_window_only and (args.close_on_finish or args.login_only or args.activity_only_recovery
                                       or not args.stage or FINAL_RETURN in args.stage):
            parser.error("--close-window-only needs explicit daily stages without boss return or other closing")
        if args.login_only and (not args.start or args.stage or args.close_on_finish
                                or args.finish_activity or args.activity_only_recovery):
            parser.error("--login-only requires --start without daily stages or closing")
        if args.activity_only_recovery and (args.stage or args.start or args.close_on_finish or args.finish_activity):
            parser.error("Activity recovery uses the existing window only; no --stage, --start or --close-on-finish")
        stages = list(ACTIVITY_REWARDS) if args.activity_only_recovery else (args.stage or list(DAILY))
        if args.login_only:
            stages = []
        if args.finish_activity:
            if not args.stage or not any(name.startswith("home-") or name == "harvest" for name in stages):
                parser.error("--finish-activity needs an explicit home stage")
            if FINAL_RETURN in stages and stages[-1] != FINAL_RETURN:
                parser.error("Return and close must follow the reward checks")
            stages = [s for s in stages if s not in ACTIVITY_REWARDS and s != FINAL_RETURN] + list(ACTIVITY_REWARDS)
            if FINAL_RETURN in args.stage:
                stages.append(FINAL_RETURN)
        if args.close_on_finish and stages[-1] != FINAL_RETURN:
            parser.error("Daily --close-on-finish requires return-morphole as the final stage")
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
        else:
            result["close_on_finish"] = args.close_on_finish
            result["close_window_only"] = args.close_window_only
            result["activity_only_recovery"] = args.activity_only_recovery
            if "home-refill-seeds" in stages:
                day = game_day()
                result["refill_review"] = refill_review(day, Journal("daily-" + day).rows)
            if any(s in stages for s in ("home-shop","home-shop-review","home-refill-seeds","home-seed-priority")):
                from azur.seeds import seed_route
                result["seed_route"]=seed_route(Journal("daily-"+game_day()))
            result["stage_plans"] = {name:definitions[name].describe() for name in stages if definitions[name].describe}
        return result, 0
    from azur.session import connect, Sighting
    from azur_cloud import InputPaused
    try:
        closing = None
        startup = None
        if not is_world and args.start:
            current = Journal("daily-"+game_day())
            if unresolved_daily(current) or any(row.get("mutation_open") for row in current.rows.values()):
                raise RuntimeError("Review pending daily actions before entering the session")
        with connect(is_world, start=args.start,
                     verify_patrol_area=is_world and args.stage == "rare",
                     allow_daily_under_exploration_pause=getattr(args, "while_exploration_paused", False)) as client:
            if not is_world and args.login_only:
                return {"status":"session_open","stages":{},"tasks_executed":False}, 0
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
                results = run_daily(client, stages, startup=startup, definitions=definitions,
                                    activity_only=args.activity_only_recovery)
                if args.close_window_only:
                    from azur.handoff import close_daily_idle
                    try:
                        closing = close_daily_idle(client, Journal("daily-"+game_day()))
                    except ValueError as exc:
                        closing = {"status":"kept_open","reason":str(exc)}
                if args.close_on_finish:
                    if results[FINAL_RETURN]["status"] == "verified":
                        from azur.handoff import close_bound_window
                        closing = close_bound_window(runtime_root() / "state/azur/last-daily-idle-close.json", client)
                    else:
                        closing = {"status": "kept_open", "reason": "daily_return_unverified"}
        ok = all(r["status"] in ("verified", "queued", "nothing_available", "scanned", "route_traversed", "skipped_busy")
                 for r in results.values())
        ok = ok and (closing is None or closing["status"] == "closed")
        ok = ok and not any(row.get("mutation_open") for row in results.values())
        report = {"status": "finished" if ok else "partial", "stages": results}
        if startup is not None:
            report["startup"] = startup
            from azur.weapons import STAGE, checklist
            if STAGE in results:
                from game_report import table, weapon_rows
                check = checklist(results[STAGE])
                report["weapon_checklist"] = check
                report["weapon_report"] = table(weapon_rows(check))
                if not (check["verified"] or check["skipped"]):
                    ok = False
                    report["status"] = "partial"
            from azur.home_production import home_checklist
            if any(step in results for step in ("harvest","home-crop-harvest","home-mill","home-workshop")):
                report["home_checklist"] = home_checklist({**Journal("daily-"+game_day()).rows, **results})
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
