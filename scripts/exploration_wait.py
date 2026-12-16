"""Wait without owning a game window or blocking the regular scheduler."""
import argparse
import os
import subprocess
import sys
import time
from uuid import uuid4

from azur.explore_daily import daily_state, wait_for_daily
from azur.state import check_exploration_pause, read, timestamp
from azur_cloud import InputPaused
from project_paths import PROJECT, runtime_root
from runner import atomic_json, exclusive_lock


def wait_for_lock():
    from azur.exploration import locked_state, unresolved
    from scheduled_daily import inventories
    if not os.environ.get("MAA_RUNTIME_ROOT"):
        raise RuntimeError("An existing shared runtime is required")
    root = runtime_root()
    folder = root/"state/azur"
    path = folder/"explore/awaiting-lock.json"
    report = folder/"exploration.json"
    resume = os.environ.get("AZUR_EXPLORE_RESUME_ID")
    command = [sys.executable,"-B","-X","utf8",str(PROJECT/"scripts/azur_workflow.py"),
               "world","--full-explore","--start","--execute"]
    with exclusive_lock(path.with_suffix(".lock")):
        original = read(report,{}).get("run")
        row = {"ticket":uuid4().hex, "started":timestamp()}
        def save(status, **fields):
            atomic_json(path,{**row, "updated":timestamp(), "status":status, **fields})
        save("waiting")
        try:
            while True:
                check_exploration_pause(root,resume)
                if read(report,{}).get("run") != original:
                    raise InputPaused("another_exploration_started")
                try:
                    session = locked_state()
                except InputPaused:
                    save("waiting",reason="windows_not_locked")
                    time.sleep(15)
                    continue
                if daily_state(root) not in ("idle","done") or unresolved(root):
                    save("waiting",reason="daily_or_pending_input")
                elif any(r["game"] in ("azur","worker") for r in inventories()):
                    save("waiting",reason="cold_start_requires_idle_session")
                else:
                    locked_state(session)
                    check_exploration_pause(root,resume)
                    break
                time.sleep(20)
            save("testing")
            code = subprocess.call([*command,"--locked-trial"],cwd=PROJECT,stdin=subprocess.DEVNULL)
            outcome = read(report,{})
            verified = outcome.get("verified",{})
            if (code or outcome.get("run") in (None,original) or outcome.get("status")!="trial_verified"
                    or not outcome.get("cold_start") or not outcome.get("flight_trial")
                    or not verified.get("puzzle") or not verified.get("chest")
                    or outcome.get("locked_start")!=session or outcome.get("locked_end")!=session):
                save("trial_incomplete",run=outcome.get("run"))
                return code or 2
            check_exploration_pause(root,resume)
            locked_state(session)
            save("trial_verified",run=outcome["run"])
            return subprocess.call(command,cwd=PROJECT,stdin=subprocess.DEVNULL)
        except InputPaused as exc:
            save("paused",reason=exc.reason)
            return 3
        except (OSError, ValueError, RuntimeError, KeyboardInterrupt) as exc:
            save("blocked",reason=str(exc))
            return 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--ticket")
    group.add_argument("--when-locked", action="store_true")
    parser.add_argument("--execute", action="store_true", required=True)
    args = parser.parse_args()
    raise SystemExit(wait_for_lock() if args.when_locked else wait_for_daily(args.ticket))
