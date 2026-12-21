"""CloudWeb sell only after all five depots have published. No operator changes."""
import datetime as dt
import json
from pathlib import Path

from endfield_mxu_basic import digest

STEP = "outpost-trading"
ENTRY = "OutpostTradingSchedule"
PREFIX = "OutpostTrading"
SITES = {"valleyiv": ("RefugeeCamp", "InfraStation", "ReconstructionHQ"),
         "wuling": ("SkyKingFlatsConstructionSite", "CardiacRemediationStation", "XiranflowCloudseederStation")}
ALL = SITES["valleyiv"] + SITES["wuling"]
FRAMES = {PREFIX + site + "Sell" for site in ALL} | {
    PREFIX + name for name in ("Sell", "SellThenLoop", "SellCheck", "SellCheckThenLoop",
                               "ZeroMoney", "ZeroMoneyWithTip", "AidQuotaExceededStop")}


def overrides():
    params = {
        "ScheduleEnabled": {"attach": {d: True for d in
            ("monday","tuesday","wednesday","thursday","friday","saturday","sunday")}},
        "ConfigureSelectionStrategy": {"custom_action_param": {"operation":"configure_strategy", "strategy":"price"}},
        "ConfigureMinimumPrice": {"custom_action_param": {"operation":"configure_minimum_price", "minimum_unit_price":10}},
        "ConfigurePrioritySession": {"custom_action_param":{"operation":"configure", "enabled":False}},
        "ScanOperatorList": {"next":[]}, "SellMain": {"next":[PREFIX+"SellLoop"]},
        "SellLoopEnd": {"next":[]},
        "ValleyIV": {"enabled":True}, "Wuling":{"enabled":True},
        # A missing result must stop this invocation, not click Trade repeatedly.
        "Sell": {"action":"Click", "post_delay":500},
        "SellCheck": {"action":"Click", "post_delay":500},
        "SellCheckThenLoop": {"action":"Click", "post_delay":500},
    }
    for site in ALL:
        params[site] = {"enabled":True}
        params["RegisterLocation"+site] = {"custom_action_param":
            {"operation":"register", "location":site, "active":True}}
    return {PREFIX + key: value for key, value in params.items()}


def depots(root, day):
    from endfield_valley_transfer import NODES, WULING, path
    from endfield_cloud_audit import checked_step
    moment = dt.datetime.fromisoformat(day+"T12:00:00+08:00")
    keys = {}
    for node in NODES | WULING:
        if checked_step(root, day, "transfer-"+node) != "verified":
            raise ValueError("Reserve depot cargo first: "+node)
        keys[node] = digest(path(root, node, moment))
    return keys


def check_limits(terms):
    if not isinstance(terms, dict) or set(terms) != set(SITES):
        raise ValueError("Need actual regional wallets and all six remaining trade quotas")
    for region, sites in SITES.items():
        row = terms[region]
        quota = row["quota"]
        if (set(quota) != set(sites) or any(type(x) is not int or x < 0 for x in
                [row["balance"], row["cap"], *quota.values()]) or not row["cap"]
                or row["balance"] + sum(quota.values()) > row["cap"]):
            raise ValueError("Ambiguous outpost balances or insufficient ticket headroom")


def authorize(root, day, review, *, fresh=True):
    from endfield_daily_scope import enabled
    from endfield_extra_audit import png
    from runner import game_day
    import time
    if fresh and not enabled("outpost_trading"):
        raise ValueError("Outpost trading needs explicit local opt-in")
    if (not isinstance(review, dict) or review.get("game_day") != day
            or review.get("supervised") is not True or review.get("exact_balances_and_quotas") is not True):
        raise ValueError("Review the exact current outpost caps and quotas")
    check_limits(review["regions"])
    shots = review["screens"]
    if set(shots) != set(SITES) | set(ALL) or len({s["sha256"] for s in shots.values()}) != len(shots):
        raise ValueError("Bind both wallets and each outpost to separate screenshots")
    for image in shots.values():
        png(image, root)
        at = Path(image["path"]).stat().st_mtime
        if game_day(dt.datetime.fromtimestamp(at, dt.timezone.utc)) != day or (fresh and not 0 <= time.time()-at <= 300):
            raise ValueError("Stale regional balance or quota evidence")
    return {"review":review, "depots":depots(root, day)}


def verify(root, day, run, approval, result):
    if authorize(root, day, approval["review"], fresh=False) != approval:
        raise ValueError("Changed depot receipts")
    request = json.loads((run/"request.json").read_text("utf8"))
    if request["entry"] != ENTRY or any(request["pipeline_override"].get(k) != v for k,v in overrides().items()):
        raise ValueError("Wrong selection policy")
    trace = run/"regional-nodes.jsonl"
    hits = [json.loads(line) for line in trace.read_text("utf8").splitlines()]
    if result.get("trace_sha256") != digest(trace) or set(result["sites"]) != set(ALL):
        raise ValueError("Review the actual outpost trace and all six locations")
    frames = {}
    seen = set()
    active = None
    pending = False
    for row in hits:
        node = row["node"]
        if node not in FRAMES:
            continue
        file = run / f"{row['reco_id']}-{node}.png"
        if file.resolve(strict=True).parent != run or row.get("screen") != file.name:
            raise ValueError("Missing outpost evidence")
        frames[file.name] = digest(file)
        if node == PREFIX+"AidQuotaExceededStop":
            raise ValueError("Regional ticket warning")
        if node in {PREFIX+site+"Sell" for site in ALL}:
            if active or pending:
                raise ValueError("Previous outpost not verified")
            active = node[len(PREFIX):-4]
        elif not active:
            raise ValueError("Unbound sale or balance")
        elif node in (PREFIX+"Sell", PREFIX+"SellThenLoop"):
            if pending:
                raise ValueError("Unconfirmed previous trade")
            pending = True
        elif node in (PREFIX+"SellCheck", PREFIX+"SellCheckThenLoop"):
            if not pending:
                raise ValueError("Unexpected receipt")
            pending = False
        else:
            if pending or result["sites"][active] != file.name:
                raise ValueError("Need a confirmed final quota screen for each location")
            seen.add(active)
            active = None
    if (seen != set(ALL) or active or pending or result.get("price_and_receipts_reviewed") is not True
            or frames != result.get("frames")):
        raise ValueError("Unverified outpost trade, price or remaining quota")
