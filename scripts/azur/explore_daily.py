"""Cooperative handoff. The waiting process owns no game lock or window."""
import datetime as dt
import os
import subprocess
import sys
import time
from uuid import uuid4

from project_paths import PROJECT, runtime_root
from runner import TZ, atomic_json, exclusive_lock, game_day
from .state import check_exploration_pause, read, timestamp


def daily_state(root, now=None):
    now = (now or dt.datetime.now(TZ)).astimezone(TZ)
    day = game_day(now)
    batch = read(root / "state/scheduled-daily" / (day + ".json"), {})
    if batch and batch.get("game_day") != day:
        return "blocked"
    results = batch.get("results", {})
    if "azur" in results:
        if not results["azur"].get("evidence", {}).get("exit_verified"):
            return "blocked"
        return "done" if len(results) == 4 and all(r.get("reported") for r in results.values()) else "wait"
    if batch.get("active") or batch.get("selected") or results or batch.get("cloud_pair") == "in_progress":
        return "wait"
    return "due" if (4, 55) <= (now.hour, now.minute) < (5, 15) else "idle"


def handoff(root, args, summary):
    if not args.start or args.locked_trial:
        return
    ticket = uuid4().hex
    path = root / "state/azur/explore/handoff.json"
    record = {"ticket": ticket, "run": summary["run"], "day": game_day(),
              "status": "waiting", "time": timestamp()}
    atomic_json(path, record)
    log = root / "runs/azur/explore" / (ticket + ".log")
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("xb") as output:
        subprocess.Popen([sys.executable, "-B", "-X", "utf8", str(PROJECT/"scripts/exploration_wait.py"),
                          "--ticket", ticket, "--execute"], stdin=subprocess.DEVNULL,
                         stdout=output, stderr=subprocess.STDOUT, cwd=PROJECT,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def wait_for_daily(ticket):
    root = runtime_root()
    folder = root / "state/azur"
    path = folder / "explore/handoff.json"
    while True:
        time.sleep(20)
        with exclusive_lock(path.with_suffix(".lock")):
            record = read(path, {})
            current = read(folder/"exploration.json", {})
            if (not ticket or ticket != record.get("ticket") or record.get("status") != "waiting"
                    or current.get("run") != record.get("run") or current.get("status") != "yielded"):
                return 2
            state = daily_state(root)
            from azur_cloud import InputPaused
            try:
                check_exploration_pause(root, os.environ.get("AZUR_EXPLORE_RESUME_ID"))
            except InputPaused:
                state = "blocked"
            if game_day() != record["day"] or state == "blocked":
                atomic_json(path, {**record, "status": "paused"})
                return 3
            if state in ("wait", "due"):
                continue
            # No batch started during the scheduled window, or all four reports
            # have been delivered. A fresh session still rechecks ownership and STOP.
            from scheduled_daily import inventories
            if any(row["game"] in ("worker", "azur") for row in inventories()):
                continue
            atomic_json(path, {**record, "status": "consumed", "time": timestamp()})
        extra = []
        if hold := current.get("deferred_challenge"):
            from .explore_plan import MAPS, catalog
            from .explore_recovery import challenge_hold
            site = hold["key"].removeprefix("challenge/")
            if challenge_hold(root,{m:catalog(m) for m in MAPS},site) != hold:
                return 3
            extra = ["--defer-challenge",site]
        return subprocess.call([sys.executable, "-B", "-X", "utf8", str(PROJECT/"scripts/azur_workflow.py"),
                                "world", "--full-explore", "--start", "--execute",*extra],
                               cwd=PROJECT, stdin=subprocess.DEVNULL)
