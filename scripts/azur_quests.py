"""Run only Long Road Echoes quests. Preview is offline."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from project_paths import runtime_root
from runner import atomic_json
from azur.quests.completion import pending_effects, waypoint_observer


def can_rescan(state, pending):
    return (not pending.get("quest") and not state.get("selected_side_quest")
            and pending.get("reason") in {
                "No other recognized available side quest in this pass",
                "Quest journal did not expose 长路余音; local OCR saved",
                "The reopened side quest journal did not confirm an empty list",
            } and not pending_effects(state) and not state.get("completed_pending_choice")
            and not state.get("pending_quest_completions"))


def resolve_visual_review(directory, state, token, decision):
    """Only accept a decision bound to the one pending captured scene."""
    pending = state.get("pending_visual_review")
    if not pending or not token or token != pending.get("token"):
        raise ValueError("No matching pending visual review")
    image = Path(pending["screenshot"]).resolve()
    if image.parent != directory.resolve() or not image.is_file():
        raise ValueError("The review screenshot is missing or outside the quest ledger")
    if pending_effects(state):
        raise ValueError("Reconcile the original quest input before resolving this review")
    if decision == "rescan":
        if not pending.get("safe_journal_rescan") or not can_rescan(state, pending):
            raise ValueError("Rescan requires a refreshed, unassigned journal review")
        state.setdefault("visual_review_history", []).append(dict(pending, decision=decision))
        state.pop("pending_visual_review")
        state["quest_pass_finished"] = True
        state["refresh_quest_map"] = True
        return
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
        # Renewing the journal view does not override a separate operator deferral.
        if title not in state.get("deferred_this_pass", {}):
            state["first_quest"] = title
        elif state.get("first_quest") == title:
            state.pop("first_quest")
        state["refresh_quest_map"] = True
        state.get("quest_navigation_progress", {}).pop(title, None)
    state.setdefault("visual_review_history", []).append(dict(pending, decision=decision))
    state.pop("pending_visual_review")


def refresh_visual_review(client, directory, state):
    """Re-observe a pending question in the current session, retaining the original evidence."""
    from azur_cloud import observed_hud, world
    from azur.quests.panel import journal_open, journal_menu_entry, open_quest_journal
    from azur.state import frame_file

    pending = state["pending_visual_review"]
    original = Path(pending["screenshot"]).resolve()
    if original.parent != directory.resolve() or not original.is_file():
        raise ValueError("Original review evidence is unavailable")
    frame = client.frame()
    hud = observed_hud(frame)
    safe = world(frame) and not any(hud[k] for k in ("loading","in_combat","hazard_vignette","confirm_dialog"))
    journal = journal_open(frame) if not safe else False
    # Opening J is a read-only recovery for a failed journal lookup. It cannot
    # establish the outcome of a previous interaction, reward or teleport.
    lookup = pending["reason"] == "Quest journal did not expose 长路余音; local OCR saved"
    if lookup and not journal:
        shortcut = journal_menu_entry(frame)
        if not shortcut and not safe:
            raise ValueError("The original journal lookup cannot be safely re-observed here")
        frame = open_quest_journal(client,shortcut=shortcut)
        journal = True
    paired_now=False
    if safe and pending["reason"]=="The selected journal instruction and field tracker could not be paired":
        from azur.quests.vision import labels,quest_ocr
        from azur_session_stages import hud_confirms_quest,match_journal_hud_goal
        title=pending["quest"]
        goal=state.get("journal_instructions",{}).get(title,{}).get("goal","")
        if goal:
            rows=labels(frame,(0,108,320,302),quest_ocr(),2.8)
            paired_now=bool(match_journal_hud_goal(goal," ".join(t for t,_ in rows)) and
                            hud_confirms_quest(rows,title,goal,state.get("listed_side_quests",{})))
    if not (safe or journal):
        raise ValueError("A fresh idle field or readable quest journal is required for review")
    token = str(time.time_ns())
    image = directory / ("quest-block-review-" + token + ".png")
    frame_file(frame,image)
    renewed = dict(pending, token=token, screenshot=str(image), hwnd=client.window.hwnd,
                   pid=client.window.pid, previous_token=pending["token"],
                   safe_journal_rescan=bool(can_rescan(state, pending) and (safe or journal)),
                   safe_to_defer=bool(not pending_effects(state) and pending.get("safe_to_defer") and (safe or journal)),
                   safe_navigation_retry=bool(not pending_effects(state) and not state.get("completed_pending_choice") and
                       not state.get("pending_quest_completions") and (
                           (lookup and journal) or paired_now or
                           (pending.get("safe_navigation_retry") and safe))))
    state.setdefault("visual_review_history", []).append(dict(pending, decision="reobserved", new_token=token))
    state["pending_visual_review"] = renewed
    return {"status":"needs_visual_review", **renewed}


def main(argv=None):
    from azur.minimap_watch import MinimapSighting
    from azur_cloud import CloudDisconnected
    try:
        return _main(argv)
    except MinimapSighting as exc:
        return {"status":"paused", "reason":"minimap_sighting", "sighting":exc.event}
    except CloudDisconnected:
        return {"status":"partial", "reason":"cloud_disconnected"}


def _main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, help="Existing account quest ledger")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--verify-empty-only", action="store_true", help="Inspect the side quest tab twice without tracking or advancing")
    parser.add_argument("--close-on-finish", action="store_true", help="Close the bound idle cloud window after verification")
    parser.add_argument("--require-visual-review", action="store_true")
    parser.add_argument("--refresh-review", action="store_true", help="capture a fresh review in the current window")
    parser.add_argument("--retrack-escort", metavar="TITLE", help="renew tracking of the selected escort once; may relocate its NPC")
    parser.add_argument("--review-token")
    parser.add_argument("--review-decision", choices=("retry", "defer", "rescan"))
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
    if (args.verify_empty_only or args.close_on_finish) and (args.refresh_review or args.retrack_escort):
        parser.error("Review and escort controls must run separately from verification and close")
    if args.verify_empty_only and (args.first_quest or args.review_token or args.review_decision or args.directory):
        parser.error("Journal-only mode requires the shared ledger and cannot retarget or resolve a review")
    directory = (args.directory or runtime_root() / "state" / "azur-quests").resolve()
    path = directory / "state.json"
    if not args.execute:
        state = json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
        return {
            "status": "preview",
            "verify_empty_only": args.verify_empty_only,
            "close_on_finish": args.close_on_finish,
            "directory": str(directory),
            "selected": state.get("selected_side_quest"),
            "verified": list(state.get("verified_side_quests", {})),
            "pending_visual_review": state.get("pending_visual_review"),
            "unresolved_input": pending_effects(state),
            "last_interruption": state.get("last_interruption"),
            "journal_scope": state.get("quest_scope") if state.get("side_quests_verified") else None,
            "input_sent": False,
        }
    if args.retrack_escort and (args.review_token or args.review_decision or args.refresh_review or args.first_quest):
        parser.error("--retrack-escort operates only on the currently selected, reviewed escort")
    if args.refresh_review and (args.review_token or args.review_decision or args.first_quest):
        parser.error("--refresh-review is separate from resolving the new review")
    if bool(args.review_token) != bool(args.review_decision):
        parser.error("--review-token requires --review-decision")
    existing = json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
    from azur.quests.finish import finish_report, require_idle_ledger, verify_empty
    if args.verify_empty_only:
        require_idle_ledger(existing)
    if existing.get("pending_quest_travel"):
        return {"status": "needs_visual_review", "reason": "unverified_landing",
                "travel": existing["pending_quest_travel"]}
    if pending_effects(existing) and (args.first_quest or args.retrack_escort):
        raise ValueError("Cannot retarget while a quest input is unresolved")
    if args.refresh_review and not existing.get("pending_visual_review"):
        raise ValueError("No pending review to refresh")
    if existing.get("pending_visual_review") and not args.review_token and not args.refresh_review and not args.verify_empty_only:
        return {"status": "needs_visual_review", **existing["pending_visual_review"]}
    if args.start and args.review_token:
        parser.error("Review resolution requires the same running cloud window")
    from azur.minimap_watch import MinimapSighting
    from azur.session import connect
    from azur_cloud import CloudDisconnected, InputPaused, entrance, map_title, world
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
        if args.verify_empty_only:
            if existing != state:
                raise ValueError("Quest ledger changed during login")
            report = verify_empty(client, directory, state)
            return finish_report(client, directory, state, report, args.close_on_finish)
        client.quest_travel_observer = waypoint_observer(path, state)
        if pending_effects(state) and (args.first_quest or args.retrack_escort):
            raise ValueError("Unresolved quest input changed before the window was bound")
        if args.refresh_review:
            if state.get("pending_visual_review",{}).get("token") != existing["pending_visual_review"]["token"]:
                raise ValueError("Pending visual review changed before the window was bound")
            report = refresh_visual_review(client,directory,state)
            atomic_json(path,state)
            return report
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
        state["side_quests_verified"] = False
        reconnected = False
        if state.pop("quest_pass_finished", False):
            state["previous_deferred_pass"] = state.pop("deferred_this_pass", {})
        deferred = state.setdefault("deferred_this_pass", {})
        if args.retrack_escort:
            if (state.get("selected_side_quest")!=args.retrack_escort or args.retrack_escort in deferred
                    or state.get("completed_pending_choice") or state.get("pending_quest_completions")):
                raise ValueError("Cannot retarget an unrelated, deferred or unresolved quest")
            state["first_quest"]=args.retrack_escort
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
                    if args.retrack_escort:
                        title=args.retrack_escort
                        # A failed tracking change is reviewed before any retry.
                        result=quest_panel(client,directory,state,retrack_escort=title)
                        if result!="escort_retracked":
                            return {"status":"partial","reason":"Escort retarget not confirmed","selected":title}
                        return {"status":"tracking_restored","review":state["escort_retrack_history"][-1]}
                    result = quest_panel(client, directory, state)
                    if result == "finished":
                        state["quest_pass_finished"] = True
                        atomic_json(path, state)
                        report = {
                            "status": "finished",
                            "scope": state.get("quest_scope"),
                            "unverified_prior_titles": state.get("unverified_prior_titles", []),
                            "verified": state.get("verified_side_quests", {}),
                        }
                        return finish_report(client, directory, state, report, args.close_on_finish)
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
                    client.release()
                    report = {"status":"partial", "reason":"cloud_disconnected", "at":time.time(),
                              "selected":state.get("selected_side_quest"), "unresolved_input":pending_effects(state)}
                    state["last_interruption"] = report
                    atomic_json(path, state)
                    if (not args.start or reconnected or pending_effects(state) or args.retrack_escort
                            or state.get("pending_quest_completions") or state.get("completed_pending_choice")):
                        return report
                    reconnected = True
                    client.check()
                    try:
                        entrance(client)
                    except (MinimapSighting, InputPaused):
                        raise
                    except RuntimeError:
                        return report
                    state["refresh_quest_map"] = True
                    state.setdefault("quest_reconnections", []).append(dict(report, resumed_at=time.time()))
                    continue
                except MinimapSighting:
                    raise
                except RuntimeError as exc:
                    if pending_effects(state):
                        return {"status":"needs_visual_review", "reason":str(exc), "unresolved_input":True,
                                "selected":state.get("selected_side_quest")}
                    if args.retrack_escort:
                        return {"status":"needs_visual_review","reason":str(exc),"selected":args.retrack_escort}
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
    sys.exit(0 if report["status"] in ("preview", "finished", "tracking_restored") else 2)
