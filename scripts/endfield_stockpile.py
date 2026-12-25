"""Validate a failed CloudWeb quantity selection without clearing its transaction."""
import json
from pathlib import Path

from endfield_mxu_basic import digest
from maa_source import PINS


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
    reads = {"AutoStockpile"+key for key in ("GetQuota","GetQuotaAddition","FindMarketMark","GetGoods")}
    ids = [e["task_id"] for e in rows if e["node"] in reads]
    if wuling and (row.get("node_traces",{}).get(trace.name)!=digest(trace)
                   or len({e["task_id"] for e in rows if e["node"] not in reads})!=1
                   or ids!=sorted(set(ids)) or min(ids)<=rows[0]["task_id"]):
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
