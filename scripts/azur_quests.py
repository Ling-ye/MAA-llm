"""Run only Long Road Echoes quests. Preview is offline."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from project_paths import runtime_root
from runner import atomic_json


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, help="Existing account quest ledger")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--start", action="store_true")
    parser.add_argument(
        "--first-quest",
        metavar="TITLE",
        help="Track this journal entry first, then continue the remaining side quests",
    )
    parser.add_argument(
        "--under-exploration-pause",
        action="store_true",
        help="Run these quests while leaving a dated exploration-only pause in place",
    )
    args = parser.parse_args(argv)
    directory = (args.directory or runtime_root() / "state" / "azur-quests").resolve()
    path = directory / "state.json"
    if not args.execute:
        state = json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
        return {
            "status": "preview",
            "directory": str(directory),
            "selected": state.get("selected_side_quest"),
            "verified": list(state.get("verified_side_quests", {})),
            "input_sent": False,
        }
    from azur.session import connect
    from azur_cloud import CloudDisconnected, InputPaused, field, map_title, world
    from azur.quests.panel import quest_panel
    from azur.quests.resources import source_root

    manifest = (
        source_root() / "AzurAssistant/AzurAssistant/assets/realtime/manifest.json"
    )
    if not manifest.is_file():
        raise FileNotFoundError(manifest)
    with connect(
        False,
        start=args.start,
        allow_quest_under_exploration_pause=args.under_exploration_pause,
    ) as client:
        directory.mkdir(parents=True, exist_ok=True)
        state = json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
        state["quest_run_id"] = str(time.time_ns())
        if state.pop("quest_pass_finished", False):
            state["previous_deferred_pass"] = state.pop("deferred_this_pass", {})
        deferred = state.setdefault("deferred_this_pass", {})
        if args.first_quest:
            state["first_quest"] = args.first_quest
            prior = deferred.pop(args.first_quest, None)
            if prior:
                state.setdefault("retried_deferred_quests", []).append(
                    dict(prior, title=args.first_quest, resumed_at=time.time())
                )
        operator = subprocess.Popen(
            [
                sys.executable,
                "-B",
                str(Path(__file__).with_name("azur_quest_operator.py")),
                str(directory),
                "--since-token",
                state["quest_run_id"],
            ]
        )
        try:
            while True:
                if operator.poll() is not None:
                    return {
                        "status": "partial",
                        "reason": "The quest text supervisor exited",
                        "selected": state.get("selected_side_quest"),
                    }
                try:
                    result = quest_panel(client, directory, state)
                    if result == "finished":
                        state["quest_pass_finished"] = True
                        return {
                            "status": "finished",
                            "verified": state.get("verified_side_quests", {}),
                        }
                except InputPaused as exc:
                    report = {
                        "status": "paused",
                        "reason": exc.reason,
                        "selected": state.get("selected_side_quest"),
                        "at": time.time(),
                    }
                    state["last_interruption"] = report
                    return report
                except CloudDisconnected:
                    raise
                except RuntimeError as exc:
                    title = state.get("selected_side_quest")
                    if not title or title in deferred:
                        state["quest_pass_finished"] = True
                        return {
                            "status": "partial",
                            "reason": str(exc),
                            "deferred": deferred,
                        }
                    frame = client.frame()
                    if map_title(frame):
                        field(client)
                    elif not world(frame):
                        raise
                    deferred[title] = {
                        "at": time.time(),
                        "reason": str(exc),
                        "goal": state.get("quest_tracker"),
                    }
                    print(
                        json.dumps(
                            {"deferred": title, "reason": str(exc)}, ensure_ascii=False
                        ),
                        flush=True,
                    )
                finally:
                    atomic_json(path, state)
        finally:
            operator.terminate()
            operator.wait()


if __name__ == "__main__":
    from azur_cloud import InputPaused

    try:
        report = main()
    except InputPaused as exc:
        report = {"status": "paused", "reason": exc.reason}
    print(json.dumps(report, ensure_ascii=False))
    sys.exit(0 if report["status"] in ("preview", "finished") else 2)
