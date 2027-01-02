"""Translate explicit local item selections into the pinned MaaEnd field routes."""
import json
import re
from datetime import datetime

from maa_source import PINS, checkout, definition
from project_paths import config_path


STEP = "auto-collect"
TRACE = "auto-collect-nodes.jsonl"
OVERVIEW = "__ScenePrivateMapAnyEnterMapOverview"
GROUPS = {f"AutoCollect{area}{kind}Items" for area in ("ValleyIV", "Wuling")
          for kind in ("Common", "Rare")}


def scheduled():
    file = config_path("endfield-collect.json")
    if file.is_file():
        data = definition(file)
        if data.get("enabled") is True:
            return data["routes"]
    return None


def require_space(image):
    from endfield_cloud_vision import frame, words
    from endfield_explore_storage import capacity
    text = " ".join(t for x,y,t in words(frame(image)) if 740 <= x <= 884 and 110 <= y <= 207)
    if capacity(text) == 40:
        raise ValueError("背包已满 40/40，未转存，未提交野外采集")


def leave_bag():
    # B toggles the bag. Recognize the open depot again immediately before the key.
    return {
        "SceneAnyEnterWorld": {"next":["DotLeaveCollectBag"], "timeout":3000},
        "DotLeaveCollectBag": {
            "recognition":"And", "all_of":[
                {"recognition":"OCR", "roi":[178,118,183,44], "expected":["四号谷地仓库","武陵仓库"]},
                {"recognition":"OCR", "roi":[782,120,90,42], "expected":["^背包$"]},
                {"recognition":"OCR", "roi":[757,169,126,42], "expected":[r"容量\s*(?:[0-9]|[1-3][0-9])/40"]}],
            "action":"ClickKey", "key":66, "max_hit":1, "post_delay":1400,
            "next":["__ScenePrivateAnyEnterWorldSuccess"], "timeout":6000},
    }


def request(routes):
    if not isinstance(routes, dict) or not routes or set(routes) - GROUPS:
        raise ValueError("Provide existing MaaEnd field item selections")
    assets = checkout("endfield") / "assets"
    options = definition(assets / "tasks/AutoCollect.json")["option"]
    loop = definition(assets / "resource/pipeline/AutoCollect/Dispatch.json")["AutoCollectLoop"]["next"]
    patch = {}
    for key, selected in routes.items():
        cases = {case["name"]:case for case in options[key]["cases"]}
        if (not isinstance(selected, list) or not all(isinstance(s,str) and s in cases for s in selected)
                or len(set(selected)) != len(selected)):
            raise ValueError("Invalid or duplicate field selection in " + key)
        for item in selected:
            for name, override in cases[item]["pipeline_override"].items():
                if (not re.fullmatch(r"(?:__)?AutoCollect(?:ValleyIV|Wuling)\w+(?:Start|Skipped|Dispatch)", name)
                        or override != {"enabled":True}):
                    raise ValueError("Unexpected MaaEnd field option")
                patch[name] = override
    dispatch = [s for s in loop if s.startswith("[JumpBack]") and s.removeprefix("[JumpBack]") in patch]
    if not dispatch or not any(name.endswith("Start") for name in patch):
        raise ValueError("No matching field routes selected")
    # Daily scheduling is external. Bypass both stash subtasks and the inventory scan.
    patch.update(AutoCollectResetMidSweepStash={"next":["AutoCollectLoop"]},
                 AutoCollectLoop={"next":[*dispatch, "AutoCollectFinish"]},
                 AutoCollectMidSweepStashCheck={"enabled":False})
    # CloudWeb's latency badge overlaps the white teleport button in both regions.
    # Keep the native match first, with a map-only text match on the same control.
    patch["__ScenePrivateMapTeleportConfirm"] = {
        "recognition":"Or", "any_of":["TeleportButton", {
            "recognition":"And", "box_index":3, "all_of":[
                "__TeleportMapAny",
                {"recognition":"OCR","roi":[20,7,245,41],"expected":["四号谷地","武陵"]},
                {"recognition":"OCR","roi":[975,45,155,40],"expected":["^协议传送点$"]},
                {"recognition":"OCR","roi":[1141,641,71,42],"expected":["^传送$"]},
            ]}]}
    from endfield_cloud_regions import inspection_overrides
    region = inspection_overrides("wuling-depot")
    for name in (OVERVIEW, "DotMonitorAreaOverview"):
        patch[name] = region[name]
    # A route may stop at a player-built device. Never interact with, relocate,
    # or remove equipment to clear the way.
    from endfield_explore_cloud import movement_overrides
    safe = movement_overrides({})
    del safe["ExploreMove"]
    patch.update(safe)
    # Use the original walking target. A player zipline can lead into a blocked
    # approach before the first collection point.
    if "AutoCollectWulingRedBolete1Start" in patch:
        name = "AutoCollectWulingRedBolete1Goto1"
        walk = definition(assets/"resource/pipeline/AutoCollect/Wuling/WulingRedBolete1.json")[name]["action"]
        walk["param"]["custom_action_param"]["zip"] = False
        patch[name] = {"action":walk}
    # The hit counter is shared across the entire collection, not per teleport.
    patch["DotMonitorAreaOverview"]["max_hit"] = len(starts(patch))
    return "AutoCollectResetFailures", patch


def starts(patch):
    return {name for name, value in patch.items()
            if re.fullmatch(r"AutoCollect(?:ValleyIV|Wuling)\w+\dStart", name)
            and value == {"enabled":True}}


def overview_stops(events, nodes, expected, *, approach=False, interrupted=False):
    """Only a failed Start subtask still opening the map can be continued."""
    if len(events) < 2:
        raise ValueError("Missing collection event boundaries")
    start, end = events[0], events[-1]
    if (start[2] != "Tasker.Task.Starting" or end[2] != "Tasker.Task.Failed"
            or start[3]["entry"] != "AutoCollectResetFailures"
            or any(not start[3][k] or start[3][k]!=end[3][k] for k in ("entry","uuid","hash","task_id"))
            or any(event[1] != start[1] for event in events)):
        raise ValueError("Expected one terminal collection task")
    completed = {n["node"][:-3]+"Start" for n in nodes if re.fullmatch(
        r"AutoCollect(?:ValleyIV|Wuling)\w+\dEnd",n["node"])}
    failed = {n["node"][2:-6]+"Start" for n in nodes if re.fullmatch(
        r"__AutoCollect(?:ValleyIV|Wuling)\w+\dFailed",n["node"])}
    observed = [n["node"] for n in nodes if n["node"] in expected]
    if (not failed or completed & failed or completed | failed != expected
            or set(observed)!=expected or len(observed)!=len(expected)):
        raise ValueError("Incomplete or ambiguous route outcomes")
    if interrupted:
        return interrupted_walk(events,nodes,failed)
    if approach:
        return approach_stops(events,nodes,expected,failed)
    for route in failed:
        hits = [n for n in nodes if n["node"].startswith(route[:-5])]
        # The two common plant routes have a DoNothing label before their teleport.
        labeled = route in {"AutoCollectWulingFluffedJincao1Start","AutoCollectWulingThornyYazhen1Start"}
        entry = route[:-5] if labeled else route
        if [n["node"] for n in hits] != ([route,entry] if labeled else [route]):
            raise ValueError("Route advanced beyond its map entry")
        hit = hits[-1]
        actions = [(kind,d) for _,_,kind,d in events if d.get("task_id")==hit["task_id"]]
        if labeled:
            if (len(actions)!=5 or hits[0]["task_id"]!=hit["task_id"]
                    or [kind for kind,_ in actions[:2]]!=["Node.Action.Starting","Node.Action.Succeeded"]
                    or any(d["name"]!=route or d["reco_id"]!=hits[0]["reco_id"] for _,d in actions[:2])
                    or actions[1][1]["action_details"]["action"]!="DoNothing"):
                raise ValueError("Unexpected common plant entry")
            actions = actions[2:]
        if ([kind for kind,_ in actions] != ["Node.Action.Starting","Node.Action.Failed","Node.PipelineNode.Failed"]
                or [d["name"] for _,d in actions] != [entry,entry,route]
                or any(d["parent_task_id"]!=start[3]["task_id"] for _,d in actions)
                or actions[0][1]["reco_id"]!=hit["reco_id"]
                or actions[0][1]["action_id"]!=actions[1][1]["action_id"]
                or actions[-1][1]["reason"]!="action_failed"):
            raise ValueError("Wrong collection task linkage")
        sub = [(kind,d) for _,_,kind,d in events if d.get("parent_task_id")==hit["task_id"]]
        names = [d["name"] for kind,d in sub if kind=="Node.Action.Starting"]
        if (len(names) not in (4,7) or not names[0].startswith("SceneEnterWorld")
                or not names[1].startswith("SceneEnterMap")
                or names[2:-2] not in ([], ["SceneEnterMapAny","__ScenePrivateWorldEnterMapAny",
                                           "__ScenePrivateAnyEnterMapSuccess"])
                or not names[-2].startswith("__ScenePrivateMapAnyEnterMap")
                or names[-1]!=OVERVIEW or len({d["task_id"] for _,d in sub})!=1
                or [(kind,d["name"]) for kind,d in sub] !=
                    [(event,k) for k in names for event in ("Node.Action.Starting","Node.Action.Succeeded")]
                    + [("Node.PipelineNode.Failed",OVERVIEW)]
                or sub[-1][1]["reason"]!="recognition_timeout"):
            raise ValueError("Collection stopped outside the map overview")
        if any(a[1]["action_id"] != b[1]["action_id"] for a,b in zip(sub[::2],sub[1::2])):
            raise ValueError("Unpaired navigation actions")
    return sorted(failed)


def interrupted_walk(events,nodes,failed):
    """Isolate the two pure travel failures. Any interrupted mining stays partial."""
    walk = "AutoCollectWulingRedBolete1"
    teleport = "AutoCollectWulingRubyBolete1"
    if failed != {walk+"Start",teleport+"Start","AutoCollectWulingProtocolith1Start"}:
        raise ValueError("Different incomplete collection")
    check_approach_path()
    for name,labels in ((walk, ["Start","AssertLocation1","Goto1"]),(teleport, ["Start"])):
        route = [n for n in nodes if n["node"].startswith(name)]
        if [n["node"] for n in route]!=[name+s for s in labels] or len({n["task_id"] for n in route})!=1:
            raise ValueError("Possible collection on the interrupted route")
        task = route[0]["task_id"]
        scope = [(k,d) for _,_,k,d in events if d.get("task_id")==task]
        if (any(d.get("parent_task_id")!=events[0][3]["task_id"] for _,d in scope)
                or [(k,d["name"],d.get("reco_id")) for k,d in scope[:-1]] != [
                    (kind,n["node"],n["reco_id"]) for n in route for kind in (
                        "Node.Action.Starting","Node.Action.Failed" if n==route[-1] else "Node.Action.Succeeded")]
                or scope[-1][0]!="Node.PipelineNode.Failed" or scope[-1][1]["reason"]!="action_failed"):
            raise ValueError("Missing terminal navigation failure")
        if name == teleport and not any(k=="Node.PipelineNode.Failed" and d.get("parent_task_id")==task
                and d["name"]=="__ScenePrivateMapWulingJingyuValleyEnterWorldWulingJingyuValleyTreadway"
                and d["reason"]=="recognition_timeout" for _,_,k,d in events):
            raise ValueError("Unconfirmed teleport failure")
    return [walk+"Start",teleport+"Start"]


def check_approach_path():
    src = checkout("endfield")/"assets/resource/pipeline/AutoCollect/Wuling/WulingRedBolete1.json"
    action = definition(src)["AutoCollectWulingRedBolete1Goto1"]["action"]["param"]
    path = action["custom_action_param"]["path"]
    if (action["custom_action"]!="MapNavigateAction" or len(path)!=2
            or path[0]!={"action":"ZONE","zone_id":"Wuling_Base"}
            or set(path[1])!={"action","target"} or path[1]["action"]!="NAVMESH"):
        raise ValueError("The original approach may include a collection")


def approach_stops(events, nodes, expected, failed):
    """Prove a stopped approach with no pickup, followed only by map-open failures."""
    first = "AutoCollectWulingRedBolete1"
    if expected!=failed or first+"Start" not in failed or len(failed)<2:
        raise ValueError("Not a navigation-only interruption")
    check_approach_path()
    names = [n["node"] for n in nodes if n["node"].startswith("AutoCollect")
             and n["node"] not in {"AutoCollectResetFailures","AutoCollectResetMidSweepStash",
                                   "AutoCollectLoop","AutoCollectEnd","AutoCollectFinish"}]
    if (names[:3] != [first+"Start", first+"AssertLocation1", first+"Goto1"]
            or sorted(names[3:]) != sorted(expected-{first+"Start"})
            or [d["name"] for _,_,k,d in events if k=="Node.Action.Starting"
                and d.get("name","").startswith(("AutoCollectValleyIV","AutoCollectWuling",
                                                  "AutoCollectClick","AutoCollectDig"))] != names):
        raise ValueError("Unexpected route or pickup action")
    for route in expected:
        hit = next(n for n in nodes if n["node"]==route)
        actions = [(k,d) for _,_,k,d in events if d.get("task_id")==hit["task_id"]]
        initial = route==first+"Start"
        failure = [first+"Goto1",first+"AssertLocation1"] if initial else [route,route]
        if (not actions or actions[0][1]["reco_id"]!=hit["reco_id"]
                or any(d["parent_task_id"]!=events[0][3]["task_id"] for _,d in actions)
                or [k for k,_ in actions] != ["Node.Action.Starting","Node.Action.Succeeded"]*(2 if initial else 0)
                    + ["Node.Action.Starting","Node.Action.Failed","Node.PipelineNode.Failed"]
                or [d["name"] for _,d in actions[-2:]]!=failure
                or actions[-1][1]["reason"]!="action_failed"):
            raise ValueError("Unexpected outcome during approach")
        if not initial:
            sub = [(k,d["name"]) for _,_,k,d in events if d.get("parent_task_id")==hit["task_id"]]
            if sub[-3:] != [("Node.Action.Starting","__ScenePrivateWorldEnterMapAny"),
                            ("Node.Action.Failed","__ScenePrivateWorldEnterMapAny"),
                            ("Node.PipelineNode.Failed","SceneEnterMapAny")]:
                raise ValueError("Expected a failed attempt to open the map")
    return sorted(failed)


def overview_recovery(root, day, original, *, record=False, capped_batch=False):
    from endfield_cloud_navigation import events_from_log
    from endfield_cloud_vision import node_frames
    from endfield_extra_audit import sha, within
    from runner import atomic_json
    row = definition(original)
    run = within(row["run"], root/"runs")
    req = definition(run/"request.json")
    identity = dict(step=STEP, game_day=day, controller="CloudWeb",
                    entry="AutoCollectResetFailures", commit=PINS["endfield"][2])
    if (row.get("status")!="failed" or bool(row.get("recovery")) != capped_batch
            or any(row.get(k)!=v or req.get(k)!=v for k,v in identity.items())
            or any(sha(run/file)!=row[k] for k,file in (("request_sha256","request.json"),
                   ("before_sha256","before.png"),("after_sha256","after.png")))
            or not row.get("node_traces",{}).get(TRACE)):
        raise ValueError("Not the original failed CloudWeb collection")
    expected = starts(req["pipeline_override"])
    frames = node_frames(run,row,TRACE,{"AutoCollectFinish"} | {s[:-5]+"End" for s in expected})
    nodes = [json.loads(line) for line in (run/TRACE).read_text("utf8").splitlines()]
    approach = capped_batch and any(n["node"]=="AutoCollectWulingRedBolete1Goto1" for n in nodes)
    interrupted = approach and "capped_batch" in row["recovery"]
    if interrupted and "AutoCollectWulingRedBolete1Goto1" in req["pipeline_override"]:
        raise ValueError("A corrected approach cannot run again")
    path = run/"overview-events.json"
    first, last = [(run/n).stat().st_mtime for n in ("before.png","after.png")]
    if record and not path.exists():
        events = events_from_log(root/"cache/endfield-cloud/debug/maafw.log",first,last)
        if not events:
            raise ValueError("No original collection log")
        overview_stops(events,nodes,expected,approach=approach,interrupted=interrupted)
        atomic_json(path,events)
    events = definition(path)
    if not events or any(not first-2<=datetime.fromisoformat(e[0]).timestamp()<=last+1 for e in events):
        raise ValueError("Missing or stale collection evidence")
    subset = overview_stops(events,nodes,expected,approach=approach,interrupted=interrupted)
    incomplete = {"AutoCollectWulingProtocolith1Start"} if interrupted else set()
    if capped_batch and expected != set(batch_routes(row["recovery"])):
        raise ValueError("Failed batch changed")
    if capped_batch and not approach:
        # Only the earlier single-use overview control is affected. Its replacement
        # must not itself qualify for another continuation.
        if (req["pipeline_override"]["DotMonitorAreaOverview"].get("max_hit") != 1
                or len(subset) >= len(expected)
                or sum(kind=="Node.Action.Succeeded" and action.get("name")=="DotMonitorAreaOverview"
                       for _,_,kind,action in events) != 1):
            raise ValueError("Not a batch affected by the single-use overview control")
    if {entry["node"] for entry,_ in frames} != {"AutoCollectFinish"} | {
            name[:-5]+"End" for name in expected-set(subset)-incomplete}:
        raise ValueError("Missing original result frames")
    return {"original_sha256":sha(original),"trace_sha256":sha(path),"map_only":subset,
            **({"incomplete":sorted(incomplete)} if incomplete else {})}


def batches(routes):
    """Keep each region separate so the operator can check bag space between runs."""
    for region in ("ValleyIV","Wuling"):
        selected = sorted(s for s in routes if s.startswith("AutoCollect"+region))
        for i in range(0, len(selected), 5):
            yield selected[i:i+5]


def limit_to(patch, group):
    if not group or not set(group) <= starts(patch):
        raise ValueError("Route outside the configured selection")
    for route in starts(patch) - set(group):
        patch[route] = {"enabled":False}
    patch["DotMonitorAreaOverview"]["max_hit"] = len(group)


def first_batch(patch):
    routes = starts(patch)
    group = next(batches(routes))
    limit_to(patch,group)
    return sorted(routes - set(group))


def batch_routes(link):
    return link["unstarted"] if "unstarted" in link else link["map_only"]


def pending_after_terminal(root, day, original, row):
    """Continue untouched groups only. Permanently exclude every started route."""
    from endfield_cloud import independent_field_result
    from endfield_extra_audit import sha, within
    if not independent_field_result(root,day,original,STEP,pending_only=True):
        raise ValueError("A terminal field result is required")
    run=within(row["run"],root/"runs")
    events=[json.loads(line)["node"] for line in (run/TRACE).read_text("utf8").splitlines()]
    pending=row["pending_routes"]
    if (not pending or len(set(pending))!=len(pending) or set(events)&set(pending)
            or any(route[:-5]+"End" in events for route in pending)):
        raise ValueError("Pending field routes overlap the original operation")
    failures=events[events.index("AutoCollectFinish")+1:]
    return {"original_sha256":sha(original),"pending_only":True,
            "incomplete":sorted(n[2:-6]+"Start" for n in failures)}


def continuation(root, day, original, *, advance=False, linked=None):
    from endfield_cloud_navigation import retry_file
    from endfield_cloud_audit import checked_step
    from endfield_extra_audit import sha
    first = retry_file(original)
    if not first.exists() and not advance:
        return original, None
    first_row = definition(original)
    pending = first_row.get("pending_routes",[])
    if pending and first_row.get("status") == "visually_verified":
        if checked_step(root,day,STEP,receipt=original) != "verified":
            raise ValueError("First batch needs visual review")
        proof = {"original_sha256":sha(original)}
    elif (pending and first_row.get("status")=="failed" and
          (not first.exists() or definition(first).get("recovery",{}).get("pending_only") is True)):
        try:
            proof = pending_after_terminal(root,day,original,first_row)
        except ValueError:
            if first.exists():
                raise
            proof = overview_recovery(root,day,original,record=advance)
    else:
        proof = overview_recovery(root,day,original,record=advance)
    from endfield_extra_audit import within
    if pending and definition(within(first_row["run"],root/"runs")/"request.json").get("pending_routes") != pending:
        raise ValueError("Pending collection routes changed")
    groups = list(batches(pending + proof.get("map_only",[])))
    previous = original
    incomplete = list(proof.get("incomplete",[]))
    for i,group in enumerate(groups):
        child = first if not i else first.with_name(first.name.replace(".recovery.",f".recovery-{i+1}."))
        link = dict(proof, previous_sha256=sha(previous), batch=i+1, total=len(groups))
        link["unstarted" if pending else "map_only"] = group
        if incomplete:
            link["incomplete"] = incomplete
        if not child.exists():
            return (child,link) if advance else (previous,None)
        if definition(child).get("recovery") != link:
            raise ValueError("Original collection or preceding batch changed")
        for suffix in (".map.json",".walk.json"):
            replacement = child.with_suffix(suffix)
            if definition(child).get("status") != "failed" or not (advance or replacement.exists()):
                break
            rem = overview_recovery(root,day,child,record=advance,capped_batch=True)
            link = dict(rem, batch=i+1, total=len(groups), capped_batch=sha(child))
            incomplete.extend(rem.get("incomplete",[]))
            if incomplete:
                link["incomplete"] = sorted(set(incomplete))
            if not replacement.exists():
                return replacement,link
            if definition(replacement).get("recovery") != link:
                raise ValueError("Unlinked map continuation")
            if linked is not None:
                linked.add(child)
            child = replacement
        if checked_step(root,day,STEP,receipt=child) != "verified":
            if advance:
                raise ValueError("Verify the previous batch first; do not replay")
            return child,None
        previous = child
    if advance:
        raise ValueError("All eligible routes already accounted for")
    return previous,None


def validate(run, report, result, proof):
    from endfield_cloud_vision import node_frames
    saved = definition(run / "request.json")
    if (not isinstance(result, dict) or result.get("evidence_sha256") != proof["sha256"]
            or result.get("drops_reviewed") is not True or saved["entry"] != "AutoCollectResetFailures"):
        raise ValueError("Review actual field pickups and route results")
    selected = starts(saved["pipeline_override"])
    if "recovery" in report and sorted(selected) != batch_routes(report["recovery"]):
        raise ValueError("Changed recovery routes")
    if saved.get("pending_routes") != report.get("pending_routes"):
        raise ValueError("Changed pending routes")
    ends = {name[:-5]+"End" for name in selected}
    trace = TRACE
    if not ends or not report.get("node_traces", {}).get(trace):
        raise ValueError("Missing field route trace")
    seen = node_frames(run, report, trace, ends | {"AutoCollectFinish"})
    if {row["node"] for row, _ in seen} != ends | {"AutoCollectFinish"}:
        raise ValueError("Check each selected route and its original frame")
