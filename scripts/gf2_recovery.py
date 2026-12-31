"""Recover an unselected Echo box and re-read autonomous duty results."""
import json
from daily_vision import guest_frame, Frame
from runner import game_day, game_lock
from supervised_evidence import contained, need, stamp, seal, save, sha


def cancel_button(frame):
    from gf2_coverage import echo
    frame.reject_prompt()
    info=echo(frame)
    need(info.get("status")=="choice_required" and len(set(info["choices"]))==7,
         "Not the seven-option Echo box")
    return frame.one("取消",(412,534,592,610),.97).center


def cancel_echo(root, guest, probe, authorize):
    import time
    import mumu_guest as mg
    import mumu_daily as md
    from gf2_prewar import check_row
    item="echo-plan-signin"
    authorize("gf2")
    with game_lock(root,"gf2"):
        mg.stop(root)
        mg.guard_replay(root)
        now=mg.utcnow()
        row=md.load_record(root,"gf2",item,now)
        need(row and row["status"]=="reserved" and row["before"]["facts"].get("slot")==8,
             "Original Echo slot 8 reservation required")
        last=mg.load(mg.unresolved(root))
        before=row["before"]
        original=mg.proof(root,before["guest_proof"]["path"],"gf2",guest.cfg,stamp(before["at"]))
        need(last==seal(last) and last.get("status")=="captured_unverified" and last["item"]==item
             and last["probe_sha256"]==original["integrity_sha256"],"Wrong last input")
        reviewed,frame=guest_frame(root,probe,"gf2",now)
        who=original["identity"]
        need(reviewed["identity"]==who==before["guest_identity"] and
             stamp(last["submitted_at"])<stamp(reviewed["captured_at"]),"Not the original session")
        point=cancel_button(frame)
        shot=guest.capture()
        need(shot[0]==who and shot[2]>stamp(reviewed["captured_at"])
             and cancel_button(Frame(shot[1],"gf2"))==point and shot[1]==contained(root,reviewed["frame"]["path"]).read_bytes(),
             "Unstable choice screen")
        xy=[round(i*1.5) for i in point]
        need(490<=xy[0]<=910 and 820<=xy[1]<=892,"Outside cancel control")
        directory=contained(root,"state/guest-steps")
        step=directory/("supervised-"+contained(root,probe).stem+".json")
        latest=mg.record_frame(root,shot)["probe"]
        need(guest.identity()==who and game_day(mg.utcnow())==row["period"]
             and (mg.utcnow()-shot[2]).total_seconds()<12,"Stale choice or changed account")
        mg.stop(root)
        save(directory/("echo-cancel-"+row["integrity_sha256"]+".json"),
             dict(status="reserved_no_replay",probe=probe),exclusive=True)
        save(step,dict(action="cancel-echo-choice",probe=probe,latest=latest,xy=xy,
                       status="reserved_no_replay"),exclusive=True)
        try:
            guest.adb("shell","input","tap",*map(str,xy))
            time.sleep(1.8)
            after=guest.capture()
            ref=mg.record_frame(root,after)["probe"]
            save(step.with_suffix(".result"),dict(status="input_sent_effect_unverified",probe=ref),exclusive=True)
            need(after[0]==who,"Changed guest")
            check_row(contained(root,original["frame"]["path"]).read_bytes(),after[1],before["facts"]["confirm_xy"])
        except Exception as error:
            return dict(status="unknown_after_submission",reason=str(error),do_not_retry=True,game_action_performed=None)
    try:
        outcome=md.mutate(root,"gf2",item,"defer-echo-choice",dict(reservation=row["integrity_sha256"],
            reviewed_unselected_box_and_return=True,cancel_path=step.relative_to(root).as_posix()),
            None,mg.utcnow(),authorize=authorize)
        return dict(outcome,game_action_performed=True,probe=ref,do_not_retry=True)
    except Exception as error:
        return dict(status="unknown_after_submission",reason=str(error),probe=ref,do_not_retry=True,game_action_performed=True)


def duty_settlement(frame, stage, *, loot):
    import re
    codes={"每日要务I":"DW-1","每日要务III":"DW-3","每日要务V":"DW-5"}
    need(stage in codes,"Unsupported daily duty")
    frame.reject_prompt()
    frame.one("任务完成",(811,54,1205,153))
    frame.one(re.escape(codes[stage]+stage),(787,135,1231,197),.84)
    need(not frame.find(".*(?:重新挑战|购买|复活|重试).*"),"Unexpected combat control")
    if loot:
        frame.one("作战奖励",(786,184,1227,530))
        return frame.one("确认",(787,565,1258,702)).center
    frame.one(r"指挥官等级\d+",(3,572,411,698))
    need(not frame.find("确认|作战奖励"),"Unexpected result page")
    return (920,676)


def duty_result(order,banner):
    order.reject_prompt()
    banner.reject_prompt()
    order.one("每日订单",(510,19,730,88))
    y=order.one("每日指标:每日要务",(468,130,835,647)).center[1]
    order.one("在每日要务中获胜一次",(474,y+10,888,y+52))
    order.one("1/1",(389,y-10,482,y+52))
    need(order.green_tick(1140,y+15,17),"Daily duty order not claimed")
    name=banner.one("每日要务(?:I|II|III|IV|V)",(827,87,1126,165),.85).text
    banner.one("作战目标",(841,194,1164,265))
    banner.one("全部歼灭",(846,262,1130,310))
    banner.one("每日要务奖励",(833,424,1185,501))
    banner.one("每日要务已完成",(860,566,1215,659))
    return dict(stage=name,order_claimed=True,task_completed=True,deployment_verified=False,
                individual_drops_verified=False)


def verify_duty(root,refs,now):
    from maa_source import PINS
    from gf2_native import cycle_game_day
    need(len(refs)==2,"Duty order and squad page required")
    day=cycle_game_day(now)
    cycle=contained(root,f"state/gf2-native/{day}/cycle-guarded.json")
    row=json.loads(cycle.read_bytes())
    need(row==seal(row) and row["phase"]=="cycle" and row["game_day"]==day and
         row["source_commit"]==PINS["gf2"][2] and row["status"]=="native_effect_verified" and
         row["monitor_state"]=="settled" and row["after"]["state"]=="ended"
         and len(row["settlement_images"])==2,"No verified cycle")
    last=None
    for proof in row["settlement_images"]:
        path=contained(root,proof["path"])
        seen=stamp(proof["captured_at"])
        need(path.parent==cycle.parent/"cycle-guarded-evidence" and sha(path.read_bytes())==proof["sha256"]
             and cycle_game_day(seen)==day and (not last or last<seen),"Cycle proof changed")
        last=seen
    frames=[]
    for ref in refs:
        doc,frame=guest_frame(root,ref,"gf2",now,archive=True)
        seen=stamp(doc["captured_at"])
        need(doc["identity"]==row["guest"] and cycle_game_day(seen)==day and seen>last,
             "Duty check requires original guest after today's cycle")
        frames.append(frame)
    need(frames[0].digest!=frames[1].digest,"Duplicate duty frame")
    return dict(duty_result(*frames),cycle_sha256=sha(cycle.read_bytes()),
                order_sha256=frames[0].digest,banner_sha256=frames[1].digest)


def check_duty_receipt(root,view,day):
    """A cycle observation covers the duty objective, never deployment or item quantities."""
    data=view["cycle_duty"]
    cycle=contained(root,f"state/gf2-native/{day}/cycle-guarded.json")
    record=json.loads(cycle.read_bytes())
    need(data["cycle_sha256"]==sha(cycle.read_bytes()) and record==seal(record)
         and record["guest"]==view["guest_identity"] and record["monitor_state"]=="settled"
         and data["order_sha256"]==view["screens"]["orders"]["sha256"]
         and data["banner_sha256"]==view["screens"]["primary"]["sha256"]
         and data["task_completed"] is True and data["order_claimed"] is True
         and data["deployment_verified"] is False and data["individual_drops_verified"] is False,
         "Duty confirmation changed")
    for image in record["settlement_images"]:
        need(sha(contained(root,image["path"]).read_bytes())==image["sha256"],"Changed settlement")
