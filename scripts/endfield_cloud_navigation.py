"""Narrow recovery for a CloudWeb Dijiang navigation-only failure."""
from datetime import datetime
import json
from pathlib import Path
import re

from endfield_mxu_basic import digest

STEP = "safe-maintenance"
ENTRY = "DijiangRewards"
FAILED_NODE = "__ScenePrivateMapDijiangEnterTeleport"
CLOUD_CONFIRM = "DotCloudDijiangTeleportConfirm"
NAVIGATION = {
    ENTRY: "DoNothing", "SceneEnterMenuDijiangControlNexus": "DoNothing",
    "SceneEnterWorldDijiang": "Custom", "SceneEnterMapAny": "DoNothing",
    "__ScenePrivateWorldEnterMapAny": "Custom", "__ScenePrivateAnyEnterMapSuccess": "DoNothing",
    "__ScenePrivateMapAnyEnterWorldDijiang": "DoNothing",
    "__ScenePrivateMapAnyEnterMapDijiang": "DoNothing",
    "__ScenePrivateMapNotDijiangEnterMapDijiang": "Click",
    "__ScenePrivateMapAnyEnterMapDijiangSuccess": "DoNothing", FAILED_NODE: "Click",
}
INVENTORY = "inventory"
INVENTORY_ENTRY = "ProtocolSpaceSchedule"
INVENTORY_NODES = dict([
    (INVENTORY_ENTRY, "DoNothing"), ("ProtocolSpaceScheduleEnabled", "DoNothing"),
    ("SupplyPlanMain", "Custom"), ("SyncItemData", "DoNothing"),
    ("SyncItemDataBegin", "DoNothing"), ("SceneEnterMenuValuablesProgressionTab", "DoNothing"),
    ("SceneEnterMenuValuables", "DoNothing"), ("SceneAnyEnterWorld", "DoNothing"),
    ("__ScenePrivateAnyExit", "ClickKey"), ("__ScenePrivateAnyEnterWorldSuccess", "DoNothing"),
    ("__ScenePrivateWorldEnterMenuValuables", "DoNothing"), ("__ScenePrivateWorldEnterMenuList", "Custom"),
    ("__SceneImageCheck", "DoNothing"), ("__SceneImageCheckDialogIn", "DoNothing"),
    ("__SceneImageCaptureUid", "Custom"), ("__SceneImageCheckFinishSave", "Custom"),
    ("__SceneImageCheckFinishExit", "DoNothing"), ("__SceneImageCheckFinishExitSuccess", "DoNothing"),
    ("__ScenePrivateMenuListEnterMenuValuables", "Custom"),
    ("__ScenePrivateAnyEnterMenuValuablesWaitExpired", "DoNothing"),
    ("__ScenePrivateAnyEnterMenuValuablesSuccess", "DoNothing"),
    ("__ScenePrivateMenuValuablesEnterProgressionTab", "Click"),
    ("__ScenePrivateAnyEnterProgressionTabSuccess", "DoNothing"),
    ("SyncItemDataInProgressionTab", "DoNothing"),
])
CURRENCY = "inventory-currency-fallback"
CURRENCY_READY = "DotCloudCurrencyFromReviewedStage"
CURRENCY_ACTIONS = {
    "ProtocolSpaceSchedule": "DoNothing", "ProtocolSpaceScheduleEnabled": "DoNothing",
    "SceneEnterMenuOperationalManualIndex": "DoNothing",
    "__ScenePrivateMenuOperationalManualEnterIndexTab": "Click",
    "__ScenePrivateAnyEnterMenuOperationalManualIndexSuccess": "DoNothing",
    "ProtocolSpaceEntry": "Custom", "ProtocolSpaceOperationalManualOpen": "Custom",
    "ProtocolSpaceOperationalManualSwitchProtocolSpaceTab": "Click",
    "ProtocolSpaceOperationalManualFindProtocolSpaceNormalEnable": "Click",
    "ProtocolSpaceNormalPrepareEnter": "DoNothing", "ProtocolSpaceLevelChoose": "Click",
}


def currency_entry_patch():
    def ocr(roi, text):
        return {"recognition": "OCR", "roi": roi, "expected": [text]}
    return {
        CURRENCY_READY: {"next": ["ProtocolSpaceEnterSpace"], "timeout": 5000},
        "ProtocolSpaceEnterSpace": {"recognition": "And", "all_of": [
            ocr([784, 53, 240, 50], "^锡币之祝$"),
            ocr([880, 642, 157, 34], "领取奖励消耗.*40"),
            ocr([1079, 644, 125, 31], "^进入协议空间$")], "box_index": 2}
    }


CREDIT_NOOP = "credit-ArsenalTicket-0"

def credit_item_patch():
    return {"CreditShoppingPriority1Item": {
        "recognition": "OCR", "roi": [79, 278, 1120, 21], "expected": ["^武库配额$"]
    }}

CURRENCY_NOOP = "currency-highest"
MONITORING = "environment-monitoring"
STEPS = {STEP: (ENTRY, "dijiang-navigation-only-v1"), INVENTORY: (INVENTORY_ENTRY, "inventory-pre-combat-v1"),
         MONITORING: ("EnvironmentMonitoringMain", "monitoring-partial-water-chimes-v1"),
         CURRENCY: (INVENTORY_ENTRY, "currency-confirm-not-submitted-v1"),
         CREDIT_NOOP: ("CreditShoppingShopping", "credit-arsenal-zero-action-v1"),
         CURRENCY_NOOP: (INVENTORY_ENTRY, "currency-no-weekdays-no-action-v1")}
NOOP = {CREDIT_NOOP, CURRENCY_NOOP}
ACTIVITY = "recover-activity-rewards"
ACTIVITY_ENTRY = "CloudClaimOneReviewedDaily"
STEPS[ACTIVITY] = (ACTIVITY_ENTRY, "daily-activity-recognition-zero-input-v1")
CABINS = "dijiang-cabins"
STEPS[CABINS] = (ENTRY, "cabins-exit-only-v1")
RETRYABLE = {STEP, CURRENCY, CABINS, *NOOP}
EVENT = re.compile(r"^\[([^]]+)\].*?\[Px(\d+)\].*?\[msg=([^]]+)\] \[details=(\{.*\})\]\s*$")
RELEVANT = {"Tasker.Task.Starting", "Tasker.Task.Failed", "Tasker.Task.Succeeded",
            "Node.Action.Starting", "Node.Action.Succeeded", "Node.Action.Failed", "Node.PipelineNode.Failed"}


MONITOR_ROUTES = ("ObservantSableChestedFowlbeast", "Waterlamp", "XiraniteNexus",
                  "BambooWaterChimes", "WitheredBranches", "CloudrestEcoSite")
# These rotating cards also use QuickTeleportSelect. They are not part of
# the older six-route recovery contract.
ROTATING_TELEPORTS = ("PierWaterwheel", "WaterTemperatureController")
JADE_PILLAR = ("CleansingJade", "SerenityGardenTianshiPillar")
CISTERN_PEACH = ("CisternOriginiumSlugs", "PeachTreeAtBabblesSHome")
INDOOR_RAINBOW = ("IndoorCrops", "Rainbow")
TRACKED_PAIRS = (JADE_PILLAR, CISTERN_PEACH, INDOOR_RAINBOW)
FIELD_TRIO = ("RainbowFin", "EcologyNearTheFieldLogisticsDepot", "TreeOfTheOldCourtyard")
PILLAR = "CollapsedTianshiPillar"
DEPOT_WATERFALL = ("EcologyNearTheFieldLogisticsDepot", "AnnularWaterfall")
DEPOT_ANCHOR = "__ScenePrivateMapWulingWulingCityEnterWorldWulingWulingCityFieldLogisticsDepotWest"
MONITOR_ANCHOR = "__ScenePrivateMapWulingMarkerStoneEnterWorldWulingMarkerStoneRestrictedArea"


def monitoring_patch(*, field_trio=False):
    """The cloud latency icon can cover the right edge of the white button template."""
    def confirm(next_nodes):
        return {"recognition":"And", "all_of":[
            "__TeleportMapAny",
            {"recognition":"OCR", "roi":[20, 7, 245, 41], "expected":["武陵"]},
            {"recognition":"OCR", "roi":[975, 45, 150, 38], "expected":["^协议传送点$"]},
            {"recognition":"OCR", "roi":[1154, 646, 61, 30], "expected":["^传送$"]}],
            "box_index":3, "action":"Click", "max_hit":1, "post_delay":600,
            "pre_wait_freezes":{"time":150,"target":[1040,638,170,48]}, "next":next_nodes}
    result = {}
    extra=FIELD_TRIO if field_trio else ()
    for route in MONITOR_ROUTES + ROTATING_TELEPORTS + DEPOT_WATERFALL + JADE_PILLAR + CISTERN_PEACH + INDOOR_RAINBOW + extra + (PILLAR, "MysteriousCryptidGraffiti"):
        native = route + "QuickTeleport"
        fallback = "DotMonitor" + route
        result[native+"Select"] = {"next":[native, fallback]}
        result[fallback] = confirm([native+"Done","[JumpBack]SceneWaitLoadingExit"])
    result[MONITOR_ANCHOR] = {"next":["[JumpBack]__ScenePrivateMapTeleportChoose",
        "[JumpBack]__ScenePrivateMapMarkerPanelClose", "__ScenePrivateMapTeleportConfirm",
        "__ScenePrivateMapTeleportAnchorLocked", "DotMonitorRestricted", "__ScenePrivateMapTeleportSuccess"]}
    result["DotMonitorRestricted"] = confirm(["[JumpBack]SceneWaitLoadingExit",
        "[JumpBack]__ScenePrivateMapTeleportTutorialConfirm", "[JumpBack]__ScenePrivateMapTeleportTutorialNext",
        "__ScenePrivateMapTeleportSuccess"])
    result[DEPOT_ANCHOR] = {"next":[name.replace("DotMonitorRestricted","DotMonitorDepot")
                                   for name in result[MONITOR_ANCHOR]["next"]]}
    result["DotMonitorDepot"] = confirm(result["DotMonitorRestricted"]["next"])
    result["__ScenePrivateMapAnyEnterMapOverview"] = {"next":[
        "__ScenePrivateMapDijiangEnterMapOverview","__ScenePrivateMapOtherAreaEnterMapOverview",
        "DotMonitorAreaOverview"]}
    result["DotMonitorAreaOverview"] = {
        "recognition":"And", "all_of":["__TeleportMapAny",
            {"recognition":"OCR","roi":[20,7,245,41],"expected":["武陵"]},
            {"recognition":"OCR","roi":[1035,632,140,52],"expected":["^地区总览$"]}],
        "box_index":2, "action":"Click", "max_hit":1, "post_wait_freezes":400,
        "next":["__ScenePrivateMapAnyEnterMapOverviewSuccess"]}
    return result


def check_depot_waterfall(scope, parent):
    depot, falls = DEPOT_WATERFALL
    failed = [(d["name"],d.get("reason"),d.get("parent_task_id")) for _,_,event,d in scope
              if event == "Node.PipelineNode.Failed"]
    sub = next((d["task_id"] for _,_,event,d in scope if event == "Node.Action.Starting"
                and d.get("name") == depot+"Execute" and d.get("parent_task_id") == parent), None)
    if not sub or failed != [(DEPOT_ANCHOR, "recognition_timeout", sub),
                             ("GoTo"+depot, "action_failed", parent),
                             (falls+"QuickTeleportSelect", "recognition_timeout", parent),
                             ("EnvironmentMonitoringLoop", "action_failed", 0)]:
        raise ValueError("Both monitored cards must have stopped before teleport")
    for suffix in ("Starting", "Succeeded"):
        expected = []
        for route in DEPOT_WATERFALL:
            names = [route+"Execute", "Accept"+route, "GoTo"+route+"Mission",
                     route+"TrackOrGoTo", "Track"+route]
            if route == depot:
                names.append("GoTo"+route)
                if suffix == "Starting":
                    names.append("GoTo"+route+"NotAtStartPos")
                names.extend(["SceneEnterWorldWulingWulingCityFieldLogisticsDepotWest", DEPOT_ANCHOR])
            else:
                names.extend([route+"InQuickTeleportMap", route+"QuickTeleportSelect"])
            job = [route+"Job"]
            expected.extend(job + names if suffix == "Starting" else names + job)
        expected.extend([depot+"Failed", falls+"Failed"])
        actual = [d["name"] for _,_,event,d in scope if event == "Node.Action."+suffix
                  and any(word in d.get("name","") for word in (*DEPOT_WATERFALL, "LogisticsDepotWest"))]
        if actual != expected:
            raise ValueError("Mismatched terminal navigation or already submitted card")
    errors = [d["name"] for _,_,event,d in scope if event == "Node.Action.Failed"]
    if errors != ["GoTo"+depot+"NotAtStartPos", "EnvironmentMonitoringFinish"]:
        raise ValueError("Unexpected route failure")
    for _,_,_,d in scope:
        name = d.get("name","")
        if any(word in name for word in ("Camera","Claim","Reward","Collect","QuickTeleportDone","TeleportConfirm","TeleportSuccess")):
            raise ValueError("Potential recording or reward action")
        if any(route in name for route in MONITOR_ROUTES + ROTATING_TELEPORTS + JADE_PILLAR):
            raise ValueError("Other terminal cards in this run")
    return DEPOT_WATERFALL


def paired_actions(scope, pid, main, *, failed=None):
    """Require a complete nested action stream, including anonymous child clicks."""
    stack, actions = [], []
    for _, process, event, d in scope:
        if process != pid:
            raise ValueError("Mixed process trace")
        if event == "Node.PipelineNode.Failed":
            continue
        key = (d["task_id"], d["action_id"], d["name"])
        if event == "Node.Action.Starting":
            if type(key[1]) is not int or (actions and key[1] != actions[-1]["action_id"] + 1):
                raise ValueError("Missing or duplicate action")
            if stack:
                parent = stack[-1]
                if (d.get("parent_task_id") != parent[0] or key[0] == parent[0]
                        or d.get("task_parent") != {"kind":"action", "id":parent[1]}):
                    raise ValueError("Unexpected child action")
            elif key[0] != main:
                raise ValueError("Wrong main task")
            stack.append(key)
            actions.append(dict(d))
            continue
        if not stack or stack.pop() != key:
            raise ValueError("Unmatched action")
        details = d["action_details"]
        if (event != ("Node.Action.Failed" if key[2] == failed else "Node.Action.Succeeded")
                or details["name"] != key[2] and key[2] != ""
                or details["action_id"] != key[1] or details["success"] != (key[2] != failed)):
            raise ValueError("Unexpected action outcome")
        actions[key[1] - actions[0]["action_id"]]["result"] = details
    if stack or not actions:
        raise ValueError("Unfinished action")
    return actions


def check_pillar(scope, pid, parent):
    # The other terminal can finish its waterfall photo after the pillar timeout.
    actions = paired_actions(scope, pid, parent, failed="EnvironmentMonitoringFinish")
    failures = [d for _,_,kind,d in scope if kind == "Node.PipelineNode.Failed"]
    target = PILLAR+"QuickTeleportSelect"
    if (len(actions) < 10 or [(d["name"],d["reason"]) for d in failures] !=
            [(target,"recognition_timeout"), ("EnvironmentMonitoringLoop","action_failed")]
            or failures[-1]["task_id"] != parent or failures[0]["parent_task_id"] != parent
            or actions[-2]["name"] != "EnvironmentMonitoringFinish" or actions[-1]["name"] != PILLAR+"Failed"):
        raise ValueError("Expected only the pillar teleport failure")
    jobs = [d for d in actions if d["name"] == PILLAR+"Job"]
    if len(jobs) != 1 or jobs[0]["task_id"] != parent:
        raise ValueError("Expected one pillar job")
    job = jobs[0]["action_id"]
    child = failures[0]["task_id"]
    if failures[0]["task_parent"] != {"kind":"action","id":job}:
        raise ValueError("Pillar failure belongs to another job")
    finish = next(i for i,(_,_,kind,d) in enumerate(scope)
                  if kind == "Node.Action.Succeeded" and d["action_id"] == job)
    if any(any(part in d.get("name","") for part in ("Photo","Camera","Reward","Collect","TeleportDone"))
           for _,_,_,d in scope[:finish]):
        raise ValueError("Camera or reward action before returning to the terminal")
    route = [d for d in actions if d["task_id"] == child]
    recovery = [d["name"] for d in actions if d["task_id"] != child
                and (d.get("task_parent") or {}).get("id") == job]
    if (not recovery or recovery[0] != "EnvironmentMonitoringGoToOutskirtsMonitoringTerminal"
            or recovery[-1] != "EnvironmentMonitoringInOutskirtsMonitoringTerminal"
            or any(not name.startswith(("SceneEnterMenuRegionalDevelopment", "__ScenePrivate", "SceneAnyEnterWorld"))
                   for name in recovery[1:-1])):
        raise ValueError("Expected return to the outskirts terminal after the timeout")
    expected = [(PILLAR+"Execute","DoNothing"), ("Accept"+PILLAR,"Click"),
                ("GoTo"+PILLAR+"Mission","Click"), (PILLAR+"TrackOrGoTo","DoNothing"),
                ("Track"+PILLAR,"Click"), (PILLAR+"InQuickTeleportMap","DoNothing"), (target,"Click")]
    if ([(d["name"],d["result"]["action"]) for d in route] != expected
            or any(d["task_parent"]["id"] != job or d["action_id"] != job+i for i,d in enumerate(route,1))
            or any(PILLAR in d["name"] and d not in route + jobs + [actions[-1]] for d in actions)):
        raise ValueError("Unproven pillar route or additional input")
    return (PILLAR,)


def check_field_trio(scope,parent):
    fish,depot,tree=FIELD_TRIO
    failures=[(d["name"],d.get("reason"),d.get("parent_task_id")) for _,_,e,d in scope
              if e=="Node.PipelineNode.Failed"]
    if failures!=[(fish+"QuickTeleportSelect","recognition_timeout",parent),
                  ("GoTo"+depot+"NotAtStartPos","action_failed",parent),
                  (tree+"QuickTeleportDone","action_failed",parent),("EnvironmentMonitoringLoop","action_failed",0)]:
        raise ValueError("Not three pre-camera failures")
    expected=[r+"Job" for r in FIELD_TRIO]
    failed=[]
    pending={}
    starts=[]
    for _,_,event,d in scope:
        if event=="Node.PipelineNode.Failed":
            continue
        name=d["name"]
        if any(s in name for s in ("Camera","Reward","Claim","Photo","Collect","Shoot")):
            raise ValueError("Possible camera or reward input")
        key=(d["task_id"],d["action_id"])
        if event=="Node.Action.Starting" and key not in pending:
            pending[key]=name
            starts.append(name)
        elif event in ("Node.Action.Succeeded","Node.Action.Failed") and pending.pop(key,None)==name:
            if event=="Node.Action.Failed":
                failed.append(name)
        else:
            raise ValueError("Incomplete navigation action")
    if (pending or [n for n in starts if n.endswith("Job")]!=expected
            or [n for n in starts if n.startswith("Track")]!=["Track"+r for r in FIELD_TRIO]
            or [n for n in starts if n.endswith("Failed")]!=[r+"Failed" for r in FIELD_TRIO]
            or failed!=["GoTo"+depot+"Move","GoTo"+tree+"Move","EnvironmentMonitoringFinish"]):
        raise ValueError("Unexpected field route or input")
    return FIELD_TRIO


def check_trio_cards(observed):
    cards={"outskirts":("七彩鳞","储备站周围的生态环境","水灯虫"),
           "marker_stone":("旧庭树","枯枝","栖云生态点")}
    for role,names in cards.items():
        expected=[{"name":name,"outcome":"pending" if i<(2 if role=="outskirts" else 1)
                   else "already_recorded"} for i,name in enumerate(names)]
        if observed[role]["cards"]!=expected:
            raise ValueError("The three pending monitoring cards changed")


def check_tracked(scope, pid, parent):
    if any(d.get("name") == PILLAR+"Job" for _,_,_,d in scope):
        return check_pillar(scope, pid, parent)
    if any(p != pid or "Photo" in d.get("name", "") for _, p, _, d in scope):
        raise ValueError("Another process or camera action is present")
    if any(d.get("name") == "TreeOfTheOldCourtyardJob" for _,_,_,d in scope):
        return check_field_trio(scope,parent)
    if any(d.get("name") == DEPOT_ANCHOR for _,_,_,d in scope):
        return check_depot_waterfall(scope, parent)
    failed = [(d["name"], d.get("reason"), d.get("parent_task_id")) for _,_,e,d in scope
              if e == "Node.PipelineNode.Failed"]
    routes = next((pair for pair in TRACKED_PAIRS
                   if failed and failed[0][0] == pair[0]+"QuickTeleportSelect"), ROTATING_TELEPORTS)
    excluded = set(MONITOR_ROUTES + ROTATING_TELEPORTS + JADE_PILLAR + CISTERN_PEACH + DEPOT_WATERFALL + INDOOR_RAINBOW) - set(routes)
    for _,_,_,detail in scope:
        name = detail.get("name", "")
        if any(part in name for part in (*excluded, "Camera", "Reward", "Collect", "QuickTeleportDone", "TeleportSuccess")) or (
                routes == INDOOR_RAINBOW and ("RainbowFin" in name or name.startswith("DotMonitor"))):
            raise ValueError("Unrelated card, recording or reward in tracked task")
    if failed != [(r+"QuickTeleportSelect", "recognition_timeout", parent) for r in routes] + [
            ("EnvironmentMonitoringLoop", "action_failed", 0)]:
        raise ValueError("Not the two pre-teleport timeouts")
    for route in routes:
        expected = [route+"Job", route+"Execute", "Accept"+route, "GoTo"+route+"Mission",
                    route+"TrackOrGoTo", "Track"+route, route+"InQuickTeleportMap",
                    route+"QuickTeleportSelect"]
        # An already accepted job starts at GoToMission. Require both action phases
        # to agree on the original path and retain the same final teleport timeout.
        if routes == JADE_PILLAR and not any(d.get("name") == "Accept"+route for _,_,e,d in scope
                                            if e.startswith("Node.Action.")):
            expected.remove("Accept"+route)
        for event in ("Node.Action.Starting","Node.Action.Succeeded"):
            names = [d["name"] for _,_,e,d in scope if e == event and route in d.get("name","")]
            # The outer Job finishes after all its child navigation actions.
            order = expected if event.endswith("Starting") else expected[1:] + expected[:1]
            if names != order + [route+"Failed"]:
                raise ValueError("Unconfirmed route or additional action")
    if routes in TRACKED_PAIRS:
        return routes


def tracked_log(directory, before, after):
    """Read a single bounded log. Never splice partial events from different processes."""
    import gzip
    def lines(stream):
        remaining = 256 * 1024 * 1024
        for raw in stream:
            remaining -= len(raw)
            if remaining < 0:
                raise ValueError("Oversized monitoring log")
            if b"[msg=" in raw:
                yield raw.decode("utf8", errors="replace").rstrip()

    active = directory/"maafw.log"
    events = []
    if active.exists():
        if active.resolve(strict=True).parent != directory.resolve() or active.stat().st_size > 256*1024**2:
            raise ValueError("Unexpected active monitoring log")
        with active.open("rb") as stream:
            events = parse_events(lines(stream), before, after)
    if events:
        return events
    candidates = sorted((p for p in directory.glob("maafw.bak.*.log.gz")
                         if p.stat().st_mtime >= after - 1), key=lambda p:p.stat().st_mtime)
    if not candidates:
        raise ValueError("No matching framework archive")
    log = candidates[0]
    if log.resolve(strict=True).parent != directory.resolve() or log.stat().st_size > 32_000_000:
        raise ValueError("Unexpected monitoring archive")
    with gzip.open(log, "rb") as stream:
        return parse_events(lines(stream), before, after)


def check_pending_pair(cards):
    for region, expected in (("outskirts","室内作物"),("marker_stone","彩虹")):
        rows=cards[region]["cards"]
        if (len(rows)!=3 or sum(row["outcome"]=="already_recorded" for row in rows)!=2
                or {"name":expected,"outcome":"pending"} not in rows):
            raise ValueError("Two matching pending cards and four recorded cards required")


def persist_tracked(root, original, day, commit, reviewed_after):
    run = artifacts(root, original, day, commit, MONITORING)
    if not reviewed_after or reviewed_after.resolve(strict=True) != run / "after.png":
        raise ValueError("Inspect original terminal image first")
    proof = original.with_suffix(".tracked")
    if proof_file(original).exists() or retry_file(original).exists() or maps_file(original).exists():
        raise ValueError("Do not change the chosen recovery route")
    if not proof.exists():
        before, after = [(run/file).stat().st_mtime for file in ("before.png","after.png")]
        trace = tracked_log(root / "cache/endfield-cloud/debug", before, after)
        routes = validate_trace(trace, before, after, MONITORING, tracked=True)
        if routes == FIELD_TRIO:
            from endfield_cloud_vision import monitor
            check_trio_cards(monitor(run,json.loads(original.read_bytes())))
        if routes == INDOOR_RAINBOW:
            from endfield_cloud_vision import monitor
            check_pending_pair(monitor(run,json.loads(original.read_bytes())))
        if routes == (PILLAR,):
            from endfield_cloud_vision import monitor
            observed = monitor(run, json.loads(original.read_text("utf8")))
            if {"name":"倒塌的天师桩","outcome":"pending"} not in observed.get("outskirts",{}).get("cards",[]):
                raise ValueError("Missing the pending pillar card on the outskirts terminal")
        with proof.open("x", encoding="utf8") as stream:
            json.dump({"original_sha256": digest(original), "scope": STEPS[MONITORING][1],
                       "trace":trace}, stream)
    return {"status":"reviewed_only", **tracked_review(root, original, day, commit)}


def tracked_review(root, original, day, commit):
    run = artifacts(root, original, day, commit, MONITORING)
    proof = original.with_suffix(".tracked")
    review = json.loads(proof.read_text("utf8"))
    if review["original_sha256"] != digest(original) or review["scope"] != STEPS[MONITORING][1]:
        raise ValueError("Wrong monitoring task")
    before, after = [(run/file).stat().st_mtime for file in ("before.png","after.png")]
    routes = validate_trace(review["trace"], before, after, MONITORING, tracked=True)
    result = {"tracked_trace": digest(proof), "original": digest(original)}
    if routes == INDOOR_RAINBOW:
        from endfield_cloud_vision import monitor
        check_pending_pair(monitor(run,json.loads(original.read_bytes())))
    if routes == FIELD_TRIO:
        from endfield_cloud_vision import monitor
        check_trio_cards(monitor(run,json.loads(original.read_bytes())))
    if routes in (DEPOT_WATERFALL, *TRACKED_PAIRS, (PILLAR,), FIELD_TRIO):
        result["routes"] = list(routes)
    return result


def tracked_patch(routes=ROTATING_TELEPORTS):
    if tuple(routes)==FIELD_TRIO:
        from maa_source import checkout,definition
        rules=monitoring_patch(field_trio=True)
        for region,selected in (("Outskirts",routes[:2]),("MarkerStone",routes[2:])):
            loop=region+"MonitoringTerminalLoop"
            rules[loop]={"next":["[JumpBack]"+r+"Job" for r in selected]+["EnvironmentMonitoringTerminalFinish"]}
            for r in selected:
                rules[r+"Execute"]={"next":["GoTo"+r+"Mission"]}
                rules["Accept"+r]={"enabled":False}
                rules[r+"Job"]={"max_hit":1}
                key="GoTo"+r+"Move"
                path=checkout("endfield")/"assets/resource/pipeline/EnvironmentMonitoring"/(region+"MonitoringTerminal")/(r+".json")
                move=definition(path)[key]
                if move.get("custom_action")!="MapNavigateAction" or move["next"]!=[r+"TakePhoto"]:
                    raise ValueError("Unrecognized movement path")
                rules[key]={"custom_action_param":dict(move["custom_action_param"],zip=False)}
        return rules
    if tuple(routes) == (PILLAR,):
        return {
            "OutskirtsMonitoringTerminalLoop": {"next": ["[JumpBack]"+PILLAR+"Job", "EnvironmentMonitoringTerminalFinish"]},
            "MarkerStoneMonitoringTerminalLoop": {"next": ["EnvironmentMonitoringTerminalFinish"]},
            PILLAR+"Execute": {"next": ["GoTo"+PILLAR+"Mission"]},
            "Accept"+PILLAR: {"enabled": False},
        }
    if tuple(routes) not in (ROTATING_TELEPORTS, DEPOT_WATERFALL, *TRACKED_PAIRS):
        raise ValueError("Unknown terminal pair")
    rules = {}
    for region, route in zip(("Outskirts","MarkerStone"), routes):
        rules[region+"MonitoringTerminalLoop"] = {
            "next": ["[JumpBack]"+route+"Job", "EnvironmentMonitoringTerminalFinish"]}
        rules[route+"Execute"] = {"next":["GoTo"+route+"Mission"]}
        rules["Accept"+route] = {"enabled": False}
    return rules


def reception_capacity_patch():
    """A full personal clue library is a limit, never an invitation to send clues."""
    return {
        "ReceptionRoomCollectClues": {"max_hit": 1},
        "ReceptionRoomSendCluesClueCollectionFull": {
            "recognition": "And", "all_of": [
                {"recognition":"OCR","roi":[745,48,250,53],"expected":["^收集线索$"]},
                {"recognition":"OCR","roi":[830,165,416,280],"expected":["自有线索库.*上限"]},
                {"recognition":"OCR","roi":[990,490,289,68],"expected":["20/20"]}],
            "action":"DoNothing","max_hit":1,"next":["ReceptionRoomCollectCluesExit"]},
        "ReceptionRoomSendCluesDirect": {"enabled": False},
        "ReceptionRoomSendCluesEntry": {"enabled": False},
    }


def maps_file(original):
    return original.with_name(original.name.replace(".attempt.json", ".maps.attempt.json"))


def pending_map_cards(root, original, day, commit):
    """Only confirmed failures before reaching the photography step."""
    marker = validate(root, original, day, commit, step=MONITORING)
    if not monitoring_stopped_at_map(marker["trace"]):
        raise ValueError("Unproven previous monitoring failure")
    prior = retry_file(original)
    run = artifacts(root, prior, day, commit, MONITORING)
    row = json.loads(prior.read_text("utf8"))
    if row.get("recovery") != {"monitor_original_sha256":digest(original),
                               "trace_sha256":digest(proof_file(original))}:
        raise ValueError("Original route review changed")
    nodes = run/"regional-nodes.jsonl"
    names = [json.loads(line)["node"] for line in nodes.read_text("utf8").splitlines()]
    before, after = [(run/name).stat().st_mtime for name in ("before.png","after.png")]
    pending = []
    for route in MONITOR_ROUTES:
        if names.count(route+"Failed") != 1 or names.count(route+"Job") != 1:
            continue
        if route+"TakePhoto" in names or any(route in name and "Photo" in name for name in names):
            continue
        node = route+"QuickTeleportSelect"
        if route == "BambooWaterChimes" and names.count(route+"QuickTeleportDone") == 1:
            # Navigation failed at the approach, before the camera was opened.
            node = "GoToBambooWaterChimesMove"
        elif any(name in names for name in ("DotMonitor"+route,route+"QuickTeleport",route+"QuickTeleportDone")):
            continue
        elif route == "CloudrestEcoSite" and node not in names:
            if "DotMonitorRestricted" in names:
                continue
            node = "__ScenePrivateMapAnyEnterMapOverview"
        elif names.count(node) != 1:
            continue
        errors = [p for p in (root/"cache/endfield-cloud/debug/on_error").glob("*_"+node+".png")
                  if before <= p.stat().st_mtime <= after]
        if len(errors) == 1:
            pending.append(route)
    if not pending:
        raise ValueError("No terminal per-card map timeouts")
    return {"maps_original":digest(prior), "nodes_sha256":digest(nodes), "routes":pending}


def restrict_monitor_cards(routes):
    if not routes or not set(routes) <= set(MONITOR_ROUTES):
        raise ValueError("Unknown monitoring route")
    return {label+"MonitoringTerminalLoop": {
        "next":["[JumpBack]"+route+"Job" for route in choices if route in routes]
                + ["EnvironmentMonitoringTerminalFinish"]}
        for label, choices in (("Outskirts",MONITOR_ROUTES[:3]), ("MarkerStone",MONITOR_ROUTES[3:]))}


def monitoring_stopped_at_map(trace):
    # All six route failures must precede recording. A partial success cannot be replayed.
    actions = [d.get("name","") for _,_,event,d in trace if event == "Node.Action.Succeeded"]
    failed = [d.get("name") for _,_,event,d in trace if event == "Node.PipelineNode.Failed"]
    expected = [r+"QuickTeleportSelect" for r in MONITOR_ROUTES[:-1]] + [MONITOR_ANCHOR]
    if failed != expected + ["GoToCloudrestEcoSite", "EnvironmentMonitoringLoop"]:
        return False
    if any(actions.count(k) != 1 for k in expected + [r+"Failed" for r in MONITOR_ROUTES]):
        return False
    allowed = {"", "OutskirtsMonitoringTerminal","OutskirtsMonitoringTerminalLoop",
               "MarkerStoneMonitoringTerminal","MarkerStoneMonitoringTerminalLoop","__ScenePrivateNextTrue"}
    for name in MONITOR_ROUTES:
        allowed.update([name+"Job",name+"Execute",name+"Failed","GoTo"+name+"Mission","Track"+name,
                        name+"TrackOrGoTo",name+"InQuickTeleportMap",name+"QuickTeleportSelect"])
    allowed.add("GoToCloudrestEcoSite")
    return all(name in allowed or name.startswith(("SceneEnter", "__ScenePrivate", "__SceneImage",
               "SceneAnyEnterWorld", "SceneMapZoomOut", "EnvironmentMonitoring")) for name in actions)


def teleport_patch():
    def ocr(roi, text):
        return {"recognition": "OCR", "roi": roi, "expected": [text]}
    return {
        FAILED_NODE: {"next": ["[JumpBack]__ScenePrivateMapTeleportChoose",
                               "[JumpBack]__ScenePrivateMapMarkerPanelClose",
                               "__ScenePrivateMapTeleportConfirm", CLOUD_CONFIRM]},
        CLOUD_CONFIRM: {
            "recognition": "And", "all_of": [
                "__TeleportMapAny", ocr([24, 12, 160, 29], "帝江号"),
                ocr([947, 46, 200, 37], "^协议传送点$"), ocr([1155, 648, 56, 26], "^传送$")],
            "box_index": 3, "action": "Click", "max_hit": 1,
            "pre_wait_freezes": {"time": 120, "target": [1040, 638, 208, 48]},
            "next": ["[JumpBack]SceneWaitLoadingExit", "[JumpBack]__ScenePrivateMapTeleportTutorialConfirm",
                     "[JumpBack]__ScenePrivateMapTeleportTutorialNext", "__ScenePrivateMapTeleportSuccess"],
        },
    }


def proof_file(original):
    return original.with_suffix(".navigation.json")


def retry_file(original):
    return original.with_name(original.name.replace(".attempt.json", ".recovery.attempt.json"))


def artifacts(root, original, day, commit, step=STEP):
    report = json.loads(original.read_text("utf8"))
    fields = {"step": step, "game_day": day, "controller": "CloudWeb", "commit": commit, "entry": STEPS[step][0]}
    if any(report.get(k) != v for k, v in fields.items()) or report.get("status") != ("awaiting_visual_verification" if step in NOOP else "failed"):
        raise ValueError("No pinned CloudWeb failure to reconcile")
    run = Path(report["run"]).resolve(strict=True)
    run.relative_to((root / "runs").resolve(strict=True))
    for role, filename in (("before", "before.png"), ("after", "after.png"), ("request", "request.json")):
        if digest(run / filename) != report.get(role + "_sha256"):
            raise ValueError("Original task artifact changed")
    saved = json.loads((run / "request.json").read_text("utf8"))
    if any(saved.get(k) != v for k, v in fields.items()):
        raise ValueError("Original request scope changed")
    if step == ACTIVITY:
        overrides = saved.get("pipeline_override", {})
        if (overrides.get(ACTIVITY_ENTRY) != {"next": ["DailyTaskClaimSingleReward"], "timeout": 1000}
                or overrides.get("DailyTaskClaimSingleReward") != {"next": [], "max_hit": 1}
                or set(overrides) - {ACTIVITY_ENTRY, "DailyTaskClaimSingleReward", "__ScenePrivateCloudWebStartGame",
                                     "__ScenePrivateCloudWebLogin", "CloudPreviousSessionSaving"}):
            raise ValueError("Not the bounded single-claim request")
    return run


def events_from_log(path, before, after):
    # Read a bounded suffix of the real framework log, never WebView2 storage.
    with path.open("rb") as stream:
        stream.seek(0, 2)
        stream.seek(max(0, stream.tell() - 32_000_000))
        lines = stream.read().decode("utf8", errors="replace").splitlines()
    return parse_events(lines, before, after)


def parse_events(lines, before, after):
    events = []
    for line in lines:
        hit = EVENT.fullmatch(line)
        if not hit or hit[3] not in RELEVANT:
            continue
        stamp = datetime.fromisoformat(hit[1]).timestamp()
        if before - 2.0 <= stamp <= after + 0.5:
            events.append([hit[1], int(hit[2]), hit[3], json.loads(hit[4])])
    return events


CABIN_FAILURES = [("SceneAnyEnterWorld", "recognition_timeout"), ("SceneEnterMenuDijiangControlNexus", "action_failed")]
CABIN_REASON = "action_failed"


def check_cabin_map(events, start):
    main = start[3]["task_id"]
    actions = paired_actions(events, start[1], main)
    failures = [(d["task_id"],d["name"],d["reason"]) for _,_,k,d in events if k == "Node.PipelineNode.Failed"]
    if failures != [(main,FAILED_NODE,"recognition_timeout")]:
        raise ValueError("Not a single teleport selection timeout")
    if [(d["name"],d["result"]["action"]) for d in actions if d["task_id"] == main] != list(NAVIGATION.items()):
        raise ValueError("Unexpected Dijiang navigation")
    # Only the observed friend exit and map controls are allowed before selection.
    alt_click = [("", "Custom"), ("", "KeyDown"), ("", "Click"), ("", "KeyUp")]
    escape = ("__ScenePrivateAnyExit", "ClickKey")
    loading = ("SceneWaitLoadingExit", "DoNothing")
    children = [(d["name"],d["result"]["action"]) for d in actions if d["task_id"] != main]
    expected = [("SceneAnyEnterWorld","DoNothing"), escape, ("__ScenePrivateWorldSpaceExit","Custom"),
                *alt_click, ("__ScenePrivateEndVisit","Custom"), ("","Click"),
                ("__ScenePrivateWorldSpaceExitConfirm","Click"), escape,
                *([loading] * children.count(loading)), ("__ScenePrivateNextTrue","DoNothing"),
                ("__ScenePrivateAnyEnterWorldSuccess","DoNothing"), *alt_click]
    if children != expected or not 1 <= children.count(loading) <= 100:
        raise ValueError("Unexpected child navigation")
    clicks = []
    for d in actions:
        result = d["result"]
        kind, detail = result["action"], result["detail"]
        if kind == "Click":
            clicks.append(detail["point"])
        if kind in ("KeyDown","KeyUp","ClickKey") and detail["keycode"] != ([27] if kind=="ClickKey" else [18]):
            raise ValueError("Unexpected navigation key")
    boxes = [(0,0,80,80),(1110,630,1260,705),(760,420,920,510),
             (90,90,140,140),(1120,80,1260,130),(792,330,860,395)]
    if not all(l <= x <= r and t <= y <= b for (x,y),(l,t,r,b) in zip(clicks,boxes,strict=True)):
        raise ValueError("Click outside known navigation control")


def validate_cabin_exit(events, start):
    """Bind the complete nested return-to-world attempt, never any cabin action."""
    error = "Expected only the original Dijiang menu navigation and Escape keys"
    main = start[3]["task_id"]
    if len(events) < 11 or any(row[1] != start[1] for row in events):
        raise ValueError(error)
    actions = [row for row in events if row[2].startswith("Node.Action.")]
    failures = [(d.get("name"), d.get("reason")) for _, _, kind, d in events
                if kind == "Node.PipelineNode.Failed"]
    names = [d.get("name") for _, _, kind, d in actions if kind == "Node.Action.Starting"]
    expected = ["DijiangRewards", "SceneEnterMenuDijiangControlNexus", "SceneEnterWorldDijiang",
                "SceneAnyEnterWorld"]
    if names[:4] != expected or not 1 <= len(names) - 4 <= 100 or set(names[4:]) != {"__ScenePrivateAnyExit"}:
        raise ValueError(error)
    parent = actions[4][3]["action_id"]
    child = actions[5][3]["task_id"]
    if type(child) is not int or child == main:
        raise ValueError(error)
    stack, ids = [], []
    for _, _, kind, d in actions:
        name, action_id = d.get("name"), d.get("action_id")
        if name in expected[:3]:
            if d.get("task_id") != main:
                raise ValueError(error)
        elif (d.get("task_id") != child or d.get("parent_task_id") != main
              or d.get("task_parent") != {"id": parent, "kind":"action"}):
            raise ValueError(error)
        if kind == "Node.Action.Starting":
            if type(action_id) is not int or (ids and action_id != ids[-1]+1):
                raise ValueError(error)
            ids.append(action_id)
            stack.append((name,action_id))
            continue
        if not stack or stack.pop() != (name,action_id):
            raise ValueError(error)
        a = d.get("action_details", {})
        if name == "SceneEnterWorldDijiang":
            if kind != "Node.Action.Failed" or a.get("action") != "Custom":
                raise ValueError(error)
        elif kind != "Node.Action.Succeeded" or a.get("action") != (
                "ClickKey" if name == "__ScenePrivateAnyExit" else "DoNothing"):
            raise ValueError(error)
        elif name == "__ScenePrivateAnyExit" and a.get("detail", {}).get("keycode") != [27]:
            raise ValueError(error)
    if stack or failures != CABIN_FAILURES:
        raise ValueError(error)


def validate_activity_zero_input(events, before, after):
    """Only the entire pinned single-claim task: DoNothing -> recognition timeout.
    Never accept an unknown, aborted, partial, or input-bearing task.
    """
    names = ["Tasker.Task.Starting", "Node.Action.Starting", "Node.Action.Succeeded",
             "Node.PipelineNode.Failed", "Tasker.Task.Failed"]
    if not 0 < after - before <= 30 or [row[2] for row in events] != names:
        raise ValueError("Expected one complete five-event daily recognition failure")
    times = [datetime.fromisoformat(row[0]).timestamp() for row in events]
    if (times != sorted(times) or any(not before - 2 <= t <= after + .5 for t in times)
            or any(row[1] != events[0][1] for row in events)):
        raise ValueError("Daily failure events differ in time or process")
    start, action, done, failure, end = [row[3] for row in events]
    if (any(not start.get(k) or start[k] != end.get(k) for k in ("entry", "uuid", "hash", "task_id"))
            or start["entry"] != ACTIVITY_ENTRY or type(start["task_id"]) is not int
            or end.get("reason") != "recognition_timeout"):
        raise ValueError("Daily task boundary changed")
    task = start["task_id"]
    if any(row.get("name") != ACTIVITY_ENTRY or row.get("task_id") != task
           or row.get("parent_task_id") != 0 or row.get("task_parent") is not None
           for row in (action, done, failure)):
        raise ValueError("Unexpected daily failure node or child task")
    if (any(not action.get(k) or action[k] != done.get(k) for k in ("action_id", "reco_id", "context_id", "parent"))
            or action["parent"].get("kind") != "node"
            or failure.get("parent") != {"id": task, "kind": "task"}
            or failure.get("context_id") != action["context_id"]
            or failure.get("reason") != "recognition_timeout" or done.get("reason") != "completed"):
        raise ValueError("Daily action linkage changed")
    expected = {"action": "DoNothing", "action_id": action["action_id"], "box": [0,0,0,0],
                "detail": {}, "name": ACTIVITY_ENTRY, "success": True}
    if done.get("action_details") != expected:
        raise ValueError("Daily task may have sent input")


def validate_trace(events, before, after, step=STEP, *, tracked=False):
    if step == ACTIVITY:
        return validate_activity_zero_input(events, before, after)
    minimum = 0 if step == CURRENCY_NOOP else 0.000001
    if not minimum <= after - before <= (900 if step == CABINS else 600 if step == MONITORING else 90):
        raise ValueError("Unexpected task duration")
    bounds = [i for i, row in enumerate(events) if row[2].startswith("Tasker.Task.")]
    if len(bounds) != 2:
        raise ValueError("No single complete task boundary in the framework trace")
    start, end = (events[i] for i in bounds)
    err = "Framework trace does not prove a navigation-only failure"
    if (start[2], end[2], start[1]) != ("Tasker.Task.Starting", "Tasker.Task.Succeeded" if step in NOOP else "Tasker.Task.Failed", end[1]):
        raise ValueError(err)
    for key in ("uuid", "task_id", "hash"):
        if not start[3].get(key) or start[3][key] != end[3].get(key):
            raise ValueError(err)
    entry, reason = STEPS[step][0], "recognition_timeout" if step in RETRYABLE else "action_failed"
    cabin_map = step == CABINS and end[3].get("reason") == "recognition_timeout"
    if step == CABINS and not cabin_map:
        reason = CABIN_REASON
    if start[3].get("entry") != entry or end[3].get("entry") != entry or end[3].get("reason") != ("completed" if step in NOOP else reason):
        raise ValueError(err)
    if any(not before - 2 <= datetime.fromisoformat(r[0]).timestamp() <= after + .5 for r in events):
        raise ValueError(err)
    if step == CABINS:
        if bounds != [0, len(events)-1]:
            raise ValueError("Unexpected event outside cabin task")
        if cabin_map:
            return check_cabin_map(events[1:-1], start)
        return validate_cabin_exit(events[1:-1], start)
    if step in NOOP:
        log = events[bounds[0] + 1:bounds[1]]
        expected = (["CreditShoppingShopping", "CreditShoppingScanItem", "CreditShoppingNothingToBuy"]
                    if step == CREDIT_NOOP else [INVENTORY_ENTRY, "", "ProtocolSpaceScheduleEnd"])
        pairs = [("Node.Action.Starting", node) for node in expected]
        action_ends = [("Node.Action.Succeeded", node) for node in expected]
        if ([(event, detail.get("name")) for _, pid, event, detail in log] !=
                [item for pair in zip(pairs, action_ends) for item in pair] or
                any(pid != start[1] or (detail.get("task_id") == start[3]["task_id"]) != (detail["name"] != "")
                    or type(detail.get("task_id")) is not int or (event == "Node.Action.Succeeded" and detail.get("action_details", {}).get("action") != "DoNothing")
                    for _, pid, event, detail in log)):
            raise ValueError("Credit trace contains an action or is incomplete")
        if any(log[i][3].get("action_id") != log[i+1][3].get("action_id")
               or log[i][3].get("task_id") != log[i+1][3].get("task_id")
               for i in range(0, len(log), 2)):
            raise ValueError("Credit action chain is incomplete")
        return
    if step == CURRENCY:
        scope = events[bounds[0] + 1:bounds[1]]
        started, complete, failed = {}, {}, []
        for _, pid, event, d in scope:
            key = (d.get("task_id"), d.get("action_id"))
            name = d.get("name")
            if pid != start[1] or name not in CURRENCY_ACTIONS:
                raise ValueError("Unexpected currency navigation event")
            if event == "Node.Action.Starting":
                if key in started:
                    raise ValueError("Duplicate currency action")
                started[key] = name
            elif event == "Node.Action.Succeeded":
                if key in complete or d.get("action_details", {}).get("action") != CURRENCY_ACTIONS[name]:
                    raise ValueError("Unexpected completed currency action")
                complete[key] = name
            elif event == "Node.PipelineNode.Failed":
                failed.append((d.get("task_id"), name, d.get("reason")))
            else:
                raise ValueError("Currency action may have been submitted")
        if (started != complete or set(started.values()) != CURRENCY_ACTIONS.keys()
                or failed != [(start[3]["task_id"], "ProtocolSpaceLevelChoose", "recognition_timeout")]):
            raise ValueError("No proven currency entry recognition-only failure")
        return
    if step == MONITORING:
        scope = events[bounds[0] + 1:bounds[1]]
        def failed(node, reason, predicate):
            return any(pid == start[1] and event == "Node.PipelineNode.Failed"
                       and detail.get("name") == node and detail.get("reason") == reason and predicate(detail)
                       for _, pid, event, detail in scope)
        if tracked:
            if bounds != [0,len(events)-1]:
                raise ValueError("Unexpected events outside tracking task")
            return check_tracked(scope, start[1], start[3]["task_id"])
        if not (failed("BambooWaterChimesQuickTeleportSelect", "recognition_timeout",
                       lambda d: d.get("parent_task_id") == start[3]["task_id"])
                and failed("EnvironmentMonitoringLoop", "action_failed",
                           lambda d: d.get("task_id") == start[3]["task_id"]
                           and d.get("action_details", {}).get("name") == "EnvironmentMonitoringFinish")):
            raise ValueError("Missing terminal Water Chimes partial result")
        return
    if step == INVENTORY:
        return validate_inventory_actions(events[bounds[0] + 1:bounds[1]], start)
    started, finished, failures = [], [], []
    for _, pid, event, detail in events[bounds[0] + 1:bounds[1]]:
        if pid != start[1] or detail.get("task_id") != start[3]["task_id"]:
            continue
        name, identity = detail.get("name"), detail.get("action_id")
        if event == "Node.Action.Starting":
            if name not in NAVIGATION or type(identity) is not int:
                raise ValueError(err)
            started.append((identity, name))
        elif event == "Node.Action.Succeeded":
            if name not in NAVIGATION or detail.get("action_details", {}).get("action") != NAVIGATION[name]:
                raise ValueError(err)
            finished.append((identity, name))
        elif event == "Node.Action.Failed":
            raise ValueError(err)
        elif event == "Node.PipelineNode.Failed":
            failures.append((name, detail.get("reason")))
    if (not started or started != finished or started[-1][1] != FAILED_NODE
            or [name for _, name in started] != list(NAVIGATION)
            or failures != [(FAILED_NODE, "recognition_timeout")]):
        raise ValueError(err)


def validate_inventory_actions(events, start):
    err = "Framework trace does not prove inventory failed before combat"
    root = start[3]["task_id"]
    expected = list(INVENTORY_NODES) + ["SyncItemDataRunFull"]
    actions, completed, failures, node_failures, child = [], {}, [], [], {}
    for _, pid, event, detail in events:
        if pid != start[1]:
            raise ValueError(err)
        name, action_id = detail.get("name"), detail.get("action_id")
        if detail.get("task_id") != root:
            if (name != "" or type(action_id) is not int or event not in
                    ("Node.Action.Starting", "Node.Action.Succeeded")):
                raise ValueError(err)
            action = detail.get("action_details", {}).get("action")
            if event == "Node.Action.Starting":
                if action_id in child or not actions or actions[-1][1] not in {
                        "__ScenePrivateWorldEnterMenuList", "__ScenePrivateMenuListEnterMenuValuables"}:
                    raise ValueError(err)
                child[action_id] = None
            elif action_id not in child or child[action_id] is not None or action not in {"KeyUp", "KeyDown", "Click", "Custom"}:
                raise ValueError(err)
            else:
                child[action_id] = action
            continue
        if event == "Node.Action.Starting":
            if name not in expected or type(action_id) is not int:
                raise ValueError(err)
            actions.append((action_id, name))
        elif event in ("Node.Action.Succeeded", "Node.Action.Failed"):
            action = detail.get("action_details", {}).get("action")
            if event == "Node.Action.Failed":
                failures.append((action_id, name, action, detail.get("reason")))
            elif action_id in completed or action != INVENTORY_NODES.get(name):
                raise ValueError(err)
            else:
                completed[action_id] = name
        elif event == "Node.PipelineNode.Failed":
            node_failures.append((name, detail.get("reason")))
    if ([name for _, name in actions] != expected or len(dict(actions)) != len(expected)
            or dict(actions[:-1]) != completed
            or failures != [(actions[-1][0], "SyncItemDataRunFull", "Custom", "action_failed")]
            or node_failures != [("SyncItemDataInProgressionTab", "action_failed")]
            or any(action is None for action in child.values())):
        raise ValueError(err)


def validate(root, original, day, commit, marker=None, *, step=STEP):
    run = artifacts(root, original, day, commit, step)
    before, after = ((run / file).stat().st_mtime for file in ("before.png", "after.png"))
    identity = {"original_sha256": digest(original), "scope": STEPS[step][1]}
    if marker is None:
        marker = json.loads(proof_file(original).read_text("utf8"))
    if not isinstance(marker, dict) or any(marker.get(k) != v for k, v in identity.items()):
        raise ValueError("Recovery is not bound to the original failure")
    validate_trace(marker["trace"], before, after, step)
    return marker


def persist(root, original, day, commit, write, *, step=STEP, reviewed_after=None):
    run = artifacts(root, original, day, commit, step)
    if step in {CABINS, MONITORING, CURRENCY, ACTIVITY, *NOOP} and (reviewed_after is None or reviewed_after.resolve(strict=True) != run / "after.png"):
        raise ValueError("Review the exact original post-task frame showing the not-yet-completed scene")
    logs = root / "cache/endfield-cloud/debug/maafw.log"
    before, after = ((run / file).stat().st_mtime for file in ("before.png", "after.png"))
    marker = {"original_sha256": digest(original), "scope": STEPS[step][1],
              "trace": tracked_log(logs.parent, before, after) if step in {CABINS, ACTIVITY} else events_from_log(logs, before, after)}
    validate(root, original, day, commit, marker, step=step)
    if not proof_file(original).exists():
        write(proof_file(original), marker)
    else:
        validate(root, original, day, commit, step=step)
    return {"status": "known_zero_input_not_retried" if step == ACTIVITY else "known_partial_not_retried" if step == MONITORING else "navigation_failure_reconciled",
            "step": step, "original_preserved": True}


def credit_card_path(original):
    return original.with_name(original.name.replace(".attempt.json", ".card.attempt.json"))


def credit_card_recovery(root, original, day, commit, reviewed_after=None, write=None):
    """Release only the single known shelf-label click, never a confirmation."""
    validate(root, original, day, commit, step=CREDIT_NOOP)
    retry = retry_file(original)
    report = json.loads(retry.read_text("utf8"))
    identity = {"step": CREDIT_NOOP, "game_day": day, "controller": "CloudWeb",
                "commit": commit, "entry": "CreditShoppingShopping"}
    if any(report.get(k) != v for k,v in identity.items()) or report.get("status") != "failed":
        raise ValueError("Need the failed pinned credit navigation retry")
    run = Path(report["run"]).resolve(strict=True)
    run.relative_to((root/"runs").resolve(strict=True))
    for key, file in (("before_sha256","before.png"),("after_sha256","after.png"),("request_sha256","request.json")):
        if digest(run/file) != report.get(key):
            raise ValueError("Credit retry artifacts changed")
    request = json.loads((run/"request.json").read_text("utf8"))
    if (any(request.get(k) != v for k,v in identity.items())
            or request["pipeline_override"].get("CreditShoppingPriority1Item") != credit_item_patch()["CreditShoppingPriority1Item"]
            or request["pipeline_override"]["CreditShoppingBuyPriority1"].get("target_offset") != [0,0,0,0]):
        raise ValueError("Not the specific old shelf-label request")
    before, after = ((run/f).stat().st_mtime for f in ("before.png","after.png"))
    marker = proof_file(retry)
    binding = {"retry_sha256": digest(retry), "scope": "credit-label-click-no-purchase-v1"}
    if write:
        if reviewed_after is None or reviewed_after.resolve(strict=True) != run/"after.png":
            raise ValueError("Verify the original after frame still shows the same stock and balance")
        proof = binding | {"trace": events_from_log(root/"cache/endfield-cloud/debug/maafw.log",before,after)}
    else:
        proof = json.loads(marker.read_text("utf8"))
    if any(proof.get(k) != v for k,v in binding.items()):
        raise ValueError("Credit retry proof identity changed")
    validate_label_click(proof["trace"], before, after)
    if write and not marker.exists():
        write(marker, proof)
    return retry


def validate_label_click(events, before, after):
    names = ("CreditShoppingShopping","CreditShoppingScanItem","CreditShoppingBuyPriority1")
    chain = [("Tasker.Task.Starting", names[0])]
    for name in names:
        chain.extend([("Node.Action.Starting",name),("Node.Action.Succeeded",name)])
    chain.extend([("Node.PipelineNode.Failed",names[-1]),("Tasker.Task.Failed",names[0])])
    if (not 0 < after-before <= 90 or
            [(e,d.get("entry") if e.startswith("Tasker.") else d.get("name")) for _,_,e,d in events] != chain):
        raise ValueError("Credit retry may have passed the navigation checkpoint")
    t,pid,_,start = events[0]
    end = events[-1][3]
    if (any(not start.get(k) or start[k] != end.get(k) for k in ("hash","task_id","uuid"))
            or any(p != pid or d.get("task_id") != start["task_id"]
                   or not before-2 <= datetime.fromisoformat(t).timestamp() <= after+.5 for t,p,_,d in events)
            or any(events[i][3].get("action_id") != events[i+1][3].get("action_id")
                   or type(events[i][3].get("action_id")) is not int for i in (1,3,5))
            or [events[i][3].get("action_details",{}).get("action") for i in (2,4,6)] != ["DoNothing","DoNothing","Click"]
            or any(events[i][3].get("reason") != "recognition_timeout" for i in (-1,-2))):
        raise ValueError("Credit retry trace IDs, actions or timeout do not prove no confirmation")


TIER_FIVE_ENTRY = "DotCloudTierFiveReviewed"


def tier_five_patch(reward="T-Creds"):
    from endfield_weekly import title_check
    def ocr(roi, text):
        return {"recognition":"OCR","roi":roi,"expected":[text]}
    return {
        TIER_FIVE_ENTRY: {"next":["ProtocolSpaceEnterSpace"], "timeout":5000},
        "ProtocolSpaceEnterSpace": {"recognition":"And","all_of":[
            ocr(*title_check(reward)),
            ocr([73,314,68,35],"^五级$"),
            ocr([889,643,145,32],r"领取奖励消耗\s*80"),
            ocr([1079,644,125,31],"^进入协议空间$")], "box_index":3},
    }


def tier_five_receipt(original):
    return original.with_name(original.name.replace(".attempt.json", ".tier-five.attempt.json"))


def reconcile_tier_five(root, original, day, commit, after_frame=None, write=None):
    validate(root, original, day, commit, step=CURRENCY_NOOP)
    parent = retry_file(original)
    r = json.loads(parent.read_text("utf8"))
    if (r.get("step"),r.get("controller"),r.get("commit"),r.get("status"),r.get("entry"),r.get("game_day")) != (
            CURRENCY_NOOP,"CloudWeb",commit,"failed",INVENTORY_ENTRY,day):
        raise ValueError("No exact tier-five navigation failure")
    run = Path(r["run"]).resolve(strict=True)
    run.relative_to((root/"runs").resolve(strict=True))
    for k,f in (("before_sha256","before.png"),("after_sha256","after.png"),("request_sha256","request.json")):
        if digest(run/f) != r.get(k):
            raise ValueError("Tier-five artifacts changed")
    request = json.loads((run/"request.json").read_text("utf8"))
    if request["pipeline_override"]["ProtocolSpaceLevelChoose"]["recognition"]["param"]["index"] != 4:
        raise ValueError("Prior navigation is not the highest tier")
    before, after = ((run/f).stat().st_mtime for f in ("before.png","after.png"))
    marker = proof_file(parent)
    binding = {"parent_sha256": digest(parent), "scope":"tier-five-menu-only-v1"}
    if write:
        if after_frame is None or after_frame.resolve(strict=True) != run/"after.png":
            raise ValueError("Review exact locked-in tier-five cost and stage page")
        proof = binding | {"trace": events_from_log(root/"cache/endfield-cloud/debug/maafw.log",before,after)}
    else:
        proof = json.loads(marker.read_text("utf8"))
    if any(proof.get(k) != v for k,v in binding.items()):
        raise ValueError("Tier-five recovery identity changed")
    validate_tier_five_trace(proof["trace"],before,after)
    if write and not marker.exists():
        write(marker,proof)
    return parent


def validate_tier_five_trace(events,before,after):
    menu_only = CURRENCY_ACTIONS | {
        "SceneEnterMenuOperationalManual":"DoNothing","SceneAnyEnterWorld":"DoNothing",
        "__ScenePrivateAnyExit":"ClickKey","__ScenePrivateMenuListLoadingEnterWorld":"DoNothing",
        "__ScenePrivateMenuListEnterWorld":"Click","__ScenePrivateAnyEnterWorldSuccess":"DoNothing",
        "__ScenePrivateWorldEnterMenuOperationalManual":"DoNothing","__ScenePrivateWorldEnterMenuList":"Custom",
        "__SceneImageCheck":"DoNothing","__SceneImageCheckDialogIn":"DoNothing","__SceneImageCaptureUid":"Custom",
        "__SceneImageCheckFinishSave":"Custom","__SceneImageCheckFinishExit":"DoNothing",
        "__SceneImageCheckFinishExitSuccess":"DoNothing","__ScenePrivateMenuListEnterMenuOperationalManual":"Custom",
        "__ScenePrivateAnyEnterMenuOperationalManualSuccess":"DoNothing","ProtocolSpaceEnterSpacePrepare":"Custom",
    }
    if not events or not 0 < after-before <= 90:
        raise ValueError("No bounded tier-five trace")
    _,pid,ev,start = events[0]
    _,endpid,terminal,end = events[-1]
    if (ev,terminal,endpid,start.get("entry"),end.get("entry"),end.get("reason")) != (
        "Tasker.Task.Starting","Tasker.Task.Failed",pid,INVENTORY_ENTRY,INVENTORY_ENTRY,"recognition_timeout"
    ) or any(not start.get(k) or start[k]!=end.get(k) for k in ("task_id","uuid","hash")):
        raise ValueError("Invalid tier-five task boundary")
    began, ended, failures = {},{},[]
    for t,p,e,d in events[1:-1]:
        name = d.get("name")
        key = (d.get("task_id"), d.get("action_id"))
        if p != pid or not before-2 <= datetime.fromisoformat(t).timestamp() <= after+.5 or name not in menu_only.keys() | {""}:
            raise ValueError("Unrecognized action in tier-five trace")
        if e == "Node.Action.Starting" and key not in began and all(type(k) is int for k in key):
            began[key] = name
        elif e == "Node.Action.Succeeded" and key not in ended:
            action=d.get("action_details",{}).get("action")
            if (name and action != menu_only[name]) or (not name and action not in {"KeyDown","KeyUp","Click","DoNothing","Custom"}):
                raise ValueError("A tier-five action may have had effects outside navigation")
            ended[key] = name
        elif e == "Node.PipelineNode.Failed":
            failures.append((key[0],name,d.get("reason")))
        else:
            raise ValueError("Incomplete tier-five action trace")
    if (began != ended or list(began.values()).count("ProtocolSpaceLevelChoose") != 1
            or failures != [(start["task_id"],"ProtocolSpaceEnterSpacePrepare","recognition_timeout")]):
        raise ValueError("Not the exact tier-five entry recognition failure")
