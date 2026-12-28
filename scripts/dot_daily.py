"""Dot's short-lived, supervised dispatcher. It never sends game input or schedules itself."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys

import dot_policy as rules
import launch_memory
import scheduled_daily as batch
from game_report import report
from project_paths import PROJECT, config_path, local_config_dir, require_execution, runtime_root
from runner import TZ, atomic_json, exclusive_lock, game_day, game_lock
from supervised_evidence import contained, integer, need, seal, sha, stamp, verify_record_evidence


def digest(value):
    return sha(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode())


def identity(policy, config, git="git"):
    def read_git(*args):
        return subprocess.check_output(
            [git, "--no-optional-locks", "-C", str(PROJECT), *args],
            timeout=15, text=True, encoding="utf-8").strip()

    head = read_git("rev-parse", "HEAD")
    need(read_git("branch", "--show-current") == "main"
         and read_git("rev-parse", "origin/main") == head
         and not read_git("status", "--porcelain", "--untracked-files=all"),
         "Use the clean, synchronized main checkout")
    profile = local_config_dir()
    files = {p.name: sha(p.read_bytes()) for p in profile.iterdir()
             if p.is_file() and p.suffix.lower() in (".json", ".md")}
    for name in ("play.ps1", "dot_sync_main.py", "dispatch_once.py"):
        path = PROJECT / "config.local" / name
        if path.is_file():
            files[name] = sha(path.read_bytes())
    return {"code": head, "rules": digest([config, policy, files])}


def daily_path(root, day):
    need(dt.date.fromisoformat(day).isoformat() == day, "Invalid day")
    return contained(root, f"state/scheduled-daily/{day}.json")


def load_day(root, day):
    path = daily_path(root, day)
    if not path.exists():
        return {"game_day": day, "results": {}}
    data = batch.read(path)
    need(data["game_day"] == day and data["results"].keys() <= set(batch.ORDER), "Invalid daily ledger")
    if "dot" in data:
        need(data == seal(data) and data["dot"]["schema"] == 1, "Dot ledger changed; reconcile first")
    return data


def live_intent(root, now, game, intent_id, item):
    """Adapters re-bind the native operation to a still-current supervised reservation."""
    cfg = rules.validate(batch.read(config_path("dot-recovery.json")))
    day = game_day(now)
    need(root.resolve() == runtime_root().resolve() and cfg["enabled"]
         and day >= cfg["start_game_day"] and game in cfg["followup_games"]
         and not (root/"STOP").exists(), "Dot operation disabled")
    data = load_day(root, day)
    need(data["dot"]["version"] == identity(batch.options(), cfg, os.environ.get("MAA_GIT", "git")),
         "Dot version drift")
    run = data["dot"]["runs"][game][-1]
    matches = [e for e in run["events"] if e["intent_id"] == intent_id and e["item"] == item]
    need(run["status"] == "claimed" and run["kind"] == "followup" and len(matches) == 1,
         "No active operation with this scope")
    verify_record_evidence(root, matches[0]["before"])
    return matches[0]


def followup_intent(root, game, item, now=None):
    """Recheck active Dot supplements at the existing game adapter boundary."""
    now = now or dt.datetime.now(TZ)
    data = load_day(root, game_day(now))
    runs = data.get("dot", {}).get("runs", {}).get(game, [])
    if not runs or runs[-1]["kind"] == "initial":
        return None
    run = runs[-1]
    need(run["status"] == "claimed" and item in run["items"], "No open Dot follow-up for this action")
    entries = [e for e in run["events"] if e["item"] == item]
    need(len(entries) == 1, "Reserve the actual new quote before input")
    event = live_intent(root, now, game, entries[0]["intent_id"], item)
    need(0 <= (now-stamp(event["at"])).total_seconds() <= 60, "Stale follow-up quote")
    return event


def result_for(data, game, run):
    return data["results"].get(game) if run["kind"] == "initial" else run.get("result")


def reports(data):
    for game, item in data["results"].items():
        yield game, "initial", item
    for game, runs in data.get("dot", {}).get("runs", {}).items():
        for run in runs:
            if run.get("result"):
                yield game, run["id"], run["result"]


def report_key(day, game, run_id, item):
    # Delivery metadata can change without changing the id of the original report.
    return digest([day, game, run_id, item["evidence"], item["report"]])


def history(root, today):
    """Read only. Yesterday's unresolved input and undelivered reports survive reset."""
    messages, blocked = [], {}
    folder = daily_path(root, today).parent
    for path in sorted(folder.glob("????-??-??.json")):
        if path.stem > today:
            continue
        data = load_day(root, path.stem)
        if "dot" not in data:
            # Legacy delivery still belongs to the legacy operator. Never rewrite a
            # previous day's JSON or automatically convert a partial into new work.
            for game, item in data["results"].items():
                if item.get("reported") is False:
                    messages.append({"day": path.stem, "game": game, "legacy_review_only": True,
                                     "report": item.get("report")})
            continue
        for game, key, item in reports(data):
            if item["reported"] is False:
                messages.append({"day": path.stem, "game": game,
                                 "report_id": report_key(path.stem, game, key, item),
                                 "report": item["report"]})
        if path.stem < today:
            for game, runs in data["dot"]["runs"].items():
                if runs[-1]["status"] != "closed" or runs[-1].get("unresolved"):
                    if not runs[-1].get("handoff"):
                        blocked[game] = path.stem
    return messages, blocked


def evidence_ref(root, raw, now, after):
    path = batch.local_file(root, raw)
    need(path.suffix.lower() in (".png", ".json") and 0 < path.stat().st_size <= 20*1024*1024,
         "Expected a local PNG or JSON receipt")
    when = dt.datetime.fromtimestamp(path.stat().st_mtime, TZ)
    need(after <= when <= now + dt.timedelta(seconds=5), "Stale or future evidence")
    content = path.read_bytes()
    if path.suffix.lower() == ".png":
        from supervised_evidence import image_size
        need(all(image_size(content)), "Invalid image")
    else:
        need(isinstance(json.loads(content), dict), "Invalid JSON evidence")
    return {"path": str(path.relative_to(root)), "sha256": sha(content)}


def controller_lock(root, game):
    if game == "azur":
        return exclusive_lock(root/"state/azur-kibo.lock")
    return game_lock(root, game)


def eligible(review):
    return (isinstance(review, dict) and review.get("user_active") is False
            and all(review.get(k) is True for k in
                    ("controller_idle", "account_checked", "background_safe", "session_verified")))


def fresh(review, now, day):
    observed = stamp(review["observed_at"])
    need(game_day(observed) == day and 0 <= (now-observed).total_seconds() <= 60,
         "A fresh review from the current game day is required")
    return observed


def plan_for(game, runs, config, now):
    if not runs:
        return {"kind": "initial", "items": []}
    last = runs[-1]
    if last["status"] != "closed":
        return {"hold": "in_progress", "id": last["id"]}
    if last.get("unresolved"):
        return {"hold": "reconcile_only", "id": last["id"]}
    if game not in config["followup_games"]:
        return {"hold": "followups_disabled"}
    queue = last["queue"]
    due = [k for k, v in queue.items() if stamp(v["at"]) <= now]
    later = [v["at"] for v in queue.values() if stamp(v["at"]) > now]
    if not due:
        return {"hold": "not_due" if later else "complete",
                "next_due_at": min(later, key=stamp) if later else None}
    return {"kind": "followup", "items": due, "source": last["id"]}


def tick(root, data, config, now):
    day = game_day(now)
    outbox, blocked = history(root, day)
    start, reset = rules.boundaries(day)
    manual = root / "state/scheduled-makeup" / (day+".json")
    if manual.exists():
        for game in batch.read(manual)["records"]:
            blocked[game] = "manual_makeup"
    legacy = "dot" not in data and daily_path(root, day).exists()
    if (root/"STOP").exists():
        reason = "stop"
    elif not config["enabled"] or day < config["start_game_day"]:
        reason = "disabled"
    elif legacy:
        reason = "legacy_batch_read_only"
    elif now < start:
        reason = "before_05"
    else:
        reason = None
    dot = data.get("dot", {})
    checks, due, times = {}, {}, []
    for game in batch.ORDER:
        if reason or game in blocked:
            checks[game] = {"hold": reason or "prior_unresolved", "source": blocked.get(game)}
            continue
        plan = plan_for(game, dot.get("runs", {}).get(game, []), config, now)
        if plan.get("next_due_at"):
            times.append(stamp(plan["next_due_at"]))
        (checks if "hold" in plan else due)[game] = plan
    if any(row["hold"] == "in_progress" for row in checks.values()):
        times.append(now + dt.timedelta(minutes=5))
    pending = [t for t in times if t < reset]
    next_at = (start if now < start else now if due else min(pending, default=start + dt.timedelta(days=1)))
    return {"status": reason or ("due" if due else "no_dispatch"), "game_day": day,
            "tick_id": digest([day, data, config, due]), "due": due, "waiting": checks,
            "next_due_at": next_at.isoformat() if not reason or reason == "before_05" else None,
            "pending_reports": outbox, "game_action_performed": False}


def review_sequence(game, audit):
    """Use the adapters' catalogues, never infer a grant from missing evidence."""
    omit = set(audit.get("do_not_repeat", []))
    if game == "azur":
        from azur.daily_stages import catalog
        stages = [s.name for s in catalog().values()
                  if s.automatic and s.name not in ("return-morphole", "home-cook-bobo", "home-cook-small-bobo")]
        if audit["weapon_record_exists"] and not audit.get("weapon_recheckable"):
            omit.add("weapon-dungeon")
        if audit.get("seed_route", {}).get("strategy") == "pause_purchases":
            omit.add("home-shop")
        omit.update(k for k, v in audit.get("home", {}).items() if v)
    elif game == "endfield":
        # The audit expands the configured regions and shelf slots. Preserve all
        # original authorisation gates. A required depot is not a free inventory.
        stages = [s for s,v in audit.get("review", {}).items() if v == "missing"]
        def priority(key):
            if key == "regional-tickets":
                return 0
            if key.startswith("tail-"):
                return 1
            if key == "outpost-trading":
                return 4
            if key.startswith("credit-"):
                return 5
            return 3 if key.startswith("transfer-") else 2
        stages.sort(key=priority)
    else:
        stages = list(audit.get("review_order", []))
        if game == "gf2":
            from mumu_daily import GF2_DAILY_REQUIRED, GF2_WEEKLY_CHECKS
            late = {"breakthrough-sweep", "tea", "cooking", "daily-rewards", "commission-rest-rewards"}
            if audit.get("garden", {}).get("enabled"):
                late.add("watering")
                omit.add("commission-rest-rewards")
            if audit.get("garden", {}).get("close_when_idle"):
                stages.append("close-guest")
            early = [x for x in (*GF2_DAILY_REQUIRED, *GF2_WEEKLY_CHECKS) if x not in late]
            stages = early + stages
        else:
            omit.update(audit.get("native_attempts_do_not_repeat", []))
    return [s for s in dict.fromkeys(stages) if s not in omit]


def guide(root, game, now, screen=None):
    """Read-only advice, including after interruption. It never produces a fresh grant."""
    review = batch.inspect_game(root, game, now)
    if (root / "STOP").exists():
        return {"action": "hold", "why": "STOP"}
    decision = rules.route(game, review)
    if decision["action"] == "initial":
        decision = {"action": "inspect_current_stage", "omit": review.get("do_not_repeat", []),
                    "review_order": review_sequence(game, review)}
    if game == "gf2" and decision["action"] == "reconcile_only":
        from gf2_no_input import check_no_input
        from mumu_daily import load_record
        for key in list(decision["reviews"]):
            try:
                check_no_input(root, load_record(root, game, key, now), now)
            except batch.OBSERVATION_ERRORS:
                # Even a recognisable error message is not proof that no click occurred.
                del decision["reviews"][key]
    if decision["action"] == "inspect_current_stage" and screen:
        decision = rules.navigation(game, screen)
    return {"game": game, **decision, "audit": review, "game_action_performed": False}


def live_route(root, game, now, items):
    review = batch.inspect_game(root, game, now)
    steps = [rules.route(game, review, key) for key in items or [None]]
    if any(step["action"] in ("hold", "reconcile_only") for step in steps):
        return None, steps
    return review, steps


def claim(root, data, config, policy, now, request, version, *, observe=batch.inventories,
          ready=batch.route_ready, authorize=require_execution):
    day = game_day(now)
    current = tick(root, data, config, now)
    need(current["due"] and request["tick_id"] == current["tick_id"], "No matching due work; re-read tick")
    need(request["schedule_id"] == config["schedule_id"] and policy.get("single_dispatch") is True,
         "Require original schedule and single dispatch")
    trigger = batch.text_value(request["trigger_id"])
    dot = data.setdefault("dot", {"schema": 1, "version": version, "runs": {}})
    need(dot["version"] == version and version and version.get("code") and version.get("rules"),
         "Version drift")
    need(not any(r["trigger"] == trigger for runs in dot["runs"].values() for r in runs),
         "Trigger already used")
    host = observe()
    need(not any(x["game"] == "worker" for x in host), "Unknown or active worker")
    candidates, waiting = {}, {}
    for game, plan in current["due"].items():
        view = request["games"].get(game)
        if not eligible(view):
            waiting[game] = "user_active_or_unverified"
            continue
        try:
            authorize(game)
            with controller_lock(root, game):
                hits = ready(game, host)
            if hits:
                need(len(hits) == 1 and hits[0]["pid"] == view.get("owned_pid")
                     and view.get("ownership_verified") is True, "Do not adopt an unowned client")
            if not hits or not hits[0].get("package_running", True):
                need(view.get("cold_start_safe") is True, "No verified background launch")
            review, steps = live_route(root, game, now, plan["items"])
            if review is None:
                waiting[game] = steps
                continue
            if plan["kind"] == "followup":
                prior = dot["runs"][game][-1]
                previous = result_for(data, game, prior)
                verify_record_evidence(root, previous["evidence"])
                verify_record_evidence(root, prior["queue"])
                if game == "azur" and "weapon-dungeon" in plan["items"]:
                    need(review.get("weapon_recheckable") is True, "Missing original threshold skip")
            candidates[game] = (hits, review, steps)
        except batch.OBSERVATION_ERRORS as exc:
            waiting[game] = str(exc)
    sample = launch_memory.snapshot(root)
    available = sample["budget_mib"]
    if available is None:
        # No RAM reading: only reuse an already verified instance.
        for game, (hits, _, _) in list(candidates.items()):
            if not hits or not hits[0].get("package_running", True):
                del candidates[game]
                waiting[game] = "unknown_memory"
    chosen, deferred = launch_memory.choose(
        [(g, bool(v[0]) and v[0][0].get("package_running", True)) for g,v in candidates.items()],
        launch_memory.policy(), available, occupied=sample["warming"],
        reserve=sample.get("warming_reserve_mib", 0))
    waiting.update(deferred)
    grants = []
    for game in chosen:
        hits, review, steps = candidates[game]
        plan = current["due"][game]
        run = {**plan, "trigger": trigger, "at": now.isoformat(), "status": "claimed",
               "id": digest([current["tick_id"], game, trigger]), "events": []}
        dot["runs"].setdefault(game, []).append(run)
        if run["kind"] == "initial":
            data.setdefault("dispatch_claims", {})[game] = {"claimed_at": run["at"]}
            data.setdefault("active", []).append(game)
            route = batch.route_plan(game, hits, policy, day, now)
            # Login is distinct from opening a dungeon, even if an old profile says otherwise.
            route.pop("opening_command", None)
            route["review_order"] = review_sequence(game, review)
            if game == "endfield":
                route["native_pipeline"]["command"] += " --run-id " + run["id"]
            if game == "azur":
                route["manual_checklist"][0] = (
                    "先核同日武备和旧经验本回执，受保护记录不重放。只打当日武备获取 V，"
                    "原初之流严格大于 200，三倍一次。不得以经验本替代。")
                if review.get("exploration_paused"):
                    route["manual_checklist"] = [s for s in route["manual_checklist"] if not s.startswith("大地图")]
                    route["daily_flags"] = ["--while-exploration-paused"]
                if review.get("seed_route", {}).get("strategy") == "pause_purchases":
                    route.pop("seed_command", None)
                    route.pop("seed_inspection", None)
        else:
            route = {"game": game, "items": plan["items"]}
        grants.append({"game": game, "run_id": run["id"], "kind": run["kind"],
                       "steps": steps, "existing_client": bool(hits), "review": review, "plan": route})
    return {"status": "claimed" if grants else "waiting", "dispatch_claimed": chosen,
            "grants": grants, "waiting": waiting, "memory": sample,
            "next_due_at": (now + dt.timedelta(minutes=5)).isoformat()}



def active(data, game, request):
    run = data["dot"]["runs"][game][-1]
    need(request["run_id"] == run["id"] and run["status"] == "claimed",
         "Stale or closed grant; inspect the original session")
    return run


def reserve(root, data, now, game, request):
    """Write a one-use review before handing a follow-up to a native adapter."""
    run = active(data, game, request)
    item = request["item"]
    need(run["kind"] == "followup" and item in run["items"] and eligible(request),
         "Not an eligible follow-up or owner changed")
    need(not any(r["item"] == item for r in run["events"]), "Already handed off; reconcile only")
    view = request["view"]
    observed = stamp(request["observed_at"])
    need(observed >= stamp(run["at"]), "Frame predates claim")
    ref = evidence_ref(root, view["evidence"], now, stamp(run["at"]))
    source = data["dot"]["runs"][game][-2]
    verify_record_evidence(root, source["queue"])
    verify_record_evidence(root, result_for(data, game, source)["evidence"])
    review, steps = live_route(root, game, now, [item])
    if review is None:
        return {"status": "hold", "checks": steps}
    if game == "azur":
        need(review.get("weapon_recheckable") is True, "Original weapon skip no longer available")
    entry = {"item": item, "before": ref, "at": now.isoformat(), "step": steps[0]}
    if item == rules.STAMINA[game]:
        entry["count"] = rules.quote(game, steps[0], view)
        entry["quote"] = view
        if game == "arknights":
            from ark_fallback import latest_chip
            path, _ = latest_chip(root, now)
            if path.exists():
                entry["chip_makeup_of"] = sha(path.read_bytes())
    else:
        need(view.get("verified_missing") is True and view.get("no_submission") is True
             and steps[0]["item"] not in review.get("do_not_repeat", ()),
             "Must reconcile the original attempt first")
    entry["intent_id"] = digest([run["id"], entry])
    run["events"].append(entry)
    return {"status": "intent_recorded", "run_id": run["id"], "intent": entry,
            "instructions": "继续使用原游戏专用校验入口。此记录不代表已提交或已领取，禁止重复发起。"}


def confirm_native(root, game, event, proof, now, facts):
    """A free-form Dot description or a completed callback is not a settlement."""
    item = event["item"]
    day = game_day(now)
    if game == "endfield":
        from endfield_cloud_audit import checked_step
        from endfield_cloud import attempt_file
        step = event["step"]["item"]
        file = batch.local_file(root, proof["path"])
        original = attempt_file(root, day, step)
        need(file == original or (step == "currency-highest" and file.parent == original.parent
             and file.match(f"endfield-cloud-{day}-currency-highest-repeat-*.attempt.json")),
             "Not the bound Endfield receipt")
        need(checked_step(root, day, step, receipt=file) == "verified", "Check Endfield settlement")
        if step == "currency-highest":
            details = batch.read(file)
            charge = details["currency_batch"]
            need(details.get("dot_intent") == event["intent_id"]
                 and details["result_review"]["reward"]+"-V" == event["quote"]["target"]
                 and charge["sanity_start"] == event["quote"]["remaining"] and charge["count"] == event["count"]
                 and details["result_review"]["sanity_remaining"] == facts["stamina"]["remaining"],
                 "Endfield quote, balance or count changed")
    elif game == "azur":
        need(facts["weapon_checklist"]["verified"] and facts["weapon_evidence"]["sha256"] == proof["sha256"]
             and batch.read(batch.local_file(root, proof["path"])).get("intent") == event["intent_id"],
             "Unverified weapon receipt")
    elif game == "arknights" and item == "chip-packs":
        from ark_fallback import latest_chip
        path, chip = latest_chip(root, now)
        need(chip["status"] == "drops_verified" and sha(path.read_bytes()) == proof["sha256"]
             and batch.read(path)["stage_review"]["dot_intent"] == event["intent_id"],
             "No matching chip batch")
    else:
        from mumu_daily import load_record
        row = load_record(root, game, item, now)
        need(row and row["status"] == "verified" and stamp(row["after"]["at"]) >= stamp(event["at"]),
             "Review the matching supervised result")
        if item == "breakthrough-sweep":
            need(row["before"]["facts"]["dot_intent"] == event["intent_id"]
                 and row["after"]["facts"]["remaining"] == facts["stamina"]["remaining"],
                 "Breakthrough evidence does not match this follow-up")
        need(proof["sha256"] in {img["sha256"] for img in row["after"]["screens"].values()},
             "Settlement is not one of the reviewed guest frames")


def outcome_summary(raw, run, evidence):
    """Review classifications may narrow a result, never promote native evidence."""
    rows = raw["outcomes"]
    need(isinstance(rows, dict) and rows and len(rows) <= 60, "Missing per-item outcomes")
    need(len(raw["checklist"]) == len(rows) and set(rows) == {r["item"] for r in raw["checklist"]},
         "Each outcome must have exactly one checklist row")
    for row in raw["checklist"]:
        if rows[row["item"]] == "verified":
            need(row["completed"].strip() and not row["unfinished"].strip(), "Conflicting verified result")
        elif rows[row["item"]] not in {"insufficient", "unavailable"}:
            need(row["unfinished"].strip(), "An unresolved item needs a reason")
    allowed = {"verified", "insufficient", "unavailable", "user_choice", "not_started",
               "no_input", "unknown", "external", "in_progress", "technical_failure"}
    for key, state in rows.items():
        batch.text_value(key)
        need(state in allowed, "Unsupported outcome")
    if run["kind"] == "followup":
        need(set(rows) == set(run["items"]), "A supplement must cover only its claimed items")
    intents = {e["item"] for e in run["events"]}
    for key in intents:
        need(rows[key] in {"verified", "unknown", "in_progress"}, "Review handed-off input; never reset intent")
    if run["kind"] == "followup":
        need(all(key in intents or state != "verified" for key, state in rows.items()),
             "Cannot verify an unreserved action")
    if set(rows.values()) - {"verified", "unavailable", "insufficient"} and evidence["status"] == "complete":
        evidence["status"] = "partial"
    return rows


def schedule(root, day, game, raw, evidence, runs, now, config, limit):
    run = runs[-1]
    rows = outcome_summary(raw, run, evidence)
    run["outcomes"] = rows
    run["unresolved"] = any(v in {"unknown", "in_progress"} for v in rows.values())
    queue = dict(runs[-2]["queue"]) if len(runs) > 1 else {}
    for key in run["items"]:
        queue.pop(key, None)
    if run["unresolved"] or not config["enabled"] or game not in config["followup_games"]:
        return {}
    _, reset = rules.boundaries(day)
    cooldown = dt.timedelta(minutes=config["recheck_minutes"])
    for key, state in rows.items():
        if state not in {"not_started", "no_input"} or key not in rules.RECOVERY[game]:
            continue
        count = sum(r["attempts"] for r in runs if key in r["outcomes"])
        if count < limit and now + cooldown < reset:
            queue[key] = {"at": (now+cooldown).isoformat(), "kind": "inspect_missing",
                          "source": run["id"], "attempts": count}
    key = rules.STAMINA[game]
    if key not in rows or rows[key] not in {"insufficient", "verified"}:
        return queue
    if game == "azur":
        if rows[key] == "verified" or not evidence["weapon_checklist"]["skipped"]:
            return queue
        if not batch.inspect_game(root, game, now).get("weapon_recheckable"):
            return queue
    stamina = evidence["stamina"]
    measured = raw["stamina"]
    if stamina["remaining"] is None:
        return queue
    observed = stamp(measured["observed_at"])
    need(stamp(run["at"]) <= observed <= now and game_day(observed) == day,
         "Need the current session's measurement time")
    stamina["observed_at"] = observed.isoformat()
    for name in ("full_at", "seconds_per_point"):
        if name in measured:
            stamina[name] = measured[name]
    due = rules.next_observation(game, stamina, observed, config)
    # A lagged receipt or an unchanged balance must not create a hot polling loop.
    due = max(due, now + dt.timedelta(minutes=5))
    if due < reset:
        queue[key] = {"kind": "observe_balance", "at": due.isoformat(),
                      "source": run["id"], "proof": stamina["evidence"]}
    return queue


def record(root, data, config, policy, now, game, request, *,
           observe=batch.inventories, targets=batch.target_inventory):
    run = active(data, game, request)
    day = data["game_day"]
    host = observe()
    need(not any(r["game"] == "worker" for r in host) and not targets(game, host),
         "Target exit or controller release not confirmed; preserve the session")
    raw = request["receipt"]
    started = stamp(run["at"])
    need(stamp(raw["reviewed_at"]) >= started and raw.get("checklist"), "Missing fresh checklist")
    facts = batch.facts(root, raw, game, day, now, policy["max_attempts"])
    for proof in (facts.get("progress_evidence"), facts["stamina"].get("evidence"),
                  facts["activity_rewards"].get("evidence")):
        if proof:
            need(evidence_ref(root, proof["path"], now, started)["sha256"] == proof["sha256"],
                 "Changed report evidence")
    need(facts.get("progress_evidence"), "Require original progress evidence even when blocked")
    if game == "gf2" and facts["status"] == "complete":
        from mumu_daily import gf2_daily_completion
        check = gf2_daily_completion(root, now)
        if not check.get("verified_complete", False) or check.get("blocked_items"):
            facts["status"] = "partial"
    runs = data["dot"]["runs"][game]
    run["attempts"] = facts["attempts"]
    run["manual_help"] = raw.get("manual_help", False)
    need(type(run["manual_help"]) is bool, "Invalid intervention flag")
    if run["kind"] == "followup":
        for key in run["items"]:
            prior = runs[-2]["queue"][key]
            need(facts["attempts"] + prior.get("attempts", 0) <= policy["max_attempts"],
                 "Original attempt budget exhausted")
    run["queue"] = schedule(root, day, game, raw, facts, runs, now, config, policy["max_attempts"])
    for event in run["events"]:
        verify_record_evidence(root, event["before"])
        if run["outcomes"][event["item"]] != "verified":
            continue
        proof = evidence_ref(root, raw["settlements"][event["intent_id"]], now, stamp(event["at"]))
        need(proof["sha256"] != event["before"]["sha256"], "Unchanged image is not a settlement")
        confirm_native(root, game, event, proof, now, facts)
        event["after"] = proof
    if game == "azur" and (facts["weapon_checklist"]["mutation_open"]
                           or (run["outcomes"].get("weapon-dungeon") == "verified"
                               and not facts["weapon_checklist"]["verified"])):
        raise ValueError("Mutation choice unresolved or unverified weapon claim")
    if game == "arknights" and run["outcomes"].get("chip-packs") == "verified":
        from ark_fallback import latest_chip
        _, chip = latest_chip(root, now)
        need(chip["status"] == "drops_verified", "No verified chip drops")
    facts["exit_verified"] = True
    label = policy["games"][batch.ORDER.index(game)]["label"]
    if run["kind"] == "followup":
        label += "（当天补齐）"
    item = {"evidence": facts, "reported": False, "report": report(label, facts)}
    run.update(status="closed", closed_at=now.isoformat())
    if run["kind"] == "initial":
        data["active"].remove(game)
        data["results"][game] = item
    else:
        run["result"] = item
    key = "initial" if run["kind"] == "initial" else run["id"]
    return {"status": "report_pending", "report": item["report"],
            "report_id": report_key(day, game, key, item), "queue": run["queue"]}


def acknowledge(data, game, request, now):
    day = data["game_day"]
    need(request.get("delivered") is True, "Confirm delivery in the original private chat")
    message = batch.text_value(request["message_id"])
    matches = [item for g, key, item in reports(data)
               if g == game and report_key(day, g, key, item) == request["report_id"]]
    need(len(matches) == 1 and not matches[0]["reported"], "Unknown or already delivered report")
    need(not any(item.get("message_id") == message for _,_,item in reports(data)),
         "Message already bound to another report")
    matches[0].update(reported=True, message_id=message, delivered_at=now.isoformat())
    return {"status": "delivery_recorded"}


def summary(root, today, days):
    need(integer(days, 1) and days <= 31, "Expected 1-31 game days")
    records = []
    for offset in reversed(range(days)):
        day = (dt.date.fromisoformat(today)-dt.timedelta(days=offset)).isoformat()
        data = load_day(root, day)
        for game in batch.ORDER:
            runs = data.get("dot", {}).get("runs", {}).get(game, [])
            entry = data["results"].get(game)
            row = {"day": day, "game": game, "recorded": bool(entry),
                   "status": "missing" if not entry else entry["evidence"]["status"],
                   "reported": bool(entry and entry["reported"]),
                   "claimed_at": data.get("dispatch_claims", {}).get(game, {}).get("claimed_at")}
            if runs:
                first = runs[0].get("outcomes", {})
                expected = {k for k,v in first.items() if v not in {"user_choice", "unavailable", "insufficient"}}
                done = {k for k in expected if first[k] == "verified" and not runs[0].get("manual_help")}
                final = set(done)
                for r in runs[1:]:
                    if r.get("manual_help"):
                        continue
                    final.update(k for k,v in r.get("outcomes", {}).items() if k in expected and v == "verified")
                row.update(eligible=len(expected), first_verified=len(done), final_verified=len(final),
                           supplements=len(runs)-1, state=runs[-1]["status"],
                           manual_help=sum(bool(r.get("manual_help")) for r in runs),
                           outcomes=[r.get("outcomes", {}) for r in runs], version=data["dot"]["version"])
            records.append(row)
    eligible_total = sum(r.get("eligible", 0) for r in records)
    def rate(k):
        return round(sum(r.get(k, 0) for r in records) / eligible_total, 4) if eligible_total else None
    return {"days": days, "expected": len(records), "records": records,
            "missing": sum(not r["recorded"] for r in records),
            "eligible_initial_items": eligible_total, "initial_rate": rate("first_verified"),
            "same_day_rate": rate("final_verified"),
            "pending_reports": len(history(root, today)[0])}



def transition(action, root, config, policy, now, request, version, *,
               observe=batch.inventories, ready=batch.route_ready, targets=batch.target_inventory,
               authorize=require_execution, clock=None):
    today = game_day(now)
    rules.validate(config)
    need((config["enabled"] or action in ("record", "ack", "handoff"))
         and config["schedule_id"] and request["schedule_id"] == config["schedule_id"]
         and today >= config["start_game_day"], "Dot coordinator disabled or schedule mismatch")
    day = request["day"] if action in ("ack", "handoff") else today
    need(config["start_game_day"] <= day <= today, "Outside enabled game days")
    path = daily_path(root, day)
    with exclusive_lock(path.with_suffix(".lock")):
        data = load_day(root, day)
        need("dot" in data or (not path.exists() and action == "claim"),
             "Do not convert existing or missing batches")
        game = request.get("game")
        if action != "claim":
            need(game in batch.ORDER, "Select one game")
        if action == "ack":
            result = acknowledge(data, game, request, now)
        elif action == "handoff":
            need(request.get("read_only_reconciled") is True and day < today,
                 "Only an older, independently reconciled hold may be released")
            run = data["dot"]["runs"][game][-1]
            need(request["run_id"] == run["id"] and not run.get("handoff")
                 and (run["status"] != "closed" or run.get("unresolved")), "Not an unresolved handoff")
            host = observe()
            audit = batch.inspect_game(root, game, now)
            need(not targets(game, host) and not any(r["game"] == "worker" for r in host)
                 and not audit.get("input_blocked") and not audit.get("check_before_input"),
                 "Original operation or controller may still be active")
            run["handoff"] = evidence_ref(root, request["evidence"], now, stamp(run["at"]))
            result = {"status": "handoff_recorded", "original_preserved": True}
        else:
            need(not (root/"STOP").exists(), "STOP")
            observed = fresh(request, now, day)
            if action in ("claim", "reserve"):
                need(not data.get("dot") or data["dot"]["version"] == version,
                     "Code/profile changed; inspect the current batch")
                need(now >= rules.boundaries(day)[0], "Before 05:00")
            if action == "claim":
                result = claim(root, data, config, policy, now, request, version,
                               observe=observe, ready=ready, authorize=authorize)
                if not result["grants"]:
                    return result
            elif action == "reserve":
                authorize(game)
                host = observe()
                need(not any(r["game"] == "worker" for r in host), "Active worker")
                hits = ready(game, host)
                need(len(hits) == 1 and hits[0]["pid"] == request["owned_pid"]
                     and request["ownership_verified"] is True, "Missing dedicated client")
                with controller_lock(root, game):
                    result = reserve(root, data, now, game, request)
                if result["status"] == "hold":
                    return result
            elif action == "record":
                with controller_lock(root, game):
                    result = record(root, data, config, policy, now, game, request,
                                    observe=observe, targets=targets)
            else:
                raise ValueError("Unknown transition")
            end = clock() if clock else now
            need(not (root/"STOP").exists() and game_day(end) == today
                 and 0 <= (end-observed).total_seconds() <= 60, "STOP, stale review or day changed")
        atomic_json(path, seal(data))
        return {**result, "game_day": day, "game_action_performed": False}


def inspect_instructions(text):
    """Check the handoff contract without printing private prompts or invoking Dot."""
    need(0 < len(text) <= 65536, "Invalid instruction length")
    required = ("dot_daily.py", "05:00", "04:00", "STOP", "tick", "claim",
                "reserve", "record", "ack", "单控制器", "未决")
    conflicts = ("makeup-plan", "makeup-next", "makeup-record", "makeup-reported",
                 "不以武备获取替代", "不调用这个默认参数", "UR-6", "scheduled_daily.py next",
                 "scheduled_daily.py wait", "dot_daily.py --execute")
    missing = [token for token in required if token not in text]
    stale = [token for token in conflicts if token in text]
    need(not missing and not stale,
         f"Dot handoff mismatch. Missing {missing}, obsolete {stale}")
    return {"instructions_sha256": sha(text.encode()), "checked_markers": len(required)}


def check(config, policy, now):
    from azur.weapons import preview
    from ark_fallback import plan as chips
    from ark_rerun import rerun_plan

    need(policy.get("single_dispatch") is True, "Single dispatch must be enabled")
    day = game_day(now)
    fallback = chips(now)
    event = rerun_plan(now)
    need(not (fallback["enabled"] and event["status"] == "review_required"), "Conflict in battle plan")
    weapon = preview(day)
    need(weapon["stage"] == "weapon-dungeon" and weapon["tier"] == 5
         and weapon["max_claims_per_game_day"] == 1, "Review Azur weapon plan")
    return {"status": "config_checked", "game_day": day, "enabled": config["enabled"],
            "schedule": policy["schedule"], "games": list(batch.ORDER),
            "arknights": {"event": event, "fallback": fallback}, "azur": weapon,
            "gf2": "verify cycle settlement before checking remaining stamina",
            "endfield": "single tier V / tail before stockpile / protect five depots",
            "game_action_performed": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("check", "tick", "guide", "claim", "reserve", "record", "ack", "handoff", "summary"))
    parser.add_argument("--instructions", type=Path, help="Local draft to compare, only for check")
    parser.add_argument("--review")
    parser.add_argument("--game", choices=batch.ORDER)
    parser.add_argument("--screen")
    parser.add_argument("--days", type=int, default=10)
    args = parser.parse_args(argv)
    try:
        now = dt.datetime.now(TZ)
        need(not args.instructions or args.action == "check", "Use --instructions with check only")
        config = rules.validate(batch.read(config_path("dot-recovery.json")))
        policy = batch.options()
        need((bool(args.game) if args.action == "guide" else not (args.game or args.screen)),
             "--game and --screen are for guide only")
        read_only = args.action in ("check", "tick", "summary", "guide")
        need(read_only == (args.review is None), "State changes require --review; previews forbid it")
        if args.action == "check":
            result = check(config, policy, now)
            if args.instructions:
                result.update(inspect_instructions(args.instructions.read_text(encoding="utf-8-sig")))
        else:
            need(os.environ.get("MAA_RUNTIME_ROOT"), "Explicit shared MAA_RUNTIME_ROOT required")
            root = runtime_root()
            if args.action == "guide":
                result = guide(root, args.game, now, args.screen)
            elif args.action == "summary":
                result = summary(root, game_day(now), args.days)
            elif args.action == "tick":
                result = tick(root, load_day(root, game_day(now)), config, now)
            else:
                need(os.environ.get("MAA_CONFIG_DIR")
                     and config_path("dot-recovery.json").parent == local_config_dir(),
                     "No private Dot policy")
                path = batch.local_file(root, args.review)
                need(path.suffix.lower() == ".json" and 0 < path.stat().st_size <= 131072,
                     "Expected local review JSON")
                request = batch.read(path)
                version = (identity(policy, config, os.environ.get("MAA_GIT", "git"))
                           if args.action in ("claim", "reserve") else None)
                result = transition(args.action, root, config, policy, now, request, version,
                                    clock=lambda: dt.datetime.now(TZ))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except batch.OBSERVATION_ERRORS as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc), "game_action_performed": False},
                         ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
