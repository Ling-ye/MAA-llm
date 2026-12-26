"""Open only fresh single-dispatch clients through the operator's existing launcher."""
import json
import os
import subprocess
from pathlib import Path

from runner import exclusive_lock, game_day


OPEN = {
    "arknights": ("arknights", "--execute"),
    "gf2": ("gf2", "start-guest", "--execute"),
    "endfield": ("endfield", "--execute"),
    "azur": ("azur", "daily", "--start", "--login-only", "--execute"),
}


def open_clients(root, grant, launcher):
    """Called only by the dispatcher immediately after a new authorized grant."""
    day = game_day()
    status = grant.get("status")
    if status not in ("ready","parallel_ready") or grant.get("game_day") != day:
        raise ValueError("Fresh scheduled grant required")
    plans = grant["games"] if status == "parallel_ready" else [grant]
    games = [p["game"] for p in plans]
    if (not games or len(set(games)) != len(games) or not set(games) <= OPEN.keys()
            or grant.get("dispatch_claimed") != games):
        raise ValueError("Opening scope differs from the claimed games")
    state = root / "state/scheduled-daily" / (day+".json")
    launcher = Path(launcher).resolve(strict=True)
    responses = {}
    with exclusive_lock(state.with_suffix(".lock")):
        data = json.loads(state.read_bytes())
        active = data.get("active") or [data.get("selected")]
        if (data["game_day"] != day or active != games or set(games).intersection(data["results"])
                or not all(data["dispatch_claims"].get(g) for g in games)):
            raise ValueError("Stale or already handed off dispatch")
        folder = root / "runs" / ("scheduled-open-"+day)
        folder.mkdir(parents=True,exist_ok=True)
        for plan in plans:
            game = plan["game"]
            review = plan["ledger_review"]
            if (root/"STOP").exists() or game_day()!=day:
                responses[game] = {"status":"stopped"}
                continue
            if (plan["existing_client"] or review.get("check_before_input") or review.get("input_blocked")
                    or review.get("do_not_repeat") or review.get("native_attempts_do_not_repeat")):
                responses[game] = {"status":"review_existing"}
                continue
            args = OPEN[game]
            if game == "azur" and review.get("exploration_paused"):
                if not review.get("daily_only_pause"):
                    responses[game] = {"status":"stopped"}
                    continue
                args += ("--while-exploration-paused",)
            log = folder / (game+".log")
            try:
                # Exclusive creation survives a dispatcher crash between launch and PID reporting.
                with log.open("xb") as out:
                    proc = subprocess.Popen(
                        [str(Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"),
                         "-NoProfile","-NonInteractive","-File",str(launcher),*args],
                        cwd=launcher.parent.parent, stdout=out, stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                responses[game] = {"status":"requested","pid":proc.pid,"log":str(log)}
                if game == "azur" and plan.get("opening_command"):
                    plan["opening_command"] = plan["opening_command"].replace(" --start", "")
            except FileExistsError:
                responses[game] = {"status":"review_existing","log":str(log)}
            except (OSError, KeyError) as exc:
                responses[game] = {"status":"launch_unconfirmed","reason":str(exc),"log":str(log)}
    return responses
