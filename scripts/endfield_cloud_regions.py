"""Regional CloudWeb evidence and safe MaaEnd page navigation."""
import json
import re
import time
from pathlib import Path

from project_paths import PROJECT

REGIONAL_PAGES = {
    "tickets-valley": "SceneEnterMenuRegionalDevelopmentValleyIVStockRedistribution",
    "tickets-wuling": "SceneEnterMenuRegionalDevelopmentWulingStockRedistribution",
    "depot-valley": "SceneEnterMenuRegionalDevelopmentValleyIVDepotNode",
    "depot-wuling": "SceneEnterMenuRegionalDevelopmentWulingDepotNode",
    "tail-list": "DailyTaskClaimDeliveryJobsMain",
    "recycle-valley": "ResourceRecycleStationValleyIVStart",
    "recycle-wuling": "ResourceRecycleStationWulingStart",
    "rebuilding": "SceneEnterMenuRegionalDevelopmentWulingExclusionZoneRebuilding",
    "monitor-overview": "SceneEnterMenuRegionalDevelopmentWulingEnvironmentMonitoring",
}


def match_regional_navigation(actual, reference):
    """Full-frame review first; the animated ship is allowed only for non-spending navigation."""
    from PIL import Image, ImageChops, ImageStat
    from endfield_mxu_basic import match_review
    try:
        match_review(actual, reference)
        return
    except RuntimeError:
        if not 0 <= time.time() - reference.stat().st_mtime <= 300:
            raise
    with Image.open(actual) as a, Image.open(reference) as b:
        if a.size != (1280, 720) or b.size != a.size:
            raise ValueError("Expected reviewed 1280x720 CloudWeb frame")
        # Fixed HUD strips; keeping the minimap is important to reject a
        # different scene while ignoring the billboard and circular animation.
        areas = ((40, 52, 164, 156), (180, 0, 321, 51), (868, 0, 1275, 53))
        for box in areas:
            ac, bc = a.crop(box).convert("RGB"), b.crop(box).convert("RGB")
            if max(ImageStat.Stat(ImageChops.difference(ac, bc)).mean) > 8:
                raise RuntimeError("The reviewed regional navigation HUD changed")


def field_hud(path):
    from PIL import Image
    import numpy as np
    from endfield_cloud_vision import engine, frame, words
    from endfield_explore import account_id
    labels = words(frame(path))
    if (not any(t=="探索" and x<150 and y<55 for x,y,t in labels)
            or any(re.search("购买|确认|排队|背包|退出战斗", t) for _,_,t in labels)):
        raise ValueError("Unconfirmed field scene before depot navigation")
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        uid = rgb.crop((12,695,111,716))
        reads,_ = engine().text_rec([np.asarray(uid.resize((99*i,21*i))) for i in (3,4,5)])
        identities = [account_id(t) for t,p in reads if p>.85 and "UID" in t]
        if len(identities)<2 or len(set(identities))!=1:
            raise ValueError("Uncertain account before depot navigation")
        # The corners of the minimap bounding box are live scenery, not map pixels.
        y,x = np.ogrid[-52:52,-52:52]
        minimap = np.asarray(rgb.crop((57,57,161,161)))[x*x + y*y < 50**2]
        return identities[0], [minimap.ravel(), np.asarray(rgb.crop((966,17,1220,56))).ravel(),
                               np.asarray(rgb.crop((15,22,149,48))).ravel()]


def match_depot_navigation(actual, reference):
    """Allow idle animation for navigation only. Reward actions still require full review."""
    from endfield_mxu_basic import match_review
    try:
        return match_review(actual, reference)
    except RuntimeError:
        if not 0 <= time.time() - reference.stat().st_mtime <= 300:
            raise
    import numpy as np
    owner, anchors = field_hud(reference)
    current, live = field_hud(actual)
    if owner != current or not all(np.corrcoef(a,b)[0,1] > .90 for a,b in zip(anchors,live)):
        raise RuntimeError("Field account, minimap or action icons changed")


def groups():
    from endfield_extras import policy
    spec = json.loads((PROJECT / "config.example/endfield-regional.json").read_text("utf8"))
    spec["wuling"].append("exclusion-zone-rewards")
    from endfield_daily_scope import enabled
    spec["gifts"] = ["gift-" + key for key in policy()["gifts"]]
    if enabled("outpost_trading"):
        for region in ("valleyiv", "wuling"):
            spec[region].append("outpost-trading")
    if enabled("all_cultural"):
        spec["gifts"].extend("gift-regular-" + key for key in policy()["gifts"])
    return spec


def plan():
    """Fixed entry points; every mutation is still separately gated."""
    from endfield_daily_scope import enabled
    commands = {"ticket-balance":{"native":"regional-tickets","verification":"Maa OCR: identity, balance and cap"}}
    for step in dict.fromkeys(step for steps in groups().values() for step in steps):
        if step == "outpost-trading":
            commands[step] = {"native":"run", "verify":"verify", "requires_review":True,
                              "requires":"five verified CloudWeb transfers, exact wallets and six site quotas"}
        elif step.startswith("gift-regular-") or (step.startswith("gift-") and enabled("all_cultural")):
            commands[step] = {"native":"cultural-buy", "verify":"cultural-verify", "no_action":"observe",
                              "requires_review":True}
        elif step.startswith("transfer-"):
            commands[step] = {"native":"regional-depot-submit","supervised":"order journal: reserve, pack, quote, reserve transfer, verify",
                              "verification":"published order and deposit; never pending tail payment"}
        elif step.startswith(("tail-", "gift-")):
            commands[step] = {"native":"run", "verify":"verify", "no_action":"observe",
                              "requires_review":True}
        elif step.startswith("recycle-"):
            commands[step] = {"native":"regional-recycle", "verify":"regional-recycle-verify"}
        else:
            commands[step] = {"native":"run", "verify":"verify",
                              "terminal_evidence_required":True}
    return {"groups":groups(),"navigation":REGIONAL_PAGES,"commands":commands,
            "game_action_performed":False}


def review(root, day):
    """Resolve independent, validated receipts; missing/partial cannot become complete."""
    from endfield_cloud_audit import checked_step, missing_step_status
    spec = groups()
    checks = {}
    tickets = reviewed_tickets(root, day)
    for key, steps in spec.items():
        group = {}
        for step in steps:
            try:
                group[step] = checked_step(root, day, step)
                if step=="outpost-trading" and group[step]=="wuling_verified_valley_headroom_insufficient":
                    group[step]="verified" if key=="wuling" else "insufficient_ticket_headroom"
            except FileNotFoundError:
                if step.startswith("transfer-"):
                    group[step] = "missing"
                else:
                    try:
                        group[step] = missing_step_status(root, day, step)
                    except (OSError, RuntimeError, ValueError, TypeError, KeyError):
                        group[step] = "invalid_previous_receipt"
            except (OSError, RuntimeError, ValueError, TypeError, KeyError):
                group[step] = "invalid"
        if key in tickets:
            group['ticket-balance'] = tickets[key]['status']
        checks[key] = group
    accepted = {"verified", "verified_on_previous_route", "verified_supervised"}
    return {"checks": checks, "tickets": tickets, "verified_complete": bool(checks) and all(
        value in accepted for group in checks.values() for value in group.values())}



def region_switch_patch():
    # CloudShell's edge widget can expand over the left of the 30px switch.
    # Keep template recognition and click its lower-right interior.
    return {"__ScenePrivateMenuRegionalDevelopmentAnyEnterMenuRegionalDevelopmentRegionChange":
            {"target_offset": [23,23,-26,-26]}}


def inspection_overrides(page):
    if page == "wuling-depot":
        from endfield_cloud_navigation import monitoring_patch, DEPOT_ANCHOR
        source = monitoring_patch()
        source["DotMonitorAreaOverview"]["all_of"][1]["expected"] = ["武陵", "四号谷地"]
        return {key:source[key] for key in (DEPOT_ANCHOR, "DotMonitorDepot",
                "__ScenePrivateMapAnyEnterMapOverview", "DotMonitorAreaOverview")}
    if page in ("stock-wuling", "stock-valley", "valley-hub"):
        from endfield_cloud_navigation import teleport_patch, FAILED_NODE, CLOUD_CONFIRM
        patch = teleport_patch()
        # The latency badge overlaps the native checkmark both at the hub and
        # when returning from a field route to the Dijiang warehouse.
        patch[FAILED_NODE]["next"].remove(CLOUD_CONFIRM)
        patch[FAILED_NODE]["next"].insert(0, CLOUD_CONFIRM)
        # Exclude the curved antenna icon, which OCR can prepend as "(".
        patch[CLOUD_CONFIRM]["all_of"][2]["roi"] = [975,45,155,40]
        patch[CLOUD_CONFIRM]["all_of"][3]["roi"] = [1141, 641, 71, 42]
        if page == "valley-hub":
            entry = "__ScenePrivateMapValleyIVTheHubEnterWorldValleyIVTheHubHubBase"
            patch[entry] = patch.pop(FAILED_NODE)
            patch[CLOUD_CONFIRM]["all_of"][1].update(roi=[20,7,245,41],expected=["四号谷地.*枢纽区"])
        else:
            patch[CLOUD_CONFIRM]["all_of"][1]["roi"] = [20,7,245,41]
        return patch
    if page == "tail-list":
        return {"DailyTaskClaimDeliveryJobsMain": {"next": ["ClaimDeliveryJobsInMyTransferredTab",
                                                           "ClaimDeliveryJobsClickMyTransferredTab",
                                                           "[JumpBack]SceneEnterMenuRegionalDevelopmentValleyIVDepotNode"]},
                "ClaimDeliveryJobsClickMyTransferredTab": {"max_hit": 1, "next": ["ClaimDeliveryJobsInMyTransferredTab"]},
                "ClaimDeliveryJobsInMyTransferredTab": {"next": []}}
    recycle = {"recycle-valley": "ValleyIV", "recycle-wuling": "Wuling"}
    return {"ResourceRecycleClickCollectPrompt" + recycle[page]: {"next": []}} if page in recycle else {}


def recycle_navigation(page):
    # The upstream reminder matches both maps. Check the region before
    # selecting a tab so a Wuling HUD cannot finish a Valley inspection.
    suffix,title={"recycle-valley":("ValleyIV","四号谷地"),"recycle-wuling":("Wuling","武陵")}[page]
    area={"recognition":"OCR","roi":[15,6,316,44],"expected":[title]}
    reminder="ResourceRecycleClickReminder"+suffix
    tab="ResourceRecycleClickCollectPrompt"+suffix
    target="SceneEnterMapValleyIVValleyPass" if suffix=="ValleyIV" else "SceneEnterMapWulingQingboStockade"
    result={"ResourceRecycleStation"+suffix+"Start":{"next":[tab,reminder,"[JumpBack]"+target]}}
    for key,text,roi,successor in ((reminder,"事务提醒",[14,32,137,62],[tab]),
                                  (tab,"采集提示",[168,28,124,71],[])):
        result[key]={"recognition":"And","all_of":[area,{"recognition":"OCR","roi":roi,"expected":["^"+text+"$"]}],
                     "action":"Click","box_index":1,"next":successor,"post_delay":900,"on_error":[],"max_hit":1}
    return result


def leave_ticket_menu():
    # A region switch can leave this overlay open above the native navigation menu.
    name = "DotLeaveVerifiedRegionalPage"
    return name, {name: {
        "recognition": "And", "all_of": [
            {"recognition": "OCR", "roi": [18, 8, 318, 41], "expected": ["^地区建设$"]},
            {"recognition": "OCR", "roi": [1077, 12, 124, 32], "expected": [r"\d[\d,]*万?\s*/\s*\d[\d,]*万?"]},
        ],
        "action": {"type": "ClickKey", "param": {"key": 27}},
        "next": [], "on_error": [], "max_hit": 1, "timeout": 2500, "post_delay": 1800,
    }}


def read_tickets(region, ocr):
    title = {"valleyiv": "四号谷地物资调度", "wuling": "武陵物资调度"}[region]
    if not ocr([22, 10, 264, 37], title):
        raise ValueError("Cannot read the exact regional ticket page")
    raw = ocr([1077, 12, 124, 32], r"\d[\d,]*万?\s*/\s*\d[\d,]*万?")
    return parse_ticket_display(region,raw)


def parse_ticket_display(region, raw):
    value = re.fullmatch(r"(\d[\d,]*)(万?)/(\d[\d,]*)(万?)", (raw or "").replace(" ", ""))
    if not value:
        raise ValueError("Regional ticket balance/cap not readable")
    quantum = 10000 if value[2] else 1
    balance = int(value[1].replace(",", "")) * quantum
    cap = int(value[3].replace(",", "")) * (10000 if value[4] else 1)
    if cap <= 0:
        raise ValueError("Invalid regional ticket cap")
    # The 万 UI abbreviates the balance. Never spend on that approximation.
    headroom = cap - balance
    return {"region":region, "display":raw, "displayed_balance":balance, "cap":cap,
            "balance_quantum":quantum, "displayed_headroom":headroom,
            "risk":"over_cap" if headroom < -quantum + 1 else
                   "not_near_cap" if headroom >= quantum + 10000 else "near_cap_needs_exact_balance"}


def ticket_receipt(root, day):
    return root / "state" / f"endfield-cloud-region-tickets-{day}.json"


def reviewed_tickets(root, day):
    from endfield_extra_audit import png
    try:
        record = json.loads(ticket_receipt(root, day).read_text("utf8"))
    except FileNotFoundError:
        record = {}
    except (OSError, ValueError):
        record = {"invalid":True}
    if not isinstance(record,dict) or not isinstance(record.get("regions", {}), dict):
        record = {"invalid":True}
    results = {}
    for region in ("valleyiv","wuling"):
        row = record.get("regions", {}).get(region)
        if row is None:
            results[region] = {"status":"invalid" if record.get("invalid") else "missing"}
        elif not isinstance(row, dict):
            results[region] = {"status":"invalid"}
        elif row.get("status") != "verified":
            results[region] = {"status":"blocked","reason":row.get("reason")}
        else:
            try:
                if record["game_day"] != day or row["region"] != region:
                    raise ValueError("Wrong ticket scope")
                png(row["evidence"], root)
                # Keep the receipt internally consistent after hashing its frame.
                parsed = parse_ticket_display(region,row["display"])
                if any(row.get(k) != v for k,v in parsed.items()):
                    raise ValueError("Ticket fields disagree with the recorded display")
            except (OSError, ValueError, TypeError, KeyError):
                row = {"status":"invalid"}
            results[region] = row
    if (all(item["status"]=="verified" for item in results.values()) and
            len({item["evidence"]["sha256"] for item in results.values()}) != 2):
        return {region:{"status":"invalid"} for region in results}
    return results


def inspect_tickets(root, src, review):
    from endfield_cloud import inspect_page
    from endfield_cloud_shopping import native_read
    from endfield_extra_audit import sha
    from runner import atomic_json, game_day
    day = game_day()
    path = ticket_receipt(root, day)
    rows = reviewed_tickets(root, day)

    def report():
        complete = all(row["status"] == "verified" for row in rows.values())
        return {"game_day": day, "status": "verified" if complete else "partial",
                "game_action_performed": False, "regions": rows}

    for region, page in (("valleyiv", "tickets-valley"), ("wuling", "tickets-wuling")):
        if rows[region]["status"] == "verified":
            continue
        if (root / "STOP").exists() or game_day() != day:
            raise RuntimeError("STOP or game-day change before regional navigation")
        try:
            result = inspect_page(root, src, page, review)
            review = Path(result["screen"])
            if result["status"] != "page_reached":
                raise RuntimeError("MaaEnd did not reach the regional ticket page")
            _, value = native_read(root, src, lambda _, ocr: read_tickets(region, ocr), saved_screen=review)
            proof = {"path": str(review), "sha256": sha(review)}
            if any(row.get("evidence", {}).get("sha256") == proof["sha256"] for row in rows.values()):
                raise ValueError("The two regional balances need distinct page evidence")
            rows[region] = {"status": "verified", **value, "evidence": proof}
        except (OSError, ValueError, RuntimeError) as err:
            rows[region] = {"status": "blocked", "reason": str(err)}
        if game_day() != day:
            raise RuntimeError("Game day changed while inspecting regional balance")
        atomic_json(path, report())
    return report()


def read_recycle_reminder(region, frame, ocr):
    title = {"valleyiv":"四号谷地", "wuling":"武陵"}[region]
    if (not ocr([25,8,305,37], title) or not ocr([165,49,131,28], "^采集提示$")
            or frame[55:70,180:278,:3].mean() < 140):
        raise ValueError("Exact regional map and selected gathering tab required")
    rows = []
    for y in (83, 116, 149, 182, 215, 248):
        name = ocr([53,y,225,24], r"^有.+达到储存上限$")
        if name:
            rows.append(name)
    return rows


def reconcile_recycle(root, src, step, result_image):
    """The original successful pinned run plus a cleared identical reminder list."""
    from endfield_cloud import active_attempt_file, verify_visual
    from endfield_cloud_shopping import native_read
    from endfield_extra_audit import sha
    from runner import game_day
    import uuid
    if step not in {"recycle-valleyiv","recycle-wuling"}:
        raise ValueError("Choose one exact regional recycle scope")
    day, region = game_day(), step.removeprefix("recycle-")
    report = json.loads(active_attempt_file(root,day,step).read_text("utf8"))
    run = Path(report["run"]).resolve(strict=True)
    run.relative_to((root / "runs").resolve(strict=True))
    supplied = result_image.resolve(strict=True)
    supplied.relative_to(root.resolve(strict=True))
    after = root/"evidence"/f"endfield-recycle-review-{uuid.uuid4().hex}.png"
    after.write_bytes(supplied.read_bytes())
    # Bind to the original task, never a second mutation.
    before = Path(report["extra"]["review"]["evidence"]["path"])
    before.resolve(strict=True).relative_to(root.resolve(strict=True))
    if (sha(before) != report["extra"]["review"]["evidence"]["sha256"]
            or report["status"] != "awaiting_visual_verification"
            or report["entry"] != "ResourceRecycleStationStart"
            or report["extra"]["region"] != region
            or supplied.stat().st_mtime < (run/"after.png").stat().st_mtime):
        raise ValueError("No matching earlier recycle submission followed by this view")
    parser = lambda frame,ocr:read_recycle_reminder(region,frame,ocr)
    _, initial = native_read(root,src,parser,saved_screen=before)
    _, final = native_read(root,src,parser,saved_screen=after)
    marker = RECYCLE_MARKER
    common = [r for r in initial if r != marker]
    if marker not in initial or marker in final or not common or common != final:
        raise ValueError("Cannot prove the specific collection reminder cleared")
    facts = {"outcome":"collected", "visually_confirmed":True, "region_screen_reviewed":region,
             "gathering_reminders_reviewed":True, "recycle_available":False,
             "evidence_sha256":sha(after), "method":"same_region_reminder_cleared",
             "reward_popup_reviewed":False, "reward_quantity_verified":False,
             "reminders_before":initial, "reminders_after":final}
    return verify_visual(root,step,after,"MaaEnd completed the remote pickup and OCR confirmed the same region's full recycling reminder cleared; quantity not verified.",facts,locked=True,recycle_effect_verified=True)


def checklist_rows(checks, tickets):
    from endfield_extras import policy
    names = {"valleyiv":"四号谷地","wuling":"武陵","monitoring":"环境监测","gifts":"谷地人文物产"}
    labels = {"outpost-trading":"据点高单价交易", "exclusion-zone-rewards":"重建禁区维护奖励","elastic-sell":"卖出","elastic-buy":"购入","tail":"尾款","transfer":"仓储节点",
              "recycle":"远程回收","environment-monitoring":"城郊与首墩","ticket-balance":"调度券"}
    good = {"verified","verified_on_previous_route","verified_supervised"}
    depots = {"OriginiumSciencePark": "源石研究园", "OriginLodespring": "矿脉源区",
              "PowerPlateau": "供能高地", "WulingCity": "武陵城", "TestArea": "试验园区"}
    for region, rows in checks.items():
        done, missing, reasons = [], [], []
        warehouse = [status for step, status in rows.items() if step.startswith("transfer-")]
        for step, status in rows.items():
            family, _, key = step.partition("-")
            name = depots.get(key, key) if family == "transfer" else labels.get(step, labels.get(family, step))
            if family == "gift":
                name = ("原价" if key.startswith("regular-") else "折扣") + policy()["gifts"][key.removeprefix("regular-")][0]
            if status in good:
                done.append(f"{name} {tickets[region]}" if step == "ticket-balance" and region in tickets else name)
            else:
                missing.append(name)
                why = {"missing": "缺少回执", "recorded_limited": "受限", "invalid": "回执无效"}.get(status, "未通过验收")
                if why not in reasons:
                    reasons.append(why)
        detail = "地区日常" if warehouse else "城郊与首墩"
        if region == "gifts":
            detail = f"逐种核对折扣、库存与可购数量，已验收 {len(done)}/{len(rows)}"
        if warehouse:
            detail += f"，仓储已验收 {sum(s in good for s in warehouse)}/{len(warehouse)}"
        yield names[region], detail, "、".join(done), "、".join(missing), "、".join(reasons)


RECYCLE_MARKER = "有回收站资源达到储存上限"


def recycle_once(root, src, step, reviewed_frame):
    """Maa OCR preflight -> one regional native submission -> independent reread."""
    import datetime as dt
    from endfield_cloud import inspect_page, run_task, observe_extra, active_attempt_file
    from endfield_cloud_shopping import native_read
    from endfield_extra_audit import sha
    from endfield_cloud_audit import checked_step
    from runner import game_day
    if step not in {"recycle-valleyiv","recycle-wuling"}:
        raise ValueError("Choose one exact regional recycle scope")
    day, region = game_day(), step.removeprefix("recycle-")
    page = "recycle-valley" if region == "valleyiv" else "recycle-wuling"
    prior = active_attempt_file(root,day,step)
    from endfield_cloud import attempt_file, independent_recycle_failure
    recover = (prior.exists() and prior == attempt_file(root,day,step)
               and independent_recycle_failure(root,day,prior,"regional-tickets"))
    if prior.exists() and not recover:
        status = checked_step(root,day,step)
        if status == "verified":
            return {"status":"already_verified","step":step}
        if status != "awaiting_visual_verification":
            raise ValueError("Unresolved recycle attempt; do not replay")
        after = inspect_page(root,src,page,reviewed_frame)
        if after["status"] != "page_reached":
            raise ValueError("Could not read regional post-collection view")
        return reconcile_recycle(root,src,step,Path(after["screen"]))
    view = inspect_page(root,src,page,reviewed_frame)
    if view["status"] != "page_reached":
        raise ValueError("Could not open exact regional gathering view")
    before = Path(view["screen"])
    def parse(frame,ocr):
        rows = read_recycle_reminder(region,frame,ocr)
        empty = bool(ocr([36,76,226,75],r"^暂无.*"))
        return rows,empty
    _, (rows,empty) = native_read(root,src,parse,saved_screen=before)
    available = RECYCLE_MARKER in rows
    if empty and rows:
        raise ValueError("Contradictory reminder screen")
    if not available and rows and all(v=="有稀有采集物达到储存上限" for v in rows):
        return {"status":"partial","reason":"rare_only_station_unconfirmed","step":step,
                "visible_rows":len(rows),"screen":str(before),"collection_submitted":False}
    if not available and (not empty or rows):
        raise ValueError("No positive recycle reminder or explicit empty list; do not submit")
    review = {"game_day":day,"phase":"recycle","region":region,"unit":None,"cycle":0,
              "reviewed_at":dt.datetime.now(dt.timezone.utc).isoformat(),"supervised":True,
              "machine_review":"MaaFramework OCR", "region_screen_reviewed":region,
              "gathering_reminders_reviewed":True,"recycle_available":available,
              "evidence":{"path":str(before),"sha256":sha(before)}}
    if not available:
        if recover:
            raise ValueError("Keep original entrance failure until a station is available")
        return observe_extra(root,step,dict(review,outcome="nothing_collectible"),locked=True)
    task = run_task(root,src,step,before,review,resume_recycle=recover)
    if task["status"] != "awaiting_visual_verification":
        return task
    after = inspect_page(root,src,page,Path(task["run"])/"after.png")
    if after["status"] != "page_reached":
        raise ValueError("Submission finished, but post-collection view unavailable; do not replay")
    return reconcile_recycle(root,src,step,Path(after["screen"]))

DEPOT_SUBMIT = {
    "manual_pack_reserved": ("DeliveryJobsFillToMaxNextStep", {
        "DeliveryJobsFillToMaxNextStep":{"next":["DeliveryJobsInCargoRedistributionBid"],"max_hit":1},
        "DeliveryJobsInCargoRedistributionBid":{"action":"DoNothing","next":[]}}),
    "manual_transfer_reserved": ("DeliveryJobsQuickTransfer", {
        "DeliveryJobsQuickTransfer":{"next":["DeliveryJobsQuickTransferConfirm","InNoticeRewards"],"max_hit":1},
        "DeliveryJobsQuickTransferConfirm":{"next":["InNoticeRewards"],"max_hit":1},
        "InNoticeRewards":{"action":"DoNothing","next":[]}}),
}


def cargo_labels(labels):
    title, gauge, fill, choose = ("".join((v or "").split()) for v in labels)
    # The large zero may read as O. No other digit substitution is allowed.
    empty = re.fullmatch(r"[0O]/([1-9][0-9]{2,4})", gauge)
    if (title != "精密制品货物一览" or not empty or fill != "填充至满"
            or choose != "选择要放入的货物"):
        raise ValueError(f"Cargo list or empty box not confirmed: {labels!r}")
    return int(empty[1])


def cargo_unchanged(before, released):
    """Compare the empty gauge, expected payment and disabled checkout control."""
    from PIL import Image, ImageStat, ImageChops
    with Image.open(before) as a, Image.open(released) as b:
        if a.size != b.size or a.size != (1280,720):
            return False
        for box in ((1172,101,1252,138), (1137,609,1240,637), (1041,643,1246,686)):
            diff = ImageChops.difference(a.crop(box).convert("RGB"), b.crop(box).convert("RGB"))
            if max(ImageStat.Stat(diff).mean) > 1:
                return False
    return True


def powder_type_page(panel):
    """The same caption commits an order from the packing screen. Require the type selector."""
    panel.reject_prompt()
    panel.one(".*仓储节点/货物装箱",(20,6,335,60))
    panel.one("选择装箱货物类型",(21,80,220,138))
    panel.one("大型货箱",(1160,145,1280,195))
    panel.one("精密制品",(30,180,200,245))
    panel.one("下一步",(1100,630,1240,700))
    if panel.find(".*(货箱总容量|放入数量|填充至满|快速转交|开始运送|购买|支付).*"):
        raise ValueError("Not an isolated cargo type selection")


def inspect_cargo(root, src, node, reference, cell, *, search_blue_iron=False, recheck_pack=None, powder_type=None):
    """Hold a reviewed icon to capture its tooltip. Never select Fill or Next."""
    from uuid import uuid4
    from endfield_cloud import capture, controller, prior_attempts, window, window_pid
    from endfield_mxu_basic import match_review
    from endfield_valley_transfer import NODES, WULING, day, now, legacy_guard, path
    from supervised_evidence import contained
    from runner import atomic_json
    if node not in (NODES | WULING) or not reference or (not cell and not search_blue_iron):
        raise ValueError("Review a named depot, empty cargo list and material cell first")
    if search_blue_iron:
        if node not in NODES or cell is not None:
            raise ValueError("Blue-iron search is Valley-only and detects the current card")
    else:
        column, row = cell
        if not (1 <= column <= 5 and 1 <= row <= 4):
            raise ValueError("Only full cells on the initial cargo screen are eligible")
    moment = now()
    legacy_guard(root, node, moment)
    journal=path(root,node,moment)
    pending=prior_attempts(root,day(moment),"transfer-"+node)
    if recheck_pack:
        from endfield_valley_transfer import expired_pack
        expired_pack(root,node,moment,recheck_pack)
        if pending != [journal]:
            raise ValueError("Other unsettled operations prevent reinspection")
    elif journal.exists() or pending:
        raise ValueError("Resolve prior operations before inspecting a new cargo order")
    hwnd = window(src)
    pid = window_pid(hwnd)
    ctl = controller(src,expected_window=(hwnd, pid))
    folder = root/"runs"/("cargo-inspection-"+uuid4().hex)
    if powder_type:
        from endfield_daily_scope import enabled
        from daily_vision import Frame
        if not enabled("sandleaf_only") or not cell or search_blue_iron or recheck_pack:
            raise ValueError("Refresh is only for an unreserved powder inspection")
        first = capture(ctl,folder/"type.png")
        match_review(first,contained(root,powder_type))
        powder_type_page(Frame(first.read_bytes(),"endfield"))
        before=contained(root,reference)
    else:
        before = capture(ctl,folder/("initial.png" if search_blue_iron else "before.png"))
    match_review(before,contained(root,reference))
    from endfield_cloud_shopping import native_read
    # The gray inventory text is too small for full-screen text detection.
    # Isolate it for recognition without replacing the original evidence.
    from PIL import Image, ImageOps
    with Image.open(before) as source:
        gray = source.convert("L")
    panel = Image.new("RGB", (1280,720), "white")
    boxes = ((26,97,150,120), (1187,104,1249,134), (1105,170,1171,195), (160,625,350,653))
    areas = []
    for index, box in enumerate(boxes):
        crop = ImageOps.invert(ImageOps.autocontrast(gray.crop(box)))
        size = (crop.width * 4, crop.height * 4)
        offset = (32, 20 + index * 170)
        panel.paste(crop.resize(size), offset)
        areas.append([*offset,*size])
    panel.save(folder/"labels.png")
    def inspect(frame, ocr):
        return cargo_labels([ocr(area, ".+") for area in areas])
    _, capacity = native_read(root, src, inspect, saved_screen=folder/"labels.png", recognition_only=True)
    if powder_type:
        from endfield_valley_transfer import BOX_VOLUMES
        if capacity != BOX_VOLUMES[node]:
            raise ValueError("Different depot capacity")
        second = capture(ctl,folder/"type-confirmed.png")
        match_review(second,first)
        powder_type_page(Frame(second.read_bytes(),"endfield"))
        if ((root/"STOP").exists() or day()!=day(moment) or window(src)!=hwnd or window_pid(hwnd)!=pid
                or prior_attempts(root,day(moment),"transfer-"+node) or journal.exists()):
            raise ValueError("Review the original inventory and session")
        match_review(capture(ctl,folder/"type-final.png"),second)
        if not ctl.post_click(1140,661).wait().succeeded:
            raise RuntimeError("Inventory navigation unconfirmed")
        time.sleep(1.0)
        # Freeze the new list and tooltip close together before ongoing production
        # changes the live stock. A mismatched quantity still prevents packing.
        fresh=capture(ctl,folder/"before.png")
        match_review(fresh,before)
        if not cargo_unchanged(before,fresh):
            raise ValueError("Reviewed empty box changed")
        before=fresh
    current = capture(ctl,folder/"current.png")
    if powder_type:
        # exFAT rounds write times to a two-second boundary. Keep the strict
        # timestamp check and let the fresh capture's timestamp arrive.
        delay=before.stat().st_mtime-time.time()
        if 0 < delay <= 2:
            time.sleep(delay+.02)
    match_review(current,before)

    def check():
        if ((root/"STOP").exists() or day() != day(moment)
                or window(src) != hwnd or window_pid(hwnd) != pid):
            raise RuntimeError("Cloud window changed or inspection stopped")
    check()
    geometry = None
    if search_blue_iron:
        from endfield_cargo_scroll import find_blue_card
        geometry, before = find_blue_card(ctl, before, folder, check,
            lambda role: capture(ctl, folder/(role+".png")))
        column, top = geometry
        # Native Maa OCR re-verifies the selected volume on the immutable
        # full card; the search OCR alone cannot grant even a tooltip hold.
        from endfield_cargo_scroll import card_boxes, same_card
        with Image.open(before) as source:
            crop=ImageOps.invert(ImageOps.autocontrast(source.convert("L").crop(card_boxes(column,top)[1])))
        volume_panel=Image.new("RGB",(1280,720),"white")
        enlarged=crop.resize((crop.width*4,crop.height*4))
        volume_panel.paste(enlarged,(32,32))
        volume_path=folder/"candidate-volume.png"
        volume_panel.save(volume_path)
        _, volume=native_read(root,src,lambda frame,ocr:ocr([32,32,*enlarged.size],r"^20$"),
                             saved_screen=volume_path,recognition_only=True)
        if (volume or "").strip()!="20":
            raise ValueError("Native Maa OCR did not verify candidate volume 20")
        check()
        hover_frame=capture(ctl,folder/"pre-hover.png")
        match_review(hover_frame,before)
        with Image.open(before) as a, Image.open(hover_frame) as b:
            if not same_card(a,b,column,top):
                raise ValueError("Selected card changed during native OCR")
        if not cargo_unchanged(before,hover_frame):
            raise ValueError("Box changed during candidate native OCR")
        x,y=79+(column-1)*74, top+30
        cell=[column,top]
    else:
        x,y = 79 + (column-1)*74, 178 + (row-1)*112
    held, after = capture_cargo_detail(ctl, x, y, check, lambda role: capture(ctl,folder/(role+".png")))
    from endfield_extra_audit import sha
    unchanged = cargo_unchanged(before, after)
    report = {"node":node,"cell":list(cell),"capacity":capacity,"pid":pid,
              "status":"detail_review_required" if unchanged else "unknown",
              "empty_indicators_unchanged":unchanged,
              "frame_hashes":{p.name:sha(p) for p in (before, held, after)},
              "before":str(before), "detail":str(held), "screen":str(after)}
    if search_blue_iron:
        report["layout"]="scrolled_blue_iron"
    else:
        from endfield_daily_scope import enabled
        if enabled("sandleaf_only"):
            report["layout"]="sandleaf_powder"
    if recheck_pack:
        report["unsubmitted_pack_sha256"]=recheck_pack
    atomic_json(folder/"inspection.json",report)
    if not unchanged:
        raise RuntimeError(f"Cargo state changed during inspection, inspect without resending: {folder}")
    return report


def search_material(root,src,node,reference):
    from endfield_valley_transfer import NODES,WULING
    from endfield_cargo_review import inspect_saved
    from endfield_daily_scope import enabled
    if enabled("sandleaf_only"):
        raise ValueError("Use inspect-cargo --cell on the reviewed 砂叶粉末 card only")
    if node in NODES:
        expected,cells="精选荞愈胶囊",((1,1),(2,1),(5,1))
    elif node in WULING:
        expected,cells="赤铜耐压罐（惰气）",((1,3),(2,3),(3,3))
    else:
        raise ValueError("Unknown depot")
    checks=[]
    for cell in cells:
        # inspect_cargo stops on a changed empty gauge, payment or submission control.
        record=inspect_cargo(root,src,node,reference,cell)
        receipt=Path(record["screen"]).with_name("inspection.json")
        try:
            result=inspect_saved(root,receipt)
        except ValueError as exc:
            checks.append({"cell":cell,"reason":str(exc),"review":str(receipt)})
            continue
        checks.append(dict(result,cell=cell,review=str(receipt)))
        if result["status"]=="stock_conflict":
            break
        if result["status"]=="consistent" and result["item_name"]==expected and result["item_volume"]==50:
            return dict(status="material_review_required",node=node,checks=checks,review=str(receipt),
                        packing_submitted=False)
    return dict(status="partial",node=node,checks=checks,packing_submitted=False)


def capture_cargo_detail(ctl, x, y, check, capture):
    check()
    try:
        if not ctl.post_touch_down(x,y).wait().succeeded:
            raise RuntimeError("Cargo detail hold uncertain")
        time.sleep(1.6)
        check()
        held = capture("detail")
    finally:
        if not ctl.post_touch_up().wait().succeeded:
            raise RuntimeError("Cargo detail release uncertain")
    time.sleep(0.7)
    check()
    return held, capture("released")


def reserved_pack_button(entry, config, review):
    # Cloud latency text overlaps the native checkmark. Confirm the caption,
    # enabled yellow control and exact full gauge together, on one frame.
    size = review["capacity"]
    return {**config, entry:{**config[entry], "recognition":"And", "box_index":0,
        "all_of":[
            {"recognition":"OCR","roi":[1132,640,80,44],"expected":["^下一步$"]},
            {"recognition":"ColorMatch", "roi":[1050,650,78,26],
             "method":4, "lower":[215,185,0], "upper":[255,255,95], "count":1150},
            {"recognition":"OCR","roi":[1100,94,155,46],"expected":[f"^{size}/{size}$"]},
            "DeliveryJobsCheckCargoFilledToMax"]}}


def quick_quote(review, previous=None):
    """For daily quick transfer only. No yellow self-delivery and no second bid."""
    from endfield_valley_transfer import ready
    ready(review)
    quote = review.get("quick_quote", {})
    # The payout shown after publication can include modifiers. Do not infer
    # the actual tail by subtracting a deposit from the nominal bid.
    pending = quote.get("tail") is None and quote.get("tail_shown_after_publication") is True
    if pending:
        total, paid = quote.get("nominal_bid"), quote.get("deposit")
        if (type(total) is not int or type(paid) is not int or total <= 0 or paid * 10 != total * 3
                or quote.get("bid_display") != (f"{total//1000/10:g}万" if total >= 100000
                                                else f"{total//100/100:g}万")):
            raise ValueError("Verify the displayed bid and the explicit 30 percent deposit")
    if (review.get("order_state") != "quoted_unpublished"
            or quote.get("order_reference") != review["order_reference"]
            or quote.get("node") != review["node"]
            or quote.get("screen_sha256") != review["evidence"]["sha256"]
            or type(quote.get("deposit")) is not int or quote["deposit"] <= 0
            or (not pending and (type(quote.get("tail")) is not int or quote["tail"] < 0))
            or not quote["deposit"] or quote.get("paid_cost") != 0 or type(quote["paid_cost"]) is not int):
        raise ValueError("Check the white quick-transfer quote, deposit, pending tail and no paid cost")
    if previous is not None:
        original = quick_quote(previous)
        if any(quote.get(k) != original.get(k) for k in ("node", "order_reference", "deposit", "tail",
                "paid_cost", "tail_shown_after_publication", "nominal_bid", "bid_display")):
            raise ValueError("White quick-transfer quote changed after packing")
    return quote


def submit_depot(root, src, node, frame):
    """Submit only the reviewed pack or transfer control for one reserved order."""
    import uuid
    from contextlib import ExitStack
    from endfield_cloud import bind_source_tasker, capture, prior_attempts, window
    from endfield_mxu_basic import match_review
    from endfield_extra_audit import sha
    from endfield_valley_transfer import day, now, path, read_record, check_frame, ready
    from supervised_evidence import contained, verify_record_evidence
    from maa_source import PINS, catalog
    from runner import atomic_json
    moment = now()
    journal = path(root,node,moment)
    record = read_record(journal,node,moment)
    verify_record_evidence(root,record)
    if record["status"] not in DEPOT_SUBMIT or record.get("transport") != "cloud" or record.get("version") != PINS["endfield"][1]:
        raise ValueError("Review and reserve the exact CloudWeb order and the intended phase first")
    from endfield_valley_transfer import bound_powder_quote
    review = check_frame(root,record["latest"],node,moment,fresh=True,transport="cloud",
                         recorded_quote=bound_powder_quote(record))
    ready(review)
    if record["status"] == "manual_pack_reserved":
        from endfield_cargo_review import check_reservation
        check_reservation(root, review)
    frame = contained(root, frame)
    if sha(frame) != review["evidence"]["sha256"] or frame != contained(root, review["evidence"]["path"]):
        raise ValueError("Use the exact reserved image")
    # Ignore only this phase's already verified reservation, never another open order.
    if [item for item in prior_attempts(root,day(moment),"transfer-"+node) if item != journal]:
        raise ValueError("An unrelated game input is not settled")
    from endfield_cloud_audit import checked_step
    if checked_step(root,day(moment),"tail-"+review["region"]) != "verified":
        raise ValueError("Missing verified regional tail review")
    stage = record["status"]
    from endfield_daily_scope import enabled
    if enabled("sandleaf_only"):
        from endfield_valley_transfer import powder_cargo
        if not powder_cargo(review) or not enabled("quick_transfer"):
            raise ValueError("Only a reviewed full box of 砂叶粉末 and white quick transfer are permitted")
    if stage == "manual_transfer_reserved" and enabled("quick_transfer"):
        quick_quote(review)
    entry, override = DEPOT_SUBMIT[stage]
    if stage == "manual_pack_reserved":
        override = reserved_pack_button(entry, override, review)
    attempt = root/"state"/f"endfield-cloud-depot-{day(moment)}-{node}-{stage}.json"
    if attempt.exists():
        raise ValueError("Reserved control already attempted; inspect the quote/order, do not replay")
    run = root/"runs"/f"endfield-depot-{uuid.uuid4().hex}"
    run.mkdir(parents=True)
    with ExitStack() as stack:
        hwnd = window(src)
        ctl,res,tasker = bind_source_tasker(src,root,run,catalog("endfield")["controller"],stack)
        if not set(override) <= set(res.node_list):
            raise ValueError("Pinned MaaEnd depot action unavailable")
        before = capture(ctl,run/"before.png")
        match_review(before,frame)
        if stage=="manual_transfer_reserved" and enabled("quick_transfer"):
            from daily_vision import Frame
            from endfield_coverage import quick_quote as read_quote
            observed=read_quote(Frame(before.read_bytes(),"endfield"),
                                original=Frame(frame.read_bytes(),"endfield"))
            quoted=review["quick_quote"]
            if observed["region"]!=review["region"] or any(observed[k]!=quoted.get(k)
                    for k in ("nominal_bid","bid_display","deposit") if k=="deposit" or quoted.get("tail") is None):
                raise ValueError("Live quick quote differs from the reserved order")
            match_review(capture(ctl,run/"quote-check.png"),before)
        if (root/"STOP").exists() or window(src)!=hwnd or day()!=day(moment):
            raise RuntimeError("CloudWeb window or current game day changed")
        # Use an explicit start so MaaEnd must positively recognize rather than
        # directly executing an entry action on the reviewed page.
        start = "DotReservedDepotStart"
        p = {**override, start:{"next":[entry],"timeout":3000}}
        request = {"controller":"CloudWeb","game_day":day(moment),"commit":PINS["endfield"][2],
                   "node":node,"reservation_sha256":sha(journal),"entry":start,"override":p}
        atomic_json(run/"request.json",request)
        receipt = {**request,"status":"submitting","run":str(run),"before_sha256":sha(before),
                   "request_sha256":sha(run/"request.json")}
        with attempt.open("x",encoding="utf8") as stream:
            json.dump(receipt,stream,ensure_ascii=False)
        job = None
        try:
            job = tasker.post_task(start,p)
            deadline = time.monotonic() + 35
            while not job.done:
                if (root/"STOP").exists() or day()!=day(moment) or time.monotonic() >= deadline:
                    raise RuntimeError("Depot submission outcome unknown; do not replay")
                time.sleep(.2)
            after = capture(ctl,run/"after.png")
            receipt.update(status="awaiting_order_review" if job.succeeded else "unknown",
                           after_sha256=sha(after))
        except BaseException:
            receipt["status"] = "unknown"
            if job is not None and not job.done:
                tasker.post_stop().wait()
            raise
        finally:
            atomic_json(attempt,receipt)
    return receipt


def pack_held_before_input(root, day, node, journal, record, step):
    """A reviewed external rejection holds the original depot, not a separate shop."""
    from endfield_valley_transfer import check_frame, now, ready
    from supervised_evidence import contained, seal, sha, verify_record_evidence
    from endfield_extras import policy
    if step not in {"elastic-sell", "elastic-buy", *("gift-"+key for key in policy()["gifts"])}:
        return False
    if (record.get("transport") != "cloud" or record.get("status") != "manual_pack_reserved"
            or [event["action"] for event in record["events"]] != ["reserve"]
            or record["latest"].get("order_state") != "ready_to_pack"
            or any((root/"state").glob(f"endfield-cloud-depot-{day}-{node}-*"))):
        return False
    marker = root/"state"/f"endfield-cloud-held-{day}-{node}.json"
    if not marker.is_file():
        return False
    audit = json.loads(marker.read_text("utf8"))
    if (seal(audit) != audit or audit.get("status") != "approval_denied_before_launch"
            or audit.get("journal_sha256") != sha(journal.read_bytes())
            or audit.get("node") != node or audit.get("game_day") != day
            or audit.get("same_unsubmitted_pack_reviewed") is not True):
        return False
    review = check_frame(root,record["latest"],node,now(),transport="cloud")
    ready(review)
    verify_record_evidence(root,audit)
    before = contained(root,review["evidence"]["path"])
    after = contained(root,audit["after"]["path"])
    if after.stat().st_mtime <= journal.stat().st_mtime or before == after:
        return False
    from PIL import Image, ImageChops, ImageStat
    with Image.open(before) as a, Image.open(after) as b:
        if a.size != (1280,720) or b.size != a.size:
            return False
        # The moving fill gauge is not the numeric capacity. Compare the actual
        # stock grid, selected amount, capacity and unsubmitted control separately.
        for area in ((34,104,414,600),(1044,55,1277,159),(178,612,291,647),(1030,607,1280,688)):
            diff = ImageChops.difference(a.crop(area).convert("RGB"), b.crop(area).convert("RGB"))
            if max(ImageStat.Stat(diff).mean) > 3:
                return False
    return True


def independent_monitor_failure(root, day, candidate, step):
    """A terminal pinned camera-route failure can't be replayed as a transaction."""
    from endfield_extra_audit import sha, within
    from maa_source import PINS
    import endfield_cloud_navigation as nav
    original = root/"state"/f"endfield-cloud-{day}-environment-monitoring.attempt.json"
    if (candidate.name not in {p.name for p in (original,nav.retry_file(original),nav.maps_file(original))}
            or step == nav.MONITORING or (step not in ("auto-collect", "visit-friends", "dijiang-cabins", "close", "claim-daily-rewards", "claim-daily-rewards-post-fight")
                                           and not any(step in group for group in groups().values()))):
        return False
    try:
        row = json.loads(candidate.read_text("utf8"))
        keys = {"game_day":day,"step":"environment-monitoring","controller":"CloudWeb",
                "commit":PINS["endfield"][2],"entry":"EnvironmentMonitoringMain"}
        if row.get("status") != "failed" or any(row.get(k)!=v for k,v in keys.items()):
            return False
        run = within(row["run"],root/"runs")
        inputs = json.loads((run/"request.json").read_text("utf8"))
        return (all(inputs.get(k)==v for k,v in keys.items()) and
                all(row.get(k)==sha(run/name) for k,name in (
                    ("before_sha256","before.png"),("after_sha256","after.png"),("request_sha256","request.json"))))
    except (OSError, ValueError, TypeError, KeyError):
        return False
