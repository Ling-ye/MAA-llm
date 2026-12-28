"""Read the same ledgers as the game adapters. Missing entries never authorize input."""
from runner import game_day

AZUR_SUPPLIES = {"home-shop": "栗栗花小铺", "home-refill-seeds": "种子仓库",
                 "home-feed-bobo": "奇波餐桌", "free-gift": "免费礼包", "travelogue": "旅记"}


def mumu_review(root, game, now):
    from mumu_daily import reported_state
    state = reported_state(root, game, now)
    rows = state["items"]
    native = root / "state"
    day = game_day(now)
    result = {
        "check_before_input": [r["id"] for r in rows if
            r["status"] in {"unknown", "reserved", "blocked_invalid_receipt"}
            and r.get("resolution") != "reviewed_no_submission"],
        "do_not_repeat": [r["id"] for r in rows if r["status"] not in ("unreviewed", "reviewed_no_submission")],
    }
    if game == "arknights":
        result["native_attempts_do_not_repeat"] = [
            step for step in ("recruit", "infrast", "infrast-collect", "infrast-drones", "mall", "final-awards")
            if (native / f"arknights-{day}.operations.{step}.attempt.json").exists()]
        from mumu_daily import load_record
        import json
        award = native / f"arknights-{day}.operations.final-awards.attempt.json"
        if award.is_file():
            result["award_attempt"] = json.loads(award.read_text(encoding="utf-8-sig")).get("status", "unknown")
        from ark_events import agenda, weekly_checks
        result["weekly_review"] = weekly_checks(now)
        result["event_review"] = agenda(now)
        result["rerun"] = state["rerun"]
        from ark_fallback import plan as chip_plan, audit as chip_audit
        result["natural_sanity_fallback"]=chip_plan(now)
        result["chip_receipt"]=chip_audit(root,now)
        if result["chip_receipt"].get("do_not_replay"):
            result["do_not_repeat"].append("chip-packs")
        # Re-read sealed receipts independently of the first report, which may predate recovery.
        verified = {}
        for key in ("friend-visit", "sanity-event-stage", "daily-rewards"):
            if not any(row["id"] == key and row["status"] == "verified" for row in rows):
                continue
            row = load_record(root, game, key, now)
            facts = row["after"]["facts"]
            if key == "sanity-event-stage":
                if row["before"]["facts"].get("scheduled_rerun") is not True:
                    continue
                if row.get("continuous"):
                    from ark_rerun import batch_summary
                    verified[key] = batch_summary(row)
                    continue
                fields = ("stage", "completed_runs", "observed_sanity_spent", "sanity_after")
            elif key == "friend-visit":
                fields = ("visit_count", "credit_visible")
            else:
                fields = ("all_reward_tiers_claimed",)
            verified[key] = {k: facts[k] for k in fields if k in facts}
        result["verified_today"] = verified
        result["review_order"] = ["public-recruit", "base", "reception", "friend-visit",
                                  "credit-claim", "credit", "mail", "expiring-medicine-review"]
        if any(event["battle_until"] for event in result["event_review"]):
            result["review_order"].append("检修单与蚀刻章缺项")
        if state["rerun"]["status"] == "review_required":
            result["review_order"].append("sanity-event-stage")
        elif result["natural_sanity_fallback"]["enabled"] and not result["chip_receipt"].get("do_not_replay"):
            result["review_order"].append("chip-packs")
        for event in result["event_review"]:
            result["review_order"].extend([event["tasks"], event["shop"]])
        result["review_order"].extend(["event-pages-review", "daily-rewards", "weekly-rewards"])
    else:
        from mumu_daily import GF2_DAILY_REQUIRED, GF2_WEEKLY_CHECKS
        if "event_review" in state:
            result["event_review"] = state["event_review"]
        required = ("targeted-study", "rest-room-order", *GF2_DAILY_REQUIRED, *GF2_WEEKLY_CHECKS)
        result["unreviewed"] = [key for key in required if key not in result["do_not_repeat"]]
        result["order_routes"] = {"watering": "commission-rest-rewards", "rest_room": "rest-room-order"}
        from gf2_garden_daily import plan as garden_plan, open_garden
        result["garden"] = garden_plan()
        if open_garden(root, day):
            result["check_before_input"].append("garden-daily")
        result["tea_status"] = next((r["status"] for r in rows if r["id"] == "tea"), "unreviewed")
        result["echo_recovery"] = {
            "hold_before_reservation":[8],
            "pending_command":("mumu_guest.py cancel-echo-choice --game gf2 --probe-proof <probe> "
                               "--reviewed-frame --execute") if "echo-plan-signin" in result["check_before_input"] else None}
        result["optional_claims_to_review"] = [
            key for key in state.get("supervised_review", {}).get("optional_claims", [])
            if key not in result["do_not_repeat"] and not result["check_before_input"]]
        result["review_order"] = ["periodic-review", "tea", "cooking", "targeted-study",
                                  "watering", "commission-rest-rewards", "rest-room-order",
                                  "activity-review", "autonomous", "breakthrough-sweep", "daily-rewards"]
        batch = state["opt_in_activity_scope"].get("reviewed_material_batch")
        if result["garden"]["enabled"]:
            order = result["review_order"]
            order.remove("watering")
            order.insert(order.index("cooking")+1,"garden-daily")
            if "commission-rest-rewards" in result["do_not_repeat"]:
                result["do_not_repeat"].append("garden-daily")
        if batch:
            result["material_review_only"] = batch["scope"]["stage"]
    return result


def cloud_review(root, game, day):
    if game == "endfield":
        from endfield_cloud_audit import audit
        from endfield_acceptance import review as acceptance
        result = audit(root, day)
        checks = result["checks"]
        cases = acceptance(root, day, audited=result)
        from endfield_weekly import target
        from endfield_cloud import attempt_file, independent_recycle_failure
        isolated = [key for key in ("recycle-valleyiv","recycle-wuling")
                    if checks.get(key) == "failed" and independent_recycle_failure(
                        root,day,attempt_file(root,day,key),"currency-highest")]
        return {"verified_complete": result["verified_complete"], "stamina_target": target(day)+"-V",
                "isolated_failures": isolated,
                "case_checklist":cases["checklist"], "case_complete":cases["verified_complete"],
                "recovery_candidates":cases["recovery_candidates"],
                "do_not_repeat": [k for k, v in checks.items() if v != "missing"],
                "review": {k: v for k, v in checks.items() if v not in {"verified", "verified_supervised"}}}

    from azur.activity_status import activity_checks
    from azur.home_production import home_verified
    from azur.state import read, stops, exploration_pause_id, refill_review
    from azur.weapons import checklist, STAGE, LEGACY, legacy_spent, recheckable_skip
    rows = read(root / "state" / "azur" / f"daily-{day}.json", {})
    from azur.state import Journal
    from azur.seeds import seed_route
    seeds=seed_route(Journal("daily-"+day,root))
    pause = stops(root)[1]
    tracks = activity_checks(rows)
    daily = tracks["daily-activity"]
    review_training = (daily["status"] == "checked"
                       and daily["tiers"] == {"20": "claimed", "40": "claimed", "60": "claimed",
                                              "80": "claimed", "100": "locked"}
                       and not (root / "STOP").exists()
                       and (not pause.exists() or bool(exploration_pause_id(pause)))
                       and not any(r.get("status") in {"pending", "unknown"} or r.get("mutation_open")
                                   for r in rows.values()))
    return {"exploration_paused": pause.exists(),
            "seed_route": seeds,
            "refill_review": refill_review(day, rows),
            "weapon_record_exists": STAGE in rows or legacy_spent(rows.get(LEGACY, {})),
            "weapon_recheckable": recheckable_skip(root, day, rows.get(STAGE, {}), rows.get(LEGACY, {})),
            "daily_only_pause": bool(exploration_pause_id(pause)),
            "weapon": checklist(rows.get(STAGE, {}), day),
            "check_before_input": [k for k, row in rows.items()
                                   if row.get("status") in {"pending", "unknown"} or row.get("mutation_open")],
            "do_not_repeat": [k for k, row in rows.items()
                              if row.get("do_not_repeat") is True or row.get("status") in
                              {"verified", "collected", "pending", "unknown", "queued"}],
            "review_free_training": review_training,
            "home": home_verified(rows),
            "production": {key: {k: row[k] for k in ("status", "quantity", "requested", "produced", "reason") if k in row}
                           for key, row in rows.items() if key in {"home-mill", "home-workshop"}},
            "supplies": {k: rows.get(k, {}).get("status", "missing")
                         for k in AZUR_SUPPLIES},
            "activity": {k: v["status"] for k, v in tracks.items()},
            "activity_tiers": {k: v["tiers"] for k, v in tracks.items()}}


def inspect_game(root, game, now):
    try:
        if game in ("arknights", "gf2"):
            return mumu_review(root, game, now)
        return cloud_review(root, game, game_day(now))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError, ImportError) as exc:
        return {"review_error": str(exc), "input_blocked": True}


def overview(root, data, order, now):
    day = game_day(now)
    results = data["results"]
    if data["game_day"] != day or not set(results).issubset(order):
        raise ValueError("Unexpected batch day or game")
    games = {}
    for game in order:
        entry = results.get(game, {})
        evidence = entry.get("evidence", {})
        games[game] = {"outcome": evidence.get("status", "unrecorded"),
                       "reported": entry.get("reported", False), **inspect_game(root, game, now)}
        if game == "gf2" and "event_review" in games[game]:
            review = games[game]["event_review"]
            # A mention can include unfinished work. Never promote prose to a receipt.
            for reward in review["rewards"]:
                if reward["status"] != "unreviewed":
                    continue
                mentions = [r for r in evidence.get("checklist") or [] if isinstance(r, dict)
                            and any(reward["event"] in str(value) for value in r.values())]
                if mentions:
                    reward["prior_report_for_review_only"] = mentions
                    if reward["id"] in games[game]["optional_claims_to_review"]:
                        games[game]["optional_claims_to_review"].remove(reward["id"])
    return {"status": "review_only", "game_day": day, "stop": (root / "STOP").exists(),
            "active": data.get("active", []), "selected": data.get("selected"), "cloud_pair": data.get("cloud_pair"),
            "pending_reports": [g for g in results if not results[g]["reported"]],
            "games": games, "instructions": "先查原进程、在途提交及当日画面。旧关卡不覆盖当前配置。缺记录不代表未执行。"}
