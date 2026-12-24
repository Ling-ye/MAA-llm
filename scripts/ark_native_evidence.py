"""Decode only what Arknights v6.22.0's positive MAA recognition callbacks prove."""
import json
from collections import Counter


HOME_TEMPLATES = {"@".join(("SwitchTheme", "ToggleSettingsMenu"+suffix))
                  for suffix in (".png", "-v2.png")}


def validate_home_resources(root):
    # Native Asst.load uses this pinned CN package, not a caller-selected overlay.
    p = root/"resource"/"tasks"/"tasks.json"
    home = json.loads(p.read_text(encoding="utf-8-sig"))["Home"]
    # No additional fields, inherited actions or edges may be present.
    if (set(home)!={"action","template","roi"} or home["action"]!="Stop"
            or len(home["template"])!=2 or set(home["template"])!=HOME_TEMPLATES
            or home["roi"]!=[227,327,159,152]):
        raise ValueError("Pinned Maa Home node is not recognition-only")
    if (root/"resource"/"tasks.json").is_file():
        raise ValueError("Legacy task override present; do not run native Home probe")


def bound_rows(path, proof):
    rows = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines() if line.strip()]
    def owned(event):
        d=event["details"]
        return (d.get("taskchain"),d.get("taskid"),d.get("uuid")) == (
            proof["type"],proof["taskid"],proof["uuid"])
    start=[i for i,e in enumerate(rows) if e.get("msg")==10001 and owned(e)]
    end=[i for i,e in enumerate(rows) if e.get("msg")==10002 and owned(e)]
    if len(start)!=1 or len(end)!=1 or start[0]>=end[0]:
        raise ValueError("Missing unique bound MAA task chain")
    return [e for e in rows[start[0]+1:end[0]] if owned(e)]


def result(event):
    return event["details"].get("details",{})


def task_key(event):
    return result(event).get("task")


def template(event, name, allowed, action, threshold=.8):
    data = result(event)
    match = data.get("result",{})
    score = match.get("score")
    if (task_key(event)!=name or data.get("algorithm")!="MatchTemplate"
            or data.get("action")!=action or match.get("template") not in allowed
            or type(score) not in (int,float) or not threshold<=score<=1):
        return None
    rect=match.get("rect")
    if (not isinstance(rect,list) or len(rect)!=4 or any(type(x) is not int or x<0 for x in rect)
            or rect[2]<=0 or rect[3]<=0 or rect[0]+rect[2]>1280 or rect[1]+rect[3]>720):
        return None
    return {"node":name,"template":match["template"],"score":score,"rect":rect}


def home_terminal(path, proof):
    rows = bound_rows(path,proof)
    events = [e for e in rows if e.get("msg") in (20001,20002)]
    if len(events) not in (1,2) or events[0]["msg"]!=20001 or (
        len(events)==2 and events[1]["msg"]!=20002):
        raise ValueError("Unexpected action chain in recognition-only Home probe")
    # ProcessTask Stop may emit only SubTaskStart, but start already carries the
    # successful template recognition; enclosing task and process must both finish.
    matches = [template(e,"Home",HOME_TEMPLATES,"Stop",.88) for e in events]
    if any(not m or not (227<=m["rect"][0]<=386 and 327<=m["rect"][1]<=479) for m in matches):
        raise ValueError("Native Home did not return a positive template match")
    return matches[-1]


HARVEST_LABELS = {"可收获":"production", "订单交付":"orders", "员信赖":"trust",
                  "干员信赖":"trust", "材料产出":"materials"}


def infrast_progress(rows, completed, counts):
    # The OCR text can be a substring (notably 员信赖). Repeated clicks are common.
    hits = Counter()
    for event in completed:
        data = result(event)
        if (data.get("task") == "InfrastReward" and data.get("algorithm") == "OcrDetect"
                and data.get("action") == "ClickSelf"):
            label = data.get("result", {}).get("text")
            if label in HARVEST_LABELS:
                hits[HARVEST_LABELS[label]] += 1
    failures = sorted({e["details"]["subtask"] for e in rows if e.get("msg")==20000
                       and str(e["details"].get("subtask")).startswith("Infrast")})
    stopped = any(e.get("msg")==20001 and e["details"].get("subtask")=="ProcessTask"
                  and template(e, "DroneAssist-Trade-Stop", {"DroneAssistTrade.png"}, "Stop")
                  for e in rows)
    return {
        "harvest_callbacks": {k:hits[k] for k in ("production","orders","trust","materials")},
        "unclassified_harvest_callbacks": counts["InfrastReward"] - hits.total(),
        "harvest_verified": False, "facility_errors": failures,
        "drone_trade_callbacks": counts["DroneAssistTrade"],
        "drone_confirm_callbacks": counts["DroneConfirm"],
        "drone_cancel_callbacks": counts["DroneCancel"],
        "trade_stop_observed": stopped,
        "deliver_order_callbacks": counts["DeliverableOrder"],
        "drone_progress": "confirmation_callback_only" if counts["DroneConfirm"] else "no_confirmation_observed",
        "drone_spent_verified": False,
        "remaining_drones":"not_exposed_by_maa", "remaining_base_todos":"not_exposed_by_maa",
    }


def summarize(kind, path, proof, task):
    rows=bound_rows(path,proof)
    completed=[e for e in rows if e.get("msg")==20002 and e["details"].get("subtask")=="ProcessTask"]
    counts=Counter(task_key(e) for e in completed)
    summary={"status":"native_actions_verified","count_unit":"callbacks_not_resource_amounts"}
    if kind=="Recruit":
        selected, holds = [], []
        latest, tags = None, None
        for e in rows:
            name=e["details"].get("what")
            val=result(e)
            if e.get("msg")==20003 and e["details"].get("subtask")=="AutoRecruitTask":
                if name=="RecruitTagsDetected":
                    latest,tags=None,val.get("tags")
                    if isinstance(tags,list) and "高级资深干员" in tags:
                        holds.append({"status":"protected_tag_seen"})
                elif name=="RecruitResult":
                    if val.get("tags")==tags and isinstance(tags,list) and type(val.get("level")) is int:
                        latest=val["level"]
            if e.get("msg")==20002 and task_key(e)=="RecruitRefreshConfirm":
                latest,tags=None,None
            if e.get("msg")==20002 and task_key(e)=="RecruitConfirm":
                protected=isinstance(tags,list) and "高级资深干员" in tags
                level=latest if not protected and latest in task["params"]["confirm"] else None
                selected.append({"stars":level,"status":"native_submit_observed" if level else "unresolved_policy_trace"})
                latest,tags=None,None
        return summary|{"new_recruitments":selected,"six_star_observations":holds,
                        "hire_button_callbacks":counts["RecruitFinish"],"refresh_confirm_callbacks":counts["RecruitRefreshConfirm"],
                        "expedite_callbacks":counts["RecruitNowConfirm"],"final_slot_state":"not_exposed_by_maa"}
    if kind=="Custom" and task["params"].get("task_names") in (["InfrastNotification"], ["DroneAssistTrade"]):
        return summary | infrast_progress(rows,completed,counts)
    if kind=="Infrast":
        facilities={}
        for e in rows:
            d=e["details"]; item=result(e); group=item.get("facility"); idx=item.get("index")
            if (e.get("msg")==20003 and group in task["params"]["facility"] and type(idx) is int and 0<=idx<32
                    and d.get("subtask")==f"Infrast{group}Task"):
                state=facilities.setdefault((group,idx),{})
                if d.get("what")=="EnterFacility":state["visited"]=True
                if d.get("what")=="ProductOfFacility" and isinstance(item.get("product"),str):state["product"]=item["product"]
                if d.get("what")=="InfrastConfirmButton":state["staff_confirmation_callback"]=True
        return summary | infrast_progress(rows,completed,counts) | {
            "facilities":[{"group":g,"index":i,**status} for (g,i),status in sorted(facilities.items())],
            "money_trade_indices": sorted(i for (g,i),s in facilities.items()
                                          if g=="Trade" and s.get("product")=="Money")}
    if kind=="Mall":
        states=[e["msg"] for e in rows if e["details"].get("subtask")=="CreditShoppingTask"]
        return summary|{"purchase_click_callbacks":counts["CreditShop-BuyIt"],"collect_credit_click_callbacks":counts["CollectCredit"],
                        "purchase_reward_popup_callbacks":counts["CreditShop-Bought"],
                        "shopping_subtasks_completed":states.count(20002),"shopping_subtask_error":20000 in states,
                        "item_and_balance_effects":"not_exposed_by_maa"}
    if kind=="Award":
        mailbox=[(i,template(e,"MailWithoutAward",{"MailWithoutAward.png"},"DoNothing",.9))
                 for i,e in enumerate(rows) if e.get("msg")==20002 and e["details"].get("subtask")=="ProcessTask" and task_key(e)=="MailWithoutAward"]
        idx,clean=next(((i,m) for i,m in reversed(mailbox) if m),(-1,None))
        if clean and not any(e.get("msg")==20001 and task_key(e)=="ReceiveMail" for e in rows[idx+1:]):
            mail={"status":"native_home_badge_no_award","match":clean}
        else:
            mail={"status":"unresolved_no_terminal_home_badge"}
        return summary|{"claim_button_callbacks":counts["ReceiveAward"],"weekly_tab_click_callbacks":counts["WeeklyTask"],
                        "award_finished_matches":sum(bool(template(e,"AwardFinished",{"AwardFinished.png"},"Stop"))
                                                    for e in rows if e.get("msg")==20001),
                        "daily":"unresolved_no_per_tab_terminal","weekly":"unresolved_no_per_tab_terminal","mail":mail,
                        "verified_complete":False}
    raise ValueError("Unsupported native report scope")
