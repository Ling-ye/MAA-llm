"""Run only Long Road Echoes quests. Preview is offline."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from project_paths import runtime_root
from runner import atomic_json


def resolve_visual_review(directory, state, token, decision):
    """Only accept a decision bound to the one pending captured scene."""
    pending = state.get("pending_visual_review")
    if not pending or not token or token != pending.get("token"):
        raise ValueError("No matching pending visual review")
    image = Path(pending["screenshot"]).resolve()
    if image.parent != directory.resolve() or not image.is_file():
        raise ValueError("The review screenshot is missing or outside the quest ledger")
    if decision == "retry" and not pending.get("safe_navigation_retry"):
        raise ValueError("Only verified navigation can retry automatically; check the effects first")
    if decision == "defer" and not pending.get("safe_to_defer"):
        raise ValueError("This screen is not safe to leave")
    if decision not in ("retry", "defer"):
        raise ValueError("Unknown visual review decision")
    title = pending.get("quest")
    if not title:
        raise ValueError("No identified quest in the pending review")
    if decision == "defer":
        state.setdefault("deferred_this_pass", {})[title] = {
            "at": time.time(), "reason": pending["reason"],
            "goal": pending.get("goal"), "visual_review": pending["screenshot"],
        }
    else:
        state["first_quest"] = title
        state["refresh_quest_map"] = True
        state.get("quest_navigation_progress", {}).pop(title, None)
    state.setdefault("visual_review_history", []).append(dict(pending, decision=decision))
    state.pop("pending_visual_review")


def main(argv=None):
    from azur.minimap_watch import MinimapSighting
    try:
        return _main(argv)
    except MinimapSighting as exc:
        return {"status":"paused", "reason":"minimap_sighting", "sighting":exc.event}


def _main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, help="Existing account quest ledger")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--require-visual-review", action="store_true")
    parser.add_argument("--review-token")
    parser.add_argument("--review-decision", choices=("retry", "defer"))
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
    if bool(args.review_token) != bool(args.review_decision):
        parser.error("--review-token requires --review-decision")
    existing = json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
    if existing.get("pending_visual_review") and not args.review_token:
        return {"status": "needs_visual_review", **existing["pending_visual_review"]}
    if args.start and args.review_token:
        parser.error("Review resolution requires the same running cloud window")
    from azur.minimap_watch import MinimapSighting
    from azur.session import connect
    from azur_cloud import CloudDisconnected, InputPaused, map_title, world
    from azur.quests.panel import (
        QuestNavigationBlocked, journal_open, quest_panel, same_quest_recovery_due,
    )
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
        quest=True,
    ) as client:
        if client.sightings is not None:
            client.sightings.stage = "quest"
        directory.mkdir(parents=True, exist_ok=True)
        state = json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
        if state.get("pending_visual_review") and not args.review_token:
            return {"status": "needs_visual_review", **state["pending_visual_review"]}
        if args.review_token:
            pending = state.get("pending_visual_review", {})
            import win32process

            hwnd = client.window.hwnd
            if pending.get("hwnd") != hwnd or win32process.GetWindowThreadProcessId(hwnd)[1] != pending.get("pid"):
                raise ValueError("The cloud window changed since the review")
            if args.first_quest:
                parser.error("Review resolution cannot also select a different quest")
            resolve_visual_review(directory, state, args.review_token, args.review_decision)
            atomic_json(path, state)
        require_review = args.require_visual_review or state.get("require_visual_review", False)
        if require_review:
            state["require_visual_review"] = True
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
                except (CloudDisconnected, MinimapSighting):
                    raise
                except RuntimeError as exc:
                    title = state.get("selected_side_quest")
                    if (
                        title and isinstance(exc, QuestNavigationBlocked)
                        and same_quest_recovery_due(state, title)
                        and world(client.frame())
                    ):
                        state["refresh_quest_map"] = True
                        print(json.dumps({
                            "event": "retry_same_quest", "quest": title, "reason": str(exc)
                        }, ensure_ascii=False), flush=True)
                        time.sleep(2)
                        continue
                    if require_review:
                        import win32process
                        from azp.vision import check_hud_state, mask_uid_image

                        frame = client.frame()
                        token = str(time.time_ns())
                        screenshot = directory / ("quest-block-review-" + token + ".png")
                        mask_uid_image(frame, str(screenshot))
                        hud = check_hud_state(frame)
                        safe_field = world(frame) and not any(
                            hud[k] for k in ("loading", "confirm_dialog", "in_combat", "hazard_vignette")
                        )
                        safe_to_defer = bool(title and (safe_field or map_title(frame) or journal_open(frame)))
                        hwnd = client.window.hwnd
                        state["pending_visual_review"] = {
                            "quest": title, "goal": state.get("quest_tracker"),
                            "token": token, "screenshot": str(screenshot), "reason": str(exc),
                            "hwnd": hwnd, "pid": win32process.GetWindowThreadProcessId(hwnd)[1],
                            "safe_navigation_retry": bool(safe_field and isinstance(exc, QuestNavigationBlocked)),
                            "safe_to_defer": safe_to_defer,
                        }
                        return {"status": "needs_visual_review", **state["pending_visual_review"]}
                    if not title or title in deferred:
                        state["quest_pass_finished"] = True
                        return {
                            "status": "partial",
                            "reason": str(exc),
                            "deferred": deferred,
                        }
                    frame = client.frame()
                    if not (world(frame) or map_title(frame) or journal_open(frame)):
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
