"""Run one reviewed MaaEnd source task in the official CloudWeb window."""
import argparse
from contextlib import ExitStack, nullcontext
import ctypes
from ctypes import wintypes
import json
import os
import re
from pathlib import Path
import subprocess
import time
import uuid

from maa_source import PINS, catalog, checkout, definition, verify
from endfield_queue import LaunchWatch, configure_login
from project_paths import config_path, require_execution, runtime_root
from endfield_extras import cloud_extra, cloud_extra_request
import endfield_cloud_navigation as navigation
import endfield_rebuilding as rebuilding
import endfield_stockpile as stockpile
import endfield_collect as collect
import endfield_outposts as outposts
from endfield_cloud_regions import REGIONAL_PAGES, inspection_overrides, match_regional_navigation, independent_monitor_failure
from runner import atomic_json, exclusive_lock, game_lock, game_day

# Workflow step -> Project Interface definition. A supported upstream task can still
# need a region-, order- or budget-specific adapter before it is safe to submit.
TASKS = {
    collect.STEP: "AutoCollect",
    outposts.STEP: "SellProduct",
    rebuilding.STEP: "ExclusionZoneRebuilding",
    "safe-maintenance": "DijiangRewards", "recover-activity-rewards": "DailyRewards",
    "visit-friends": "VisitFriends", "dijiang-cabins": "DijiangRewards",
    "environment-monitoring": "EnvironmentMonitoring", "elastic-sell": "AutoSell",
    "currency-highest": "ProtocolSpace", "inventory-currency-fallback": "ProtocolSpace",
    "elastic-buy": "AutoStockpile", "inventory": "ProtocolSpace",
    "recycle-valleyiv": "ResourceRecycleStation", "recycle-wuling": "ResourceRecycleStation",
    "close": "CloseGameCloudWeb", "claim-daily-rewards": "DailyRewards",
    "claim-daily-rewards-post-fight": "DailyRewards",
}
FAMILIES = {"tail-": "DeliveryJobs", "transfer-": "DeliveryJobs", "gift-": "AutoStockStaple",
            "credit-": "CreditShoppingN2"}
IMPLEMENTED = {collect.STEP, outposts.STEP, rebuilding.STEP, "safe-maintenance", "recover-activity-rewards", "environment-monitoring", "visit-friends",
               "dijiang-cabins", "recycle-valleyiv", "recycle-wuling", "inventory", "currency-highest", "inventory-currency-fallback", "elastic-buy", "elastic-sell", "claim-daily-rewards",
               "claim-daily-rewards-post-fight"}


def task_name(step):
    if step in TASKS:
        return TASKS[step]
    return next((task for prefix, task in FAMILIES.items() if step.startswith(prefix)), None)


def runnable(step):
    return step in IMPLEMENTED or (cloud_extra(step) is not None and step != "credit-review")


def description(step, index):
    if step in {"launch", "close", "daily-audit"}:
        return {"step": step, "kind": "lifecycle" if step != "daily-audit" else "audit",
                "adapter_available": True}
    if step == "regional-tickets":
        return {"step": step, "kind": "balance_inspection", "adapter_available": True}
    task = task_name(step)
    if not task or task not in index["tasks"]:
        raise ValueError("Unknown CloudWeb source task for " + step)
    row = index["tasks"][task]
    if step == "elastic-sell":
        return {"step": step, "task": task, **row, "adapter_available": row["entry"] == "AutoSellMain",
                "adapter": "local_cloud_sell", "live_trade_verified": True, "verified_mode": "supervised_single_form"}
    return {"step": step, "task": task, **row, "adapter_available": runnable(step) and row["supported"],
            "supervised_journal": step.startswith("transfer-")}


def inventory_overrides(*, currency_fallback=False, highest_currency=False, currency_count=None, weekly_day=None):
    """Materialize the selected currency or legacy inventory options of the pinned source."""
    from maa_source import interface_tasks
    from policy_integrity import read_policy
    root = checkout("endfield") / "assets"
    _, definitions = interface_tasks(root, definition(root / "interface.json"), "CloudWeb")
    if highest_currency:
        selected = definition(config_path("endfield-cloud-currency.json"))
        fixed = {"ProtocolSpaceMode":"ByCount","ProtocolSpaceObtainMode":"ObtainScaling1",
                 "ProtocolSpaceUseSpMedication":"EndTask","ProtocolSpaceSuccessCount":"ProtocolSpaceSuccessCountUnlimited",
                 "ProtocolSpaceFailedCount":"ProtocolSpaceFailedCount1","ProtocolSpaceTab":"OperatorProgression",
                 "OperatorProgression":"T-Creds","ProtocolSpaceLevel":"ProtocolSpaceLevel05"}
        if selected != fixed:
            raise ValueError("Cloud currency mode only permits unlimited single natural-sanity tier 5")
    else:
        selected = read_policy("endfield-target-inventory-request.json")["options"]
        if (selected["ProtocolSpaceMode"], selected["ProtocolSpaceUseSpMedication"],
                selected["ProtocolSpaceObtainModeClaim"]) != ("TargetInventory", "EndTask", "ObtainScaling1"):
            raise ValueError("Inventory requires natural sanity, one reward and the target inventory")
        if currency_fallback:
            selected = dict(selected, ProtocolSpaceMode="ByCount", ProtocolSpaceObtainMode="ObtainScaling1",
                            ProtocolSpaceSuccessCount="ProtocolSpaceSuccessCount3",
                            ProtocolSpaceFailedCount="ProtocolSpaceFailedCount1",
                            ProtocolSpaceTab="OperatorProgression", OperatorProgression="T-Creds",
                            ProtocolSpaceLevel="ProtocolSpaceLevel01")
            del selected["SupplyPlanLimits"], selected["ProtocolSpaceObtainModeClaim"]
    if weekly_day:
        from endfield_weekly import options
        if not highest_currency or currency_fallback:
            raise ValueError("Only the tier-five adapter supports the weekly plan")
        # The coordinator already chose the game day. A second calendar check
        # can short-circuit to ScheduleEnd without reaching any level.
        selected = {k:v for k,v in options(weekly_day).items() if k != "ProtocolSpaceSchedule"}
    if currency_count is not None:
        if not highest_currency or type(currency_count) is not int or not 1 <= currency_count <= 4:
            raise ValueError("Only 1–4 tier-five clears may be requested per bounded batch")
        selected = dict(selected, ProtocolSpaceSuccessCount=f"ProtocolSpaceSuccessCount{currency_count}")
    result = {}
    def merge(dest, patch):
        for key, value in patch.items():
            if isinstance(value, dict) and isinstance(dest.get(key), dict):
                merge(dest[key], value)
            else:
                dest[key] = value
    for key, choice in selected.items():
        opt = definitions[key]
        if opt["type"] == "input":
            template = json.dumps(opt["pipeline_override"], ensure_ascii=False)
            for field in opt["inputs"]:
                name = field["name"]
                value = choice[name]
                if not re.fullmatch(field["verify"], str(value)):
                    raise ValueError("Invalid fixed inventory target " + name)
                marker = "{" + name + "}"
                template = template.replace(json.dumps(marker), str(int(value))).replace(marker, str(int(value)))
            merge(result, json.loads(template))
        else:
            cases = {case["name"]: case for case in opt["cases"]}
            for value in choice if isinstance(choice, list) else [choice]:
                merge(result, cases[value].get("pipeline_override", {}))
    return result


def request(step, index, review=None):
    from endfield_mxu_basic import daily_policy, tasks
    row = description(step, index)
    if not row["adapter_available"] or "entry" not in row:
        raise ValueError("This phase needs a reviewed CloudWeb adapter: " + step)
    entry, override = row["entry"], {}
    if step == collect.STEP:
        if entry != "AutoCollectSchedule":
            raise ValueError("Unexpected AutoCollect entry")
        return collect.request(collect.scheduled() if review is None else review)
    if step == "recover-activity-rewards":
        # Caller is already on the reviewed daily list. Force recognition before
        # exactly one click and terminate without navigating or claiming another row.
        entry = "CloudClaimOneReviewedDaily"
        override = {entry: {"next": ["DailyTaskClaimSingleReward"], "timeout": 1000},
                    "DailyTaskClaimSingleReward": {"next": [], "max_hit": 1}}
    elif step in ("claim-daily-rewards", "claim-daily-rewards-post-fight"):
        # Use the source daily list only. Exclude all growth/crafting branches.
        entry = "DailyTaskStart"
        override = {name: {"enabled": False} for name in ("DailyTaskCheckActivityStatus",
                    "DailyTaskUpgradeWeapon", "DailyTaskCreation", "DailyTaskAssemble",
                    "DailyTaskLevelUpOperator", "DailyTaskActivityFullCheck")}
        # More than one claim can be visible. The upstream inverse check waits for
        # every button to disappear after one click. Return to the list and re-detect.
        override["DailyTaskClaimSingleReward"] = {"next": [], "max_hit": 12, "post_delay": 900}
    elif step == outposts.STEP:
        if entry != outposts.ENTRY:
            raise ValueError("Unexpected SellProduct entry")
        override = outposts.overrides(wuling_only=(review or {}).get("wuling_only") is True)
    elif step == rebuilding.STEP:
        if entry != rebuilding.ENTRY:
            raise ValueError("Unexpected exclusion zone entry")
        override = {"ExclusionZoneRebuildingClaim": {"max_hit": 1}}
    elif step == "elastic-sell":
        from endfield_extras import cloud_sell_overrides
        override = cloud_sell_overrides()
    elif step in ("inventory", "inventory-currency-fallback", "currency-highest"):
        override = inventory_overrides(currency_fallback=step == "inventory-currency-fallback",
                                       highest_currency=step == "currency-highest")
        if step == "currency-highest":
            # Use the source highest-tier selector. Only the entry control is
            # ported to CloudWeb OCR; don't pick a lower tier or a different reward.
            override["ProtocolSpaceEnterSpace"] = navigation.tier_five_patch()["ProtocolSpaceEnterSpace"]
            # Our caller already schedules the day. The source JSON has all
            # weekdays off unless the interface materializes its default cases.
            override["ProtocolSpaceScheduleEnabled"] = {"attach": {
                day: True for day in ("monday","tuesday","wednesday","thursday","friday","saturday","sunday")
            }}
    elif step == "environment-monitoring":
        override = navigation.monitoring_patch()
    elif step == "safe-maintenance":
        override = json.loads(tasks()[0]["pipeline_override"])
        override.update(navigation.teleport_patch())
    elif step in ("visit-friends", "dijiang-cabins", "elastic-buy"):
        override = dict(daily_policy()["native"][step]["pipeline_override"])
        if step == "elastic-buy":
            override.update(stockpile.slider_patch())
        if step == "dijiang-cabins":
            from endfield_daily_scope import enabled, growth_options
            if enabled("growth_all_materials"):
                override.update(growth_options(checkout("endfield")))
            # A stalled stream must not receive the upstream default of 100 Escape presses.
            override["__ScenePrivateAnyExit"] = {"max_hit": 6}
            override.update(navigation.teleport_patch())
            override.update(navigation.reception_capacity_patch())
    elif cloud_extra(step):
        _, entry, override = cloud_extra_request(step, review or {})
        if step.startswith("recycle-"):
            # The first reward frame can still be counting up. Re-recognize after
            # the animation, leaving confirmation to the original single click.
            override["ResourceRecycleConfirmDialog"] = {
                "next": ["DotRecycleWait", "[JumpBack]SceneDialogConfirm"]}
            override["DotRecycleWait"] = {
                "recognition": "And", "all_of": ["InNoticeRewards", "CloseRewardsButton"],
                "action": "DoNothing", "post_delay": 900, "next": ["ResourceRecycleConfirm"]}
        if step.startswith("tail-") and (review or {}).get("screen") == "transferred_orders":
            override["DotTailStart"] = {"next": ["ClaimDeliveryJobsInMyTransferredTab"]}
            override["ClaimDeliveryJobsInMyTransferredTab"] = {"next": ["[JumpBack]ClaimDeliveryJobsClaimButton",
                                                                        "ClaimDeliveryJobsFinished"]}
            override["ClaimDeliveryJobsClaimButton"] = {"next": ["SceneNoticeRewardsConfirm"], "max_hit": 1}
    if step in ("elastic-sell","elastic-buy","environment-monitoring",rebuilding.STEP,outposts.STEP) or step.startswith(("gift-","tail-")):
        from endfield_cloud_regions import region_switch_patch
        override.update(region_switch_patch())
    return entry, override


def verify_visual(root, step, image, note, result=None, *, locked=False, receipt=None, recycle_effect_verified=False):
    if step in ("expiring-medication","weekly-rewards","signin-mail"):
        raise ValueError("Use the independent weekly or sanity evidence check")
    from endfield_mxu_basic import digest
    day = game_day()
    if not note or not note.strip() or image is None:
        raise ValueError("Supply the observed result and the reviewed image")
    link = receipt or active_attempt_file(root, day, step)
    with (nullcontext() if locked else game_lock(root, "endfield")):
        report = json.loads(link.read_text("utf8"))
        if (report["step"], report["game_day"], report["status"]) != (step, day, "awaiting_visual_verification"):
            raise ValueError("No matching completed source task awaiting review")
        run = Path(report["run"]).resolve(strict=True)
        run.relative_to((root / "runs").resolve(strict=True))
        if any(digest(run / (role + ".png")) != report[role + "_sha256"] for role in ("before", "after")):
            raise ValueError("The recorded before/after screenshots changed")
        image = image.resolve(strict=True)
        if not (image.is_relative_to((root / "evidence").resolve()) or image == run / "after.png"):
            raise ValueError("Review evidence must belong to the shared runtime")
        from endfield_extra_audit import png
        proof = {"path": str(image), "sha256": digest(image)}
        png(proof, root)
        if image.stat().st_mtime < (run / "before.png").stat().st_mtime:
            raise ValueError("Observed image predates the task")
        from endfield_cloud_audit import NATIVE_REVIEW
        if step == collect.STEP:
            collect.validate(run, report, result, proof)
            report["result_review"] = result
        if step == "currency-highest":
            from endfield_cloud_audit import validate_currency
            validate_currency(result, proof["sha256"], batch=report.get("currency_batch"))
            report["result_review"] = result
        if step == outposts.STEP:
            outposts.verify(root, day, run, report["outpost_approval"], result or {})
            report["result_review"] = result
        if step == rebuilding.STEP:
            report["result_review"] = rebuilding.outcome(run)
        if step in NATIVE_REVIEW:
            from endfield_mxu_basic import check_native_review
            if step == "elastic-buy" and (result or {}).get("controller") != "CloudWeb":
                raise ValueError("Review CloudWeb elastic purchases by item and region")
            if step == "elastic-buy" and result.get("two_region_skip") is True:
                stockpile.check_skipped_regions(root, run, report, result, day)
            else:
                check_native_review(root, step, result or {}, day)
            if step == "elastic-buy" and report.get("quota_review_required"):
                stockpile.check_quota_review(result)
            if any(Path(shot["path"]).stat().st_mtime < (run / "before.png").stat().st_mtime for shot in result["screens"].values()):
                raise ValueError("A scope screenshot predates this task")
            report["result_review"] = result
        if step == "recover-activity-rewards":
            from endfield_cloud_vision import recovered_activity, frame
            report["result_review"] = dict(recovered_activity(frame(image)), evidence_sha256=proof["sha256"])
        if step in ("claim-daily-rewards", "claim-daily-rewards-post-fight"):
            from endfield_cloud_audit import validate_activity
            validate_activity(result)
            if result.get("evidence_sha256") != proof["sha256"]:
                raise ValueError("Activity review must refer to the reviewed reward page")
            report["result_review"] = result
        if step == "elastic-sell":
            from endfield_extras import cloud_sell_recovery_proofs, verify_cloud_sell
            report["recovery_evidence"] = cloud_sell_recovery_proofs(run, root)
            verify_cloud_sell(result, day, run, root)
            report["result_review"] = result
        if "extra" in report:
            from endfield_extras import OUTCOMES, verify_mxu_effect
            extra = report["extra"]
            if "posted_orders" in report.get("recovery",{}):
                from endfield_extras import posted_tail_result
                result = posted_tail_result(root,run,report)
            outcome = (result or {}).get("outcome")
            if outcome not in OUTCOMES[extra["phase"]]:
                raise ValueError("Supply a phase-specific result review")
            if extra["phase"] == "tail":
                if outcome != "claimed" or result.get("evidence_sha256") != proof["sha256"] or not result.get("received_orders"):
                    raise ValueError("Review the actual received tail payments and their order references")
            else:
                if not (extra["phase"] == "recycle" and recycle_effect_verified
                        and outcome == "collected" and result.get("evidence_sha256") == proof["sha256"]):
                    verify_mxu_effect(extra, outcome, result, proof)
            extra.update(outcome=outcome, result_review=result)
        report.update(status="visually_verified", observation=note.strip(), verification_evidence=proof)
        atomic_json(link, report)
    return report


def shared_root():
    if not os.environ.get("MAA_RUNTIME_ROOT"):
        raise ValueError("Select the existing MAA_RUNTIME_ROOT before a live cloud operation")
    root = runtime_root()
    if not (root / "state").is_dir() or (root / "STOP").exists():
        raise ValueError("Shared ledger is absent or STOP is present")
    return root


def attempt_file(root, day, step):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", step):
        raise ValueError("Invalid step ID")
    return root / "state" / f"endfield-cloud-{day}-{step}.attempt.json"


def navigation_reconciled(root, day, step=navigation.STEP):
    original = attempt_file(root, day, step)
    if not navigation.proof_file(original).is_file():
        return False
    navigation.validate(root, original, day, PINS["endfield"][2], step=step)
    return True


def reconciled_credit_label(root, day):
    original = attempt_file(root, day, navigation.CREDIT_NOOP)
    if navigation.proof_file(navigation.retry_file(original)).exists():
        return navigation.credit_card_recovery(root, original, day, PINS["endfield"][2])
    return None


def reconciled_tier_five(root, day):
    original = attempt_file(root, day, navigation.CURRENCY_NOOP)
    if navigation.proof_file(navigation.retry_file(original)).exists():
        return navigation.reconcile_tier_five(root,original,day,PINS["endfield"][2])
    return None


def credit_step(step):
    return bool(re.fullmatch(
        r"credit-(?:claim|review|refresh-[0-3]|(?:Oroberyl|ArsenalTicket|Protoprism|TCreds)-[0-4](?:-slot(?:[1-9]|1[0-4]))?)", step))


def current_credit_review(root, day):
    """Only a verified refresh bound to the previous shortage opens a new review."""
    from endfield_cloud_audit import checked_step
    path = attempt_file(root, day, "credit-review")
    for cycle in range(4):
        refresh = attempt_file(root, day, f"credit-refresh-{cycle}")
        child = attempt_file(root, day, f"credit-review-after-{cycle+1}")
        row = definition(refresh) if refresh.exists() else {}
        link = row.get("extra", {}).get("review", {}).get("resume_review_sha256")
        if not link:
            if child.exists():
                raise ValueError("Credit review has no matching refresh")
            continue
        if not path.exists() or link != navigation.digest(path):
            raise ValueError("Credit shortage receipt missing or changed")
        old = definition(path)["extra"]
        if (old["outcome"] != "refresh_unaffordable" or
                row["extra"].get("outcome") != "refreshed" or
                old["review"].get("shelf_cycle") != cycle or
                checked_step(root, day, "credit-review", receipt=path) != "recorded_limited" or
                checked_step(root, day, f"credit-refresh-{cycle}") != "verified"):
            raise ValueError("Unverified credit continuation")
        path = child
    return path


def active_attempt_file(root, day, step):
    original = attempt_file(root, day, step)
    if step == "tail-wuling":
        posted = attempt_file(root,day,"tail-wuling-posted")
        if posted.exists():
            return posted
    if step == collect.STEP:
        return collect.continuation(root, day, original)[0]
    if step in ("recycle-valleyiv","recycle-wuling") and navigation.retry_file(original).exists():
        child = navigation.retry_file(original)
        if definition(child).get("recovery") != recycle_proof(root, day, step):
            raise ValueError("Changed regional recycle recovery")
        return child
    if step == "credit-review":
        return current_credit_review(root, day)
    if step == outposts.STEP and navigation.retry_file(original).exists():
        child = navigation.retry_file(original)
        row = definition(child)
        if row.get("recovery") != outposts.continuation(root,day,row["outpost_approval"]["review"]):
            raise ValueError("Unlinked outpost continuation")
        return child
    if step == "elastic-buy" and navigation.retry_file(original).exists():
        child = navigation.retry_file(original)
        if definition(child).get("recovery") != stockpile.recovery_proof(root, day):
            raise ValueError("Stockpile recovery is not tied to a proven pre-buy failure")
        return child
    if step == "elastic-sell" and navigation.retry_file(original).exists():
        child = navigation.retry_file(original)
        if json.loads(child.read_text("utf8")).get("recovery") != price_failure_proof(root, day):
            raise ValueError("Sale recovery is not bound to the original failed price comparison")
        return child
    if step == navigation.MONITORING and navigation.maps_file(original).exists():
        return navigation.maps_file(original)
    if step == navigation.MONITORING and navigation.retry_file(original).exists():
        return navigation.retry_file(original)
    if step == navigation.CREDIT_NOOP and reconciled_credit_label(root, day):
        return navigation.credit_card_path(original)
    if step == navigation.CURRENCY_NOOP and reconciled_tier_five(root, day):
        return navigation.tier_five_receipt(original)
    return navigation.retry_file(original) if step in navigation.RETRYABLE and navigation_reconciled(root, day, step) else original


def independent_credit_timeout(root, day, other, step):
    if step.startswith("credit-") or other != attempt_file(root, day, "credit-TCreds-0"):
        return False
    marker = other.with_suffix(".review")
    trace_path = other.with_suffix(".trace")
    if not marker.is_file() or not trace_path.is_file():
        return False
    receipt = json.loads(other.read_text("utf8"))
    if (receipt.get("status") != "failed" or receipt.get("commit") != PINS["endfield"][2]
            or receipt.get("game_day") != day or receipt.get("step") != "credit-TCreds-0"
            or receipt.get("controller") != "CloudWeb" or receipt.get("entry") != "CreditShoppingShopping"
            or marker.read_text("utf8").strip() != navigation.digest(other)):
        return False
    run = Path(receipt["run"])
    if run.resolve().parent != (root/"runs").resolve():
        return False
    for key, filename in (("before","before.png"),("after","after.png"),("request","request.json")):
        if navigation.digest(run/filename) != receipt[key+"_sha256"]:
            return False
    a,b = [(run/n).stat().st_mtime for n in ("before.png","after.png")]
    trace = json.loads(trace_path.read_text("utf8"))
    navigation.validate_label_click(trace,a,b)
    return True


def isolated_price_failure(root, day, other, step):
    """Permit independent regional work only. A failed sale stays non-replayable."""
    from endfield_cloud_regions import groups
    if other != attempt_file(root, day, "elastic-sell") or step == "elastic-sell":
        return False
    if (step not in ("visit-friends", "dijiang-cabins", "close")
            and not any(step in group for group in groups().values())):
        return False
    try:
        from endfield_extra_audit import within, sha
        row = json.loads(other.read_text("utf8"))
        keys = dict(step="elastic-sell", game_day=day, controller="CloudWeb",
                    commit=PINS["endfield"][2], entry="AutoSellMain")
        if row.get("status") != "failed" or any(row.get(k) != v for k, v in keys.items()):
            return False
        run = within(row["run"], root / "runs")
        if any(sha(run / name) != row[k + "_sha256"] for k, name in
               (("before","before.png"), ("after","after.png"), ("request","request.json"))):
            return False
        request_data = json.loads((run / "request.json").read_text("utf8"))
        if any(request_data.get(k) != v for k, v in keys.items()):
            return False
        trace = run / "sell-nodes.jsonl"
        proof = json.loads(other.with_suffix(".review").read_text("utf8"))
        if proof != {"attempt": sha(other), "trace": sha(trace), "terminal": "failed_before_trade"}:
            return False
        events = [json.loads(line) for line in trace.read_text("utf8").splitlines()]
        b,a = (run/"before.png").stat().st_mtime, (run/"after.png").stat().st_mtime
        if price_only(events,b,a):
            return True
        slider = other.with_suffix(".slider")
        if (not slider.is_file() or slider.is_symlink() or slider.stat().st_size > 4_000_000
                or row.get("node_traces",{}).get(trace.name)!=sha(trace)):
            return False
        from supervised_evidence import seal
        data=json.loads(slider.read_bytes())
        return (isinstance(data,dict) and data==seal(data) and data.get("original")==sha(other)
                and data.get("reviewed_before_submit") is True
                and slider_before_sale(events,data["events"],b,a))
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return False


def slider_before_sale(nodes, trace, before, after):
    """Accept only a failed first Valley 1% slider, before any sale action."""
    from datetime import datetime
    if not trace or not 0 < after-before < 360:
        return False
    _,pid,event,first=trace[0]
    _,_,last,final=trace[-1]
    if (event!="Tasker.Task.Starting" or last!="Tasker.Task.Failed" or first.get("entry")!="AutoSellMain"
            or final.get("reason")!="action_failed"
            or any(not first.get(k) or first[k]!=final.get(k) for k in ("entry","hash","task_id","uuid"))
            or any(p!=pid or not before-2<=datetime.fromisoformat(t).timestamp()<=after+.5 for t,p,_,_ in trace)
            or any(e.startswith("Tasker.") for _,_,e,_ in trace[1:-1])):
        return False
    failed=[(d.get("name"),d.get("reason")) for _,_,e,d in trace[1:-1] if e.endswith(".Failed")]
    if failed!=[("BetterSlidingCheckQuantity","recognition_timeout"),("AutoSellSlideP1","action_failed"),
                ("AutoSellSellPageStock","action_failed"),("AutoSellExecuteValleyIVMain","action_failed"),
                ("AutoSellMain","action_failed")]:
        return False
    started=[d for _,_,e,d in trace if e=="Node.Action.Starting"]
    completed=[d for _,_,e,d in trace if e in ("Node.Action.Succeeded","Node.Action.Failed")]
    def action(row):
        return row["task_id"],row["action_id"],row["name"]
    if not started or sorted(map(action,started))!=sorted(map(action,completed)):
        return False
    if any(y["action_id"]!=x["action_id"]+1 for x,y in zip(started,started[1:])):
        return False
    names=[d["name"] for d in started]
    business=[n for n in names if n.startswith("AutoSell")]
    suffix=["AutoSell"+s for s in ("FriendsPricesExpectedBuy","FriendsPricesExpectedBuyBackToSellGoods",
                                     "FriendsPricesExpectedBuyBackToSellGoodsSuccess",
                                     "FriendsPricesExpectedNeedSlide","SellPageTicketBalance",
                                     "SellPagePrice","SellPageStock","SlideP1")]
    recognition={"AutoSellOwnTicketCountRecognition","AutoSellFriendsPriceRecognition",
                 "AutoSellStockRedistributionItemText","AutoSellFriendsPriceCurrentRecognition"}
    # The recognition-only events have no Action.Starting counterpart.
    return (business==[n["node"] for n in nodes if n["node"] not in recognition] and business[-len(suffix):]==suffix
            and business[:2]==["AutoSellMain","AutoSellScanValleyIVMain"]
            and business.count("AutoSellSlideP1")==1
            and business.count("AutoSellFriendsPricesExpectedBuy")==1
            and names[-1]=="BetterSlidingCheckQuantity"
            and all(n in ("","MapNavigatorInteract","MapNavigatorInteractStart","MapNavigatorInteractEnd")
                    or n.startswith(("AutoSell","Scene","__Scene","CloudSellCapReadyValleyIV","BetterSliding")) for n in names)
            and not any(any(bad in n for bad in ("BuyClick","SellPageTotal","Reward","FinishTrade","Wuling","ConfirmBuy","ConfirmSell")) for n in names)
            and all(before-2<=n["at"]<=after+1 for n in nodes))


def review_sell_slider(root, day, *, record=False):
    """Bind a single original log to the failed attempt without running a controller."""
    from supervised_evidence import save, seal
    from endfield_extra_audit import within
    path = attempt_file(root, day, "elastic-sell")
    if (prior_attempts(root,day,"elastic-sell") != [path] or navigation.retry_file(path).exists()
            or path.with_suffix(".review").exists()):
        raise ValueError("Only the first unreviewed sale attempt is eligible")
    row = json.loads(path.read_bytes())
    run = within(row["run"], root/"runs")
    fields = dict(step="elastic-sell", game_day=day, controller="CloudWeb",
                  commit=PINS["endfield"][2], entry="AutoSellMain")
    trace = run/"sell-nodes.jsonl"
    if (row.get("status") != "failed" or (run/"reviewed-form-sale.json").exists()
            or trace.is_symlink() or trace.stat().st_size > 2_000_000
            or navigation.digest(trace) != row.get("node_traces",{}).get(trace.name)):
        raise ValueError("Not an original pinned sale failure")
    for key,name in (("before","before.png"),("after","after.png"),("request","request.json")):
        if (run/name).is_symlink() or navigation.digest(run/name) != row[key+"_sha256"]:
            raise ValueError("Sale evidence changed")
    request = json.loads((run/"request.json").read_bytes())
    if any(doc.get(k)!=v for doc in (request,row) for k,v in fields.items()):
        raise ValueError("Sale request mismatch")
    nodes = [json.loads(line) for line in trace.read_text("utf8").splitlines()]
    b,a = [(run/name).stat().st_mtime for name in ("before.png","after.png")]
    directory = root/"cache/endfield-cloud/debug"
    slider = path.with_suffix(".slider")
    if slider.exists():
        data = json.loads(slider.read_bytes())
        if (slider.is_symlink() or data != seal(data) or data["original"] != navigation.digest(path)
                or data.get("reviewed_before_submit") is not True):
            raise ValueError("Unbound slider receipt")
        events = data["events"]
    else:
        logs = [p for p in directory.glob("maafw.bak.*.log") if p.stat().st_mtime >= a-1 and not p.is_symlink()]
        events = navigation.events_from_log(min(logs,key=lambda p:p.stat().st_mtime),b,a) if logs else []
        if not events:
            events = navigation.tracked_log(directory,b,a)
    if not slider_before_sale(nodes,events,b,a):
        raise ValueError("No complete pre-sale slider evidence")
    if record:
        if not slider.exists():
            save(slider,dict(original=navigation.digest(path),events=events,reviewed_before_submit=True),exclusive=True)
        with path.with_suffix(".review").open("x",encoding="utf8") as stream:
            json.dump(dict(attempt=navigation.digest(path),trace=navigation.digest(trace),terminal="failed_before_trade"),stream)
    return dict(status="reviewed" if record else "eligible",game_action_performed=False)


def price_failure_proof(root, day):
    original = attempt_file(root, day, "elastic-sell")
    if not isolated_price_failure(root, day, original, "elastic-buy"):
        raise ValueError("No reviewed terminal pre-sale price failure")
    evidence={"failed_price_review_sha256": navigation.digest(original.with_suffix(".review")),
              "original_attempt_sha256": navigation.digest(original)}
    if original.with_suffix(".slider").exists():
        evidence["slider_trace_sha256"]=navigation.digest(original.with_suffix(".slider"))
    return evidence


def price_only(events, start, end):
    initial = ["Main", "ScanValleyIVMain", "ScanValleyIVSwitchTab", "ScanValleyIVSwitchTabSuccess",
               "ScanValleyIVClearCap", "ScanValleyIVTicketCap", "StockRedistributionItemText",
               "ScanValleyIVSave", "ExecuteValleyIVMain"]
    quote = ["StockRedistributionItemOpenPrepare", "StockRedistributionItemOpenPrepareRegionalDevelopmentValleyIV",
             "OwnTicketCountRecognition", "StockRedistributionItemOpenInRegionalDevelopment",
             "SellGoodsOpenSuccess", "FriendsPricesOpen", "FriendsPricesOpenSuccess", "FriendsPriceRecognition"]
    back = ["FriendsPricesUnExpected", "FriendsPricesBackToSellGoods", "FriendsPricesBackToView0"]
    names = [e["node"] for e in events]
    times = [e["at"] for e in events]
    return (names == ["AutoSell" + name for name in initial + quote + back + quote + ["FriendsPricesExpected"]]
            # The shared volume may round file times to two-second intervals.
            and times == sorted(times) and start - 1 <= times[0] <= times[-1] <= end + 1
            and all(type(e["task_id"]) is int and e["task_id"] > 0 for e in events))


def separate_reception_timeout(root, day, candidate, step):
    """Only the reviewed clue-library timeout can release independent operations."""
    from endfield_valley_transfer import NODES, WULING
    from endfield_cloud_regions import groups
    independent = set(groups()["gifts"]) | {"elastic-sell","elastic-buy","tail-valleyiv","tail-wuling"}
    if not credit_step(step) and step not in ("visit-friends", "environment-monitoring", "close", *independent,
                    *("transfer-" + node for node in (NODES | WULING)),
                    "claim-daily-rewards", "claim-daily-rewards-post-fight"):
        return False
    if candidate != attempt_file(root, day, "dijiang-cabins"):
        return False
    try:
        row = definition(candidate)
        if (row.get("step"), row.get("entry"), row.get("status"), row.get("controller"),
                row.get("game_day"), row.get("commit")) != (
                "dijiang-cabins", "DijiangRewards", "failed", "CloudWeb", day, PINS["endfield"][2]):
            return False
        run = Path(row["run"]).resolve(strict=True)
        if run.parent != (root/"runs").resolve() or any(
                navigation.digest(run/name) != row[key+"_sha256"]
                for key, name in (("before","before.png"),("after","after.png"),("request","request.json"))):
            return False
        marker = candidate.with_suffix(".review")
        if not marker.exists() or marker.read_text("utf8").strip() != navigation.digest(candidate):
            return False
        events = json.loads(candidate.with_suffix(".trace").read_bytes())
        bounds = [d for _,_,e,d in events if e.startswith("Tasker.Task.")]
        failures = [d.get("name") for _,_,e,d in events if e == "Node.PipelineNode.Failed"]
        return (len(bounds) == 2 and events[0][2] == "Tasker.Task.Starting"
                and events[-1][2] == "Tasker.Task.Failed" and bounds[-1]["reason"] == "recognition_timeout"
                and bounds[0]["entry"] == "DijiangRewards" and len({e[1] for e in events}) == 1
                and all(bounds[0][k] and bounds[0][k] == bounds[1][k] for k in ("entry","task_id","hash","uuid"))
                and failures == ["ReceptionRoomSendCluesClueCollectionOpen"]
                and all(not d.get("name","").startswith(("VisitFriends","EnvironmentMonitoring","AutoSell","AutoStock","ClaimDeliveryJobs","Credit"))
                        for _,_,_,d in events))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
        return False


def reviewed_mail_pair(root, day, path, step):
    """Bind a supervised free attachment and its return screen, never authorize mail replay."""
    if step not in {"elastic-buy", "dijiang-cabins", "close"}:
        return False
    import re
    from supervised_evidence import contained, seal, sha
    from runner import game_day
    import datetime as dt
    if path.suffix not in (".json", ".result"):
        return False
    if path.parent != root / "state" or not path.name.startswith(f"endfield-reviewed-{day}-"):
        return False
    name=path.stem.removeprefix(f"endfield-reviewed-{day}-")
    if name not in ("每日签到邮件免费附件三张票","版本调研通知中已有的1000份免费附件"):
        return False
    try:
        original, result = path.with_suffix(".json"), path.with_suffix(".result")
        review = contained(root, "evidence/"+path.stem+".review.json")
        def read(p):
            doc=json.loads(p.read_bytes())
            if not isinstance(doc,dict) or doc!=seal(doc) or p.is_symlink():
                raise ValueError("Changed mail record")
            return doc
        a,b,v=map(read,(original,result,review))
        if (a.get("action")!=name or a.get("status")!="reserved_no_replay"
                or b.get("status")!="input_sent_effect_unverified"
                or not (1100<=a["xy"][0]<=1160 and 648<=a["xy"][1]<=680)
                or v.get("game_day")!=day or v.get("step")!="mail" or v.get("action")!=name
                or v.get("reward_and_checked_attachment_reviewed") is not True):
            return False
        images=[contained(root,p) for p in (a["reference"],a["live"],b["image"],v["returned"])]
        stamps=[p.stat().st_mtime_ns for p in images]
        return (len(set(images))==4 and stamps==sorted(stamps) and
                len({sha(p.read_bytes()) for p in images[1:]})==3 and
                all(p.parent==root/"evidence" and re.fullmatch(r"ef-nav-[0-9a-f]{32}\.png",p.name)
                    and game_day(dt.datetime.fromtimestamp(p.stat().st_mtime,dt.timezone.utc))==day for p in images)
                and v["hashes"]==[sha(p.read_bytes()) for p in (original,result,*images)])
    except (OSError, ValueError, TypeError, KeyError, IndexError, RuntimeError):
        return False


def independent_recycle_failure(root, day, candidate, step):
    """An entrance-only recycle failure still owns its region, not other daily actions."""
    from endfield_extra_audit import sha, within
    for region, suffix in (("valleyiv", "ValleyIV"), ("wuling", "Wuling")):
        original = "recycle-" + region
        if candidate == attempt_file(root, day, original):
            break
    else:
        return False
    if step == original or step == "explore":
        return False
    try:
        row = definition(candidate)
        expected = dict(step=original, game_day=day, controller="CloudWeb",
                        commit=PINS["endfield"][2], entry="ResourceRecycleStationStart")
        if row["status"] != "failed" or row["extra"]["region"] != region:
            return False
        run = within(row["run"], root / "runs")
        for key, name in (("before", "before.png"), ("after", "after.png"), ("request", "request.json")):
            if sha(within(run / name, run)) != row[key + "_sha256"]:
                return False
        request = definition(run / "request.json")
        if any(doc.get(k) != v for doc in (row, request) for k, v in expected.items()):
            return False
        trace = "recycle-nodes.jsonl"
        path = within(run / trace, run)
        if sha(path) != row["node_traces"][trace]:
            return False
        events = [json.loads(line) for line in path.read_text("utf8").splitlines()]
        prefix = "ResourceRecycleStation" + suffix
        return ([e["node"] for e in events] == [expected["entry"], prefix + "Sub", prefix + "Start"]
                and len({e["task_id"] for e in events}) == 1
                and all(type(e["task_id"]) is int and e["task_id"] > 0 for e in events))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def recycle_proof(root, day, step):
    original = attempt_file(root, day, step)
    if not independent_recycle_failure(root,day,original,"regional-tickets"):
        raise ValueError("No proven entrance-only recycle failure")
    return {"entrance_only_sha256":navigation.digest(original)}


def reviewed_login_gift(root, day, path, step):
    """A separate supervised login gift never settles a native task or another gift."""
    from datetime import datetime, timezone
    from endfield_cloud_regions import groups
    from supervised_evidence import contained, seal, sha, image_size

    if path != root / "state" / f"endfield-celebration-daily-{day}.json":
        return False
    if step not in {collect.STEP, "regional-tickets", "visit-friends", "safe-maintenance", "dijiang-cabins",
                    "environment-monitoring", "recycle-wuling", "recycle-valleyiv", "weekly-rewards",
                    "currency-highest", "exclusion-zone-rewards", "claim-daily-rewards", "close",
                    "claim-daily-rewards-post-fight", "recover-activity-rewards", "signin-mail",
                    "elastic-buy", "elastic-sell", "tail-valleyiv", "tail-wuling", "outpost-trading",
                    "transfer-OriginiumSciencePark", "transfer-OriginLodespring", "transfer-PowerPlateau",
                    "transfer-WulingCity", "transfer-TestArea"} and not credit_step(step) and not (
                        step.startswith("gift-") and step in groups()["gifts"]):
        return False
    try:
        review = root / "evidence" / (path.stem + ".review.json")
        def read(p):
            if p.is_symlink() or contained(root, p) != p or p.stat().st_size > 65536:
                raise ValueError("Invalid record")
            data = json.loads(p.read_bytes())
            if not isinstance(data, dict) or data != seal(data):
                raise ValueError("Invalid receipt")
            return data
        original, verdict = read(path), read(review)
        if (set(original) != {"before","check","pid","status","integrity_sha256"}
                or original["status"] != "reserved_no_replay"
                or type(original["pid"]) is not int or original["pid"] <= 0
                or verdict["game_day"] != day or verdict["pid"] != original["pid"]
                or verdict["scope"] != "anniversary-free-login-only"
                or verdict["reviewed_same_account"] is not True
                or verdict["free_claim_twice_seen"] is not True
                or verdict["reward_seen"] is not True or verdict["no_other_input"] is not True):
            return False
        directory = Path(original["before"]).parent
        if directory.parent != root / "runs" or not re.fullmatch(r"endfield-supervised-[a-f0-9]{32}", directory.name):
            return False
        before, check, result = (directory / f"{stem}.png" for stem in ("before","confirmed","after"))
        if Path(original["before"]) != before or Path(original["check"]) != check:
            return False
        files = [before, check, path, result, review]
        times = [p.stat().st_mtime for p in files]
        if (times != sorted(times) or times[3]-times[0] > 120
                or any(game_day(datetime.fromtimestamp(t, timezone.utc)) != day for t in times)):
            return False
        hashes = []
        for image in (before, check, result):
            if image.is_symlink() or contained(root, image) != image or image.stat().st_size > 8*1024*1024:
                return False
            data = image.read_bytes()
            if not data.startswith(b"\x89PNG\r\n\x1a\n") or tuple(image_size(data)) != (1280,720):
                return False
            hashes.append(sha(data))
        return (hashes[-1] not in hashes[:2] and verdict["frames"] == hashes
                and verdict["reservation_sha256"] == sha(path.read_bytes()))
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, AttributeError):
        return False


def separate_reward(step):
    return step in {"signin-mail", "weekly-rewards"} or credit_step(step)


def independent_field_result(root, day, candidate, step, *, shelf_observation=False, pending_only=False):
    """Only a finished, unmodified field job. Never clear or retry any route."""
    from endfield_cloud_regions import groups
    from endfield_cloud_vision import node_frames
    from endfield_extra_audit import png, sha, within
    monitoring = candidate == attempt_file(root, day, navigation.MONITORING)
    if not monitoring and candidate != attempt_file(root, day, collect.STEP):
        return False
    if pending_only and (monitoring or step!=collect.STEP):
        return False
    if not pending_only and not shelf_observation and not separate_reward(step) and (monitoring or not (
            step in {"elastic-sell", "elastic-buy", "outpost-trading", navigation.MONITORING,
                     "currency-highest", "dijiang-cabins", "recover-activity-rewards"} or
            step.startswith("transfer-") and any(step in g for g in groups().values()))):
        return False
    if (not pending_only and navigation.retry_file(candidate).exists()) or navigation.maps_file(candidate).exists():
        return False
    try:
        row = definition(candidate)
        if row.get("status") != "failed" or "recovery" in row or "extra" in row:
            return False
        key = navigation.MONITORING if monitoring else collect.STEP
        entry, patch = request(key, catalog("endfield"))
        expected = dict(step=key, game_day=day, controller="CloudWeb", commit=PINS["endfield"][2], entry=entry)
        if not monitoring:
            pending = collect.first_batch(patch)
            if pending:
                expected["pending_routes"] = pending
        run = within(row["run"], root / "runs")
        if (any(row.get(k) != v for k, v in expected.items())
                or row["request_sha256"] != sha(run / "request.json")
                or definition(run / "request.json") != dict(expected,
                    pipeline_override=patch | free_cloud_start(checkout("endfield")))):
            return False
        for name in ("before", "after"):
            png({"path":run/(name+".png"), "sha256":row[name+"_sha256"]}, run)
        log = "regional-nodes.jsonl" if monitoring else collect.TRACE
        if not row.get("node_traces", {}).get(log):
            return False
        nodes = [json.loads(line) for line in (run/log).read_text("utf8").splitlines()]
        names = [n["node"] for n in nodes]
        finish = "EnvironmentMonitoringFinish" if monitoring else "AutoCollectFinish"
        idx = names.index(finish)
        if (names.count(finish) != 1 or not nodes[idx]["task_id"] or not names[idx+1:]
                or not all(n.endswith("Failed") for n in names[idx+1:])):
            return False
        if monitoring:
            terminal = "EnvironmentMonitoringTerminalFinish"
            frames = node_frames(run, row, log, {terminal})
            return (len(frames) == 2 and names[:idx].count(terminal) == 2
                    and all(n["task_id"] == nodes[idx]["task_id"] for n,_ in frames))
        routes = collect.starts(patch)
        starts = [n for n in names if n in routes]
        ends = [n for n in names[:idx] if n in {s[:-5]+"End" for s in routes}]
        failed = names[idx+1:]
        outcomes = [n[:-3]+"Start" for n in ends] + [n[2:-6]+"Start" for n in failed]
        if (names[0] != entry or nodes[0]["task_id"] != nodes[idx]["task_id"]
                or not all(n.startswith("__AutoCollect") for n in failed)
                or sorted(starts) != sorted(routes) or sorted(outcomes) != sorted(routes)):
            return False
        node_frames(run, row, log, {finish, *ends, *failed})
        return True
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, AttributeError, IndexError, StopIteration):
        return False


def independent_cabin_result(root, day, candidate, step, *, shelf_observation=False):
    """A finished cabins job can await visual review without owning unrelated rewards or orders."""
    from endfield_cloud_regions import groups
    from endfield_extra_audit import png, sha, within
    from endfield_cloud_vision import node_frames
    key = navigation.CABINS
    if candidate != attempt_file(root, day, key) or navigation.retry_file(candidate).exists():
        return False
    if not shelf_observation and not separate_reward(step) and step not in {
                    collect.STEP, navigation.MONITORING, "currency-highest", "claim-daily-rewards", "claim-daily-rewards-post-fight", "recover-activity-rewards",
                    "elastic-sell", "elastic-buy", "tail-valleyiv", "tail-wuling",
                    "recycle-valleyiv", "recycle-wuling"} and not (
                        step.startswith("transfer-") and any(step in g for g in groups().values())):
        return False
    try:
        row = definition(candidate)
        if row.get("status") != "awaiting_visual_verification":
            return False
        run = within(row["run"], root / "runs")
        entry, overrides = request(key, catalog("endfield"))
        expected = dict(step=key, game_day=day, controller="CloudWeb", commit=PINS["endfield"][2], entry=entry)
        if (entry != "DijiangRewards" or any(row.get(k) != v for k,v in expected.items())
                or row["request_sha256"] != sha(run / "request.json")
                or definition(run / "request.json") != dict(expected,
                    pipeline_override=overrides | free_cloud_start(checkout("endfield")))):
            return False
        for name in ("before", "after"):
            png({"path": run / (name+".png"), "sha256": row[name+"_sha256"]}, run)
        log = "quick-collect-nodes.jsonl"
        if not row.get("node_traces", {}).get(log):
            return False
        frames = node_frames(run, row, log, {"ControlNexus", "ReceptionRoomMain", "GrowthChamberMain", "MFGCabinMain"})
        return (frames[0][0]["node"] == "ControlNexus" and len(frames) > 1
                and len({event["task_id"] for event, _ in frames}) == 1)
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, AttributeError):
        return False


def prior_attempts(root, day, step, *, shelf_observation=False, tracked_navigation=False):
    # Native PC tasks can overlap multiple cloud phases (in particular daily/maintenance).
    state = root / "state"
    own = active_attempt_file(root, day, step)
    resolved = {attempt_file(root, day, x) for x in navigation.STEPS
                if navigation_reconciled(root, day, x) and (x != step or x in navigation.RETRYABLE)}
    collection = attempt_file(root, day, collect.STEP)
    if navigation.retry_file(collection).exists():
        linked = set()
        current,_ = collect.continuation(root,day,collection,linked=linked)
        if step==collect.STEP or definition(current).get("status")=="visually_verified":
            resolved.update(linked)
    if step != collect.STEP and navigation.retry_file(collection).exists():
        from endfield_cloud_audit import checked_step
        if checked_step(root, day, collect.STEP) == "verified":
            resolved.add(collection)
        elif (step=="dijiang-cabins" and definition(current).get("status")=="visually_verified"
              and definition(current).get("recovery",{}).get("pending_only") is True
              and checked_step(root,day,collect.STEP,receipt=current)=="verified"):
            resolved.add(collection)
    if step != "weekly-rewards":
        from endfield_weekly_recovery import settled
        if settled(root,day,PINS["endfield"][2]):
            resolved.add(attempt_file(root,day,"weekly-rewards"))
            resolved.add(attempt_file(root,day,"weekly-milestone-recovery"))
    if step != "mail-free-attachments":
        from endfield_mail_all import dismissed
        if dismissed(root,day,PINS["endfield"][2]):
            resolved.add(attempt_file(root,day,"mail-free-attachments"))
    if step not in {"signin-mail","signin-dismiss"}:
        from endfield_extras import signin_closed
        if signin_closed(root,day,PINS["endfield"][2]):
            resolved.add(attempt_file(root,day,"signin-mail"))
            resolved.add(attempt_file(root,day,"signin-dismiss"))
    original_cabin = attempt_file(root,day,navigation.CABINS)
    followup = navigation.retry_file(original_cabin)
    cabin = followup if followup.exists() else original_cabin
    if step != navigation.CABINS and cabin.with_suffix(".facilities").is_file():
        from endfield_cloud_audit import checked_step
        if checked_step(root,day,navigation.CABINS,receipt=cabin) == "recorded_limited":
            resolved.add(cabin)
    if step != outposts.STEP:
        parent_trade = attempt_file(root,day,outposts.STEP)
        if navigation.retry_file(parent_trade).exists():
            from endfield_cloud_audit import checked_step
            if checked_step(root, day, outposts.STEP) == "verified":
                resolved.add(parent_trade)
    if step in ("currency-highest", "claim-daily-rewards", "claim-daily-rewards-post-fight", "recover-activity-rewards"):
        from endfield_cloud_audit import checked_step
        for phase in ("elastic-sell", navigation.MONITORING):
            parent = attempt_file(root, day, phase)
            retry = navigation.retry_file(parent)
            if retry.exists():
                outcome = checked_step(root, day, phase)
                if outcome == "verified":
                    resolved.add(parent)
                elif (phase==navigation.MONITORING and outcome=="verified_supervised"
                        and active_attempt_file(root,day,phase)==retry):
                    resolved.update((parent,retry))
    if credit_step(step) or step in ("safe-maintenance","weekly-rewards","signin-mail"):
        from endfield_cloud_audit import checked_step
        monitor = attempt_file(root, day, navigation.MONITORING)
        if monitor.with_suffix(".tracked").is_file() and not navigation.retry_file(monitor).exists():
            proof = navigation.tracked_review(root, monitor, day, PINS["endfield"][2])
            if proof.get("routes") == [navigation.PILLAR] or (
                    step!="safe-maintenance" and proof.get("routes")==list(navigation.INDOOR_RAINBOW)):
                resolved.add(monitor)
        if (navigation.retry_file(monitor).exists() and
                checked_step(root, day, navigation.MONITORING) == "verified"):
            resolved.add(monitor)
    credit_label = reconciled_credit_label(root, day)
    if credit_label:
        resolved.add(credit_label)
    currency_navigation = reconciled_tier_five(root,day)
    if currency_navigation:
        resolved.add(currency_navigation)
    old = []
    for p in state.glob(f"endfield*{day}*"):
        if not p.is_file() or p.name.startswith("endfield-cloud-"):
            continue
        if p.name.startswith(f"endfield-reviewed-{day}-") and reviewed_mail_pair(root,day,p,step):
            continue
        if reviewed_login_gift(root, day, p, step):
            continue
        if p.name.startswith(("endfield-valley-", "endfield-wuling-")):
            from endfield_valley_transfer import read_record
            node = p.name.split(day + "-", 1)[1].split(".", 1)[0]
            record = read_record(p, node, None)
            if record["status"] not in {"manual_transferred_pending", "already_transferred_observed", "blocked_observed"}:
                from endfield_cloud_regions import pack_held_before_input
                if not pack_held_before_input(root,day,node,p,record,step):
                    old.append(p)
            continue
        # The original PC daily/success can cover several distinct cloud steps.
        covered = (p.name.startswith(f"endfield-{day}-daily.") or p.name.startswith(f"endfield-{day}.success.")
                   or f"-{step}." in p.name)
        if covered or not p.name.endswith(".json"):
            old.append(p)
            continue
        from endfield_mxu_basic import native_paths, settled_noncombat_attempt
        # Some v3.3 phases used regional/stock aliases. They still own that
        # exact business operation. Only release unrelated work when its
        # existing summary and task IDs prove a terminal successful run.
        if p in native_paths(root, day, step):
            old.append(p)
            continue
        if settled_noncombat_attempt(root, day, p):
            continue
        link = json.loads(p.read_text("utf-8-sig"))
        if link.get("status") != "verified" or not p.name.startswith("endfield-extras-"):
            old.append(p)
        # A settled extra is checked against its exact scope and budget by checked_extra().
    coordinated = state / f"daily-{day}.json"
    if coordinated.exists():
        item = json.loads(coordinated.read_text("utf-8-sig")).get("games", {}).get("endfield", {})
        if item and item.get("phase", item.get("status")) not in ("pending",):
            old.append(coordinated)
    unresolved = []
    if shelf_observation:
        from endfield_cloud_regions import groups
        if step not in groups()["gifts"]:
            raise ValueError("Only cultural stock observations are supported")
    independent = step != navigation.MONITORING or tracked_navigation
    if step == "currency-highest":
        # The exception applies only to regenerated sanity after a proven clear.
        independent = own.is_file() and checked_step(root,day,step)=="verified"
    for other in state.glob(f"endfield-cloud-{day}-*.attempt.json"):
        if (other in resolved or independent and independent_cabin_result(root, day, other, step, shelf_observation=shelf_observation)
                or independent and independent_field_result(root, day, other, step, shelf_observation=shelf_observation)
                or independent_recycle_failure(root, day, other, step)
                or independent_credit_timeout(root,day,other,step)
                or independent_monitor_failure(root,day,other,step)
                or stockpile.independent_quantity_failure(root, day, other, step)
                or isolated_price_failure(root,day,other,step)
                or separate_reception_timeout(root,day,other,step)):
            continue
        if other != own and json.loads(other.read_text("utf8")).get("status") not in ("visually_verified", "observed"):
            unresolved.append(other)
    return [*old, *unresolved, *([own] if own.exists() else [])]


def shell_exe(src):
    return src / "install/cloud-shell/maaend-cloud.exe"


def shell_command(root, src):
    from project_paths import settings
    cache = root / "cache/endfield-cloud"
    command = [str(shell_exe(src)), "--user-data-dir", str(cache/"WebView2")]
    if settings().get("cloud_desktop") == "verified-rdp":
        # A retained desktop may stop repainting the video while its overlay
        # still changes. Use the same local-only renderer as exploration.
        from endfield_explore_cloud import VIDEO_MIRROR
        render = root / "runs" / ("endfield-cloud-render-"+uuid.uuid4().hex)
        render.mkdir(parents=True)
        script = render/"video-mirror.js"
        script.write_text(VIDEO_MIRROR,encoding="utf8")
        command.extend(["--inject",str(script)])
    return command


def window_pid(hwnd):
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return pid.value


def window(src, *, optional=False):
    from maa.toolkit import Toolkit
    matches = [w for w in Toolkit.find_desktop_windows() if
               w.class_name == "MaaEnd.CloudShell" and w.window_name == "MaaEnd CloudShell"]
    if not matches and optional:
        return None
    if len(matches) != 1:
        raise RuntimeError("Open one MaaEnd CloudShell window")
    hwnd = matches[0].hwnd
    pid = window_pid(hwnd)
    from endfield_mxu_close import snapshot_process
    from gf2_locked import process_session
    if process_session(pid) != process_session(os.getpid()):
        raise RuntimeError("CloudShell belongs to another Windows session")
    proc = snapshot_process(pid, "maaend-cloud.exe")
    exe = Path(proc["path"]).resolve()
    allowed = (shell_exe(src), src / "CloudShell/build-vs/bin/RelWithDebInfo/maaend-cloud.exe")
    if exe not in allowed:
        raise RuntimeError("CloudShell does not belong to this source build")
    return hwnd


def wait_launch_frame(root, src, *, clock=time.monotonic, sleep=time.sleep, seconds=30):
    """Wait for real pixels on the exact source-build window before any input."""
    from scheduled_window_probe import check_window

    deadline = clock() + seconds
    while clock() < deadline and not (root / "STOP").exists():
        hwnd = window(src, optional=True)
        if hwnd:
            pid = window_pid(hwnd)
            try:
                visible = bool(pid and check_window("endfield", pid))
            except subprocess.TimeoutExpired:
                visible = False
            if (visible and clock() < deadline and window(src, optional=True) == hwnd
                    and window_pid(hwnd) == pid and not (root / "STOP").exists()):
                return hwnd, pid
        sleep(.5)
    if (root / "STOP").exists():
        raise RuntimeError("STOP prevents CloudWeb game entry")
    raise RuntimeError("CloudShell did not provide a verifiable client frame; no game-entry input sent")


def controller(src, *, expected_window=None):
    from maa.controller import Win32Controller
    from maa.define import MaaWin32InputMethodEnum as Input, MaaWin32ScreencapMethodEnum as Capture
    hwnd = window(src)
    if expected_window is not None and (hwnd, window_pid(hwnd)) != expected_window:
        raise RuntimeError("CloudShell changed after the game-entry frame check")
    ctl = Win32Controller(hwnd, Capture.PrintWindow, Input.PostMessage, Input.PostMessage)
    if not ctl.post_connection().wait().succeeded:
        raise RuntimeError("CloudWeb connection failed")
    return ctl


def capture(ctl, path):
    from PIL import Image
    if not ctl.post_screencap().wait().succeeded:
        raise RuntimeError("CloudWeb capture failed")
    frame = ctl.cached_image
    if frame is None or frame.shape[:2] != (720, 1280):
        raise ValueError("Expected 1280x720 CloudWeb client area")
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(frame[:, :, :3][:, :, ::-1]).save(path)
    return path


def attach_task_evidence(tasker, ctl, run, stack, step):
    """Capture transient reward and sale screens for the operator to verify."""
    from maa.context import ContextEventSink
    from maa.event_sink import NotificationType
    from PIL import Image

    recycle = step in {"recycle-valleyiv", "recycle-wuling"}
    tail = step.startswith("tail-")
    filename = ("tail-nodes.jsonl" if tail else "recycle-nodes.jsonl" if recycle else
                "sell-nodes.jsonl" if step == "elastic-sell" else "quick-collect-nodes.jsonl")
    if step in {"elastic-buy", navigation.MONITORING, rebuilding.STEP, outposts.STEP} or step.startswith("gift-"):
        filename = "regional-nodes.jsonl"
    if step == collect.STEP:
        filename = "auto-collect-nodes.jsonl"
    trace = stack.enter_context((run / filename).open("x", encoding="utf8"))
    prefix = "AutoSell" if step == "elastic-sell" else "DijiangRewardsFastCollect"
    frames = {"AutoSellScanValleyIVSwitchTabSuccess", "AutoSellScanWulingSwitchTabSuccess",
              "AutoSellSellGoodsEmpty", "AutoSellFriendsPricesOpenSuccess", "AutoSellFriendsPricesUnExpected",
              "AutoSellLocalPriceUnExpected", "AutoSellSellPageTotalFits", "AutoSellFriendsPricesExpectedBuyClick",
              "AutoSellSlideNoRoom", "SceneNoticeRewardsConfirm"}

    if step == "dijiang-cabins":
        prefix = ("RecoveryEmotion", "ReceptionRoom", "MFGCabin", "GrowthChamber")
        frames = {"ReceptionRoomSendCluesClueCollectionFull", "ControlNexus", "RecoveryEmotionMain", "ReceptionRoomMain", "MFGCabinMain",
                  "GrowthChamberMain", "RecoveryEmotionSelectCurrentOperator", "DijiangRewardsEnd"}
    if step == outposts.STEP:
        prefix, frames = outposts.PREFIX, outposts.FRAMES
    if step == rebuilding.STEP:
        prefix = rebuilding.PREFIX
        frames = {"ExclusionZoneRebuildingClaim", "ExclusionZoneRebuildingEmpty",
                  "ExclusionZoneRebuildingConstructionStage", "SceneNoticeRewardsConfirmClick"}
    if step == "elastic-buy":
        prefix = "AutoStockpile"
        frames = {"AutoStockpileGetQuota", "AutoStockpileGetQuotaAddition", "AutoStockpileCheckBuy", "AutoStockpileCheckQuota", "AutoStockpileBuy",
                  "AutoStockpileCheckBuyResult","AutoStockpileCancelBuy","AutoStockpileReconcileDecision"}
    if step.startswith("gift-"):
        prefix = ("AutoStock", "DotGift")
        frames = {"AutoStockBuyItemValleyIVTaskCultural","AutoStockStapleQuantityControl",
                  "AutoStockStapleQuantityControlConfirmBuy","DotGiftReceipt"}
    if step == navigation.MONITORING:
        prefix = ("EnvironmentMonitoring", "DotMonitor", navigation.PILLAR, *navigation.MONITOR_ROUTES, *navigation.ROTATING_TELEPORTS, *navigation.DEPOT_WATERFALL, *navigation.JADE_PILLAR, *navigation.CISTERN_PEACH, *navigation.INDOOR_RAINBOW)
        frames = {navigation.PILLAR+"Failed", "EnvironmentMonitoringInOutskirtsMonitoringTerminal",
                  "EnvironmentMonitoringInMarkerStoneMonitoringTerminal", "EnvironmentMonitoringTerminalFinish",
                  *(k for k in navigation.monitoring_patch() if k.startswith("DotMonitor")),
                  *(r+"Failed" for r in navigation.MONITOR_ROUTES + navigation.ROTATING_TELEPORTS + navigation.DEPOT_WATERFALL + navigation.JADE_PILLAR + navigation.CISTERN_PEACH + navigation.INDOOR_RAINBOW),
                  *(r+"TakePhoto" for r in navigation.JADE_PILLAR + navigation.CISTERN_PEACH + navigation.INDOOR_RAINBOW)}
    if tail:
        prefix = "ClaimDeliveryJobs"
        frames = {"ClaimDeliveryJobsClaimButton", "SceneNoticeRewardsConfirm", "SceneNoticeRewardsConfirmClick"}
    if recycle:
        prefix = "ResourceRecycle"
        frames = {"ResourceRecycleClickCollectBtn", "ResourceRecycleConfirm"}
    if step == "safe-maintenance":
        frames = {"__ScenePrivateCloudWebStartGame", "__ScenePrivateCloudWebEnterGameSuccess", "ControlNexus",
                  "DijiangRewardsFastCollectProduction", "DijiangRewardsFastCollectProductionSuccess",
                  "DijiangRewardsFastCollectClues", "DijiangRewardsFastCollectCluesSuccess",
                  "DijiangRewardsFastCollectAddItemData", "SceneNoticeRewardsConfirmClick"}

    if step == collect.STEP:
        prefix = ("AutoCollect", "__AutoCollect")
        frames = {"AutoCollectFinish"}
    if step in ("claim-daily-rewards", "claim-daily-rewards-post-fight"):
        prefix = "DailyTask"
        frames = {"DailyTaskClaimSingleReward", "DailyTaskClaimActivityRewards", "SceneNoticeRewardsConfirmClick", "DailyTaskComplete"}

    class TaskEvidence(ContextEventSink):
        def on_node_recognition(self, context, noti_type, detail):
            if noti_type != NotificationType.Succeeded or not (detail.name.startswith(prefix) or detail.name in frames):
                return
            row = {"at": time.time(), "node": detail.name, "task_id": detail.task_id, "reco_id": detail.reco_id}
            if detail.name in frames or (step == collect.STEP and detail.name.endswith(("1End","2End","3End","Failed"))):
                try:
                    frame = ctl.cached_image
                    if frame is not None and frame.shape[:2] == (720, 1280):
                        path = run / f"{detail.reco_id}-{detail.name}.png"
                        Image.fromarray(frame[:, :, :3][:, :, ::-1]).save(path)
                        row["screen"] = path.name
                        row["sha256"] = navigation.digest(path)
                except (OSError, RuntimeError, ValueError) as exc:
                    row["capture_error"] = str(exc)
            trace.write(json.dumps(row) + "\n")
            trace.flush()

    sink = TaskEvidence()
    sink_id = tasker.add_context_sink(sink)
    if sink_id is None:
        raise RuntimeError("Could not attach task evidence recorder")
    stack.callback(tasker.remove_context_sink, sink_id)


def cleanup_agent(client, proc):
    try:
        client.disconnect()
    finally:
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=10)


def checked_extra(root, step, review, *, resume_credit=None, resume_recycle=False):
    from endfield_extras import attempted, preflight_budget
    if not review:
        raise ValueError("This scope requires its existing structured --review JSON")
    plan, _, _ = cloud_extra_request(step, review)
    attempted(plan, root)
    history = []
    if credit_step(step):
        current = current_credit_review(root, plan["game_day"])
        active = definition(current) if current.exists() else None
    for record in cloud_attempts(root, plan["game_day"], independent_of="regional-tickets" if resume_recycle else step):
        if (record.get("step") == navigation.CREDIT_NOOP
                and record.get("status") == "awaiting_visual_verification"
                and navigation_reconciled(root, plan["game_day"], navigation.CREDIT_NOOP)):
            original = json.loads(attempt_file(root, plan["game_day"], navigation.CREDIT_NOOP).read_text("utf8"))
            if record == original:
                continue
        label_failure = reconciled_credit_label(root, plan["game_day"])
        if label_failure and record == json.loads(label_failure.read_text("utf8")):
            continue
        if "extra" in record:
            if record["status"] not in ("visually_verified", "observed"):
                raise ValueError("A prior cloud transaction is unresolved")
            if credit_step(step) and record.get("step") == "credit-review":
                if record != active:
                    prior_cycle = record["extra"]["review"]["shelf_cycle"]
                    refresh = attempt_file(root, plan["game_day"], f"credit-refresh-{prior_cycle}")
                    if (record["extra"]["outcome"] != "refresh_unaffordable" or not refresh.exists()
                            or not definition(refresh)["extra"]["review"].get("resume_review_sha256")):
                        raise ValueError("Unlinked prior credit review")
                    continue
                old = record["extra"]
                if (plan["phase"] == "credit-refresh" and old["outcome"] == "refresh_unaffordable"
                        and old["review"]["shelf_cycle"] == plan["cycle"]
                        and resume_credit == review.get("resume_review_sha256") == navigation.digest(current)
                        and review.get("price") == old["review"]["next_refresh_price"]
                        and old["review"]["balance"] < review["price"] <= review["balance"]):
                    continue
            history.append(record["extra"])
    if plan["phase"] == "credit-buy" and ("-slot" in step or review.get("screen") == "shelf"):
        from endfield_cloud_shopping import checked_card_step
        original = review.get("card_roi")
        if "original_card_roi" in review:
            from endfield_cloud_shopping import original_card, native_shelf
            from endfield_mxu_basic import digest
            old = review["previous_shelf"]
            past = [row for row in cloud_attempts(root, plan["game_day"]) if row.get("extra",{}).get("cycle") == plan["cycle"]
                    and row["extra"].get("outcome") == "purchased" and row["extra"]["phase"] == "credit-buy"]
            if (len(past)!=1 or past[0]["verification_evidence"] != old or
                    digest(Path(old["path"])) != old["sha256"] or
                    digest(Path(review["evidence"]["path"])) != review["evidence"]["sha256"]):
                raise ValueError("Card mapping requires one settled same-shelf purchase")
            src = checkout("endfield")
            _, before = native_shelf(root,src,saved_screen=Path(old["path"]))
            _, live = native_shelf(root,src,saved_screen=Path(review["evidence"]["path"]))
            offers = [o for o in live["cards"] if o.get("card_roi") == original and o.get("unit")==plan["unit"]]
            if (len(offers) != 1 or offers[0]["price"] != review["price"] or
                    original_card(before, live, offers[0]) != review["original_card_roi"]):
                raise ValueError("Cannot bind the original unsold card")
            original = review["original_card_roi"]
        if (review.get("screen") != "shelf" or review.get("outcome") or
                checked_card_step(plan["unit"], plan["cycle"], original, history) != step):
            raise ValueError("Credit receipt must match the exact available shelf slot")
    cost = preflight_budget(plan, review, root, cloud_records=history, cloud_policy=True)
    return {key: plan[key] for key in ("phase", "region", "unit", "cycle")} | {"review": review, "reserved_cost": cost}


def valley_recovery_receipt(root, day, prior):
    """Resume only the proven empty-animation miss; never replay a region that traded."""
    from endfield_mxu_basic import digest
    original = attempt_file(root, day, "elastic-sell")
    if prior != [original]:
        raise ValueError("Recovery requires the original attempt and no other unresolved scope")
    r = json.loads(original.read_text("utf8"))
    if (r.get("status"), r.get("step"), r.get("game_day"), r.get("controller"), r.get("commit")) != (
            "awaiting_visual_verification", "elastic-sell", day, "CloudWeb", PINS["endfield"][2]):
        raise ValueError("Original sell attempt is not terminal and reviewable")
    directory = Path(r["run"]).resolve(strict=True)
    directory.relative_to((root / "runs").resolve(strict=True))
    for key, filename in (("before_sha256", "before.png"), ("after_sha256", "after.png"), ("request_sha256", "request.json")):
        if digest(directory / filename) != r.get(key):
            raise ValueError("Original sell evidence changed")
    trace = directory / "sell-nodes.jsonl"
    names = [json.loads(line)["node"] for line in trace.read_text("utf8").splitlines()]
    split = names.index("AutoSellScanWulingMain")
    before = names[:split]
    if (not before or before[0] != "AutoSellMain" or before[-2:] != ["AutoSellScanRegionNull", "AutoSellExecuteValleyIVMain"]
            or any(n not in {"AutoSellMain", "AutoSellScanValleyIVMain", "AutoSellScanValleyIVSwitchTab",
                             "AutoSellScanValleyIVSwitchTabSuccess", "AutoSellScanValleyIVClearCap",
                             "AutoSellScanValleyIVTicketCap", "AutoSellScanRegionNull", "AutoSellExecuteValleyIVMain"} for n in before)
            or "AutoSellScanValleyIVSwitchTabSuccess" not in before or before.count("AutoSellExecuteValleyIVMain") != 1
            or names[-2:] != ["AutoSellTicketWulingOverflow", "AutoSellFinish"]
            or "AutoSellFriendsPricesExpectedBuyClick" in names):
        raise ValueError("Trace does not prove a Valley pre-trade miss followed by a Wuling threshold stop")
    receipt = directory / "valley-scan-recovery.json"
    origin = {"original_request_sha256": r["request_sha256"], "original_trace_sha256": digest(trace)}
    if receipt.exists():
        # An earlier Valley-only scan proved the native color-count threshold misses
        # every fully rendered card. Continue only after a terminal, pre-trade failure
        # of that specific old graph, never after a price or sell action.
        first = json.loads(receipt.read_text("utf8"))
        if (first.get("status"), first.get("game_day"), first.get("step"), first.get("recovery")) != (
                "failed", day, "elastic-sell", origin):
            raise ValueError("Previous Valley recovery is not the proven pre-trade failure")
        folder = Path(first["run"]).resolve(strict=True)
        folder.relative_to((root / "runs").resolve(strict=True))
        for name in ("request", "before", "after"):
            if digest(folder / (name + (".json" if name == "request" else ".png"))) != first[name+"_sha256"]:
                raise ValueError("Valley scan evidence changed")
        previous = json.loads((folder / "request.json").read_text("utf8"))["pipeline_override"]
        stages = [json.loads(line)["node"] for line in (folder / "sell-nodes.jsonl").read_text("utf8").splitlines()]
        if ("AutoSellStockRedistributionItemGreenLineRecognition" in previous or
            previous.get("AutoSellScanRegionNull") != {"enabled": False} or
            stages != ["AutoSellMain", "AutoSellScanValleyIVMain", "AutoSellScanValleyIVSwitchTab",
                       "AutoSellScanValleyIVSwitchTabSuccess", "AutoSellScanValleyIVClearCap", "AutoSellScanValleyIVTicketCap"]):
            raise ValueError("The failed Valley scan could not be isolated before item execution")
        origin["previous_scan_sha256"] = digest(receipt)
        receipt = directory / "valley-card-recognition-recovery.json"
        if receipt.exists():
            price = json.loads(receipt.read_text("utf8"))
            if (price.get("status"), price.get("game_day"), price.get("recovery"), price.get("step")) != (
                    "failed", day, origin, "elastic-sell"):
                raise ValueError("Card-recognition run did not stop at a safe pre-trade checkpoint")
            price_run = Path(price["run"]).resolve(strict=True)
            price_run.relative_to((root / "runs").resolve(strict=True))
            for key, name in (("request_sha256","request.json"),("before_sha256","before.png"),("after_sha256","after.png")):
                if digest(price_run / name) != price[key]:
                    raise ValueError("Changed price checkpoint evidence")
            trace = [json.loads(line)["node"] for line in (price_run / "sell-nodes.jsonl").read_text("utf8").splitlines()]
            if (trace[-3:] != ["AutoSellFriendsPricesOpenSuccess", "AutoSellFriendsPriceRecognition", "AutoSellFriendsPricesExpected"]
                    or "AutoSellFriendsPricesExpectedGoToConfirm" not in trace or "AutoSellScanValleyIVSave" not in trace
                    or any(n in trace for n in ("AutoSellFriendsPricesExpectedBuy","AutoSellFriendsPricesExpectedBuyClick",
                                               "AutoSellSellPageTicketBalance", "AutoSellExecuteWulingMain"))):
                raise ValueError("Current-friend price miss is not positively isolated before selling")
            origin["previous_price_sha256"] = digest(receipt)
            receipt = directory / "valley-current-price-recovery.json"
            if receipt.exists():
                raise ValueError("Price checkpoint already attempted")
    return receipt, origin


def reviewed_sale(root, day, prior, fields):
    """Finish a pre-trade slider skip on the currently reviewed single-item form."""
    from endfield_extra_audit import within, sha
    from endfield_extras import cloud_sell_recovery_proofs
    from endfield_mxu_basic import daily_policy
    parent = attempt_file(root, day, "elastic-sell")
    if prior != [parent] or not fields:
        raise ValueError("Single-form settlement requires the original daily sell attempt")
    original = json.loads(parent.read_text("utf8"))
    if original["status"] != "awaiting_visual_verification":
        raise ValueError("Sell receipt is not reviewable")
    run = within(original["run"], root / "runs")
    recoveries = cloud_sell_recovery_proofs(run, root)
    result = json.loads(Path(recoveries[-1]["path"]).read_text("utf8")) if recoveries else original
    last = within(result["run"], root / "runs")
    trace = [json.loads(line)["node"] for line in (last/"sell-nodes.jsonl").read_text("utf8").splitlines()]
    if (trace[-1:] != ["AutoSellFinish"] or trace.count("AutoSellSlideSkip") != 1
            or "AutoSellFriendsPricesExpectedBuy" not in trace or "AutoSellFriendsPricesExpectedBuyClick" in trace):
        raise ValueError("Need an isolated pre-trade skip, with no prior sale")
    params = daily_policy()["native"]["elastic-sell"]["pipeline_override"]
    band, item = fields["price_band"], fields["item"]
    price, stock, balance, cap, quantity = [fields[k] for k in ("unit_price","stock","balance","cap","quantity")]
    if (fields.get("region") != "valleyiv" or not isinstance(item,str) or not item.strip()
            or band not in ("moderate","large","massive") or not all(type(v) is int for v in (price,stock,balance,cap,quantity))
            or price < params["AutoSellExecuteValleyIVMain"]["custom_action_param"][band+"_price"]
            or stock <= 0 or not 0 <= balance < cap):
        raise ValueError("Invalid Valley price, stock or wallet")
    limit = params["AutoSellFriendsPricesExpectedBuySlide"]["attach"]["TargetQuantity"]
    candidates = [min(stock, limit)] + [(stock*p+50)//100 for p in (90,80,70,60,50,40,30,20,10,5,1)] + [1]
    expected = next((n for n in candidates if 0 < n <= limit and balance+n*price <= cap), 0)
    if quantity != expected or quantity <= 0:
        raise ValueError("Selected quantity does not match the reviewed stock/headroom policy")
    def exact(roi, value):
        return {"recognition":"OCR", "roi":roi, "expected":["^"+re.escape(str(value))+"$"], "only_rec":True}
    button = "AutoSellFriendsPricesExpectedBuyClick"
    entry = "CloudSellReviewedOnce"
    overrides = {entry: {"next":[button], "timeout":3000}, button: {"max_hit":1, "next":[], "box_index":0,
                 "all_of":["YellowConfirmButtonType2", exact([480,182,131,26],item),
                           exact([1025,239,72,23],price),exact([370,510,78,35],quantity),
                           exact([963,510,92,32],quantity*price),exact([1102,13,96,34],balance)]}}
    link = run/"reviewed-form-sale.json"
    if link.exists():
        raise ValueError("The supervised form already has a submission record")
    return link, {"form":fields,"source_request_sha256":sha(last/"request.json")}, entry, overrides


def bind_source_tasker(src, root, run, profile, stack, *, use_agents=True, expected_window=None, agent_timeout=10000):
    from maa.agent_client import AgentClient
    from maa.resource import Resource
    from maa.tasker import Tasker
    ctl = controller(src, expected_window=expected_window) if expected_window else controller(src)
    manifest = definition(src / "assets/interface.json")
    region = next(r for r in manifest["resource"] if r["name"] == "官服")
    res = Resource()
    for folder in region["path"] + profile["attach_resource_path"]:
        if not res.post_bundle(src / "assets" / folder).wait().succeeded:
            raise RuntimeError("CloudWeb resource load failed: " + folder)
    if use_agents:
        env = dict(os.environ, PI_VERSION=PINS["endfield"][1], PI_CONTROLLER=json.dumps(profile),
                   PI_RESOURCE=json.dumps(region, ensure_ascii=False), PI_CLIENT_LANGUAGE="zh_cn",
                   PI_USER_DATA_DIR=str(root / "cache/endfield-cloud"),
                   MAAFW_BINARY_PATH=str(src / "deps/bin"))
        env["PATH"] = str(src / "deps/bin") + os.pathsep + env.get("PATH", "")
        for agent in manifest["agent"]:
            client = AgentClient()
            if not client.bind(res) or not client.set_timeout(agent_timeout):
                raise RuntimeError("Could not bind the upstream agent")
            binary = src / "install" / (agent["child_exec"] + ".exe")
            log = stack.enter_context((run / (binary.stem + ".log")).open("wb"))
            proc = subprocess.Popen([str(binary), *agent.get("child_args", []), client.identifier],
                                    cwd=src / "install", env=env, stdout=log, stderr=log)
            stack.callback(cleanup_agent, client, proc)
            if not client.connect():
                raise RuntimeError("Source agent failed to connect: " + binary.name)
    tasker = Tasker()
    if not tasker.bind(res, ctl) or not tasker.inited:
        raise RuntimeError("CloudWeb tasker binding failed")
    return ctl, res, tasker


INSPECTION_ENTRIES = {
    **REGIONAL_PAGES,
    "world": "SceneAnyEnterWorld",
    "collect-world": "SceneAnyEnterWorld",
    "friends": "SceneEnterMenuFriendsList",
    "daily-orders": "SceneEnterMenuOperationalManualDaily",
    "mail": "DailyEmailStart",
    "signin": "DailyEmailStart",
    "valley-cultural": "SceneEnterMenuRegionalDevelopmentValleyIVStockRedistribution",
    "weekly": "DailyEventStart",
    "pass": "SceneEnterMenuProtocolPass",
    "pass-tasks": "SceneEnterMenuProtocolPass",
    "cabin-overview": "SceneEnterMenuDijiangControlNexus",
    "valley-hub": "SceneEnterWorldValleyIVTheHubHubBase",
    "wuling-depot": "SceneEnterWorldWulingWulingCityFieldLogisticsDepotWest",
    "stock-valley": "SceneEnterMenuBackpackWithDepotValleyIVProduct",
    "stock-wuling": "SceneEnterMenuBackpackWithDepotWulingProduct",
    "credit": "CreditShoppingMain",
    "map": "SceneEnterMapAny",
    "currency-tier": "ProtocolSpaceSchedule",
    "weekly-tier": "ProtocolSpaceSchedule",
    "tickets-valley": "SceneEnterMenuRegionalDevelopmentValleyIVStockRedistribution",
    "tickets-wuling": "SceneEnterMenuRegionalDevelopmentWulingStockRedistribution",
    "outskirts": "EnvironmentMonitoringGoToOutskirtsMonitoringTerminal",
    "marker-stone": "EnvironmentMonitoringGoToMarkerStoneMonitoringTerminal",
}


def free_cloud_start(src):
    """Let the official start-button node run only alongside a positive free balance or an active pass."""
    login = definition(src / "assets/resource_cloud_web/pipeline/SceneManager/SceneCloudWebLogin.json")
    node = "__ScenePrivateCloudWebStartGame"
    button = login[node]
    portal = "__ScenePrivateCloudWebLogin"
    saving = "CloudPreviousSessionSaving"
    return {
        node: {"recognition":"And","all_of":[
            {k:button[k] for k in ("recognition","roi","expected")},
            {"recognition":"OCR","roi":[775,346,415,207],
             "expected":["正在使用畅玩卡", r"免费时长\s*[1-9]\d*\s*分钟"]}], "box_index":0},
        # The service explicitly says the last session is saving and to retry
        # later. Only acknowledge that exact notice, then recheck the portal.
        portal: {"any_of":[saving,*login[portal]["any_of"]],
                 "next":["[JumpBack]"+saving,*login[portal]["next"]]},
        saving: {"recognition":"And","all_of":[
            {"recognition":"OCR","roi":[475,310,330,77],"expected":["上次游戏的数据.*处理中"]},
            {"recognition":"OCR","roi":[490,391,292,52],"expected":["^知道了$"]}],
            "box_index":1,"action":"Click","post_delay":15000,"max_hit":2},
    }


def queue_reconnect(overrides):
    # This is only installed in the login navigation job. Never resume a
    # transaction on an unexplained disconnect or click the adjacent Exit.
    portal = overrides.get("__ScenePrivateCloudWebLogin")
    if not portal:
        return
    name = "CloudReconnectQueue"
    overrides[name] = {
        "recognition":"And", "all_of":[
            {"recognition":"OCR","roi":[485,326,312,50],"expected":["^连接服务器超时$"]},
            {"recognition":"OCR","roi":[487,376,154,52],"expected":["^退出游戏$"]},
            {"recognition":"OCR","roi":[645,376,152,52],"expected":["^重试连接$"]}],
        "box_index":2, "action":"Click", "post_delay":3000, "max_hit":1,
    }
    portal["any_of"].insert(0, name)
    portal["next"].insert(0, "[JumpBack]"+name)


def weekly_navigation():
    # Do not follow DailyEvent's generic red-dot / claim chain.
    return {"DailyEventEnterMenu":{"next":["DotWeeklyTab","[JumpBack]DailyEventSwipe"]},
            "DailyEventSwipe":{"max_hit":1,"next":[]},
            "DotWeeklyTab":{"recognition":"And","all_of":["InEventCenter",
                {"recognition":"OCR","roi":[13,124,228,494],"expected":["^每周事务$"]}],
                "box_index":1,"action":"Click","max_hit":1,"post_delay":1600,"next":[],"on_error":[]}}


def inspect_page(root, src, page, review=None, *, expected_window=None, preview_day=None):
    """Use a navigation entry ending at the requested page, without invoking its daily task."""
    from endfield_mxu_basic import match_review
    run = root / "runs" / ("endfield-cloud-view-" + uuid.uuid4().hex)
    run.mkdir(parents=True)
    ticket_page = page in {"tickets-valley", "tickets-wuling","valley-cultural"}
    panels={"signin","valley-cultural","recycle-valley","recycle-wuling","pass-tasks"}
    depot_page = page in {"stock-valley","stock-wuling"}
    if (ticket_page or page in panels or page=="weekly" or depot_page) and expected_window is None:
        hwnd = window(src)
        expected_window = (hwnd, window_pid(hwnd))
    with ExitStack() as stack:
        options = {"expected_window": expected_window} if expected_window else {}
        ctl, res, tasker = bind_source_tasker(src,root,run,catalog("endfield")["controller"],stack,**options)
        before = capture(ctl, run / "before.png")
        if review is not None:
            # Tier inspection stops at selection. Combat still matches the full reviewed frame.
            if depot_page or page in {"weekly", "signin"}:
                from endfield_cloud_regions import match_depot_navigation
                match_depot_navigation(before, review)
            elif page in REGIONAL_PAGES or page in ("outskirts", "marker-stone","valley-cultural","currency-tier","weekly-tier"):
                match_regional_navigation(before, review)
            else:
                match_review(before, review)
        entry = INSPECTION_ENTRIES[page]
        if entry not in res.node_list:
            raise ValueError("Missing source navigation entry: " + entry)
        overrides = free_cloud_start(src)
        overrides.update(inspection_overrides(page))
        if page=="cabin-overview":
            overrides.update(navigation.teleport_patch())
            overrides["__ScenePrivateAnyExit"]={"max_hit":6}
        if page == "collect-world":
            overrides.update(collect.leave_bag())
        if page=="weekly":
            overrides.update(weekly_navigation())
        if page in ("recycle-valley","recycle-wuling"):
            from endfield_cloud_regions import recycle_navigation
            overrides.update(recycle_navigation(page))
        if page in REGIONAL_PAGES or page in ("outskirts", "marker-stone","valley-cultural"):
            from endfield_cloud_regions import region_switch_patch
            overrides.update(region_switch_patch())
        if page == "world":
            if expected_window:
                queue_reconnect(overrides)
            # Opening a session may handle the portal/title/loading flow. Do not
            # use the generic exit-battle/skip-story branches on an existing game.
            overrides[entry] = {"next":["__ScenePrivateAnyEnterWorldSuccess",
                "[JumpBack]__ScenePrivateCloudWebLogin","[JumpBack]__ScenePrivateLogin",
                "[JumpBack]__ScenePrivateLoginMonthlyPassConfirm","[JumpBack]SceneWaitLoadingExit",
                "[JumpBack]__ScenePrivateWhiteScreen1"]}
        if page in ("currency-tier", "weekly-tier"):
            entry, choices = request("currency-highest",catalog("endfield"))
            if page == "weekly-tier":
                choices.update(inventory_overrides(highest_currency=True, weekly_day=preview_day or game_day()))
            overrides.update(choices)
            selected = overrides["ProtocolSpaceLevelChoose"]
            overrides["ProtocolSpaceLevelChoose"] = {**selected,"next":[]}
        if page == "credit":
            # Use only the official shop tab navigation; never claim or buy during inspection.
            overrides["CreditShoppingInShop"] = {"next": []}
        if page in ("mail","signin"):
            overrides["DailyEmailAlreadyInEmail"] = {"next": []}
            overrides["DailyEmailNoUnreadMessage"] = {"enabled": False}
        watch = None
        def navigate(node, pipeline, timeout):
            if (root / "STOP").exists():
                raise RuntimeError("STOP prevents navigation")
            if expected_window:
                hwnd = window(src)
                if (hwnd, window_pid(hwnd)) != expected_window:
                    raise RuntimeError("CloudShell changed before navigation")
            job = tasker.post_task(node, pipeline)
            try:
                started = next_check = time.monotonic()
                while not job.done:
                    now = time.monotonic()
                    if (root / "STOP").exists():
                        raise RuntimeError("STOP prevents navigation")
                    if watch:
                        watch.check(now)
                    elif now > started + timeout:
                        raise RuntimeError("Source navigation stopped or timed out")
                    if expected_window and now >= next_check:
                        hwnd = window(src)
                        if (hwnd, window_pid(hwnd)) != expected_window:
                            raise RuntimeError("CloudShell changed during navigation")
                        if watch:
                            atomic_json(run / "launch-status.json", watch.status(now))
                        next_check = now + 3
                    time.sleep(.2)
            finally:
                if not job.done:
                    tasker.post_stop().wait()
            return job.succeeded

        if expected_window:
            from PIL import Image
            with Image.open(before) as screen:
                if not any(high - low >= 8 for low, high in screen.convert("RGB").getextrema()):
                    raise RuntimeError("CloudShell capture became blank; no game-entry input sent")

        if page == "world" and expected_window:
            from maa.context import ContextEventSink
            from maa.event_sink import NotificationType

            if "__ScenePrivateCloudWebLogin" in overrides:
                configure_login(overrides, definition(src / "assets/resource/pipeline/SceneManager/SceneLogin.json"))
                overrides[entry]["next"][:0] = ["CloudAuthenticationExpired", "CloudIdleSessionEnded"]
            watch = LaunchWatch(time.monotonic())

            class QueueObserver(ContextEventSink):
                def on_node_recognition(self, context, noti_type, detail):
                    if noti_type == NotificationType.Succeeded:
                        watch.observe(detail.name, time.monotonic())

            sink = QueueObserver()
            handle = tasker.add_context_sink(sink)
            if handle is None:
                raise RuntimeError("Could not observe the cloud queue")
            stack.callback(tasker.remove_context_sink, handle)

        try:
            reached = navigate(entry, overrides, 180)
            if watch:
                watch.check(time.monotonic())
                hwnd = window(src)
                if (hwnd, window_pid(hwnd)) != expected_window:
                    raise RuntimeError("CloudShell changed on game entry")
                if not reached or watch.phase != "world":
                    raise RuntimeError("Cloud world not confirmed during " + watch.phase)
        except RuntimeError as exc:
            if watch and not watch.reason:
                watch.reason = str(exc)
            raise
        finally:
            if watch:
                atomic_json(run / "launch-status.json", watch.status(time.monotonic()))
        if not reached and ticket_page:
            from endfield_cloud_regions import leave_ticket_menu
            capture(ctl, run / "stalled.png")
            node, back = leave_ticket_menu()
            if navigate(node, back, 12):
                reached = navigate(entry, overrides, 180)
        if reached and page in panels:
            from daily_vision import Frame
            from endfield_coverage import panel_action
            first=Frame(capture(ctl,run/"panel.png").read_bytes(),"endfield")
            action=panel_action(page,first)
            if action:
                reached=navigate("DotFindPanel",{"DotFindPanel":{"next":["DotOpenPanel"],"timeout":2500,
                                 "on_error":[]},"DotOpenPanel":action},12)
        screen = capture(ctl, run / "after.png")
        if reached and page in ("signin","valley-cultural"):
            from endfield_coverage import signin_mail,gift_shelf
            target=Frame(screen.read_bytes(),"endfield")
            if page=="signin":
                import datetime as dt
                if game_day(dt.datetime.fromisoformat(signin_mail(target)["issued"]))!=game_day():
                    raise ValueError("Wrong sign-in day")
            else:
                gift_shelf(target)
        if reached and page=="weekly":
            from daily_vision import Frame
            from endfield_coverage import weekly
            weekly(Frame(screen.read_bytes(),"endfield"))
        if reached and page in {"mail","signin","valley-cultural","pass","pass-tasks","daily-orders","outskirts","marker-stone","weekly"}:
            day = game_day()
            atomic_json(root / "evidence" / f"endfield-inspect-{day}-{page}-{run.name}.json", {
                "page": page, "entry": entry, "game_day": day, "controller": "CloudWeb",
                "commit": PINS["endfield"][2], "sha256": navigation.digest(screen), "path":str(screen)})
        return {"status":"page_reached" if reached else "failed","entry":entry,
                "screen":str(screen),"daily_task_submitted":False}


def currency_prior(root, day, prior):
    """A settled same-day currency task is history, not a lock on regenerated sanity."""
    from endfield_cloud_audit import checked_step
    from endfield_mxu_basic import digest
    base = attempt_file(root, day, "currency-highest")
    blockers = []
    for item in prior:
        if item == base:
            if checked_step(root, day, "currency-highest") == "verified":
                continue
        elif item == attempt_file(root, day, "dijiang-cabins"):
            data = definition(item)
            # A terminal cabin-collection failure cannot spend sanity. Keep its receipt
            # and leave it unresolved for every other gameplay step.
            if (data.get("status"), data.get("step"), data.get("entry"), data.get("game_day"),
                    data.get("controller"), data.get("commit")) == (
                    "failed", "dijiang-cabins", "DijiangRewards", day, "CloudWeb", PINS["endfield"][2]):
                run = Path(data["run"]).resolve(strict=True)
                if run.is_relative_to((root / "runs").resolve()) and all(
                        digest(run / name) == data.get(key) for name, key in
                        (("before.png", "before_sha256"), ("after.png", "after_sha256"),
                         ("request.json", "request_sha256"))):
                    continue
        blockers.append(item)
    # Verified supplemental receipts must also pass the same artifact checks.
    for item in (root / "state").glob(f"endfield-cloud-{day}-currency-highest-repeat-*.attempt.json"):
        if item not in blockers and checked_step(root, day, "currency-highest", receipt=item) != "verified":
            blockers.append(item)
    return blockers


def run_task(root, src, step, review, transaction=None, *, recover_valley=False, finish_form=False, resume_price=False,
             currency_batch=None, resume_monitoring=False, finish_monitor_maps=False, resume_tracked=False,
             resume_credit=None, resume_stock=False, resume_recycle=False, resume_collect=False):
    from endfield_mxu_basic import digest, match_review
    index = catalog("endfield")
    entry, overrides = request(step, index, transaction)
    extra = checked_extra(root, step, transaction, resume_credit=resume_credit, resume_recycle=resume_recycle) if cloud_extra(step) else None
    if extra:
        if transaction.get("outcome") or digest(review) != transaction["evidence"]["sha256"]:
            raise ValueError("Use the current pre-submission review and matching screen")
    today = game_day()
    prior = prior_attempts(root, today, step, tracked_navigation=resume_tracked)
    if step == outposts.STEP:
        approval = outposts.authorize(root, today, transaction)
    if currency_batch is not None:
        if step != "currency-highest":
            raise ValueError("Currency batch can only run the tier-five currency stage")
        count, start = (currency_batch[k] for k in ("count", "sanity_start"))
        if type(count) is not int or not 1 <= count <= 4 or type(start) is not int or start < count * 80:
            raise ValueError("Not enough verified natural sanity for the requested clears")
        weekly_day = currency_batch.get("weekly_day")
        if weekly_day is not None:
            from endfield_weekly import target
            if weekly_day != today or currency_batch.get("reward") != target(today):
                raise ValueError("Weekly ProtocolSpace target changed")
            overrides["ProtocolSpaceEnterSpace"] = navigation.tier_five_patch(target(today))["ProtocolSpaceEnterSpace"]
        overrides.update(inventory_overrides(highest_currency=True, currency_count=count, weekly_day=weekly_day))
    if step == "inventory-currency-fallback":
        if not navigation_reconciled(root, today, navigation.INVENTORY):
            raise ValueError("Fixed currency fallback requires proof that target-inventory failed before combat")
        if (not isinstance(transaction, dict) or transaction.get("stock_verified") is not True
                or type(transaction.get("currency_stock")) is not int
                or not 0 <= transaction["currency_stock"] < 3_580_000
                or transaction.get("fixed_level_one_single_natural_only") is not True):
            raise ValueError("Review actual currency stock and the narrow natural-sanity fallback")
        original = attempt_file(root, today, navigation.INVENTORY)
        stock_frame = navigation.artifacts(root, original, today, PINS["endfield"][2], navigation.INVENTORY) / "after.png"
        if transaction.get("stock_evidence_sha256") != digest(stock_frame):
            raise ValueError("Currency review must refer to the original progression inventory frame")
    if step == "claim-daily-rewards-post-fight":
        from endfield_cloud_audit import checked_step
        if (checked_step(root, today, "claim-daily-rewards", include_post_fight=False) != "partial_activity"
                or not any(attempt_file(root, today, phase).exists() and checked_step(root, today, phase) == "verified"
                           for phase in ("currency-highest", "inventory-currency-fallback"))):
            raise ValueError("Need initial partial rewards and a verified fallback fight before the last claim")
    receipt = active_attempt_file(root, today, step)
    blockers = prior
    if step == "currency-highest" and currency_batch is not None:
        blockers = currency_prior(root, today, prior)
        if receipt.exists() and not blockers:
            prior_reward = definition(receipt)["result_review"]["reward"]
            if prior_reward != currency_batch.get("reward", "T-Creds"):
                raise ValueError("Already ran another ProtocolSpace target today")
            receipt = attempt_file(root, today, step + "-repeat-" + uuid.uuid4().hex)
    if step == navigation.CURRENCY and navigation_reconciled(root, today, step):
        entry = navigation.CURRENCY_READY
        overrides.update(navigation.currency_entry_patch())
    if (step == navigation.CREDIT_NOOP and navigation_reconciled(root, today, step)
            and transaction.get("screen") != "shelf"):
        overrides.update(navigation.credit_item_patch())
    recovery = None
    posted = step=="tail-wuling" and (transaction or {}).get("newly_completed_five") is True
    if posted:
        from endfield_extras import posted_tail_proof
        receipt = attempt_file(root,today,"tail-wuling-posted")
        if receipt.exists():
            raise ValueError("New deliveries already reviewed for collection")
        recovery = {"posted_orders":posted_tail_proof(root,today,prior,transaction,review)}
        overrides["ClaimDeliveryJobsInMyTransferredTab"] = {"next":["ClaimDeliveryJobsClaimButton"]}
        blockers = []
    pending_routes = []
    if step == collect.STEP and transaction is None and not resume_collect:
        pending_routes = collect.first_batch(overrides)
    if resume_collect:
        original = attempt_file(root,today,collect.STEP)
        if (step != collect.STEP or receipt not in prior or set(prior) - {original,receipt}
                or transaction is not None or any((resume_stock,resume_tracked,finish_monitor_maps,
                    resume_monitoring,resume_price,finish_form,recover_valley,resume_credit,resume_recycle))):
            raise ValueError("Resolve other work before continuing the selected field routes")
        receipt, recovery = collect.continuation(root,today,original,advance=True)
        previous = definition(Path(definition(original)["run"])/"request.json")
        if (collect.starts(previous["pipeline_override"]) | set(previous.get("pending_routes",[]))
                != collect.starts(overrides)):
            raise ValueError("Collection selections changed")
        collect.limit_to(overrides,collect.batch_routes(recovery))
        blockers = []
    if resume_recycle:
        original = attempt_file(root,today,step)
        if (step not in ("recycle-valleyiv","recycle-wuling") or prior != [original]
                or navigation.retry_file(original).exists() or not transaction.get("recycle_available")
                or transaction.get("machine_review") != "MaaFramework OCR"):
            raise ValueError("Require the original entrance miss and a new regional reminder")
        recovery = recycle_proof(root,today,step)
        receipt = navigation.retry_file(original)
        # The matching region and selected tab were read on this frame. Do not
        # replay the failed trip through the world and region switch.
        overrides["ResourceRecycleStationStart"] = {"next":["ResourceRecycleCheckStation"], "max_hit":1}
        blockers = []
    if step == navigation.CREDIT_NOOP and receipt == navigation.credit_card_path(attempt_file(root, today, step)):
        if transaction.get("screen") != "shelf" or not transaction.get("card_roi"):
            raise ValueError("The final safe retry needs a reviewed card and native shelf click")
        recovery = {"known_no_purchase": digest(reconciled_credit_label(root, today))}
    if step == outposts.STEP and "completed_first" in transaction:
        original = attempt_file(root,today,step)
        if (prior != [original] or navigation.retry_file(original).exists()
                or any((resume_stock,resume_credit,resume_monitoring,resume_tracked,resume_price,
                        currency_batch,finish_form,recover_valley,finish_monitor_maps))):
            raise ValueError("Require exactly the original interrupted trade")
        recovery = outposts.continuation(root,today,transaction)
        overrides.update(outposts.overrides(remaining=True))
        receipt = navigation.retry_file(original)
        blockers = []
    if resume_stock:
        original = attempt_file(root, today, "elastic-buy")
        if (step != "elastic-buy" or prior != [original] or navigation.retry_file(original).exists()
                or any((resume_tracked, finish_monitor_maps, resume_monitoring, resume_price,
                        finish_form, recover_valley, resume_credit, transaction))):
            raise ValueError("Only a proven first quantity failure can resume stockpile once")
        recovery = stockpile.recovery_proof(root, today)
        if recovery.get("skipped_valley_before_first_wuling_slider"):
            overrides["AutoStockpileStart"]={"next":["[JumpBack]AutoStockpileElasticWuling","AutoStockpileDone"]}
        receipt = navigation.retry_file(original)
        blockers = []
    if resume_tracked:
        original = attempt_file(root, today, navigation.MONITORING)
        if (step != navigation.MONITORING or prior != [original] or resume_monitoring or finish_monitor_maps
                or recover_valley or resume_price or finish_form or navigation.retry_file(original).exists()
                or navigation.maps_file(original).exists()):
            raise ValueError("Only the original two unphotographed assignments may be resumed")
        recovery = navigation.tracked_review(root, original, today, PINS["endfield"][2])
        if recovery.get("routes")==list(navigation.FIELD_TRIO):
            from endfield_acceptance import inspection
            from endfield_cloud_vision import terminal,frame,fresh
            observed={}
            for page in ("outskirts","marker-stone"):
                image=fresh(inspection(root,today,page))
                role,cards=terminal(frame(image))
                if role!=page.replace("-","_"):
                    raise ValueError("Changed terminal")
                observed[role]={"cards":cards}
            navigation.check_trio_cards(observed)
        overrides.update(navigation.tracked_patch(recovery.get("routes", navigation.ROTATING_TELEPORTS)))
        receipt = navigation.retry_file(original)
        blockers = []
    if finish_monitor_maps:
        original = attempt_file(root,today,navigation.MONITORING)
        if (step != navigation.MONITORING or resume_monitoring or finish_form or recover_valley
                or set(prior) != {original, navigation.retry_file(original)}
                or navigation.maps_file(original).exists()):
            raise ValueError("Only the reviewed monitoring map failures can be continued")
        recovery = navigation.pending_map_cards(root,original,today,PINS["endfield"][2])
        overrides.update(navigation.restrict_monitor_cards(recovery["routes"]))
        receipt = navigation.maps_file(original)
        blockers = []
    if resume_monitoring:
        original = attempt_file(root,today,navigation.MONITORING)
        if (step != navigation.MONITORING or prior != [original] or finish_form or recover_valley
                or navigation.retry_file(original).exists()):
            raise ValueError("Need only the original settled monitoring failure")
        marker = navigation.validate(root,original,today,PINS["endfield"][2],step=navigation.MONITORING)
        if not navigation.monitoring_stopped_at_map(marker["trace"]):
            raise ValueError("Not all six monitoring routes failed before recording")
        receipt = navigation.retry_file(original)
        recovery = {"monitor_original_sha256":digest(original),
                    "trace_sha256":digest(navigation.proof_file(original))}
        blockers = []
    if resume_price:
        original = attempt_file(root, today, "elastic-sell")
        if (step != "elastic-sell" or prior != [original] or recover_valley or finish_form
                or resume_monitoring or finish_monitor_maps or transaction or navigation.retry_file(original).exists()):
            raise ValueError("One price continuation requires the original pre-trade failure only")
        recovery = price_failure_proof(root, today)
        receipt = navigation.retry_file(original)
    elif finish_form:
        if step != "elastic-sell" or recover_valley:
            raise ValueError("Choose one sell continuation")
        receipt, recovery, entry, overrides = reviewed_sale(root,today,prior,transaction)
    elif recover_valley:
        if step != "elastic-sell":
            raise ValueError("Recovery only applies to elastic-sell")
        receipt, recovery = valley_recovery_receipt(root, today, prior)
        overrides["AutoSellMain"] = {"next": ["[JumpBack]AutoSellScanValleyIVMain",
                                              "[JumpBack]AutoSellExecuteValleyIVMain", "AutoSellFinish"]}
    elif blockers:
        raise ValueError("Existing same-day attempt requires review: " + ", ".join(p.name for p in blockers))
    if step == navigation.CURRENCY_NOOP and receipt == navigation.tier_five_receipt(attempt_file(root,today,step)):
        if currency_batch and currency_batch.get("reward","T-Creds") != "T-Creds":
            raise ValueError("Cannot reuse the currency-only recovery for a different stage")
        entry = navigation.TIER_FIVE_ENTRY
        overrides.update(navigation.tier_five_patch())
    run = root / "runs" / ("endfield-cloud-" + uuid.uuid4().hex)
    run.mkdir(parents=True)
    with ExitStack() as stack:
        ctl, res, tasker = bind_source_tasker(src,root,run,index["controller"],stack,
                                            use_agents=step != "recover-activity-rewards",
                                            **({"agent_timeout": 60000} if step == navigation.MONITORING else {}))
        overrides.update(free_cloud_start(src))
        # Source-only overrides must resolve against the combined CN and CloudWeb resources.
        unknown = set(overrides) - set(res.node_list) - {"CloudClaimOneReviewedDaily", "CloudSellSingleStock", "CloudSellReviewedOnce", "CloudPreviousSessionSaving",
                                           "CloudSellCapReadyValleyIV", "CloudSellCapReadyWuling", navigation.CLOUD_CONFIRM,
                                           navigation.CURRENCY_READY, navigation.TIER_FIVE_ENTRY}
        if step == navigation.MONITORING:
            unknown -= {k for k in navigation.monitoring_patch(field_trio=resume_tracked) if k.startswith("DotMonitor")}
        if step == collect.STEP:
            unknown.discard("DotMonitorAreaOverview")
        if extra:
            unknown = {name for name in unknown if not name.startswith("Dot")}
        if unknown:
            raise ValueError("Pipeline nodes absent in this source: " + ", ".join(sorted(unknown)))
        if step in {collect.STEP, outposts.STEP, rebuilding.STEP, "elastic-sell", "elastic-buy", "environment-monitoring", "safe-maintenance", "dijiang-cabins", "recycle-valleyiv", "recycle-wuling",
                    "claim-daily-rewards", "claim-daily-rewards-post-fight"} or step.startswith(("tail-", "gift-")):
            attach_task_evidence(tasker, ctl, run, stack, step)
        before = capture(ctl, run / "before.png")
        match_review(before, review)
        if shared_root() != root or game_day() != today or prior_attempts(
                root, today, step, tracked_navigation=resume_tracked) != prior:
            raise RuntimeError("Daily ledger or game day changed before submit")
        if posted and recovery["posted_orders"] != posted_tail_proof(root,today,prior,transaction,before):
            raise ValueError("Completed delivery list changed")
        if resume_recycle and recovery != recycle_proof(root,today,step):
            raise ValueError("Recycle proof changed")
        if resume_stock and recovery != stockpile.recovery_proof(root, today):
            raise ValueError("Stockpile recovery evidence changed")
        if resume_collect and (receipt,recovery) != collect.continuation(root,today,original,advance=True):
            raise ValueError("Collection evidence changed before submission")
        if resume_price and recovery != price_failure_proof(root, today):
            raise RuntimeError("Changed price failure review before submit")
        report = {"game_day": today, "step": step, "entry": entry, "controller": "CloudWeb",
                  "commit": PINS["endfield"][2], "run": str(run), "before_sha256": digest(before),
                  "status": "submitting"}
        if step == outposts.STEP:
            if approval != outposts.authorize(root, today, transaction):
                raise ValueError("Depot or trade scope changed")
            if recovery and recovery != outposts.continuation(root,today,transaction):
                raise ValueError("First sale evidence changed")
            report["outpost_approval"] = approval
        if step == "elastic-buy":
            report["quota_review_required"] = True
        if step == "inventory-currency-fallback":
            report["currency_fallback_review"] = transaction
        if step == "currency-highest":
            from dot_daily import followup_intent
            intent = followup_intent(root, "endfield", step)
            if intent:
                if (not currency_batch or currency_batch["count"] != intent["count"]
                        or intent["quote"]["target"] != currency_batch.get("reward","T-Creds")+"-V"
                        or currency_batch["sanity_start"] != intent["quote"]["remaining"]):
                    raise ValueError("New live currency quote differs from the Dot reservation")
                for old in (root/"state").glob(f"endfield-cloud-{today}-currency-highest*.attempt.json"):
                    if definition(old).get("dot_intent") == intent["intent_id"]:
                        raise ValueError("This Dot currency batch has already been attempted")
                report["dot_intent"] = intent["intent_id"]
        if currency_batch is not None:
            report["currency_batch"] = currency_batch
        if pending_routes:
            report["pending_routes"] = pending_routes
        if recovery:
            report["recovery"] = recovery
        if extra:
            report["extra"] = extra
        atomic_json(run / "request.json", {"step": step, "game_day": today, "controller": "CloudWeb",
                    "commit": report["commit"], "entry": entry, "pipeline_override": overrides,
                    **({"pending_routes":pending_routes} if pending_routes else {}),
                    **({"currency_batch":currency_batch} if currency_batch else {})})
        report["request_sha256"] = digest(run / "request.json")
        with receipt.open("x", encoding="utf8") as f:
            json.dump(report, f)
        try:
            job = tasker.post_task(entry, overrides)
            deadline = time.monotonic() + {"recover-activity-rewards":20, collect.STEP:3600}.get(step, 900)
            while not job.done:
                if (root / "STOP").exists() or time.monotonic() >= deadline or game_day() != today:
                    raise RuntimeError("Stopped or timed out after submission")
                time.sleep(.2)
            report["after_sha256"] = digest(capture(ctl, run / "after.png"))
            for trace in run.glob("*-nodes.jsonl"):
                report.setdefault("node_traces", {})[trace.name] = digest(trace)
            report["status"] = "awaiting_visual_verification" if job.succeeded else "failed"
        except BaseException:
            report["status"] = "unknown"
            tasker.post_stop().wait()
            raise
        finally:
            atomic_json(receipt, report)
    return {**report, "receipt_path": str(receipt)}


def observe_extra(root, step, review, *, locked=False):
    from endfield_extras import NO_ACTION, OUTCOMES
    with (nullcontext() if locked else game_lock(root, "endfield")):
        today = game_day()
        empty_shelf = (step.startswith("gift-") and review.get("outcome") == "sold_out"
                       and review.get("screen") == "cultural_shelf" and review.get("stock") == 0)
        if prior_attempts(root, today, step, shelf_observation=empty_shelf):
            raise ValueError("Read existing same-day attempts before observing")
        extra = checked_extra(root, step, review)
        outcome = review.get("outcome")
        if outcome not in NO_ACTION or outcome not in OUTCOMES[extra["phase"]]:
            raise ValueError("This observation must describe a phase-specific no-action result")
        extra["outcome"] = outcome
        report = {"step": step, "game_day": today, "controller": "CloudWeb", "status": "observed",
                  "extra": extra, "verification_evidence": review["evidence"]}
        target = current_credit_review(root, today) if step == "credit-review" else attempt_file(root, today, step)
        with target.open("x", encoding="utf8") as f:
            json.dump(report, f, ensure_ascii=False)
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    exploration = ("explore-plan", "explore-status", "explore-audit", "explore-probe",
                   "explore-run", "explore-pause", "explore-resume")
    p.add_argument("action", choices=(*exploration, "acceptance", "review-sell-slider", "verify-saved", "plan", "describe", "launch", "close", "capture", "inspect", "run", "status", "audit", "verify", "observe", "reconcile-navigation", "reconcile-credit-label", "reconcile-tier-five", "regional-audit", "regional-plan", "regional-tickets", "cultural-buy", "cultural-verify", "regional-recycle-verify", "regional-recycle", "regional-depot-submit", "inspect-cargo", "cargo-check", "credit-plan", "credit-auto", "currency-check", "currency-auto", "signin-dismiss", "weekly-rewards", "weekly-milestone-recovery", "weekly-milestone-close", "mail-free-attachments", "mail-free-dismissal", "signin-mail", "expiring-medication", "verify-medication"))
    p.add_argument("--region", help="Exploration only: area ID, area name, WL or VL")
    p.add_argument("--point", help="Explore one area/marker ID, including its prerequisite if present")
    p.add_argument("--limit", type=int, help="Exploration point sample size")
    p.add_argument("--locked", action="store_true", help="Require WTS locked throughout the run")
    p.add_argument("--revisit", action="store_true", help="Resurvey misses without repeating submissions")
    p.add_argument("--hazards-only", action="store_true", help="Limit exploration to temporary alluvia with one linked chest")
    p.add_argument("--step")
    p.add_argument("--home-evidence", type=Path)
    p.add_argument("--review", type=Path)
    p.add_argument("--observation")
    p.add_argument("--page", choices=INSPECTION_ENTRIES)
    p.add_argument("--cell", nargs=2, type=int, metavar=("COLUMN","ROW"))
    p.add_argument("--search-material",action="store_true",help="Inspect calibrated cargo cells, never pack")
    p.add_argument("--powder-type",type=Path,help="Reviewed type selector after returning from the same empty powder list")
    p.add_argument("--search-blue-iron", action="store_true", help="Valley empty box only: bounded read-only search for a full volume-20 card")
    p.add_argument("--recheck-pack",help="inspect-cargo only, original unsubmitted reservation file SHA-256")
    p.add_argument("--currency-count", type=int, choices=(1, 2, 3, 4))
    p.add_argument("--weekly-plan", action="store_true", help="Use today's configured ProtocolSpace V reward")
    p.add_argument("--enter-game", action="store_true")
    p.add_argument("--workflow-output", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--partial-close-reason")
    p.add_argument("--finish-reviewed-sell", action="store_true")
    p.add_argument("--recover-valley-scan", action="store_true")
    p.add_argument("--resume-price", action="store_true", help="One reviewed continuation before any sale")
    p.add_argument("--resume-monitoring", action="store_true")
    p.add_argument("--resume-tracked", action="store_true")
    p.add_argument("--resume-collect", action="store_true", help="Continue the next verified unstarted collection batch")
    p.add_argument("--resume-stock", action="store_true",
                   help="Resume one proven pre-purchase quantity failure from a newly reviewed screen")
    p.add_argument("--finish-monitor-maps", action="store_true")
    p.add_argument("--execute", action="store_true")
    a = p.parse_args(argv)
    if a.resume_collect and (a.action != "run" or a.step != collect.STEP or not a.execute):
        p.error("--resume-collect requires run --step auto-collect --execute")
    if a.weekly_plan and a.action not in ("currency-auto","currency-check"):
        p.error("--weekly-plan requires currency-auto or currency-check")
    if a.step is None and a.action != "cultural-buy":
        a.step = "recover-activity-rewards"
    def output(value):
        if a.workflow_output:
            print("MAA_WORKFLOW_RESULT=" + json.dumps(value, ensure_ascii=False), flush=True)
        else:
            print(json.dumps(value, ensure_ascii=False, indent=2))
    try:
        if a.action not in exploration and (a.region is not None or a.point is not None or
                a.limit is not None or a.locked or a.revisit or a.hazards_only):
            raise ValueError("Exploration options require an explore-* command")
        if a.powder_type and (a.action!="inspect-cargo" or not a.cell or a.search_material or a.search_blue_iron or a.recheck_pack):
            raise ValueError("--powder-type needs a reviewed empty list and a single cell")
        if a.search_material and (a.action!="inspect-cargo" or a.cell or a.search_blue_iron or a.recheck_pack):
            raise ValueError("Material search needs an unreserved empty cargo list")
        if a.recheck_pack is not None and (a.action != "inspect-cargo" or not a.recheck_pack):
            raise ValueError("--recheck-pack requires inspect-cargo and the original journal digest")
        if a.search_blue_iron and (a.action != "inspect-cargo" or a.cell is not None):
            raise ValueError("--search-blue-iron applies only to inspect-cargo without --cell")
        if a.action == "acceptance":
            if a.execute:
                raise ValueError("Acceptance is read-only")
            from endfield_acceptance import review
            report = review(runtime_root(),game_day())
            output(report)
            return 0 if report["verified_complete"] else 2
        if a.action == "review-sell-slider":
            root = shared_root()
            if a.execute:
                require_execution("endfield")
            with game_lock(root,"endfield") if a.execute else nullcontext():
                output(review_sell_slider(root,game_day(),record=a.execute))
            return 0
        if a.action == "verify-saved":
            from endfield_acceptance import verify_saved
            root = shared_root()
            if a.execute:
                require_execution("endfield")
            with game_lock(root,"endfield") if a.execute else nullcontext():
                output(verify_saved(root,game_day(),a.step,record=a.execute))
            return 0
        src = checkout("endfield")
        transaction = definition(a.review) if a.review else None
        if a.action == "cargo-check":
            if a.execute or not a.review:
                raise ValueError("Read-only cargo-check requires --review and forbids --execute")
            from endfield_cargo_review import inspect_saved
            report = inspect_saved(runtime_root(), a.review)
            output(report)
            return 0 if report["status"] == "consistent" else 2
        if a.action in exploration:
            from endfield_explore import dispatch
            report = dispatch(a)
        elif a.action == "audit":
            from endfield_cloud_audit import audit
            report = audit(runtime_root(), game_day())
        elif a.action == "regional-plan":
            from endfield_cloud_regions import plan
            report = plan()
        elif a.action == "regional-audit":
            from endfield_cloud_regions import review
            report = review(runtime_root(), game_day())
        elif a.action == "status":
            report = status(runtime_root(), game_day())
        elif a.action == "observe":
            report = observe_extra(shared_root(), a.step, transaction)
        elif a.action == "reconcile-tier-five":
            root = shared_root()
            require_execution("endfield")
            if not a.execute:
                raise ValueError("Review the original tier-five entry frame")
            with game_lock(root, "endfield"):
                day = game_day()
                navigation.reconcile_tier_five(root,attempt_file(root,day,navigation.CURRENCY_NOOP),
                                               day,PINS["endfield"][2],a.home_evidence,atomic_json)
                report = {"status":"reconciled_tier_five_no_entry"}
        elif a.action == "reconcile-credit-label":
            root = shared_root()
            require_execution("endfield")
            if not a.execute:
                raise ValueError("Explicit review of unchanged stock and balance required")
            with game_lock(root, "endfield"):
                day = game_day()
                original = attempt_file(root, day, navigation.CREDIT_NOOP)
                navigation.credit_card_recovery(root, original, day, PINS["endfield"][2], a.home_evidence, atomic_json)
                report = {"status": "reconciled_label_click_no_confirmation"}
        elif a.action == "reconcile-navigation":
            root = shared_root()
            require_execution("endfield")
            if not a.execute or a.step not in navigation.STEPS:
                raise ValueError("Reconciliation requires explicit navigation recovery execution scope")
            with game_lock(root, "endfield"):
                day = game_day()
                original = attempt_file(root, day, a.step)
                if a.resume_tracked:
                    if a.step != navigation.MONITORING:
                        raise ValueError("Tracked recovery is for monitoring only")
                    report = navigation.persist_tracked(root, original, day, PINS["endfield"][2], a.home_evidence)
                else:
                    report = navigation.persist(root, original, day, PINS["endfield"][2], atomic_json, step=a.step,
                                                reviewed_after=a.home_evidence)
        elif a.action == "verify":
            report = verify_visual(shared_root(), a.step, a.home_evidence, a.observation, transaction)
        elif a.action in ("describe", "plan"):
            index = catalog("endfield")
            if a.action == "describe":
                report = description(a.step, index)
            else:
                from workflow import load_workflows
                steps = load_workflows(config_path("daily-workflows.json"), "endfield")["games"]["endfield"]["steps"]
                report = {"controller": index["controller"], "phases": [description(s["id"], index) for s in steps]}
        else:
            if not a.execute:
                raise ValueError("Live cloud operations require --execute")
            verify("endfield")
            root = shared_root()
            require_execution("endfield", cloud_launch=a.action == "launch")
            from scheduled_daily import check_endfield_cloud_launch, endfield_conflicts, inventories, target_inventory
            with exclusive_lock(root / "state/workflow-serial.lock"), game_lock(root, "endfield"):
                if (root / "STOP").exists():
                    raise RuntimeError("STOP prevents CloudWeb actions")
                host = inventories()
                conflicts = endfield_conflicts(host)
                if conflicts:
                    raise RuntimeError("Endfield already has a conflicting client or worker: " + ", ".join(conflicts))
                os.environ["MAAFW_BINARY_PATH"] = str(src / "deps/bin")
                from maa.toolkit import Toolkit
                Toolkit.init_option(str(root / "cache/endfield-cloud"))
                if a.action == "launch":
                    existing = window(src, optional=True)
                    if existing:
                        report = {"status": "reused_cloud_window"}
                    else:
                        if target_inventory("endfield", host):
                            raise RuntimeError("An existing CloudWeb client is outside the verified window view")
                        check_endfield_cloud_launch()
                        from launch_memory import before_launch
                        before_launch(root, "endfield")
                        proc = subprocess.Popen(shell_command(root,src), cwd=src / "install")
                        report = {"status": "window_requested", "pid": proc.pid}
                    if a.enter_game:
                        active_window = wait_launch_frame(root,src)
                        report.update(inspect_page(root,src,"world",expected_window=active_window))
                elif a.action in ("mail-free-attachments", "mail-free-dismissal"):
                    from endfield_mail_all import run,finish
                    if not a.home_evidence or a.review:
                        raise ValueError("Fresh mailbox review required")
                    report = (run if a.action=="mail-free-attachments" else finish)(root,src,a.home_evidence)
                elif a.action in ("weekly-milestone-recovery", "weekly-milestone-close"):
                    from endfield_weekly_recovery import recover,finish_dismissal
                    if not a.home_evidence or a.review:
                        raise ValueError("Fresh reviewed weekly page required")
                    report = (recover if a.action=="weekly-milestone-recovery" else finish_dismissal)(root,src,a.home_evidence)
                elif a.action in ("expiring-medication","verify-medication","weekly-rewards","signin-mail","signin-dismiss"):
                    from endfield_extras import run_medication, verify_medication, run_weekly, run_mail, dismiss_signin
                    if not a.home_evidence or a.review:
                        raise ValueError("A fresh reviewed page is required")
                    action={"expiring-medication":run_medication,"verify-medication":verify_medication,
                            "weekly-rewards":run_weekly,"signin-mail":run_mail,"signin-dismiss":dismiss_signin}[a.action]
                    report=action(root,src,a.home_evidence)
                elif a.action in ("currency-auto", "currency-check"):
                    from endfield_cloud_shopping import native_read, read_currency
                    from endfield_mxu_basic import digest
                    from endfield_weekly import target
                    day = game_day()
                    reward = target(day) if a.weekly_plan else "T-Creds"
                    inspect_target = "weekly-tier" if a.weekly_plan else "currency-tier"
                    def read_stage(frame, ocr):
                        return read_currency(frame, ocr, reward)
                    if not a.home_evidence:
                        raise ValueError("Supply a fresh game frame for this session")
                    if a.action == "currency-auto":
                        page = inspect_page(root, src, inspect_target, a.home_evidence)
                        if page["status"] != "page_reached":
                            raise ValueError("Could not locate the tier-five currency page")
                        start_evidence = Path(page["screen"])
                        _, start = native_read(root, src, read_stage, saved_screen=start_evidence)
                        available = start["sanity_remaining"] // start["sanity_cost"]
                        count = a.currency_count if a.currency_count is not None else min(4, available)
                        if not available and a.currency_count is None:
                            output({"status":"observed","sanity":start,"game_action_performed":False})
                            return 0
                        batch = {"count":count,"sanity_start":start["sanity_remaining"]}
                        if a.weekly_plan:
                            batch.update(reward=reward, weekly_day=day)
                        attempt = run_task(root,src,"currency-highest",start_evidence,currency_batch=batch)
                        if attempt.get("status") != "awaiting_visual_verification":
                            raise ValueError("Currency run did not settle; inspect original before retrying")
                        observed = Path(attempt["run"])/"after.png"
                        page = inspect_page(root,src,inspect_target,observed)
                        if page["status"] != "page_reached":
                            raise ValueError("Stage unavailable after combat, inspect the original result")
                        evidence = root/"evidence"/("endfield-tier-five-final-"+uuid.uuid4().hex+".png")
                        evidence.write_bytes(Path(page["screen"]).read_bytes())
                    else:
                        evidence = a.home_evidence
                    _, facts = native_read(root,src,read_stage,saved_screen=evidence)
                    facts["evidence_sha256"] = digest(evidence)
                    if a.action == "currency-auto":
                        report = verify_visual(root,"currency-highest",evidence,"Native tier-five and remaining sanity OCR",
                                               facts,locked=True,receipt=Path(attempt["receipt_path"]))
                    else:
                        report = {"status":"recognized","sanity":facts,"game_action_performed":False}
                elif a.action == "credit-auto":
                    from endfield_cloud_shopping import auto_shop
                    if not a.home_evidence:
                        raise ValueError("Supply a current session screen to enter the credit shop")
                    credit_review = active_attempt_file(root,game_day(),"credit-review")
                    blockers = [x for x in prior_attempts(root,game_day(),"credit-review")
                                if x!=credit_review or json.loads(x.read_text("utf8")).get("status")!="observed"]
                    if blockers:
                        raise ValueError("Unsettled game action; do not navigate to the credit shelf: "
                                         + ", ".join(p.name for p in blockers))
                    view = inspect_page(root,src,"credit",a.home_evidence)
                    if view["status"]!="page_reached":
                        raise ValueError("MaaEnd did not reach the credit shelf")
                    report = auto_shop(root,src)
                elif a.action == "credit-plan":
                    from endfield_cloud_shopping import native_shelf, decide
                    path, shelf = native_shelf(root, src, saved_screen=a.home_evidence)
                    from endfield_extras import policy
                    records = cloud_attempts(root, game_day())
                    spent = sum(r.get("extra", {}).get("reserved_cost", 0) for r in records
                                if r.get("step","").startswith("credit-") and r.get("status") in ("visually_verified","observed"))
                    report = {"status":"planned", "screen":str(path), "shelf":shelf,
                              "decision":decide(shelf, max(0, policy()["limits"]["credit_daily_spend"]-spent)),
                              "game_action_performed":False}
                elif a.action=="inspect-cargo" and a.search_material:
                    from endfield_cloud_regions import search_material
                    report=search_material(root,src,a.step.removeprefix("transfer-"),a.home_evidence)
                elif a.action == "inspect-cargo":
                    from endfield_cloud_regions import inspect_cargo
                    report = inspect_cargo(root, src, a.step.removeprefix("transfer-"), a.home_evidence, a.cell,
                                           search_blue_iron=a.search_blue_iron, recheck_pack=a.recheck_pack,
                                           powder_type=a.powder_type)
                elif a.action == "regional-depot-submit":
                    if not a.home_evidence or not a.step.startswith("transfer-"):
                        raise ValueError("Supply the exact reserved order frame and transfer-<node> step")
                    from endfield_cloud_regions import submit_depot
                    report = submit_depot(root,src,a.step.removeprefix("transfer-"),a.home_evidence)
                elif a.action in ("cultural-buy", "cultural-verify"):
                    from endfield_cultural import buy_one, settle
                    if a.action == "cultural-buy":
                        report = buy_one(root, src, a.home_evidence, expected=a.step)
                    else:
                        report = settle(root, src, a.step, a.home_evidence)
                elif a.action == "regional-recycle":
                    if not a.home_evidence:
                        raise ValueError("Supply a current reviewed CloudWeb frame")
                    from endfield_cloud_regions import recycle_once
                    report = recycle_once(root, src, a.step, a.home_evidence)
                elif a.action == "regional-recycle-verify":
                    if not a.home_evidence:
                        raise ValueError("Supply the post-collection regional gathering screen")
                    from endfield_cloud_regions import reconcile_recycle
                    report = reconcile_recycle(root, src, a.step, a.home_evidence)
                elif a.action == "regional-tickets":
                    if not a.home_evidence:
                        raise ValueError("Supply a current reviewed CloudWeb frame")
                    from endfield_cloud_regions import inspect_tickets
                    report = inspect_tickets(root, src, a.home_evidence)
                elif a.action == "inspect":
                    if not a.page or not a.home_evidence:
                        raise ValueError("Supply the target page and a current reviewed CloudWeb frame")
                    report = inspect_page(root, src, a.page, a.home_evidence)
                elif a.action == "close":
                    from endfield_cloud_audit import audit
                    complete = audit(root, game_day())["verified_complete"]
                    if not a.home_evidence or (not complete and not a.partial_close_reason):
                        raise ValueError("Review the idle cloud screen; partial closure needs a reason")
                    from endfield_mxu_basic import match_review
                    hwnd = window(src)
                    path = root / "evidence" / ("endfield-cloud-close-" + uuid.uuid4().hex + ".png")
                    match_review(capture(controller(src), path), a.home_evidence)
                    if window(src) != hwnd or not ctypes.windll.user32.PostMessageW(wintypes.HWND(hwnd), 0x10, 0, 0):
                        raise RuntimeError("Could not request close for the reviewed CloudShell")
                    deadline = time.monotonic() + 10
                    while ctypes.windll.user32.IsWindow(wintypes.HWND(hwnd)):
                        if time.monotonic() >= deadline:
                            raise RuntimeError("CloudShell close unconfirmed")
                        time.sleep(.2)
                    report = {"status": "cloud_window_closed", "reason": a.partial_close_reason,
                              "evidence": str(path), "verified_complete": complete}
                else:
                    if a.action == "capture":
                        path = root / "evidence" / ("endfield-cloud-" + uuid.uuid4().hex + ".png")
                        report = {"capture": str(capture(controller(src), path))}
                    elif a.home_evidence is None:
                        raise ValueError("Review a current cloud screenshot and supply --home-evidence")
                    else:
                        report = run_task(root, src, a.step, a.home_evidence, transaction, resume_collect=a.resume_collect, resume_stock=a.resume_stock, resume_tracked=a.resume_tracked, resume_price=a.resume_price, recover_valley=a.recover_valley_scan, finish_form=a.finish_reviewed_sell, resume_monitoring=a.resume_monitoring, finish_monitor_maps=a.finish_monitor_maps)
        output(report)
        if a.action in exploration and report.get("status") in ("blocked","unknown","failed"):
            return 2
        return 2 if (a.action in ("audit", "regional-audit") and not report["verified_complete"]) or (a.action == "regional-tickets" and report["status"]!="verified") or report.get("status") in ("failed", "unknown") else 0
    except (OSError, RuntimeError, ValueError, ImportError, KeyError, subprocess.SubprocessError) as exc:
        output({"status": "blocked", "reason": str(exc)})
        return 2


def cloud_attempts(root, day, *, independent_of=None):
    files = sorted((root / "state").glob(f"endfield-cloud-{day}-*.attempt.json"))
    return [json.loads(p.read_text("utf-8-sig")) for p in files
            if not independent_of or not independent_recycle_failure(root, day, p, independent_of)]


def status(root, day):
    from endfield_cloud_audit import audit
    return {**audit(root, day), "attempts": cloud_attempts(root, day)}


if __name__ == "__main__":
    raise SystemExit(main())
