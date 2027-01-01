"""Run the authorized Endfield checklist through the pinned CloudWeb adapter first."""
import argparse
import json
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import endfield_cloud as cloud
import endfield_collect as collect
import endfield_weekly as weekly
from endfield_cloud_audit import audit, checked_step
from endfield_cloud_vision import fresh
from endfield_extra_audit import sha
from maa_source import checkout
from project_paths import PROJECT, config_path, require_execution, runtime_root
from runner import exclusive_lock, game_day
from workflow import load_workflows


# Keep operations that need individual quotes or per-region evidence separate.
# One native shop invocation owns all its shelf, claim and refresh receipts.
TAIL_PAGES = {"tail-valleyiv": ("depot-valley", 30000000), "tail-wuling": ("depot-wuling", 56000000)}
NATIVE = ("regional-tickets", "signin-mail", "visit-friends", "currency-highest",
          "safe-maintenance", "claim-daily-rewards", "recycle-wuling", "recycle-valleyiv",
          *TAIL_PAGES, "credit-review", "gift-shelf", "pass", "exclusion-zone-rewards", "environment-monitoring", "dijiang-cabins",
          "elastic-sell", "elastic-buy", "weekly-rewards", collect.STEP)
SAVED = {"visit-friends", "environment-monitoring", "exclusion-zone-rewards"}
RECYCLE = {"recycle-valleyiv", "recycle-wuling"}
GOOD = {"verified", "verified_supervised", "verified_on_previous_route"}
PAGES = {"weekly-rewards": "weekly", "signin-mail": "signin"}
MARKER = "MAA_WORKFLOW_RESULT="


def schedule(day):
    today = date.fromisoformat(day)
    monday = today - timedelta(days=today.weekday())
    return {"game_day": day, "week_start": monday.isoformat(),
            "target": weekly.target(day), "label": weekly.LABELS[weekly.target(day)],
            "week": [weekly.target((monday + timedelta(days=n)).isoformat()) for n in range(7)],
            "command": "python scripts/endfield_daily.py run --execute --home-evidence <reviewed-cloud-frame>",
            "verify": "python scripts/endfield_daily.py audit",
            "order": ["MaaEnd", "verify", "LLM exceptions", "audit"]}


def checklist():
    from daily_coverage import profile
    data = load_workflows(config_path("daily-workflows.json"), "endfield")
    steps = [s["id"] for s in data["games"]["endfield"]["steps"]]
    keys = [s for s in steps if s not in {"launch", "close", "daily-audit", "recover-activity-rewards"}]
    if any(k.startswith("gift-") for k in keys):
        keys.append("gift-shelf")
    keys.append("pass")
    if collect.scheduled() and collect.STEP not in keys:
        keys.append(collect.STEP)
    settings = profile("endfield")
    keys.extend(k for k in PAGES if settings.get(k.replace("-", "_")) is True and k not in keys)
    return keys


def status(root, day):
    checks = audit(root, day)["checks"]
    if any((root/"evidence").glob(f"endfield-inspect-{day}-pass-tasks-*.json")):
        checks["pass"]=pass_status(root,day)
    gifts = [v for k,v in checks.items() if k.startswith("gift-") and not k.startswith("gift-regular-")]
    if gifts:
        checks["gift-shelf"] = ("verified" if all(v in GOOD for v in gifts) else
                                "missing" if all(v in GOOD | {"missing"} for v in gifts) else "needs_review")
    for key in PAGES:
        path = cloud.attempt_file(root, day, key)
        if path.exists():
            from endfield_extras import audit_extra
            try:
                row = audit_extra(root, checkout("endfield"), day, key)
                checks[key] = "verified" if row["status"] == "visually_verified" else row["status"]
            except (OSError, ValueError, KeyError, TypeError, RuntimeError):
                checks[key] = "invalid"
    return checks


def pass_status(root,day):
    from endfield_acceptance import free_result
    try:
        result=free_result(root,day,"pass")
        return "needs_review" if result.startswith("出现领取入口") else "verified"
    except (OSError, ImportError, RuntimeError, ValueError, KeyError, TypeError):
        return "needs_review"


def current(root, day, key):
    if key=="pass":
        return pass_status(root,day)
    if key in PAGES or key in {"regional-tickets","gift-shelf"}:
        return status(root, day).get(key, "missing")
    try:
        return checked_step(root,day,key)
    except FileNotFoundError:
        if cloud.active_attempt_file(root,day,key).exists():
            return "invalid"
        return "missing"
    except (ValueError, OSError, RuntimeError, KeyError, TypeError):
        return "invalid"


def split(keys, checks):
    native, review = [], {}
    for key in keys:
        state = checks.get(key, "missing")
        if state in GOOD:
            continue
        if key.startswith("credit-") and key != "credit-review":
            if state not in ("missing", "observed"):
                review[key] = state
            continue
        if key in NATIVE and (state == "missing" or
                              state == "awaiting_visual_verification" and key in SAVED | RECYCLE):
            native.append(key)
        else:
            review[key] = state
    return [k for k in NATIVE if k in native], review


def call(*args):
    exe = checkout("endfield") / ".venv-runtime/Scripts/python.exe"
    cmd = [str(exe), "-B", "-X", "utf8", str(PROJECT / "scripts/endfield_cloud.py"),
           *map(str, args), "--workflow-output", "--execute"]
    result = subprocess.run(cmd, capture_output=True, encoding="utf8", errors="replace")
    rows = [line[len(MARKER):] for line in result.stdout.splitlines() if line.startswith(MARKER)]
    if len(rows) != 1:
        raise RuntimeError("No unique MaaEnd result. Inspect the original attempt.")
    row = json.loads(rows[0])
    if result.returncode or row.get("status") in ("failed","blocked","unknown"):
        raise RuntimeError(row.get("reason") or row.get("status") or "Native task interrupted")
    return row


def threshold_trace(events):
    names = [e["node"] for e in events]
    plan = ["AutoSellMain"]
    counts = {}
    for area in ("ValleyIV", "Wuling"):
        scan = "AutoSellScan"+area
        plan += [scan+s for s in ("Main","SwitchTab","SwitchTabSuccess","ClearCap","TicketCap")]
        plan += ["AutoSellStockRedistributionItemText",scan+"Save","AutoSellExecute"+area+"Main"]
        start = "AutoSellStockRedistributionItemOpenPrepare"
        skip = [start,start+"RegionalDevelopment"+area,"AutoSellOwnTicketCountRecognition",
                "AutoSellTicket"+area+"Overflow"]
        n=0
        while names[len(plan):len(plan)+4]==skip:
            a,b,c,d=[e["task_id"] for e in events[len(plan):len(plan)+4]]
            if not (0<a==b==d<c):
                raise ValueError("Unlinked ticket check")
            n+=1
            plan+=skip
        if not n:
            raise ValueError("No threshold decision for "+area)
        counts[area.lower()]=n
    if names != plan+["AutoSellFinish"] or events[0]["task_id"]!=events[-1]["task_id"]:
        raise ValueError("Check the actual sales and balances")
    return counts


def threshold_result(root, raw, valley):
    from endfield_cloud_vision import node_frames
    from endfield_cloud_regions import parse_ticket_display
    from daily_vision import Frame
    from endfield_extra_audit import within
    run=within(raw["run"],root/"runs")
    log="sell-nodes.jsonl"
    if (raw["entry"]!="AutoSellMain" or raw.get("recovery") or not raw["node_traces"].get(log)
            or raw["game_day"]!=game_day() or raw["step"]!="elastic-sell"):
        raise ValueError("Require original sale scan")
    counts=threshold_trace([json.loads(line) for line in (run/log).read_text("utf8").splitlines()])
    pairs=node_frames(run,raw,log,{"AutoSellScanValleyIVSwitchTabSuccess","AutoSellScanWulingSwitchTabSuccess"})
    if len(pairs)!=2 or valley.stat().st_mtime < (run/"after.png").stat().st_mtime:
        raise ValueError("Need both original regions and a new Valley frame")
    def link(p):
        return dict(path=str(p),sha256=sha(p))
    def wallet(path,area,title,cap):
        f=Frame(path.read_bytes(),"endfield")
        f.one(".*"+title+"物资调度",(18,5,343,55))
        amount=parse_ticket_display(area,f.one(r"[\d,]+万?/[\d,]+万?",(1050,5,1220,55)).text)
        if amount["cap"]!=cap:
            raise ValueError("Wrong region cap")
        return amount
    result=dict(phase="elastic-sell", controller="CloudWeb", game_day=raw["game_day"],
                facts={},screens={},supporting_evidence={})
    for (area,title,cap,end),(_,before) in zip(
            [("valleyiv","四号谷地",30000000,valley),("wuling","武陵",56000000,run/"after.png")],pairs):
        amount=wallet(before,area,title,cap)
        if amount!=wallet(end,area,title,cap):
            raise ValueError("Regional balance changed")
        result["screens"][area]=link(end)
        result["supporting_evidence"][area]=link(before)
        result["facts"][area]=dict(outcome="at_threshold",quantity=0,sales=[],skips=counts[area],
            balance_before=amount["displayed_balance"],balance_after=amount["displayed_balance"],
            display=amount["display"],balance_quantum=amount["balance_quantum"])
    return result


def verify_result(root, key, raw, invoke):
    from endfield_cloud_vision import frame, recovered_activity, node_frames, words
    if key in SAVED:
        return invoke("verify-saved", "--step", key)
    if raw.get("status") != "awaiting_visual_verification":
        return raw
    run = Path(raw["run"])
    after = run / "after.png"
    if key == "elastic-sell":
        threshold_trace([json.loads(line) for line in (run/"sell-nodes.jsonl").read_text("utf8").splitlines()])
        view = invoke("inspect","--page","tickets-valley","--home-evidence",fresh(after))
        if view["status"]!="page_reached":
            raise ValueError("Check the Valley ticket balance")
        facts=threshold_result(root,raw,fresh(view["screen"]))
        return cloud.verify_visual(root,key,after,"Both regions skipped at ticket threshold",facts)
    if key == "claim-daily-rewards":
        facts = recovered_activity(frame(after))
        facts["evidence_sha256"] = sha(after)
        return cloud.verify_visual(root, key, after, "Verified 100 and all five claimed tiers", facts)
    if key == "safe-maintenance":
        pairs = node_frames(run, raw, "quick-collect-nodes.jsonl", {"SceneNoticeRewardsConfirmClick"})
        labels = [words(frame(p)) for _,p in pairs]
        if len(labels) != 2 or not all(any("获得奖励" in t and y < 150 for _,y,t in page) for page in labels):
            raise ValueError("Review the original quick-collect popups")
        if any("上限" in t or "已满" in t for page in labels for _,_,t in page):
            raise ValueError("Review capacity-limited collection")
        return cloud.verify_visual(root, key, after, "Verified quick-collect reward screens")
    return raw


def reread_settlement(root, day, invoke):
    """A changed world HUD may interrupt the return to the detail page after settlement."""
    key = "currency-highest"
    pending = [p for p in (root/"state").glob(f"endfield-cloud-{day}-{key}*.attempt.json")
               if cloud.definition(p)["status"] == "awaiting_visual_verification"]
    if len(pending) != 1:
        raise ValueError("Need a unique unverified result. No combat replay.")
    receipt = pending[0]
    original = cloud.definition(receipt)
    batch = original.get("currency_batch", {})
    if batch.get("weekly_day") != day or batch.get("reward") != weekly.target(day):
        raise ValueError("Review original ProtocolSpace target")
    view = invoke("inspect","--page","weekly-tier","--home-evidence",fresh(invoke("capture")["capture"]))
    if view["status"] != "page_reached":
        raise ValueError("The original stage could not be reviewed")
    image = fresh(invoke("capture")["capture"])
    result = invoke("currency-check","--weekly-plan","--home-evidence",image)
    if result["status"] != "recognized" or result.get("game_action_performed") is not False:
        raise ValueError("Check tier and remaining balance before continuing")
    return cloud.verify_visual(root,key,image,"Read-only post-combat tier and balance review",
                               result["sanity"],receipt=receipt)


def empty_tail_list(image, key):
    from daily_vision import Frame
    from endfield_coverage import transfers
    from endfield_cloud_regions import parse_ticket_display
    page = Frame(image.read_bytes(), "endfield")
    wallet = page.one(r"[\d,]+万?/[\d,]+万?", (1050, 0, 1260, 56)).text
    if parse_ticket_display(key, wallet)["cap"] != TAIL_PAGES[key][1]:
        raise ValueError("Wrong regional wallet on the transfer tab")
    if transfers(page)["orders"]:
        raise ValueError("Review the existing orders and any claimable tail before packing")


def observe_empty_shelf(root, day, checks, capture, run):
    from daily_vision import Frame
    from endfield_coverage import gift_shelf
    from endfield_cloud_regions import groups
    keys = [k for k in groups()["gifts"] if checks.get(k) == "missing"]
    if not keys or any(cloud.prior_attempts(root,day,k,shelf_observation=True) for k in keys):
        raise ValueError("Review pending actions before inspecting cultural stock")
    view = run(["inspect","--page","valley-cultural"], capture())
    if view["status"] != "page_reached":
        raise ValueError("Check the Valley cultural shelf")
    image = fresh(view["screen"])
    shelf = gift_shelf(Frame(image.read_bytes(), "endfield"))
    if shelf["status"] not in {"sold_out","discount_sold_out"}:
        raise ValueError("Stock available or unclear. Review individual offers")
    if shelf["status"]=="discount_sold_out":
        keys = [k for k in keys if not k.startswith("gift-regular-")]
    proof = {"path":str(image), "sha256":sha(image)}
    for step in keys:
        offer = shelf["offers"][step]
        phase, region, unit, cycle = cloud.cloud_extra(step)
        if (unit != offer["unit"] or offer["stock"] != 0 or game_day() != day or cloud.shared_root() != root):
            raise ValueError("Changed shelf, day, STOP or ledger")
        cloud.observe_extra(root,step,dict(offer, game_day=day, phase=phase, region=region, cycle=cycle,
            screen="cultural_shelf", outcome="sold_out", supervised=True, evidence=proof,
            reviewed_at=datetime.now(timezone.utc).isoformat()))
    return {"status":shelf["status"], "game_action_performed":False}


def execute_one(root, day, key, checks, invoke):
    if checks.get(key) == "awaiting_visual_verification" and key in SAVED:
        return invoke("verify-saved", "--step", key)
    if key.startswith("elastic-") and any(checks.get("tail-"+r) not in GOOD for r in ("valleyiv","wuling")):
        raise ValueError("Review both tail lists before stock transactions")
    if key == "elastic-buy" and checks.get("elastic-sell") not in GOOD:
        raise ValueError("Review sales first")
    def capture():
        return fresh(invoke("capture")["capture"])
    def run(args, image):
        return invoke(*args, "--home-evidence", fresh(image))
    if key=="pass":
        # Read both tabs. No reward or paid pass control is part of this path.
        if any(v in ("unknown","submitting","reserved_no_replay","unresolved_no_replay","invalid")
               for v in checks.values()):
            raise ValueError("Check unsettled work before navigation")
        for page in ("pass","pass-tasks"):
            view=run(["inspect","--page",page],capture())
            if view["status"]!="page_reached":
                raise ValueError("Check pass page")
        return view
    if key == "gift-shelf":
        return observe_empty_shelf(root, day, checks, capture, run)
    if key in RECYCLE and checks.get(key) == "awaiting_visual_verification":
        page = "recycle-valley" if key == "recycle-valleyiv" else key
        view = run(["inspect","--page",page], capture())
        if view["status"] != "page_reached":
            raise ValueError("Recheck the original region without collecting again")
        return run(["regional-recycle-verify","--step",key], view["screen"])
    prior = cloud.prior_attempts(root, day, key)
    if key in RECYCLE and checks.get(key) == "failed" and prior == [cloud.attempt_file(root,day,key)]:
        cloud.recycle_proof(root, day, key)
        return run(["regional-recycle","--step",key], capture())
    if prior:
        raise ValueError("Check prior attempts: " + ", ".join(p.name for p in prior))
    if key == collect.STEP:
        collect.request(collect.scheduled())
        bag = run(["inspect", "--page", "stock-valley"], capture())
        if bag["status"] != "page_reached":
            raise ValueError("Check the backpack before collection")
        collect.require_space(fresh(bag["screen"]))
        world = run(["inspect", "--page", "collect-world"], fresh(bag["screen"]))
        if world["status"] != "page_reached":
            raise ValueError("World not confirmed before collection")
        return run(["run", "--step", key], fresh(world["screen"]))
    if key in TAIL_PAGES:
        image = capture()
        for page in (TAIL_PAGES[key][0], "tail-list"):
            view = run(["inspect", "--page", page], image)
            if view["status"] != "page_reached":
                raise ValueError("Review the depot and transferred orders tab")
            image = fresh(view["screen"])
        empty_tail_list(image, key)
        second = capture()
        empty_tail_list(second, key)
        if game_day() != day or cloud.shared_root() != root:
            raise RuntimeError("Day, STOP or ledger changed")
        # Only an empty list is automatic. An order still needs its own payment evidence.
        return cloud.observe_extra(root, key, dict(
            game_day=day, phase="tail", region=key.removeprefix("tail-"), unit=None, cycle=0,
            supervised=True, reviewed_at=datetime.now(timezone.utc).isoformat(), screen="transferred_orders",
            orders=[], no_orders_visible=True, outcome="nothing_claimable",
            first_frame={"path":str(image), "sha256":sha(image)},
            evidence={"path":str(second), "sha256":sha(second)}))
    if key == "currency-highest":
        weekly.options(day)
        while True:
            try:
                row = run(["currency-auto","--weekly-plan"], capture())
            except RuntimeError as exc:
                if "changed before submission" not in str(exc) and "navigation HUD changed" not in str(exc):
                    raise
                row = reread_settlement(root, day, invoke)
            if row.get("status") == "observed" and row["sanity"]["sanity_remaining"] < 80:
                return row
            if row.get("status") != "visually_verified" or row["result_review"]["reward"] != weekly.target(day):
                raise ValueError("Check original weekly settlement")
            if row["result_review"]["sanity_remaining"] < 80:
                return row
    if key in PAGES:
        page = run(["inspect","--page",PAGES[key]], capture())
        if page["status"] != "page_reached":
            raise ValueError("Review reward page")
        return run([key], page["screen"])
    if key.startswith("recycle-"):
        args = ["regional-recycle","--step",key]
    elif key in ("regional-tickets", "credit-review"):
        args = ["credit-auto" if key=="credit-review" else key]
    else:
        args = ["run","--step",key]
    try:
        row = run(args, capture())
    except RuntimeError:
        if key not in RECYCLE or current(root,day,key) != "awaiting_visual_verification":
            raise
        return execute_one(root,day,key,{key:"awaiting_visual_verification"},invoke)
    return verify_result(root, key, row, invoke)


def run_native(root, day, keys, guard, *, invoke=call):
    log = []
    checks = status(root,day)
    def checked(*args):
        guard()
        return invoke(*args)
    for key in NATIVE:
        if key not in keys:
            continue
        recover = (key in RECYCLE and checks.get(key)=="failed" and
                   cloud.independent_recycle_failure(root,day,cloud.attempt_file(root,day,key),"regional-tickets"))
        if not recover and key not in split(keys, checks)[0]:
            continue
        guard()
        try:
            row = execute_one(root, day, key, checks, checked)
            state = current(root, day, key)
            event = {"step":key, "result":row.get("status"), "audit":state}
        except (ValueError, RuntimeError, OSError, KeyError) as exc:
            event = {"step":key,"reason":str(exc),"audit":current(root,day,key)}
        checks[key] = event["audit"]
        log.append(event)
        print(json.dumps(event,ensure_ascii=False),file=sys.stderr,flush=True)
        guard()
        if event["audit"] in ("submitting","unknown","reserved_no_replay","unresolved_no_replay","invalid"):
            break
    return log


def run_checked(root, day, keys, evidence, run_id):
    from scheduled_daily import inventories, route_ready, endfield_conflicts
    from endfield_mxu_basic import match_review
    from dot_daily import load_day
    require_execution("endfield")
    cloud.shared_root()
    cloud.verify("endfield")
    def session():
        host = inventories()
        hits = route_ready("endfield", host)
        if len(hits) != 1 or endfield_conflicts(host):
            raise RuntimeError("Need one reviewed idle Endfield CloudWeb client")
        return hits[0]["pid"]
    pid = session()
    def guard():
        if day != game_day() or cloud.shared_root() != root or session() != pid:
            raise RuntimeError("Game day, session or STOP changed")
        data = load_day(root, day)
        runs = data.get("dot",{}).get("runs",{}).get("endfield",[])
        active = runs[-1] if runs and runs[-1]["status"] == "claimed" else None
        if run_id or active:
            if not active or active["kind"] != "initial" or active["id"] != run_id:
                raise RuntimeError("Only the matching initial Dot grant may run the full checklist")
    with exclusive_lock(root/"state/endfield-native-daily.lock"):
        guard()
        match_review(Path(call("capture")["capture"]),fresh(evidence))
        return run_native(root,day,keys,guard)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan","run","audit","review-buy"), nargs="?", default="plan")
    parser.add_argument("--stock-evidence",type=Path,nargs=4,
                        metavar=("VALLEY_DETAIL","WULING_DETAIL","VALLEY_QUOTA","WULING_QUOTA"))
    parser.add_argument("--execute",action="store_true")
    parser.add_argument("--home-evidence",type=Path)
    parser.add_argument("--run-id")
    parser.add_argument("--only",action="append",choices=NATIVE)
    args = parser.parse_args(argv)
    if args.action=="review-buy":
        if not args.stock_evidence or args.only or args.run_id or args.home_evidence:
            parser.error("Only the two purchased item details and both end quotas are accepted")
        from endfield_stockpile import full_purchase_review
        root,day=runtime_root(),game_day()
        key="elastic-buy"
        original=cloud.attempt_file(root,day,key)
        row=cloud.definition(original)
        if row["status"]!="awaiting_visual_verification" or cloud.active_attempt_file(root,day,key)!=original:
            parser.error("Review the original unresolved transaction. No purchase was sent.")
        proof=full_purchase_review(root,day,row,args.stock_evidence[:2],args.stock_evidence[2:])
        if args.execute:
            require_execution("endfield")
            if cloud.shared_root()!=root or day!=game_day() or cloud.definition(original)!=row:
                parser.error("Shared ledger or game day changed")
            cloud.verify_visual(root,key,Path(row["run"])/"after.png",
                                "Two full purchases reconciled by OCR against final balances and stock",proof)
        print(json.dumps(dict(facts=proof["facts"],recorded=args.execute,game_action_performed=False),
                         ensure_ascii=False,indent=2))
        return 0
    if args.stock_evidence:
        parser.error("--stock-evidence requires review-buy")
    if args.execute != (args.action=="run") or (args.execute and not args.home_evidence):
        parser.error("Only run accepts and requires --execute and --home-evidence")
    root, day = runtime_root(), game_day()
    keys = checklist()
    report = schedule(day)
    if args.execute:
        scope = [key for key in keys if not args.only or key in args.only]
        report["executed"] = run_checked(root, day, scope, args.home_evidence, args.run_id)
    checks = status(root,day)
    native, review = split(keys,checks)
    if args.execute:
        for event in report["executed"]:
            if event["step"] in native:
                native.remove(event["step"])
                review[event["step"]] = event.get("reason") or event["result"]
    report.update(native=native, needs_review=review, checks=checks)
    if (root/"STOP").exists():
        report["stop"] = True
    if args.action != "plan":
        from endfield_acceptance import review as acceptance
        result = acceptance(root,day)
        for row in result["checklist"]:
            if row["item"]=="通行证" and not row["unfinished"] and row["completed"]:
                review.pop("pass",None)
        if args.execute:
            for row in result["checklist"]:
                if row["item"] == "退出":
                    row.update(completed="",unfinished="本轮关窗",reason="复核缺项后再核查实际退出")
        report.update(checklist=result["checklist"], verified_complete=bool(
            not args.execute and not report.get("stop") and result["verified_complete"] and not native and not review))
        report["native_complete"] = not native and not any(k in NATIVE for k in review)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if args.action=="plan" or report["verified_complete"] else 2


if __name__=="__main__":
    raise SystemExit(main())
