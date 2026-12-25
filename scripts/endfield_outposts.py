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
                               "ZeroMoney", "ZeroMoneyWithTip", "AidQuotaExceededStop", "SellLoopEnd")}


def original_overrides():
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


def check_sale(facts):
    price, units, quota, payout = (facts[k] for k in ("unit_price","quantity","quota","base_payout"))
    if (any(type(x) is not int or x <= 0 for x in (price,units,quota,payout))
            or price < 10 or price * units != payout or not 0 <= quota-payout < price
            or facts.get("highest_available_price_reviewed") is not True):
        raise ValueError("Need actual trade, maximum whole units and unit price")


def continuation(root, day, review):
    """Resume only the remaining five after a proven single completed Sky King sale."""
    from endfield_extra_audit import png, within
    from maa_source import PINS
    file = root/"state"/f"endfield-cloud-{day}-{STEP}.attempt.json"
    row = json.loads(file.read_text("utf8"))
    run = within(row["run"],root/"runs")
    expected = dict(step=STEP,controller="CloudWeb",entry=ENTRY,game_day=day,commit=PINS["endfield"][2])
    request = json.loads((run/"request.json").read_text("utf8"))
    if (row["status"] != "failed" or any(row[k] != v or request[k] != v for k,v in expected.items())
            or any(request["pipeline_override"].get(k) != v for k,v in original_overrides().items())
            or row["outpost_approval"]["depots"] != depots(root,day)):
        raise ValueError("Invalid original trade or depot binding")
    for key,name in (("before","before.png"),("after","after.png"),("request","request.json")):
        if digest(run/name) != row[key+"_sha256"]:
            raise ValueError("Changed original outpost receipt")
    trace = run/"regional-nodes.jsonl"
    events = [json.loads(s) for s in trace.read_text("utf8").splitlines()]
    first = SITES["wuling"][0]
    actions = [r for r in events if r["node"] in FRAMES]
    if ([r["node"] for r in actions] != [PREFIX+first+"Sell", PREFIX+"Sell", PREFIX+"SellCheck"]
            or events[-1] != actions[-1] or any(r["node"] == PREFIX+site for r in events for site in ALL if site != first)):
        raise ValueError("Cannot exclude other site submissions")
    pictures = {}
    for event in actions:
        image = run / f"{event['reco_id']}-{event['node']}.png"
        if image.name != event["screen"] or image.resolve(strict=True).parent != run:
            raise ValueError("Missing single sale proof")
        pictures[image.name] = digest(image)
    sale = review["completed_first"]
    check_sale(sale)
    png(sale["returned"],root)
    if (sale.get("site") != first or sale["unit_price"] != 54
            or sale["original_sha256"] != digest(file) or sale["payout_sha256"] != digest(run/"after.png")
            or sale["frames"] != pictures or not sale.get("reward_and_return_reviewed") is True
            or Path(sale["returned"]["path"]).stat().st_mtime <= (run/"after.png").stat().st_mtime):
        raise ValueError("Review first trade, reward and return before continuation")
    return dict(original=digest(file),trace=digest(trace),excluded=first,frames=pictures)


def overrides(*, remaining=False, wuling_only=False):
    options = original_overrides()
    if wuling_only:
        if remaining:
            raise ValueError("Cannot change regions during an outpost continuation")
        options[PREFIX+"Loop"]={"next":[PREFIX+"Wuling",PREFIX+"TaskEnd"]}
        options[PREFIX+"ValleyIV"]={"enabled":False}
        for site in SITES["valleyiv"]:
            options[PREFIX+site]={"enabled":False}
            options[PREFIX+site+"Sell"]={"enabled":False}
            options[PREFIX+"RegisterLocation"+site]["custom_action_param"]["active"]=False
    for key in ("SellCheck","SellCheckThenLoop"):
        # The title appears before the reward can be dismissed. Never tap Trade again.
        options[PREFIX+key] = dict(action="Click", pre_delay=1850, target=[627,619,26,22],
                                   post_delay=1250, next=[PREFIX+"SellLoopEnd"])
    if not remaining:
        # For a depleted product select another by price. Do not loop on regenerating quotas.
        for key in ("SellCheck","SellCheckThenLoop"):
            options[PREFIX+key]["next"] = ["[Anchor]OutpostTradingZeroMoneyHandler",
                                           PREFIX+"LowStockAfterTrade",PREFIX+"SellLoopEnd"]
    if remaining:
        first, *rest = SITES["wuling"]
        options[PREFIX+first] = {"enabled":False}
        options[PREFIX+"RegisterLocation"+first]["custom_action_param"]["active"] = False
        options[PREFIX+"WulingPrepareOperatorCache"] = {"next":[
            *("[JumpBack]"+PREFIX+s for s in rest),PREFIX+"Loop","[JumpBack]SceneEnterMenuRegionalDevelopment"]}
    return options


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


def check_limits(terms, *, wuling_only=False):
    if not isinstance(terms, dict) or set(terms) != set(SITES):
        raise ValueError("Need actual regional wallets and all six remaining trade quotas")
    for region, sites in SITES.items():
        row = terms[region]
        quota = row["quota"]
        if (set(quota) != set(sites) or any(type(x) is not int or x < 0 for x in
                [row["balance"], row["cap"], *quota.values()]) or not row["cap"]
                or row["balance"] > row["cap"]):
            raise ValueError("Ambiguous outpost balances or insufficient ticket headroom")
        space=row["cap"]-row["balance"]
        total=sum(quota.values())
        if wuling_only and region=="valleyiv":
            if space >= total:
                raise ValueError("Valley still fits, use normal six-site review")
        elif total > space or (wuling_only and (not total or total*6 > space*5)):
            raise ValueError("Insufficient regional ticket headroom")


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
    limited=review.get("wuling_only",False)
    if type(limited) is not bool or (limited and "completed_first" in review):
        raise ValueError("Invalid limited outpost scope")
    check_limits(review["regions"],wuling_only=limited)
    shots = review["screens"]
    if set(shots) != set(SITES) | set(ALL) or len({s["sha256"] for s in shots.values()}) != len(shots):
        raise ValueError("Bind both wallets and each outpost to separate screenshots")
    for image in shots.values():
        png(image, root)
        at = Path(image["path"]).stat().st_mtime
        if game_day(dt.datetime.fromtimestamp(at, dt.timezone.utc)) != day or (fresh and not 0 <= time.time()-at <= 300):
            raise ValueError("Stale regional balance or quota evidence")
    return {"review":review, "depots":depots(root, day)}


def verify_supplement(root, day, run, sale, extra):
    """Audit separately reserved, stock-limited HQ fulfillment. No original sale is replayed."""
    from endfield_cloud import attempt_file
    from endfield_cloud_navigation import retry_file
    from endfield_extra_audit import png
    from supervised_evidence import seal, sha
    parent = retry_file(attempt_file(root,day,STEP))
    row = json.loads(parent.read_text("utf8"))
    if Path(row["run"]).resolve() != run.resolve():
        raise ValueError("Wrong parent for HQ follow-up")
    # Recreate the original pending report after the normal visual check adds its result.
    if row["status"] == "visually_verified":
        for key in ("result_review", "verification_evidence", "observation"):
            row.pop(key)
        row["status"] = "awaiting_visual_verification"
    pending = sha(json.dumps(row,ensure_ascii=False,indent=2).replace("\n","\r\n").encode())
    parent_hashes = {pending,sha(json.dumps(row,ensure_ascii=False,indent=2).encode())}
    file = parent.with_suffix(".remaining-hq.json")
    result = file.with_suffix(".result")
    order, after = [json.loads(f.read_text("utf8")) for f in (file,result)]
    if (order != seal(order) or after != seal(after) or after["original"] != digest(file)
            or order["parent"] not in parent_hashes or row["status"] != "awaiting_visual_verification"
            or order["status"] != "reserved_no_replay" or after["status"] != "effect_unverified"
            or extra["reserved"] != digest(file) or extra["result"] != digest(result)
            or order["site"] != "ReconstructionHQ" or order["unit"] != "高容谷地电池"
            or order["currency"] != "ValleyIVStockBills" or sale["quantity"] != order["part_sold"]
            or sale["quota"] != order["quota"] or sale["unit_price"] != order["first_price"]
            or order["unit_price"] != 70 or order["quantity"] > order["stock"]
            or order["current_quota"] < order["quota_at_selection"]
            or order["quota_at_selection"] < sale["quota"]-sale["base_payout"]
            or extra["wallet_after"]-order["wallet"] < order["base_payout"]
            or extra["wallet_after"] > order["cap"]
            or extra["remaining"] != order["current_quota"]-order["base_payout"]):
        raise ValueError("HQ supplemental trade does not reconcile")
    check_sale(dict(order,quota=order["quota_at_selection"],
                    highest_available_price_reviewed=extra.get("highest_available_price_reviewed")))
    timeline = [order[k] for k in ("prior","balance","after_first","options","initial",
                                   "selection_screen","review","before")]
    timeline.extend([after["after"],extra["returned"],extra["wallet_screen"]])
    for shot in timeline:
        png(shot,root)
    times = [Path(s["path"]).stat().st_mtime for s in timeline]
    if times != sorted(times) or Path(order["prior"]["path"]).resolve().parent != run:
        raise ValueError("Wrong order of supplemental trade evidence")


def verify_trades(sales, count):
    rows = sales if isinstance(sales,list) else [sales]
    if len(rows) != count or not rows:
        raise ValueError("Need a price and count for each actual sale")
    for idx, row in enumerate(rows):
        if idx == len(rows)-1:
            check_sale(row)
        else:
            if (row["quantity"] != row["stock"] or row["quantity"] <= 0
                    or row["unit_price"] < 10 or row["unit_price"]*row["quantity"] != row["base_payout"]
                    or not 0 < row["base_payout"] < row["quota"]
                    or rows[idx+1]["quota"] < row["quota"]-row["base_payout"]
                    or row.get("highest_available_price_reviewed") is not True):
                raise ValueError("Unverified depletion or missing second offer")


def verify(root, day, run, approval, result):
    if authorize(root, day, approval["review"], fresh=False) != approval:
        raise ValueError("Changed depot receipts")
    request = json.loads((run/"request.json").read_text("utf8"))
    remaining = "completed_first" in approval["review"]
    if remaining:
        prior = continuation(root,day,approval["review"])
        if result.get("first_trade") != prior:
            raise ValueError("Missing original first sale")
    limited=approval["review"].get("wuling_only",False)
    expected_sites=set(SITES["wuling"] if limited else ALL)
    policy = overrides(remaining=remaining,wuling_only=limited)
    if request["entry"] != ENTRY or any(request["pipeline_override"].get(k) != v for k,v in policy.items()):
        raise ValueError("Wrong selection policy")
    if remaining:
        from endfield_extra_audit import png
        required = set(ALL)-{SITES["wuling"][0]}
        if set(result["returned"]) != required or set(result["sales"]) != required:
            raise ValueError("Need the other five post-trade screens")
        for image in [*result["returned"].values(),result["wuling"]]:
            png(image,root)
            if Path(image["path"]).stat().st_mtime < (run/"after.png").stat().st_mtime:
                raise ValueError("Outpost return frame predates the run")
        for region,sites in SITES.items():
            wallet = approval["review"]["regions"][region]
            credited = result["final_wallets"][region] - wallet["balance"]
            base = sum(result["sales"][site]["base_payout"] for site in sites if site in required)
            if region == "valleyiv" and result.get("supplement"):
                extra = result["supplement"]
                if extra["wallet_after"] != result["final_wallets"][region]:
                    raise ValueError("Wrong final Valley wallet")
                from endfield_cloud_navigation import retry_file
                from endfield_cloud import attempt_file
                reserved = retry_file(attempt_file(root,day,STEP)).with_suffix(".remaining-hq.json")
                credited = json.loads(reserved.read_text("utf8"))["wallet"] - wallet["balance"]
            if credited < base or result["final_wallets"][region] > wallet["cap"]:
                raise ValueError("Regional sales and wallet changes disagree")
    trace = run/"regional-nodes.jsonl"
    hits = [json.loads(line) for line in trace.read_text("utf8").splitlines()]
    if result.get("trace_sha256") != digest(trace) or set(result["sites"]) != expected_sites:
        raise ValueError("Review the actual outpost trace and every enabled location")
    if limited:
        if set(result.get("sales",{}))!=expected_sites or any(
                hit["node"]==PREFIX+"ValleyIV" or any(hit["node"].startswith(PREFIX+s) for s in SITES["valleyiv"])
                for hit in hits):
            raise ValueError("Unexpected region or incomplete Wuling receipts")
    frames = {}
    if remaining and result["sites"].get(SITES["wuling"][0]) != prior["original"]:
        raise ValueError("Missing linked original settlement")
    seen = {SITES["wuling"][0]} if remaining else set()
    last_site = None
    active = None
    pending = False
    count = 0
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
            if active in seen:
                raise ValueError("Do not repeat a completed outpost")
        elif node == PREFIX+"SellLoopEnd" and not active and last_site:
            continue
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
            count += 1
        else:
            if pending or result["sites"][active] != file.name:
                raise ValueError("Need a confirmed final quota screen for each location")
            if limited or node == PREFIX+"SellLoopEnd" or (count and "sales" in result):
                sale = result["sales"][active]
                if active == "ReconstructionHQ" and remaining and result.get("supplement"):
                    if count != 1 or sale["stock"] != sale["quantity"]:
                        raise ValueError("Need the single depleted native offer")
                    check_sale(dict(sale,quota=sale["base_payout"]))
                    verify_supplement(root,day,run,sale,result["supplement"])
                else:
                    verify_trades(sale,count)
            count = 0
            seen.add(active)
            last_site = active
            active = None
    if (seen != expected_sites or active or pending or result.get("price_and_receipts_reviewed") is not True
            or frames != result.get("frames")):
        raise ValueError("Unverified outpost trade, price or remaining quota")
    if limited:
        from endfield_extra_audit import png
        proof=result["wallet_screen"]
        png(proof,root)
        wallet=approval["review"]["regions"]["wuling"]
        amount=result["final_balance"]
        credited=0
        for site,sales in result["sales"].items():
            rows=sales if isinstance(sales,list) else [sales]
            if not rows or rows[0]["quota"]!=wallet["quota"][site]:
                raise ValueError("Unbound Wuling sale quota")
            credited+=sum(row["base_payout"] for row in rows)
        if (type(amount) is not int or not wallet["balance"]+credited <= amount <= wallet["cap"]
                or (amount-wallet["balance"])*5 > credited*6
                or Path(proof["path"]).stat().st_mtime <= (run/"after.png").stat().st_mtime):
            raise ValueError("Review Wuling payout and final wallet")
