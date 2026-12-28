"""Daily workflow front door: offline plan, status and verified GF2 completion."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path

from project_paths import config_path, local_config_dir, runtime_root

ROUTES = {
    "arknights": ("mumu", "prepare_game.py", "runner.py", "ark_operations_v2.py"),
    "gf2": ("mumu", "gf2_locked.py", "mumu_guest.py", "mumu_daily.py", "gf2_source.py", "gf2_native.py"),
    "endfield": ("cloud", "workflow.py", "endfield_cloud.py"),
}
TZ = dt.timezone(dt.timedelta(hours=8))


def plan(game=None):
    from azur import plan as azur_plan
    if game == "azur":
        return azur_plan()
    from policy_integrity import read_policy
    from daily_coverage import plan as coverage_plan
    from endfield_extras import policy
    from workflow import load_workflows
    from endfield_daily import schedule
    from runner import game_day
    cloud_steps = load_workflows(config_path("daily-workflows.json"), "endfield")["games"]["endfield"]["steps"]
    native = read_policy("endfield-mxu-daily.json")
    extra = policy()
    return {
        "order": list(ROUTES),
        "supplemental_checks": {key:coverage_plan(key) for key in ROUTES},
        "handoff":"MuMu Arknights -> MuMu GF2 -> MaaEnd CloudWeb",
        "native_first": {"runbook":"docs/MAA-NATIVE-DAILY.md",
                         "gf2_alternatives":"python scripts/workflow.py plan --game gf2",
                         "boundary":"Native execution and independently verified outcomes are separate."},
        "endfield_daily": {"phases":[step["id"] for step in cloud_steps], "source_plan":"python scripts/endfield_cloud.py plan", "activity_goal":native["activity_goal"],
            "native_pipeline":schedule(game_day()),
            "claimed_tiers":native["claimed_tiers"], "monitoring_terminals":native["native"]["environment-monitoring"]["terminals"],
            "credit_targets":list(extra["credit_items"]), "valley_gifts":list(extra["gifts"]),
            "gift_discount_label":extra["limits"]["gift_discount_label"],
            "gift_purchase_quantity":extra["limits"]["gift_purchase_quantity"]},
        "routes": {
            game: {"transport": route, "source_entry": f"python scripts/maa_source.py list --game {game}", "entries": [f"scripts/{name}" for name in entries]}
            for game, (route, *entries) in ROUTES.items()
        },
        "exploration": {"azur": {"transport": "cloud", "entry": "scripts/azur_kibo.py",
                                 "task": "persistent open-world Kibo puzzles"}},
        "modules": {"azur": azur_plan()},
        "boundary": "Supervised only. This entry point never launches games or sends input.",
    }


def gf2_verdict(now):
    # Import after the CLI selects its runtime and profile.
    from mumu_daily import binding, gf2_daily_completion
    from gf2_native import ROOT_NODES, verified_scope
    from supervised_evidence import Blocked
    root = runtime_root()
    verdict = gf2_daily_completion(root, now)
    bound = binding("gf2")
    native = {}
    for phase in ROOT_NODES:
        try:
            receipt = verified_scope(root, phase, now, bound)
        except (Blocked, OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            native[phase] = {"status":"unresolved_or_invalid", "reason":str(exc)}
        else:
            if receipt is not None:
                native[phase] = receipt
    # Scope receipts are useful to report but do not replace the independent
    # daily completion gate, especially the reward tiers and weekly progress.
    verdict["native_evidence"] = native
    return verdict


def workflow_status(game, now):
    from runner import game_day

    root = runtime_root()
    day = game_day(now)
    if game == "azur":
        from azur.state import status
        return {"game_day": day, "games": {"azur": status(root, now)}}
    if game == "gf2":
        return {"game_day": day, "games": {"gf2": gf2_verdict(now)}}

    from daily_audit import audit
    coverage = audit(day, root)
    selected = [game] if game else list(ROUTES)
    games = {}
    for key in selected:
        if key == "endfield":
            from endfield_cloud import status
            games[key] = status(root, day)
            continue
        if key == "gf2":
            try:
                games[key] = gf2_verdict(now)
            except (ValueError, RuntimeError, OSError) as exc:
                games[key] = {"status": "blocked", "reason": str(exc), "verified_complete": False}
            continue
        stages = [row for row in coverage["stages"] if row["game"] == key]
        games[key] = {
            "transport": ROUTES[key][0],
            "status": "legacy_evidence_review",
            "stages": stages,
            "all_legacy_stages_verified": bool(stages) and all(s["status"] == "recorded_verified" for s in stages),
        }
    return {"game_day": day, "games": games}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "status", "verify-gf2", "init"))
    parser.add_argument("--game", choices=(*ROUTES, "azur"))
    parser.add_argument("--runtime-root", type=Path, help="existing local runtime data directory")
    parser.add_argument("--config-dir", type=Path, help="existing directory of local configuration")
    parser.add_argument("--execute", action="store_true", help="init only: copy missing example configs")
    args = parser.parse_args(argv)
    if args.game and args.action != "status" and not (args.action == "plan" and args.game == "azur"):
        parser.error("--game selects status or the independent Azur plan")
    if args.execute and args.action != "init":
        parser.error("--execute is only for copying missing config templates")
    values = {"MAA_RUNTIME_ROOT": args.runtime_root, "MAA_CONFIG_DIR": args.config_dir}
    for name, value in values.items():
        if value is not None and not value.is_absolute():
            parser.error(f"{name} must be absolute")
    old = {name: os.environ.get(name) for name in values}
    try:
        os.environ.update({name: str(value) for name, value in values.items() if value is not None})
        root = runtime_root()
        profile = local_config_dir()
        now = dt.datetime.now(TZ)
        status = 0
        if args.action == "plan":
            result = plan(args.game)
        elif args.action == "status":
            result = workflow_status(args.game, now)
        elif args.action == "verify-gf2":
            result = gf2_verdict(now)
            status = 0 if result.get("verified_complete") is True else 2
        else:
            if args.execute:
                from bootstrap import initialize
                result = initialize()
            else:
                result = {"mode": "plan_only", "execution_enabled": False}
        result["runtime"] = {"data": str(root), "local_config": str(profile),
                             "stop_present": (root / "STOP").exists(),
                             "ledger_present": (root / "state").is_dir()}
    except (ValueError, OSError, RuntimeError) as exc:
        result = {"status": "blocked", "reason": str(exc), "game_action_performed": False}
        status = 2
    finally:
        for key, prev in old.items():
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
