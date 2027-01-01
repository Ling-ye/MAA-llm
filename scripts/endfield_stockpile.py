"""Validate a failed CloudWeb quantity selection without clearing its transaction."""
import json
from pathlib import Path

from endfield_mxu_basic import digest
from maa_source import PINS


def full_purchase_review(root, day, report, details, quotas):
    """Read two complete single-item purchases, never submit market actions."""
    import re
    from endfield_cloud_vision import engine, frame, node_frames
    from endfield_extra_audit import within
    run=within(report["run"], root/"runs")
    log="regional-nodes.jsonl"
    if (report.get("recovery") or report["step"]!="elastic-buy" or report["game_day"]!=day
            or report["entry"]!="AutoStockpileMain" or not report["node_traces"].get(log)):
        raise ValueError("Expected original stockpile run")
    buy,done="AutoStockpileBuy","AutoStockpileCheckBuyResult"
    shots=node_frames(run,report,log,{buy,done})
    events=[json.loads(line)["node"] for line in (run/log).read_text("utf8").splitlines()]
    if ([n["node"] for n,_ in shots]!=[buy,done,buy,done] or events[-1]!="AutoStockpileDone"
            or [n for n in events if n in (buy,done,"AutoStockpileElasticValleyIV","AutoStockpileElasticWuling")]
            !=["AutoStockpileElasticValleyIV",buy,done,"AutoStockpileElasticWuling",buy,done]):
        raise ValueError("Not one purchase per region")
    def read(image,box,pattern):
        import cv2
        a,b,c,d=box
        rows,_=engine().text_rec([cv2.resize(image[b:d,a:c],None,fx=i,fy=i) for i in (3,4)])
        if len(rows)!=2 or rows[0][0]!=rows[1][0] or any(p<.90 or not re.fullmatch(pattern,t) for t,p in rows):
            raise ValueError(f"Uncertain stockpile OCR {box}: {rows}")
        return rows[0][0]
    def offer(img):
        return (read(img,(481,184,624,209),r"[\u4e00-\u9fff]+货组"),
                int(read(img,(1027,243,1068,265),r"\d+")),
                int(read(img,(1106,17,1197,42),r"\d+")),
                int(read(img,(355,403,406,423),r"\d+")))
    facts,screens={},{}
    for i,region in enumerate(("valleyiv","wuling")):
        detail,quota=[within(p,root) for p in (details[i],quotas[i])]
        for name,path in ((region,detail),(region+"_quota",quota)):
            if path.stat().st_mtime < (run/"after.png").stat().st_mtime:
                raise ValueError("Inspect the final quota and purchased item")
            screens[name]=dict(path=str(path),sha256=digest(path))
        form,receipt=[frame(path) for _,path in shots[2*i:2*i+2]]
        item,price,before,old=offer(form)
        product,current_price,after,new=offer(frame(detail))
        qty=int(read(form,(372,486,432,521),r"\d+"))
        cost=int(read(form,(967,490,1048,519),r"\d+"))
        refill=int(read(form,(679,527,714,545),r"\+\d+"))
        read(form,(530,527,593,545),f"{qty}/{qty}")
        read(receipt,(602,84,679,110),"购买成功")
        read(receipt,(574,405,708,431),item)
        read(frame(quota),(187,139,236,161),f"0/{qty}")
        if item!=product or price!=current_price or new-old!=qty or before-after!=cost or qty*price!=cost:
            raise ValueError("Item, inventory and debit do not match")
        facts[region]=dict(outcome="traded",balance_before=before,balance_after=after,quantity=qty,
            purchases=[dict(item=item,unit_price=price,quantity=qty)],stock_before=old,stock_after=new,
            quota_before=qty,quota_after=0,quota_capacity=qty,next_replenishment=refill)
    return dict(game_day=day,phase="elastic-buy",controller="CloudWeb",visually_reviewed=True,
                method="RapidOCR",screens=screens,facts=facts)


def skipped_valley_before_wuling(names):
    """No purchases in either region. One complete pass per region, in order."""
    valley = "Main Start ElasticValleyIV".split()
    enter = "Task GotoElasticGoods SelectMarket EnaureElasticClicked GetQuota GetQuotaAddition".split()
    skip = "DecisionValleyIV ClearDecisionHitCount RelayNodeDecision Skip ElasticWuling".split()
    end = ("DecisionWuling ClearDecisionHitCount RelayNodeDecision SelectedGoodsClick "
           "EnsureDetailFrameStable EnsureCashAnchor ReconcileDecision RelayNodeDecisionReady "
           "CheckBuy SwipeSpecificQuantity").split()
    scan = ["FindMarketMark","GetGoods"]
    return any(names == ["AutoStockpile"+k for k in valley+enter+scan*i+skip+enter+scan*j+end]
               for i in range(1,13) for j in range(1,13))


def bound_task_ids(rows):
    # MaaEnd issues each OCR read as a separate child task.
    reads = {"AutoStockpile"+key for key in ("GetQuota","GetQuotaAddition","FindMarketMark","GetGoods")}
    ids = [e["task_id"] for e in rows if e["node"] in reads]
    return (bool(ids) and all(type(e["task_id"]) is int and e["task_id"]>0 for e in rows)
            and len({e["task_id"] for e in rows if e["node"] not in reads})==1
            and ids==sorted(set(ids)) and min(ids)>rows[0]["task_id"])


def quantity_failure(root, day, original):
    """Require a complete first attempted slider with no earlier buy or uncertain transaction."""
    expected = root / "state" / f"endfield-cloud-{day}-elastic-buy.attempt.json"
    if original != expected:
        raise ValueError("Expected original elastic-buy attempt")
    row = json.loads(original.read_text("utf8"))
    fields = dict(step="elastic-buy", game_day=day, controller="CloudWeb",
                  commit=PINS["endfield"][2], entry="AutoStockpileMain")
    if row.get("status") != "failed" or any(row.get(k) != v for k, v in fields.items()):
        raise ValueError("Not a terminal pinned stockpile failure")
    run = Path(row["run"]).resolve(strict=True)
    if run.parent != (root / "runs").resolve(strict=True):
        raise ValueError("Invalid stockpile evidence directory")
    for key, name in (("before", "before.png"), ("after", "after.png"), ("request", "request.json")):
        file = run / name
        if file.resolve(strict=True).parent != run or digest(file) != row[key + "_sha256"]:
            raise ValueError("Changed stockpile evidence")
    request = json.loads((run / "request.json").read_text("utf8"))
    if any(request.get(k) != v for k, v in fields.items()):
        raise ValueError("Wrong stockpile request")
    trace = run / "regional-nodes.jsonl"
    log = run / "go-service.log"
    if any(f.resolve(strict=True).parent != run or f.stat().st_size > 2_000_000 for f in (trace, log)):
        raise ValueError("Unbounded stockpile trace")
    rows = [json.loads(line) for line in trace.read_text("utf8").splitlines()]
    before, after = [(run / f).stat().st_mtime for f in ("before.png", "after.png")]
    names = [event["node"] for event in rows]
    times = [event["at"] for event in rows]
    prefix = "Main Start ElasticValleyIV Task GotoElasticGoods SelectMarket EnaureElasticClicked GetQuota GetQuotaAddition"
    suffix = ("DecisionValleyIV ClearDecisionHitCount RelayNodeDecision SelectedGoodsClick "
              "EnsureDetailFrameStable EnsureCashAnchor ReconcileDecision RelayNodeDecisionReady "
              "CheckBuy SwipeSpecificQuantity")
    scan = ["FindMarketMark", "GetGoods"]
    scans = (len(rows) - len(prefix.split()) - len(suffix.split())) // 2
    wuling = skipped_valley_before_wuling(names)
    if any(type(e.get("task_id")) is not int or e["task_id"] <= 0 for e in rows):
        raise ValueError("Missing or invalid stockpile task ID")
    if wuling and (row.get("node_traces",{}).get(trace.name)!=digest(trace)
                   or not bound_task_ids(rows)):
        raise ValueError("Unbound Wuling stockpile trace")
    if not wuling and (not 1 <= scans <= 12 or names != [
        "AutoStockpile" + name for name in prefix.split() + scan * scans + suffix.split()
    ]):
        raise ValueError("Incomplete or post-purchase stockpile trace")
    if times != sorted(times) or not before - (2 if wuling else 1) <= times[0] <= times[-1] <= after + 1:
        raise ValueError("Stockpile events outside the original run")
    errors = [line for line in log.read_text("utf8").splitlines() if " ERR " in line]
    if len(errors) != 1 or not all(token in errors[0] for token in
            ("component=BetterSliding", "subtask_status=failure", "task=BetterSlidingCheckQuantity")):
        raise ValueError("Not the pre-purchase quantity check failure")
    link=dict(original=digest(original), trace=digest(trace), log=digest(log))
    if wuling:
        link["skipped_valley_before_first_wuling_slider"]=True
    return link


def independent_quantity_failure(root, day, candidate, step):
    if step == "elastic-buy" or candidate.name != f"endfield-cloud-{day}-elastic-buy.attempt.json":
        return False
    try:
        quantity_failure(root, day, candidate)
        return True
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


def quota_need(current, capacity, replenishment):
    """Units that must be bought before the next reset to avoid losing new quota."""
    if (any(type(n) is not int for n in (current, capacity, replenishment))
            or not 0 <= current <= capacity or not 0 < replenishment <= capacity):
        raise ValueError("Check the current quota, capacity and next replenishment")
    return max(0, current + replenishment - capacity)


def check_skipped_regions(root, run, report, review, day):
    """Rounded wallet labels are only admissible for two proven non-purchases."""
    from endfield_extra_audit import png
    from endfield_cloud_vision import node_frames
    from datetime import datetime, timezone
    from runner import game_day
    if (review.get("phase") != "elastic-buy" or review.get("game_day") != day
            or review.get("controller") != "CloudWeb" or review.get("visually_reviewed") is not True
            or report.get("entry") != "AutoStockpileMain" or report.get("recovery")):
        raise ValueError("Expected a reviewed initial two-region stockpile run")
    name = "regional-nodes.jsonl"
    if not report.get("node_traces", {}).get(name):
        raise ValueError("Missing bound stockpile trace")
    shots = node_frames(run, report, name, {"AutoStockpileGetQuota"})
    events = [json.loads(s) for s in (run/name).read_text("utf8").splitlines()]
    names = [s["node"] for s in events]
    plan = ["Main", "Start"]
    for region in ("ValleyIV", "Wuling"):
        plan += ["Elastic"+region, "Task", "GotoElasticGoods", "SelectMarket",
                 "EnaureElasticClicked", "GetQuota", "GetQuotaAddition"]
        while names[len(plan):len(plan)+2] == ["AutoStockpileFindMarketMark","AutoStockpileGetGoods"]:
            plan += ["FindMarketMark","GetGoods"]
        plan += ["Decision"+region,"ClearDecisionHitCount","RelayNodeDecision","Skip"]
    if (names != ["AutoStockpile"+s for s in plan+["Done"]] or len(shots) != 2
            or not bound_task_ids(events)):
        raise ValueError("Not two complete skip decisions")
    for region, (_, image) in zip(("valleyiv","wuling"), shots):
        fact, screens = review["facts"][region], review["screens"]
        quota, end = screens[region+"_quota"], screens[region]
        png(quota,root)
        png(end,root)
        after = Path(end["path"]).stat().st_mtime
        if (Path(quota["path"]).resolve() != image or after < (run/"after.png").stat().st_mtime
                or game_day(datetime.fromtimestamp(after, timezone.utc)) != day
                or fact["outcome"] != ("quota_used" if fact["quota_before"] == 0 else "no_eligible_goods")
                or fact["quantity"] != 0 or fact["purchases"] != []
                or not fact["balance_display_before"] or fact["balance_display_before"] != fact["balance_display_after"]):
            raise ValueError("Inconsistent no-trade review")
    if review["screens"]["valleyiv"]["sha256"] == review["screens"]["wuling"]["sha256"]:
        raise ValueError("Need both end screens")
    check_quota_review(review)


def slider_patch():
    # The CloudWeb slider has yellow digits. Detection missed '320' even at
    # the correct stop. Read the number directly, keeping BetterSliding's
    # target comparison and the subsequent buy/result checks.
    return {
        "BetterSlidingGetSliderQuantity": {"recognition": {"type": "OCR", "param": {
            "only_rec": True, "expected": [r"^[1-9]\d{0,3}$"]}}},
        "BetterSlidingCheckQuantity": {"pre_delay": 350},
        "AutoStockpileCheckBuy": {"pre_delay": 250},
    }


def recovery_proof(root, day):
    original = root / "state" / f"endfield-cloud-{day}-elastic-buy.attempt.json"
    return quantity_failure(root, day, original)

def check_quota_review(review):
    for region in ("valleyiv", "wuling"):
        facts = review["facts"][region]
        current, after, limit, refill = (facts[k] for k in
            ("quota_before", "quota_after", "quota_capacity", "next_replenishment"))
        needed = quota_need(current, limit, refill)
        if (type(after) is not int or type(facts.get("quantity")) is not int or current - facts["quantity"] != after
                or facts["quantity"] < needed or quota_need(after, limit, refill)):
            raise ValueError("Remaining regional purchase quota will overflow or does not reconcile")
        if region + "_quota" not in review["screens"]:
            raise ValueError("Provide both regional quota screens")
