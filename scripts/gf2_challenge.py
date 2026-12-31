"""CN event challenge deployment. Only the visible, fully selected preset team."""
import argparse
import json
import re
import time

import mumu_guest as mg
import mumu_daily as ledger
from daily_vision import Frame, guest_frame
from gf2_garden_daily import desktop_state
from gf2_zero_stamina import DESTINY_SCOPE, RESULT, SCOPE, scope_key
from maa_source import verify
from project_paths import require_execution, runtime_root
from runner import game_day, game_lock
from supervised_evidence import Blocked, contained, need, save, seal, sha, stamp


def home(frame):
    frame.reject_prompt()
    frame.one("战役推进",(958,47,1256,150))
    frame.one("委托",(746,621,914,719))
    stamina=int(frame.read((191,659,265,688),r"\d+/240").split("/")[0])
    crystals=int(frame.read((318,656,375,689),r"\d{3,6}"))
    return stamina,crystals


def scope(stage):
    return dict(mode="event-stage",activity="天命终轨·上篇",stage=stage,difficulty="挑战模式·上篇",
                cycle=DESTINY_SCOPE["cycle"],attempt=1,quota_type="first-clear")


def review(item,doc,ref,facts,**extra):
    primary=dict(doc["frame"],captured_at=doc["captured_at"])
    return dict(game="gf2",item=item,day=game_day(),transport="mumu",package=doc["identity"]["package"],
                maa_version=ledger.VERSIONS["gf2"],desktop_state=desktop_state(),supervised=True,
                exact_mumu_instance_reviewed=True,adb_device=True,official_package_reviewed=True,
                decoded_fresh_guest_frame=True,no_unhandled_prompt=True,cross_transport_history_reviewed=True,
                correct_account_home_reviewed=True,expected_foreground_package_reviewed=True,
                probe_proof=ref,facts=facts,screens=dict(primary=primary,**extra),**ledger.binding("gf2"))


def card_state(frame, number, *, selected=False):
    import numpy as np
    x=frame.one(f"LT-1-{number}",(19,387,1264,462)).center[0]
    need(122<x<1158,"Only complete challenge cards")
    if selected:
        edge=np.asarray(frame.image.crop((x-116,175,x-97,584)))
        r,g,b=edge.transpose(2,0,1)
        need(((r>171)&(g<111)&(b<108)).sum()>935,"Different challenge highlighted")
    icon=np.asarray(frame.image.crop((x-16,510,x+17,544)).convert("L"))
    core=(icon[9:24,9:23]>180).sum()
    if 280<=(icon>100).sum()<=487 and 40<=core<=100:
        return "cleared"
    if 128<=(icon>100).sum()<=242 and core==0 and (icon>210).sum()<18:
        return "available"
    return "unknown"


def stage_info(frame):
    frame.reject_prompt()
    frame.one("挑战模式·上篇",(482,5,792,55))
    frame.one("挑战模式",(488,53,793,99))
    frame.one("特殊奖励",(853,417,1103,506))
    label=frame.one("绝境应战[IVX]+",(856,89,1225,151),.82).text
    level=frame.one(r"推荐等级\d+",(856,38,1226,100)).text
    tier=label.removeprefix("绝境应战")
    numbers=("I","II","III","IV","V","VI","VII","VIII","IX","X")
    need(tier in numbers,"Check challenge number")
    stage="LT-1-"+str(numbers.index(tier)+1)
    frame.one(re.escape(stage),(15,386,856,463))
    need(card_state(frame,numbers.index(tier)+1,selected=True)=="available","Check the first-clear ring")
    frame.one("100",(866,510,1005,580))
    frame.one("挑战",(934,609,1232,709))
    need(not frame.find(r".*(?:购买|消耗|补充|重新挑战|自律).*"),"Unexpected cost or replay")
    return dict(stage=stage+" "+label,level=int(level.removeprefix("推荐等级")))


def preset(frame):
    import numpy as np
    frame.reject_prompt()
    frame.one("我的人形",(900,5,1062,77))
    frame.one("使用整备室配置",(922,62,1236,125))
    frame.one("部署人形",(430,9,559,78))
    frame.one("4/4",(560,10,640,77))
    if not frame.find("全部歼灭",(42,87,222,152)):
        frame.read((65,94,171,131),"全部歼灭")
    else:
        frame.one("全部歼灭",(42,87,222,152))
    frame.one("作战效能",(641,12,747,76))
    frame.one("作战开始",(522,598,759,685))
    need(not frame.find(r".*(?:确认|消耗|撤退|购买|补充|重新挑战).*"),"Unexpected deployment prompt")
    powers=[]
    for x,y in ((1006,206),(1120,206),(1239,206),(1006,346)):
        frame.one("预设人形",(x-90,y+48,x+5,y+91))
        powers.append(int(frame.one("[1-9][0-9]{2,4}",(x-85,y+86,x+7,y+119)).text))
        r,g,b=np.asarray(frame.image.crop((x-15,y-15,x+15,y+15)),dtype=int).transpose(2,0,1)
        need(225<=((r>200)&(g>64)&(g<182)&(b<91)).sum()<=391,"Unselected preset member")
    frame.one(str(sum(powers)),(738,12,839,76))
    for x in (508,768):
        r,g,b=frame.image.getpixel((x,641))
        need(r>191 and 120<g<207 and b<96,"Start disabled")
    return powers


def result(frame, number, *, loot):
    frame.reject_prompt()
    frame.one("任务完成",(825,37,1225,188))
    frame.one("LT-1-"+str(number)+r"绝境应战.*",(633,118,1268,209),.8)
    need(not frame.find("重新挑战|再次挑战|再次作战|任务失败"),"Not the initial challenge win")
    if not loot:
        frame.one(r"指挥官等级\d+",(25,580,487,680),.83)
        need(not frame.find("确认|作战奖励"),"Not the character summary")
        return (922,676)
    # Small dividers on both sides of the title may be read as 一.
    if not frame.find("[-一—]?作战奖励[-一—]?",(832,314,1157,423),.83):
        frame.read((966,338,1050,376),"作战奖励")
    else:
        frame.one("[-一—]?作战奖励[-一—]?",(832,314,1157,423),.83)
    frame.one("100",(956,418,1069,470))
    frame.one("伤害统计",(55,597,282,685))
    return frame.one("确认",(949,594,1082,679)).center


def check_start(root,before,expected,live,xy,now):
    facts=before["facts"]
    scope=facts["activity_scope"]
    proof=before["screens"]["quota"]
    raw=contained(root,proof["path"]).read_bytes()
    prior=contained(root,expected["frame"]["path"]).read_bytes()
    need(scope["activity"]=="天命终轨·上篇" and scope["difficulty"]=="挑战模式·上篇"
         and scope["mode"]=="event-stage" and scope["quota_type"]=="first-clear" and scope["attempt"]==1
         and facts["stamina_cost"]==facts["ticket_per_attempt"]==0 and list(xy)==[960,960]
         and expected["frame"]["raw_size"]==[1920,1080]
         and sha(raw)==proof["sha256"] and sha(prior)==before["screens"]["primary"]["sha256"]
         and 0<(now-stamp(proof["captured_at"])).total_seconds()<=300
         and stamp(proof["captured_at"])<stamp(expected["captured_at"]),"Check the selected free challenge")
    need(stage_info(Frame(raw,"gf2"))["stage"]==scope["stage"]
         and preset(Frame(prior,"gf2"))==facts["preset"]==preset(Frame(live,"gf2")),
         "Different challenge or formation")


def enter(root,ref,stage_ref,balance_ref):
    from gf2_locked import no_pending
    from workflow import observe_handoff
    require_execution("gf2")
    verify("gf2")
    no_pending(root)
    need(observe_handoff("gf2")["status"]=="clear","Review GF2 ownership first")
    now=mg.utcnow()
    doc,frame=guest_frame(root,ref,"gf2",now)
    quota,stage=guest_frame(root,stage_ref,"gf2",now,archive=True)
    balance,lobby=guest_frame(root,balance_ref,"gf2",now,archive=True)
    need(balance["identity"]==quota["identity"]==doc["identity"]
         and stamp(balance["captured_at"])<stamp(quota["captured_at"])<stamp(doc["captured_at"])
         and (now-stamp(balance["captured_at"])).total_seconds()<=300,"Review home, stage and deployment")
    info=stage_info(stage)
    target=scope(info["stage"])
    item=scope_key(target)
    stamina,crystals=home(lobby)
    units=preset(frame)
    facts=dict(activity_scope=target,window_start="2026-12-22T05:00:00+08:00",window_end=target["cycle"],
               stamina=stamina,stamina_cost=0,first_clear_pending=True,quota_remaining=1,ticket_per_attempt=0,
               explicitly_selected_current_attempt=True,current_exact_item_eligible=True,
               purchase_or_refill_prompt=False,preset=units,entry_tap_xy=[960,960],crystals=crystals)
    facts.update({field:True for field in SCOPE.split()})
    guest=mg.Guest(root,"gf2",mg.config("gf2"))
    need(guest.identity()==doc["identity"],"Guest changed")
    body=review(item,doc,ref,facts,quota=dict(quota["frame"],captured_at=quota["captured_at"]),
                balance=dict(balance["frame"],captured_at=balance["captured_at"]))
    ledger.mutate(root,"gf2",item,"reserve",body,None,mg.utcnow())
    receipt=mg.gesture(root,guest,"tap",ref,[960,960],reviewed=True,navigation=False,item=item)
    return dict(receipt,item=item,stage=info["stage"])


def active(root,item,guest):
    mg.guard_replay(root)
    row=ledger.load_record(root,"gf2",item,mg.utcnow())
    need(row and row["status"]=="reserved","No current challenge reservation")
    before=row["before"]
    facts=before["facts"]
    spec=facts["activity_scope"]
    need(scope(spec["stage"])==spec and scope_key(spec)==item
         and facts["entry_tap_xy"]==[960,960] and len(facts["preset"])==4
         and before["day"]==game_day() and before["guest_identity"]==guest.identity(),
         "Only the original preset deployment")
    source=mg.proof(root,before["guest_proof"]["path"],"gf2",guest.cfg,stamp(before["at"]))
    key=source["integrity_sha256"]
    latch=mg.load(contained(root,f"state/guest-steps/{key}.json"))
    last=mg.load(mg.unresolved(root))
    need(latch==seal(latch) and latch["item"]==item and latch["action"]=="tap" and latch["probe_sha256"]==key
         and last==seal(dict(latch,status="captured_unverified",after_probe=last["after_probe"]))
         and source["identity"]==before["guest_identity"],"Not the original submitted battle")
    return before,key,stamp(latch["submitted_at"])


def settle(root,item,ref):
    """One confirmed victory only. A stored close request can never be sent twice."""
    require_execution("gf2")
    verify("gf2")
    guest=mg.Guest(root,"gf2",mg.config("gf2"))
    with game_lock(root,"gf2"):
        before,key,submitted=active(root,item,guest)
        facts=before["facts"]
        n=int(facts["activity_scope"]["stage"].split()[0].split("-")[-1])
        doc,terminal=guest_frame(root,ref,"gf2",mg.utcnow())
        need(doc["identity"]==before["guest_identity"] and stamp(doc["captured_at"])>submitted,
             "Review this battle first")
        def previous(name):
            path=contained(root,f"state/guest-steps/{key}-lt-{name}.json")
            if not path.exists():
                return None
            latch=mg.load(path)
            need(latch==seal(latch) and latch["original"]==key and latch["status"]=="reserved_no_replay"
                 and latch["action"]==name,"Invalid challenge dismissal")
            prior=latch["latest"]
            old,frame=guest_frame(root,prior["probe"],"gf2",mg.utcnow(),archive=True)
            need(old["frame"]==prior["frame"] and old["identity"]==doc["identity"]
                 and submitted<stamp(old["captured_at"])<stamp(doc["captured_at"]),"Invalid previous close")
            return prior,frame
        def check():
            mg.stop(root)
            need(guest.identity()==doc["identity"] and before["day"]==game_day(),"Different guest or day")
        def capture(delay=0):
            time.sleep(delay)
            check()
            shot=guest.capture()
            need(shot[0]==doc["identity"] and shot[3]==[1920,1080],"Unexpected challenge guest")
            return mg.record_frame(root,shot),Frame(shot[1],"gf2")
        def move(view,name,point):
            check()
            path=contained(root,f"state/guest-steps/{key}-lt-{name}.json")
            need(0<=(mg.utcnow()-stamp(view["captured_at"])).total_seconds()<15,"Stale settlement")
            xy=[round(x*1.5) for x in point[:4]]
            if len(point)>2:
                xy.append(790)
            save(path,dict(original=key,reviewed=ref,latest=view,xy=xy,action=name,
                           status="reserved_no_replay"),exclusive=True)
            guest.adb("shell","input","swipe" if len(xy)>2 else "tap",*map(str,xy))
        earlier=previous("result")
        if earlier:
            first,summary=earlier
            result(summary,n,loot=False)
            result(terminal,n,loot=True)
        else:
            result(terminal,n,loot=False)
            first,summary=capture()
            move(first,"result",result(summary,n,loot=False))
        prize,loot=capture(0 if earlier else 3)
        point=result(loot,n,loot=True)
        settled,stable=capture()
        need(result(stable,n,loot=True)==point,"Changed first-clear reward")
        move(settled,"prize",point)
        def cards(frame):
            frame.reject_prompt()
            frame.one("挑战模式·上篇",(495,0,818,58),.84)
            frame.one("挑战模式",(510,53,776,114),.85)
            frame.one("英雄难度",(1000,612,1266,716))
            need(not frame.find("挑战|重新挑战|确认|作战开始"),"Not the post-victory map")
        quota,page=capture(11)
        cards(page)
        if not page.find(f"LT-1-{n}",(122,387,1158,462)):
            page.one(f"LT-1-{n+1}",(128,392,358,462))
            move(quota,"history",(436,405,800,405))
            quota,page=capture(3)
            cards(page)
        need(card_state(page,n)=="cleared","No check on the same challenge")
        move(quota,"map",(121,42))
        final,lobby=capture(4)
        seen=mg.load(contained(root,final["probe"]))
        stamina,crystals=home(lobby)
        opening=before["screens"]["balance"]
        start=Frame(contained(root,opening["path"]).read_bytes(),"gf2")
        old,balance=home(start)
        need(stamina>=old==facts["stamina"] and crystals==balance+100,"Review stamina and first-clear payout")
        check()
    after=dict(facts,result="clear",stamina=stamina,first_clear_pending=False,quota_remaining=0,
               reward_name="坍塌晶条",reward_quantity=100,no_stamina_use_verified=True,crystals=crystals)
    after.update({field:True for field in RESULT.split()})
    def evidence(view):
        return dict(view["frame"],captured_at=view["captured_at"])
    body=review(item,seen,final["probe"],after,quota=evidence(quota),reward=evidence(settled),
                result=evidence(first))
    status=ledger.mutate(root,"gf2",item,"verify",body,None,mg.utcnow())
    return dict(status,stage=facts["activity_scope"]["stage"],stamina=stamina,crystals=crystals,
                probe=final["probe"],quota=quota,reward=settled,game_action_performed=True)


def monitor(root,item):
    from gf2_native import native_session
    from gf2_bonus import monitor_battle, native_nodes
    require_execution("gf2")
    source=verify("gf2")
    guest=mg.Guest(root,"gf2",mg.config("gf2"))
    with game_lock(root,"gf2"):
        before,key,submitted=active(root,item,guest)
        need(0<=(mg.utcnow()-submitted).total_seconds()<120,"Not a current challenge")
        def check():
            mg.stop(root)
            need(guest.identity()==before["guest_identity"] and game_day()==before["day"],
                 "Different guest or day")
        check()
        ctl,res,tasker,_=native_session(root,source,guest)
        path=contained(root,f"state/guest-steps/{key}-lt-monitor.json")
        save(path,dict(item=item,original=key,status="reserved_no_replay"),exclusive=True)
        monitor_battle(tasker,native_nodes(source),check)
        check()
        post=guest.capture()
        need(post[0]==before["guest_identity"],"Different end screen")
        proof=mg.record_frame(root,post)
        save(path.with_suffix(".result"),proof,exclusive=True)
        return dict(proof,status="review_battle_result",do_not_retry=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("start","monitor","settle"))
    p.add_argument("--item")
    p.add_argument("--probe-proof")
    p.add_argument("--stage-proof")
    p.add_argument("--balance-proof")
    p.add_argument("--execute",action="store_true")
    args=p.parse_args()
    if not args.execute:
        print(json.dumps(dict(action=args.action,game_action_performed=False)))
    else:
        try:
            if args.action=="start":
                need(args.probe_proof and args.stage_proof and args.balance_proof and not args.item,
                     "Review this deployment, free stage and prior home")
                outcome=enter(runtime_root(),args.probe_proof,args.stage_proof,args.balance_proof)
            else:
                from gf2_zero_stamina import key_format
                need(key_format(args.item) and not args.stage_proof and not args.balance_proof,
                     "Use the original challenge receipt")
                if args.action=="monitor":
                    need(not args.probe_proof,"Only monitor the active battle")
                    outcome=monitor(runtime_root(),args.item)
                else:
                    need(args.probe_proof,"Review the original win first")
                    outcome=settle(runtime_root(),args.item,args.probe_proof)
            print(json.dumps(outcome,ensure_ascii=False))
            if outcome["status"] not in ("verified","input_sent_effect_unverified","review_battle_result"):
                raise SystemExit(2)
        except (Blocked, OSError, RuntimeError, TypeError, KeyError, ValueError) as exc:
            print(json.dumps(dict(status="review_required",reason=str(exc),do_not_retry=True),ensure_ascii=False))
            raise SystemExit(2)
