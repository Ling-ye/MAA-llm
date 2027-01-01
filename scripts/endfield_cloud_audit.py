"""Read-only audit of CloudWeb gameplay receipts for one CN game day."""
import datetime as dt
import json
from pathlib import Path

from endfield_extra_audit import CREDIT_LIMITED, png, sha, within
from endfield_extras import NO_ACTION, OUTCOMES, cloud_extra
from maa_source import PINS
from project_paths import PROJECT
from supervised_evidence import verify_record_evidence


NATIVE_REVIEW = {"environment-monitoring", "visit-friends", "dijiang-cabins", "elastic-buy"}


def validate_activity(proof):
    if not isinstance(proof, dict) or type(proof.get("activity")) is not int:
        raise ValueError("Review the visible activity and claimed tiers")
    activity, tiers = proof["activity"], proof.get("claimed_tiers")
    if not (0 <= activity <= 100 and isinstance(tiers, list)
            and all(type(t) is int and t in (20, 40, 60, 80, 100) and t <= activity for t in tiers)
            and len(tiers) == len(set(tiers))):
        raise ValueError("Invalid daily activity or reward tiers")
    return activity == 100 and sorted(tiers) == [20, 40, 60, 80, 100]


def validate_currency(proof, evidence_sha256, *, batch=None):
    reward = "T-Creds"
    if batch and "weekly_day" in batch:
        from endfield_weekly import target
        reward = target(batch["weekly_day"])
        if batch.get("reward") != reward:
            raise ValueError("Wrong weekly ProtocolSpace stage")
    if (not isinstance(proof, dict) or proof.get("evidence_sha256") != evidence_sha256
            or proof.get("tier") != 5 or proof.get("reward") != reward
            or proof.get("single_reward_verified") is not True):
        raise ValueError("Verify the live tier-five currency stage, reward and screenshot")
    cost, remaining = proof.get("sanity_cost"), proof.get("sanity_remaining")
    if batch is not None:
        start, count = batch.get("sanity_start"), batch.get("count")
        if (cost != 80 or type(start) is not int or type(count) is not int or not 1 <= count <= 4
                or start < cost * count or type(remaining) is not int):
            raise ValueError("Invalid tier-five currency batch")
        expected = start - cost * count
        # Natural recovery stops at the cap. Existing excess can only decrease.
        if not expected <= remaining <= max(expected, min(360, expected + 5)):
            raise ValueError("Natural sanity decrease does not confirm the requested batch")
        return
    if type(cost) is not int or type(remaining) is not int or not 0 <= remaining < cost <= 360:
        raise ValueError("Natural sanity must be below the reviewed single reward cost")


def tree_review(root, day, report, shots):
    from endfield_cloud_navigation import FIELD_TRIO
    from endfield_cloud_vision import frame, monitor, terminal, words
    from runner import game_day
    if report.get("recovery",{}).get("routes")!=list(FIELD_TRIO) or report["status"]!="failed":
        raise ValueError("Expected the interrupted three-card recovery")
    run=within(report["run"],root/"runs")
    observed=monitor(run,report)
    if any(c["outcome"]!="already_recorded" for c in observed["outskirts"]["cards"]):
        raise ValueError("Original outskirts incomplete")
    pending=[c for c in observed["marker_stone"]["cards"] if c["outcome"]!="already_recorded"]
    if pending!=[dict(name="旧庭树",outcome="pending")]:
        raise ValueError("Different missing monitoring card")
    for shot in shots.values():
        png(shot,root)
        if game_day(dt.datetime.fromtimestamp(Path(shot["path"]).stat().st_mtime,dt.timezone.utc))!=day:
            raise ValueError("Different day")
    def labels(name):
        return {t for x,y,t in words(frame(shots[name]["path"])) if x<760 and 66<y<460}
    if ("目标拍摄成功！" not in labels("tree_photo") or
            not {"拍摄“旧庭树”","任务完成","36万"}<=labels("tree_reward")):
        raise ValueError("Missing target success or reward")
    facts={}
    for role in ("outskirts","marker_stone"):
        area,cards=terminal(frame(shots[role]["path"]))
        if (role!=area or not all(c["outcome"]=="already_recorded" for c in cards)
                or [c["name"] for c in cards]!=[c["name"] for c in observed[role]["cards"]]):
            raise ValueError("Monitoring cards not fully recorded")
        facts[role]=cards
    return facts


def verified_monitor_review(root, day, file, report, *, proposed=None):
    from endfield_mxu_basic import check_native_review
    from supervised_evidence import seal, stamp
    sidecar = file.with_suffix(".supervised.json")
    if report["status"] != "failed" or (proposed is None and not sidecar.exists()):
        return False
    review = json.loads(sidecar.read_text("utf8")) if proposed is None else proposed
    direct = file.name == f"endfield-cloud-{day}-environment-monitoring.attempt.json"
    cards = ["谜之生物的涂鸦"] if direct else ["水竹铃","栖云生态点"]
    prefixes = ("graffiti",) if direct else ("water","eco")
    if "tracked_trace" in report.get("recovery",{}):
        cards,prefixes=["旧庭树"],("tree",)
        if tree_review(root,day,report,review["screens"])!=review["facts"]:
            raise ValueError("Tree evidence changed")
    if (review != seal(review) or review.get("native_attempt_sha256") != sha(file)
            or review.get("native_status") != "failed" or review.get("status") != "supervised_review"
            or review.get("controller") != "CloudWeb" or review.get("supervised_cards") != cards):
        raise ValueError("Missing independent monitoring evidence or original failure")
    run = within(report["run"],root/"runs")
    for key,name in (("request_sha256","request.json"),("before_sha256","before.png"),("after_sha256","after.png")):
        if sha(run/name) != report.get(key):
            raise ValueError("Monitoring run changed")
    reviewed = stamp(review["reviewed_at"])
    from runner import game_day
    shots = review["screens"]
    required = {"outskirts","marker_stone"} | {p+s for p in prefixes for s in ("_photo","_reward")}
    if (game_day(reviewed) != day or set(shots) != required
            or len({s["sha256"] for s in shots.values()}) != len(required)):
        raise ValueError("Need both terminal images and distinct photo and reward pairs")
    check_native_review(root, "environment-monitoring", review, day, fresh=False)
    times = {k: Path(s["path"]).stat().st_mtime for k,s in shots.items()}
    if not all(0 <= reviewed.timestamp()-times[k] <= 300 for k in ("outskirts","marker_stone")):
        raise ValueError("Terminal screenshots were stale at review")
    for prefix in prefixes:
        if not ((run/"after.png").stat().st_mtime < times[prefix+"_photo"] < times[prefix+"_reward"]
                < min(times["outskirts"],times["marker_stone"])):
            raise ValueError("Photo follow-up evidence out of order")
    if not set(review["supervised_cards"]) <= {c["name"] for c in review["facts"]["marker_stone"]}:
        raise ValueError("Missing supervised terminal cards")
    if direct:
        from endfield_cloud_vision import frame, terminal, node_frames
        first = node_frames(run,report,"regional-nodes.jsonl",{"EnvironmentMonitoringInMarkerStoneMonitoringTerminal"})
        role, original = terminal(frame(first[-1][1]))
        if role != "marker_stone" or [c["name"] for c in original if c["outcome"]!="already_recorded"] != cards:
            raise ValueError("The original terminal did not have exactly this remaining card")
        for role in ("outskirts","marker_stone"):
            if terminal(frame(shots[role]["path"])) != (role,review["facts"][role]):
                raise ValueError("Terminal image and reviewed cards disagree")
    return True


def direct_cabin_actions(request):
    """One controlled assist followed by the collection drawer, before manufacturing."""
    rules = request["pipeline_override"]
    disabled = ("DijiangRewardsFastCollectClues","DijiangRewardsFastCollectProduction",
                "ReceptionRoomStartExchange","ReceptionRoomSetCluesQuickAdd",
                "ReceptionRoomWaitExchangeBeforeStart","ReceptionRoomWaitExchangeUntilReady",
                "ReceptionRoomSendCluesSendMain","ReceptionRoomSendCluesQuickGiveDuplicates",
                "GrowthChamberGrow","GrowthChamberFakeTrue")
    if (any(rules.get(k,{}).get("enabled") is not False for k in disabled)
            or rules["RecoveryEmotionCabinControlNexus"]["next"] != ["RecoveryEmotionSelectCurrentOperator"]):
        raise ValueError("Unreviewed cabin request")
    return [
        ("DijiangRewards","DoNothing"),("SceneEnterMenuDijiangControlNexus","DoNothing"),
        ("SceneEnterWorldDijiang","Custom"),("SceneAnyEnterWorld","DoNothing"),
        ("__ScenePrivateMenuListLoadingEnterWorld","DoNothing"),("__ScenePrivateMenuListEnterWorld","Click"),
        ("__ScenePrivateAnyEnterWorldSuccess","DoNothing"),("__ScenePrivateAnyEnterWorldDijiangSuccess","DoNothing"),
        ("__ScenePrivateWorldEnterMenuControlNexus","Custom"),("","Custom"),("","KeyDown"),("","Click"),("","KeyUp"),
        ("__ScenePrivateWorldEnterMenuControlNexusSuccess","DoNothing"),("ControlNexus","DoNothing"),
        ("RecoveryEmotionMain","Click"),("RecoveryEmotionAssistWindowOpen","DoNothing"),
        ("RecoveryEmotionAssistUseAssist","Click"),("RecoveryEmotionView2In","DoNothing"),
        ("RecoveryEmotionOperator1","Custom"),("RecoveryEmotionScanOperator","DoNothing"),
        ("RecoveryEmotionCabinControlNexus","DoNothing"),("RecoveryEmotionSelectCurrentOperator","Click"),
        ("RecoveryEmotionCurrentOperatorSelected","DoNothing"),("RecoveryEmotionConfirm","Click"),
        ("RecoveryEmotionExitView1ToControlNexus","Click"),("InDijiangControlNexus","DoNothing"),
        ("ReceptionRoomMain","Click"),("ReceptionRoomViewWait","DoNothing"),("ReceptionRoomViewIn","DoNothing"),
        ("ReceptionRoomCollectClues","Click"),("ReceptionRoomSendCluesClueCollectionOpen","DoNothing")]


def cabin_capacity_review(root, day, file, proof):
    """One specific reception timeout followed by supervised facility inspection."""
    import endfield_cloud_navigation as nav
    from endfield_cloud import attempt_file
    from endfield_mxu_basic import check_native_review
    from runner import game_day
    from supervised_evidence import seal, stamp
    original = attempt_file(root,day,nav.CABINS)
    direct = file == original
    if direct:
        if nav.retry_file(original).exists() or nav.proof_file(original).exists():
            raise ValueError("Cannot combine cabin recovery paths")
    elif file == nav.retry_file(original):
        nav.validate(root,original,day,PINS["endfield"][2],step=nav.CABINS)
    else:
        raise ValueError("Expected the original or the cabin navigation follow-up")
    run = nav.artifacts(root,file,day,PINS["endfield"][2],nav.CABINS)
    if (proof != seal(proof) or proof["native_attempt_sha256"] != sha(file)
            or proof["original_sha256"] != sha(original) or proof["controller"] != "CloudWeb"
            or proof["facts"].get("clue_capacity") != [20,20] or proof["facts"].get("claimed") is not False):
        raise ValueError("Wrong full-library evidence")
    before, after = [(run/name).stat().st_mtime for name in ("before.png","after.png")]
    trace = proof["trace"]
    start,end = trace[0],trace[-1]
    if (len(trace)!=(67 if direct else 21) or start[2]!="Tasker.Task.Starting" or end[2]!="Tasker.Task.Failed"
            or end[3]["reason"]!="recognition_timeout" or start[3]["entry"]!=nav.ENTRY
            or any(not start[3][k] or start[3][k]!=end[3][k] for k in ("uuid","hash","task_id","entry"))
            or any(row[1]!=start[1] or not before-2 <= dt.datetime.fromisoformat(row[0]).timestamp() <= after+.5
                   for row in trace)):
        raise ValueError("Unfinished reception task")
    actions = nav.paired_actions(trace[1:-1],start[1],start[3]["task_id"])
    expected = [("DijiangRewards","DoNothing"),("ControlNexus","DoNothing"),("ReceptionRoomMain","Click"),
                ("ReceptionRoomViewWait","DoNothing"),("ReceptionRoomClueExchangeWait","DoNothing"),
                ("ReceptionRoomClueExchangeConfirm","Click"),("ReceptionRoomViewIn","DoNothing"),
                ("ReceptionRoomCollectClues","Click"),("ReceptionRoomSendCluesClueCollectionOpen","DoNothing")]
    if direct:
        expected = direct_cabin_actions(json.loads((run/"request.json").read_bytes()))
        if not 0 < after-before <= 900 or trace[-2][3].get("task_id") != start[3]["task_id"]:
            raise ValueError("Wrong direct cabin failure scope")
    if ([(d["name"],d["result"]["action"]) for d in actions] != expected
            or trace[-2][2]!="Node.PipelineNode.Failed" or trace[-2][3]["name"]!=expected[-1][0]
            or trace[-2][3]["reason"]!="recognition_timeout"):
        raise ValueError("Unexpected additional cabin action")
    check_native_review(root,nav.CABINS,proof,day,fresh=False)
    shots=proof["screens"]
    reviewed=stamp(proof["reviewed_at"])
    if (game_day(reviewed)!=day or set(shots)!={"primary","nexus","first","second","growth","assist"}
            or len({s["sha256"] for s in shots.values()})!=6
            or Path(shots["primary"]["path"]).resolve()!=run/"after.png"
            or any(not after <= Path(s["path"]).stat().st_mtime <= reviewed.timestamp()+2 for s in shots.values())):
        raise ValueError("Missing separate post-task facility screens")
    return "recorded_limited"


def checked_step(root, day, step, *, include_post_fight=True, receipt=None):
    if step.startswith("transfer-"):
        import endfield_valley_transfer as valley
        node = step.removeprefix("transfer-")
        moment = dt.datetime.fromisoformat(day + "T12:00:00+08:00")
        record = valley.read_record(valley.path(root, node, moment), node, moment)
        if record.get("transport") != "cloud" or record.get("version") != PINS["endfield"][1]:
            raise ValueError("Transfer has no CloudWeb receipt")
        verify_record_evidence(root, record)
        if record["status"] in ("manual_transferred_pending", "already_transferred_observed"):
            valley.posted(record["latest"])
            return "verified"
        return record["status"]

    from endfield_cloud import active_attempt_file, attempt_file, navigation_reconciled
    if step == "claim-daily-rewards" and include_post_fight and attempt_file(root, day, step + "-post-fight").exists():
        return checked_step(root, day, step + "-post-fight")
    file = receipt or active_attempt_file(root, day, step)
    if receipt is None and file != attempt_file(root, day, step) and not file.exists():
        return "navigation_reconciled_retry_pending"
    report = json.loads(file.read_text("utf8"))
    if (report["step"], report["game_day"], report["controller"]) != (step, day, "CloudWeb"):
        raise ValueError("Receipt scope mismatch")
    status = report["status"]
    if (step == "environment-monitoring" and file == attempt_file(root,day,step)
            and verified_monitor_review(root,day,file,report)):
        return "verified_supervised"
    if step=="dijiang-cabins" and status=="failed" and file.with_suffix(".facilities").is_file():
        return cabin_capacity_review(root,day,file,json.loads(file.with_suffix(".facilities").read_text("utf8")))
    if step == "environment-monitoring" and file != attempt_file(root, day, step):
        import endfield_cloud_navigation as nav
        original = attempt_file(root,day,step)
        tracked = "tracked_trace" in report.get("recovery", {})
        if tracked:
            if file != nav.retry_file(original) or report["recovery"] != nav.tracked_review(root,original,day,PINS["endfield"][2]):
                raise ValueError("Changed tracked monitoring evidence")
            if verified_monitor_review(root,day,file,report):
                return "verified_supervised"
        else:
            marker = nav.validate(root,original,day,PINS["endfield"][2],step=step)
        if file == nav.maps_file(original):
            if report.get("recovery") != nav.pending_map_cards(root, original, day, PINS["endfield"][2]):
                raise ValueError("Monitoring card selection changed")
            if verified_monitor_review(root,day,file,report):
                return "verified_supervised"
        elif not tracked and (file != nav.retry_file(original) or not nav.monitoring_stopped_at_map(marker["trace"])
                or report.get("recovery") != {"monitor_original_sha256":sha(original),
                    "trace_sha256":sha(nav.proof_file(original))}):
            raise ValueError("Monitoring recovery receipt does not match the prior map failure")
    if status not in ("visually_verified", "observed"):
        if status == "failed" and file == attempt_file(root,day,step) and step in {"inventory", "environment-monitoring", "recover-activity-rewards"} and navigation_reconciled(root, day, step):
            return {"inventory": "inventory_sync_failed_before_combat",
                    "environment-monitoring": "partial_water_chimes_unrecorded",
                     "recover-activity-rewards": "daily_activity_zero_input_not_retried"}[step]
        return status
    scope = cloud_extra(step)
    if status == "observed" and not scope:
        raise ValueError("This gameplay phase requires a visual task receipt")
    proof = report["verification_evidence"]
    png(proof, root)
    if status == "visually_verified":
        if report.get("commit") != PINS["endfield"][2] or not report.get("observation"):
            raise ValueError("Missing source identity or visual observation")
        run = within(report["run"], root / "runs")
        artifacts = {"before_sha256":"before.png", "after_sha256":"after.png", "request_sha256":"request.json"}
        # The first incremental single-claim receipt predates saved request.json.
        if step == "recover-activity-rewards" and "request_sha256" not in report:
            del artifacts["request_sha256"]
        for key, name in artifacts.items():
            if sha(run / name) != report.get(key):
                raise ValueError("Missing or changed " + name)
        if "request_sha256" in artifacts:
            submitted = json.loads((run / "request.json").read_text("utf8"))
            if any(submitted.get(k) != report[k] for k in ("step", "game_day", "controller", "commit", "entry")):
                raise ValueError("Saved request does not match this task receipt")
    if step == "recover-activity-rewards":
        from endfield_cloud_vision import recovered_activity, frame
        if report["entry"]!="CloudClaimOneReviewedDaily" or "request_sha256" not in report:
            return "partial_activity"
        final = within(proof["path"], root)
        if final.stat().st_mtime < (run/"before.png").stat().st_mtime:
            raise ValueError("Recovery evidence predates submission")
        facts = dict(recovered_activity(frame(final)), evidence_sha256=proof["sha256"])
        if report.get("result_review",facts)!=facts or not validate_activity(facts):
            raise ValueError("Changed recovery evidence")
    if step in ("claim-daily-rewards", "claim-daily-rewards-post-fight"):
        facts = report.get("result_review", {})
        if facts.get("evidence_sha256") != proof["sha256"] or not validate_activity(facts):
            return "partial_activity"
    if step == "currency-highest":
        batch = report.get("currency_batch")
        if ("currency_batch" in submitted or (batch and "weekly_day" in batch)) and (
                batch != submitted.get("currency_batch") or batch.get("weekly_day", day) != day):
            raise ValueError("ProtocolSpace batch is not bound to the original day and request")
        validate_currency(report.get("result_review"), proof["sha256"], batch=report.get("currency_batch"))
    if step == "outpost-trading":
        import endfield_outposts
        endfield_outposts.verify(root, day, run, report["outpost_approval"], report["result_review"])
        if report["outpost_approval"]["review"].get("wuling_only") is True:
            return "wuling_verified_valley_headroom_insufficient"
    if step == "exclusion-zone-rewards":
        from endfield_rebuilding import ENTRY, outcome
        if report["entry"] != ENTRY or report.get("result_review") != outcome(run):
            raise ValueError("Maintenance reward evidence changed")
        if report["result_review"]["outcome"] == "not_unlocked":
            return "not_unlocked"
    if step == "auto-collect":
        import endfield_collect
        endfield_collect.validate(run, report, report.get("result_review"), proof)
        if receipt is None and (report.get("pending_routes") or report.get("recovery",{}).get("incomplete") or (
                "recovery" in report and report["recovery"]["batch"] < report["recovery"]["total"])):
            return "partial_collection"
    if step in NATIVE_REVIEW:
        from endfield_mxu_basic import check_native_review
        if step == "elastic-buy" and report.get("result_review", {}).get("two_region_skip") is True:
            from endfield_stockpile import check_skipped_regions
            check_skipped_regions(root, run, report, report["result_review"], day)
        else:
            check_native_review(root, step, report.get("result_review", {}), day, fresh=False)
        if step == "elastic-buy" and (report.get("quota_review_required") or report.get("recovery")):
            from endfield_stockpile import check_quota_review
            check_quota_review(report["result_review"])
    if step == "elastic-sell":
        from endfield_extras import cloud_sell_recovery_proofs, verify_cloud_sell
        if cloud_sell_recovery_proofs(run, root) != report.get("recovery_evidence", []):
            raise ValueError("Recorded recovery linkage changed")
        verify_cloud_sell(report.get("result_review"), day, run, root)
    if scope:
        extra = report["extra"]
        if tuple(extra.get(k) for k in ("phase", "region", "unit", "cycle")) != scope:
            raise ValueError("Extra scope mismatch")
        outcome = extra.get("outcome")
        if outcome not in OUTCOMES[extra["phase"]] or ((outcome in NO_ACTION) != (status == "observed")):
            raise ValueError("Invalid phase outcome")
        verify_record_evidence(root, extra)
        if step=="tail-wuling" and file==attempt_file(root,day,"tail-wuling-posted"):
            from endfield_extras import posted_tail_result
            if outcome!="claimed" or extra.get("result_review")!=posted_tail_result(root,run,report):
                raise ValueError("Changed five-order settlement")
        if extra["phase"] == "credit-buy" and "-slot" in step:
            from endfield_cloud_shopping import slot_number
            offer = extra["review"]
            slot = slot_number(offer.get("original_card_roi", offer.get("card_roi")))
            if (outcome != "purchased" or step != f"credit-{scope[2]}-{scope[3]}-slot{slot}" or
                    extra["result_review"].get("balance_after") != offer["balance"] - extra["reserved_cost"]):
                raise ValueError("Original credit slot or actual debit mismatch")
        if extra["phase"] == "gifts" and outcome == "purchased":
            from endfield_extras import verify_mxu_effect
            verify_mxu_effect(extra, outcome, extra["result_review"], proof)
        if outcome in CREDIT_LIMITED or (extra["phase"] == "gifts" and outcome == "purchased"
                and extra["review"]["stock"] > extra["review"]["quantity"]):
            return "recorded_limited"
    return "verified"


def missing_step_status(root, day, step):
    from endfield_mxu_basic import check_native_review, native_paths, settled_noncombat_attempt
    if (root / "state" / f"endfield-cloud-{day}-{step}.attempt.json").exists():
        return "missing_evidence"
    for old in native_paths(root,day,step):
        if not old.is_file():
            continue
        if not settled_noncombat_attempt(root,day,old):
            return "unresolved_legacy_attempt"
        link = json.loads(old.read_text("utf-8-sig"))
        if link["status"] == "verified":
            report = json.loads((Path(link["run_dir"]) / "summary.json").read_text("utf-8-sig"))
            check_native_review(root, step, report.get("visual_review", {}), day, fresh=False)
            return "verified_on_previous_route"
        return "previous_route_awaiting_review"
    if step == "claim-daily-rewards" and not any(
            (root/"state"/f"endfield-cloud-{day}-{key}.attempt.json").exists()
            for key in ("recover-activity-rewards", "claim-daily-rewards-post-fight")):
        # A player may have already collected everything. Only a bound inspection
        # with all five ticks can settle a missing task; never replace a submission.
        from endfield_acceptance import inspection
        from endfield_cloud_vision import frame, recovered_activity
        try:
            image = inspection(root, day, "daily-orders")
            if validate_activity(recovered_activity(frame(image))):
                return "verified_supervised"
        except (ImportError, OSError, ValueError, KeyError, RuntimeError, TypeError):
            pass
    return "missing"


def audit(root, day):
    # Check the daily policy even if the local scheduler omitted a required step.
    steps = json.loads((PROJECT / "config.example/daily-workflows.json").read_text("utf8"))["games"]["endfield"]["steps"]
    state_dir = root / "state"
    import endfield_collect
    if endfield_collect.scheduled() or (state_dir / f"endfield-cloud-{day}-auto-collect.attempt.json").exists():
        steps.append({"id": endfield_collect.STEP})
    refreshes = [c for c in range(4) if (state_dir / f"endfield-cloud-{day}-credit-refresh-{c}.attempt.json").is_file()]
    last_shelf = max(refreshes, default=-1) + 1
    prefix = f"endfield-cloud-{day}-"
    for extra in sorted(state_dir.glob(prefix + "credit-*-slot*.attempt.json")):
        steps.append({"id": extra.name[len(prefix):-len(".attempt.json")]})
    from endfield_cloud_regions import review as review_regions
    regional = review_regions(root, day)
    required = {s for items in regional["checks"].values() for s in items if s != "ticket-balance"}
    steps.extend({"id": name} for name in sorted(required - {s["id"] for s in steps}))
    checks = {}
    for row in steps:
        step = row["id"]
        if step == "regional-tickets":
            states = {regional["tickets"][region]["status"] for region in ("valleyiv", "wuling")}
            checks[step] = next(iter(states)) if len(states) == 1 else "partial"
            continue
        recorded = (state_dir / f"endfield-cloud-{day}-{step}.attempt.json").exists()
        if step in {"launch", "close", "daily-audit"} or (step == "recover-activity-rewards" and not recorded):
            continue
        scope = cloud_extra(step)
        if scope and not recorded and (scope[0] == "credit-buy" and scope[3] > last_shelf
                or scope[0] == "credit-refresh" and scope[3] >= last_shelf):
            continue
        try:
            state = checked_step(root, day, step)
        except FileNotFoundError:
            try:
                state = missing_step_status(root, day, step)
            except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
                state = "invalid previous route: " + str(exc)
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, ImportError) as exc:
            state = "invalid: " + str(exc)
        checks[step] = state
    if (checks.get("claim-daily-rewards")=="partial_activity"
            and checks.get("recover-activity-rewards")=="verified"):
        checks["claim-daily-rewards"]="verified"
    complete = (regional["verified_complete"] and bool(checks) and
                all(value in {"verified","verified_supervised"} for value in checks.values()))
    return {"game_day": day, "transport": "cloud", "verified_complete": complete,
            "status": "verified_complete" if complete else "partial", "checks": checks, "regional": regional}
