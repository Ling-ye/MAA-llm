"""Single-scope GF2 supplemental actions using the pinned MaaFramework session."""
from datetime import timedelta
import json
import re
import time
import uuid

from maa_source import PINS, definition
from project_paths import config_path
from supervised_evidence import contained, need, save, seal, sha, stamp

PHASES = ("boss-sweep","peak-rewards","exercise-rewards","frontier-orders","frontier-milestones",
          "frontier-invest","drill-battle")
SOURCE = {"bossChallenge.json":"890fdb83ea68415b15a493e501c06f6808701ab755d8b8fd00d76f19862ba751",
          "liveDrill.json":"7f91329cd58b41524d65fc2d9ab9db1db64c06bbe6f0a4bcb1bbb2e036506dba",
          "peakValueAssessment.json":"fe94e40e029b655d38de86e9ebd0d39dc4f23d886d9fbfe45100fc15b00202ef"}

TITLE=([533,54,225,90],"^周期报酬$")
BOSS=([865,7,204,89],"^常规挑战$")
TIER=([12,98,356,106],r"^当前层级\s*[1-9]/9$")
COST=([923,576,332,54],r"^消耗\s*[0-3]/1$")
BOSS_AUTO=([745,610,208,85],"^自律$")
NO_RECORD=([901,294,361,75],r"^挑战目标\s*0/5$")
ADVANCE=([933,343,336,133],"^进阶至下一层级$")
READY=([452,70,370,106],"^自律准备$")
CONFIRM=([671,505,293,112],"^确认$")
REWARD_BASIS=([267,165,694,91],r"^将以难度.+获得过的最高点数计算奖励[：:]?$")
RUNS=([476,300,324,77],r"^自律作战次数[：:]\s*[1-3]$")
PRICE=([492,411,302,73],r"^消耗\s*[1-3]$")
FRONT=([488,55,301,87],"^事务清单$")
DAILY=([291,132,267,65],"^每日事务$")
MILESTONE=([419,296,294,96],"^奖励总览$")
EXERCISE=([460,70,365,91],"^排名奖励$")
CLAIMS={
    "peak-rewards":(TITLE,([86,130,265,77],"^当前进度$"),([850,574,306,67],r"^一{1,2}键领取$")),
    "exercise-rewards":(EXERCISE,([681,144,337,96],"^参与奖励$"),([772,531,263,84],r"^一{1,2}键领取$")),
    "frontier-orders":(FRONT,DAILY,([858,537,273,106],r"^一{1,2}键领取$")),
    "frontier-milestones":(MILESTONE,([885,0,175,86],"^开拓目标$"),([925,615,316,88],r"^一{1,2}键领取$")),
}
ROW_LABELS={
    "peak-rewards":([112,253,700,317],r"^完成第.+阶群.*子群.+$"),
    "exercise-rewards":([219,250,494,312],r"^参与实兵演习\s*\d+/\d+次$"),
    "frontier-orders":([184,195,530,298],r"^(?:在任意区域进行1次拓荒行动|在拓荒时采集2个挖掘资源点|以S级或以上评价完成1次拓荒行动)$"),
    "frontier-milestones":([431,365,453,252],r"^本势力影响力指数达到\d+%$"),
}
CLAIM_REGION={"peak-rewards":[920,256,243,310],"exercise-rewards":[845,245,193,308],
              "frontier-orders":[926,187,190,315],"frontier-milestones":[1040,369,190,245]}
DANGER=([176,76,950,538],r".*(?:付费|购买|补充情报|消耗坍塌晶条|补充体力|自选|选择奖励|重试|库存上限|网络异常).*")
DRILL=([910,91,315,65],r"^EW-[0-9]{2}-[1-9][0-9]?$")
BRIEF=([55,108,225,80],"^作战目标$")
FIRST=([901,410,332,90],"^首次通关奖励$")
ENTER=([937,557,317,114],"^开始作战$")
SQUAD=([408,10,152,76],"^部署人形$")
FULL=([562,10,77,68],"^5/5$")
START=([470,582,347,124],"^作战开始$")
DEPLOY="点击作战开始按钮-通用战斗"
AUTO="启动自动战斗-通用战斗"
POLL=([805,102,465,66],"^.+区影响力民调$")
INFLUENCE=([1054,255,198,80],r"^[1-9]\d{0,4}$")
INVEST=([825,416,453,73],"^投放影响力$")
INVESTED=(INVEST[0],"^今日已投放$")
REGION=([1066,0,211,82],"^地区议事$")
PANEL=([833,274,218,51],"^影响力投放$")
CLAIM_NAMES={"exercise-rewards":"领取参与奖励-实兵演习","peak-rewards":"claimRewards"}


def native_nodes(src):
    from gf2_native import BASE
    nodes={}
    for name,digest in SOURCE.items():
        path=src/BASE/"SimulatedCombat"/name
        need(sha(path.read_bytes())==digest,"GF2 source graph changed")
        nodes.update(definition(path))
    combat=src/BASE/"通用战斗.json"
    need(sha(combat.read_bytes())=="080eb11b7bcf3f5f404b66d01e9cb394de706df5c73e05eca93cbc62eb7272f2",
         "Changed common combat graph")
    nodes.update(definition(combat))
    for name in ("clickBossFightAutoButton","setMaxAutoBattleCountForBossFight",DEPLOY,AUTO,*CLAIM_NAMES.values(),
                 "confirmBossFightSelfDiscipline","claimRewards","closeResultPage"):
        need(nodes[name]["action"]=="Click","Changed upstream claim")
    return nodes


def classify(phase,scan):
    from gf2_native import OVERLAY,CLOSE
    def hits(key):
        return scan(*key)
    def single(key):
        values=hits(key)
        return values[0] if len(values)==1 else None
    if hits(DANGER):
        return dict(state="stop")
    if phase=="frontier-invest":
        name=single(POLL)
        value=single(INFLUENCE)
        if (not name or not value or not single(PANEL) or not single(REGION)
                or bool(single(INVEST))==bool(single(INVESTED))):
            return dict(state="unknown")
        return dict(state="ready" if single(INVEST) else "invested",
                    region=name.removesuffix("影响力民调"),influence=int(value))
    if phase=="drill-battle":
        if single(DRILL) and single(BRIEF) and single(FIRST) and single(ENTER) and (
                single(([912,164,323,68],r"^部署上限[：:]\s*5人$"))
                and single(([52,163,469,87],"^在本次作战中取得胜利$"))):
            return dict(state="ready",stage=single(DRILL))
        if single(SQUAD) and single(START) and single(FULL):
            return dict(state="deployed")
        clear=single(([834,56,328,87],"^任务完成$"))
        failed=single(([264,26,980,160],"^任务失败$"))
        level=single(([296,123,963,88],r"^EW-[0-9]{2}-[1-9][0-9]?\s*模拟关卡.*$"))
        # A win stops first on the squad XP page. This only proves victory.
        if (level and clear and not failed and single(([28,590,346,74],r"^指挥官等级\s*\d+$"))
                and single(([29,652,263,56],r"^\d+\s*/\s*\d+$"))
                and not hits(([0,0,1280,720],r"^(?:重新挑战|作战奖励|确认|撤退|再次挑战)$"))):
            return dict(state="settled",stage=level.split("模拟")[0].strip(),cleared=True,summary=True)
        if level and bool(clear)!=bool(failed) and (failed or single(([862,427,325,97],"^作战奖励$"))):
            return dict(state="settled",stage=level.split("模拟")[0].strip(),cleared=bool(clear))
        return dict(state="unknown")
    if single(OVERLAY) and single(CLOSE):
        return dict(state="reward")
    if phase=="boss-sweep":
        if single(READY) and single(CONFIRM):
            amount=single(RUNS)
            cost=single(PRICE)
            if not single(REWARD_BASIS) or not amount or not cost:
                return dict(state="unknown")
            return dict(state="prepare",runs=int(amount[-1]),cost=int(cost[-1]),tier=single(TIER))
        if not single(BOSS) or hits(([0,85,371,119],"^选择首领$")):
            return dict(state="unknown")
        tier,cost=single(TIER),single(COST)
        if tier and cost:
            tickets=int(cost[-3])
            if tickets and (single(NO_RECORD) or single(ADVANCE)):
                return dict(state="review_tier",tier=tier,tickets=tickets)
            return dict(state="empty" if not tickets else "ready" if single(BOSS_AUTO) else "no_sweep",
                        tier=tier,tickets=tickets)
        return dict(state="unknown")
    head,tab,button=CLAIMS[phase]
    if not single(head) or not single(tab):
        return dict(state="unknown")
    rows=hits(ROW_LABELS[phase])
    if not rows or len(rows)!=len(set(rows)) or (phase=="frontier-orders" and len(rows)!=3):
        return dict(state="unknown")
    claim=hits((CLAIM_REGION[phase],r"^领取$"))
    if phase=="peak-rewards":
        subject=single(([769,123,431,96],r"^第.+阶群.*子群.+$"))
    elif phase=="frontier-milestones":
        subject=single(([23,112,242,73],r"^拓荒期[12]$"))
    else:
        subject=phase
    if not subject:
        return dict(state="unknown")
    ready=bool(single(button))
    state="ready" if claim and ready else "clear" if not claim and not ready else "unknown"
    return dict(state=state,subject=subject,rows=sorted(rows),claim_count=len(claim))


def verified_result(phase, before, steps, after):
    if phase=="frontier-invest":
        need(not steps and before["state"]=="ready" and after["state"]=="invested"
             and after["region"]==before["region"] and before["influence"]>0,
             "Missing today's placement on the selected region")
        return dict(region=before["region"],invested=True)
    if phase=="drill-battle":
        need(steps==["deployed"] and before["state"]=="ready" and after["state"]=="settled"
             and before["stage"]==after["stage"] and type(after["cleared"]) is bool,
             "Drill result does not match the reviewed stage")
        return dict(stage=before["stage"],cleared=after["cleared"],retry=False,all_objectives_verified=False)
    need(before["state"]=="ready" and steps.count("reward")==1,"No independent reward overlay")
    if phase=="boss-sweep":
        need(steps==["prepare","selected","reward"] and after["state"]=="empty"
             and before["tier"]==after["tier"] and after["tickets"]==0
             and 1<=before["tickets"]<=3,"Boss tier or ticket change not proved")
        return dict(tickets_used=before["tickets"],objectives_verified=False)
    need(steps==["reward"] and after["state"]=="clear" and after["subject"]==before["subject"]
         and after["claim_count"]==0 and before["claim_count"]>0,"Claim remains or page changed")
    if phase=="frontier-orders":
        need(after["rows"]==before["rows"],"Frontier tasks changed")
    return dict(cleared_visible_claims=before["claim_count"],all_objectives_verified=False)


def enabled(phase,profile):
    if phase=="frontier-invest":
        return (profile.get("frontier_invest") is True
                and profile.get("frontier_region") in ("十字区","红石区","白滩区","旧镇区","南区"))
    key="frontier_rewards" if phase.startswith("frontier-") else phase.replace("-","_")
    return profile.get(key) is True


def session_settings(phase, now):
    from gf2_modes import CN,frontier_phase
    profile=json.loads(config_path("daily-coverage.json").read_text("utf-8-sig"))["gf2"]
    need(enabled(phase,profile),"Enable this exact optional phase in the private profile")
    local=now.astimezone(CN)
    need(local.hour!=4 and (local+timedelta(minutes=2)).hour!=4,
         "Do not submit during the reset gap")
    if phase.startswith("frontier-"):
        season,until=frontier_phase(now)
        need(season in ("拓荒期1","拓荒期2") and now+timedelta(minutes=2)<until,"Frontier phase closed")
        if phase=="frontier-invest":
            need(season=="拓荒期2","First-period placement needs an additional rally-point check")
            return profile["frontier_region"]
        return season
    if phase=="drill-battle":
        target=profile.get("drill_stage","")
        need(re.fullmatch(r"EW-\d{2}-[1-9]\d?",target),"An explicit first-clear stage is required")
        return target


CONQUEST_TURN=(([31,149,370,68],r"^[-－]?\s*攻击首领获取开拓经验$"),
               ([1052,478,219,120],r"^行动结束$"))


def conquest_nodes(nodes):
    """The conquest toolbar can be visible before the first turn accepts input."""
    from gf2_native import and_node
    auto=nodes[AUTO]
    need(auto["recognition"]=="TemplateMatch" and auto["green_mask"] is True and auto["action"]=="Click",
         "Expected the pinned auto-off switch")
    gate=and_node(CONQUEST_TURN,box_index=2)
    gate["all_of"].append({k:auto[k] for k in ("recognition","template","threshold","green_mask","order_by")})
    gate["all_of"][-1]["roi"]=[1055,10,66,59]
    gate.update(action="Click",pre_delay=750)
    finish="任务完成-通用战斗"
    result={**nodes[finish],"expected":[*nodes[finish]["expected"],"^征讨(结束|完成|结算|结果)$","^挑战得分$"]}
    return {**nodes,AUTO:gate,finish:result}


def conquest_turn(root,src,guest,ref):
    """Arm an already running raid. No deployment, ticket, replay or settlement actions."""
    from gf2_locked import no_pending
    from gf2_modes import frontier_phase
    from gf2_native import native_session,cycle_game_day,guard_pending
    from mumu_guest import stop,utcnow,proof,record_frame
    from runner import game_day,game_lock
    def panel(_,scan):
        return all(len(scan(*label))==1 for label in CONQUEST_TURN)
    def check():
        stop(root)
        session_settings("conquest-turn",utcnow())
        need(day==cycle_game_day()==game_day() and guest.identity()==doc["identity"]
             and frontier_phase(utcnow())[0]=="征讨期","Raid phase, game or session changed")
    with game_lock(root,"gf2"):
        no_pending(root)
        guard_pending(root)
        day=game_day()
        doc=proof(root,ref,"gf2",guest.cfg,utcnow())
        need(not doc.get("navigation_anchor") and doc["frame"]["raw_size"]==[1920,1080],
             "Review a complete in-battle frame")
        check()
        nodes=conquest_nodes(native_nodes(src))
        _,_,_,review=native_session(root,src,frame=contained(root,doc["frame"]["path"]),classifier=panel)
        need(review("conquest-turn"),"Wait for the individual action menu in conquest")
        ctl,res,tasker,observe=native_session(root,src,guest,classifier=panel)
        check()
        need(observe("conquest-turn") and proof(root,ref,"gf2",guest.cfg,utcnow())==doc,
             "Live conquest turn required")
        path=contained(root,"state/guest-steps/"+doc["integrity_sha256"]+"-conquest-turn.json")
        row=dict(phase="conquest-turn",reviewed=ref,guest=doc["identity"],game_day=day,
                 status="reserved_no_replay",do_not_retry=True)
        save(path,row,exclusive=True)
        try:
            row["job"]=monitor_battle(tasker,nodes,check)
            check()
            shot=guest.capture()
            need(shot[0]==doc["identity"],"Review terminal screen")
            row.update(status="review_battle_result",probe=record_frame(root,shot)["probe"])
        except Exception as exc:
            row.update(status="effect_unverified",reason=str(exc))
        save(path,row)
        return row


def battle_graph(nodes):
    # Keep the upstream off-switch template and terminal readers. Exclude
    # the default additional deployments, restarts and result-page clicks.
    outcome=["任务完成-通用战斗","任务失败-通用战斗"]
    graph={"DotAwaitBattle":dict(next=outcome+[AUTO],timeout=360000,on_error=[])}
    graph[AUTO]={**nodes[AUTO],"max_hit":1,"next":outcome,"timeout":360000,"on_error":[]}
    for name in outcome:
        graph[name]=dict(recognition="OCR",expected=nodes[name]["expected"],action="DoNothing",
                         max_hit=1,next=[],on_error=[])
    return graph


def monitor_battle(tasker,nodes,check):
    check()
    task=tasker.post_task("DotAwaitBattle",battle_graph(nodes))
    until=time.monotonic()+380
    try:
        while not task.done:
            check()
            need(time.monotonic()<until,"Drill did not settle in time")
            time.sleep(1)
        need(task.succeeded,"Unconfirmed combat outcome")
        check()
        return task.job_id
    finally:
        if not task.done:
            tasker.post_stop().wait()


def receipt_result(phase,record):
    frames=record["frames"]
    before=frames["before"]["facts"]
    need(before==frames["first"]["facts"]==record["reviewed"],"Live and reviewed page differ")
    if phase=="frontier-invest":
        steps=[]
        names=["DotFrontierInvest"]
    elif phase=="drill-battle":
        steps=["deployed"]
        names=["DotDrillEnter",DEPLOY,"DotAwaitBattle"]
        need(frames["deployed"]["facts"]=={"state":"deployed"},"Unconfirmed deployment")
    elif phase=="boss-sweep":
        steps=["prepare","selected","reward"]
        names=["clickBossFightAutoButton","setMaxAutoBattleCountForBossFight",
               "confirmBossFightSelfDiscipline","closeResultPage"]
        for key,count in (("prepare",1),("selected",before["tickets"])):
            info=frames[key]["facts"]
            need(info["state"]=="prepare" and info["tier"]==before["tier"]
                 and info["cost"]==info["runs"]==count,"Incorrect ticket cost")
    else:
        steps=["reward"]
        names=[CLAIM_NAMES.get(phase,"DotEarnedReward"),"closeResultPage"]
    if "reward" in steps:
        need(frames["reward"]["facts"]=={"state":"reward"},"No reward screen")
    need([a["node"] for a in record["actions"]]==names and all(
         type(a["job"]) is int and a["job"]>0 for a in record["actions"]),"Incomplete native task sequence")
    order=["first","before",*steps,"after"]
    times=[stamp(frames[k]["at"]) for k in order]
    need(set(frames)==set(order) and all(t<u for t,u in zip(times,times[1:]))
         and (times[-1]-times[0]).total_seconds() <= (550 if phase=="drill-battle" else 180),
         "Invalid native evidence order or duration")
    return verified_result(phase,before,steps,frames["after"]["facts"])


def drill_receipts(folder):
    """Include the original once-per-day receipt in per-stage replay protection."""
    rows={}
    for path in sorted(folder.glob("drill-battle*.json")):
        row=json.loads(path.read_bytes())
        stage=row.get("reviewed",{}).get("stage","")
        need(row==seal(row) and row["phase"]=="drill-battle" and row["game_day"]==folder.name
             and re.fullmatch(r"EW-[0-9]{2}-[1-9][0-9]?",stage) and stage not in rows
             and path.stem in ("drill-battle","drill-battle-"+stage),"Check existing drill records")
        rows[stage]=path
    return rows


def audit(root,day,phase,now):
    from gf2_native import journal_root
    need(phase in PHASES,"Unknown supplemental phase")
    folder=journal_root(root)/day
    if phase=="drill-battle":
        records=drill_receipts(folder)
        if not records:
            return {"status":"unattempted"}
        results={k:audit_one(root,day,phase,now,p) for k,p in records.items()}
        if len(results)==1:
            return next(iter(results.values()))
        statuses={v["status"] for v in results.values()}
        status=next(s for s in ("unresolved_no_replay","battle_failed","reviewed_victory","native_effect_verified") if s in statuses)
        return dict(status=status,stages=results)
    return audit_one(root,day,phase,now,folder/(phase+".json"))


def audit_one(root,day,phase,now,path):
    from gf2_native import cycle_game_day
    from mumu_guest import proof
    from mumu_daily import binding
    if not path.is_file():
        return {"status":"unattempted"}
    row=json.loads(path.read_bytes())
    need(row==seal(row) and row["phase"]==phase and row["game_day"]==day
         and row["source_commit"]==PINS["gf2"][2] and row["daily_gate_updated"] is False,
         "Unexpected GF2 supplemental record")
    if row["status"] not in ("native_effect_verified","battle_failed"):
        if phase=="drill-battle":
            from gf2_drill_review import resolution
            result=resolution(root,path,row,recheck=True)
            if result:
                return dict(status="reviewed_victory",result=result)
        return dict(status="unresolved_no_replay")
    reviewed=proof(root,row["probe"],"gf2",binding("gf2"),stamp(row["frames"]["first"]["at"]))
    need("navigation_anchor" not in reviewed and reviewed["identity"]==row["guest"],"Different guest")
    for key,frame in row["frames"].items():
        picture=contained(root,frame["path"])
        captured=stamp(frame["at"])
        need(picture.is_relative_to(path.parent) and picture.suffix==".png"
             and sha(picture.read_bytes())==frame["sha256"] and captured<=now
             and cycle_game_day(captured)==day,"Changed GF2 frame or day")
        if key!="first":
            from daily_vision import Frame
            pic=Frame(picture.read_bytes(),"gf2",native_gf2=True)
            def scan(roi,pattern):
                x,y,w,h=roi
                return [v.text for v in pic.find(pattern,(x,y,x+w,y+h),.88)]
            recomputed=classify(phase,scan)
            def clean(data):
                return re.sub(r"\s+","",json.dumps(data,sort_keys=True,ensure_ascii=False)).replace("：",":")
            need(clean(recomputed)==clean(frame["facts"]),"Independent recognition disagrees on "+key)
    result=receipt_result(phase,row)
    need(row["result"]==result and (row["status"]=="battle_failed")==(result.get("cleared") is False),
         "Inconsistent GF2 outcome")
    return dict(status=row["status"],result=result)


def run(root,src,guest,phase,probe):
    from gf2_native import journal_root, native_session, guard_pending, OVERLAY, CLOSE, and_node
    from gf2_cycle import click_once
    from gf2_locked import no_pending
    from mumu_guest import stop,utcnow,proof
    from runner import game_day,game_lock
    need(phase in PHASES and probe,"Review a current full guest probe first")
    with game_lock(root,"gf2"):
        stop(root)
        no_pending(root)
        guard_pending(root)
        now=utcnow()
        day=game_day(now)
        season=session_settings(phase,now)
        approved=proof(root,probe,"gf2",guest.cfg,now)
        who=approved["identity"]
        need(not approved.get("navigation_anchor") and approved["frame"]["raw_size"]==[1920,1080],
             "Full reviewed GF2 guest required")
        def check():
            stop(root)
            need(guest.identity()==who and game_day()==day and session_settings(phase,utcnow())==season,
                 "Changed GF2 day, phase or guest")
        check()
        folder=journal_root(root)/day
        path=folder/(phase+".json")
        if phase=="drill-battle":
            need(season not in drill_receipts(folder),"Already attempted this drill stage")
            path=folder/(phase+"-"+season+".json")
        need(not path.exists(),"Original phase already attempted, do not replay")
        nodes=native_nodes(src)
        _,_,_,review=native_session(root,src,frame=contained(root,approved["frame"]["path"]),classifier=classify)
        snapshot=review(phase)
        if snapshot["state"]!="ready":
            return dict(status="observed_only",facts=snapshot,game_action_performed=False)
        if phase=="drill-battle":
            need(snapshot["stage"]==season,"Unapproved drill stage")
        if phase=="frontier-invest":
            need(snapshot["region"]==season,"Wrong region selected")
        ctl,res,tasker,observe=native_session(root,src,guest,classifier=classify)
        path.parent.mkdir(parents=True,exist_ok=True)
        run=path.parent/(phase+"-"+uuid.uuid4().hex)
        run.mkdir()
        record=dict(phase=phase,status="reserved_no_replay",game_day=day,source_commit=PINS["gf2"][2],
                    guest=who,probe=probe,reviewed=snapshot,frames={},actions=[],daily_gate_updated=False)
        def read(key,wanted=None):
            for attempt in range(12 if wanted=="deployed" else 5):
                check()
                target=run/f"{key}-{attempt}.png"
                facts=observe(phase,target)
                check()
                if facts["state"]=="stop":
                    raise RuntimeError("Unreviewed confirmation or resource dialog")
                if not wanted or facts["state"]==wanted:
                    record["frames"][key]=dict(path=target.relative_to(root).as_posix(),
                                               sha256=sha(target.read_bytes()),facts=facts,at=utcnow().isoformat())
                    return facts
                time.sleep(.7)
            raise RuntimeError("Missing "+str(wanted)+" after action; do not replay")
        first=read("first")
        if first["state"]!="ready":
            return dict(status="observed_only",facts=first,game_action_performed=False)
        before=read("before")
        need(first==before==snapshot,"Unstable preflight")
        if phase=="frontier-milestones":
            need(before["subject"]==season,"Not the current frontier phase")
        need(proof(root,probe,"gf2",guest.cfg,utcnow())==approved,"Original reviewed probe changed")
        save(path,record,exclusive=True)
        def click(name,anchors,recognition=None):
            job=click_once(tasker,root,name,anchors,check,recognition=recognition)
            record["actions"].append(dict(node=name,job=job))
            save(path,record)
            time.sleep(1.4)
        try:
            if phase=="frontier-invest":
                click("DotFrontierInvest",[REGION,PANEL,(POLL[0],"^"+re.escape(season)+"影响力民调$"),
                      (INFLUENCE[0],"^"+str(before["influence"])+"$"),INVEST])
                read("after","invested")
            elif phase=="drill-battle":
                click("DotDrillEnter",[(DRILL[0],"^"+re.escape(season)+"$"),BRIEF,FIRST,ENTER])
                read("deployed","deployed")
                rule=and_node([SQUAD,FULL,START],box_index=3)
                rule["all_of"].append({k:nodes[DEPLOY][k] for k in ("recognition","template","green_mask")})
                click(DEPLOY,[],rule)
                record["actions"].append(dict(node="DotAwaitBattle",job=monitor_battle(tasker,nodes,check)))
                read("after","settled")
            elif phase=="boss-sweep":
                click("clickBossFightAutoButton",[BOSS,TIER,([923,576,332,54],r"^消耗\s*"+str(before["tickets"])+"/1$"),BOSS_AUTO])
                prepared=read("prepare","prepare")
                need(prepared["tier"]==before["tier"] and prepared["cost"]==prepared["runs"]==1,
                     "Unexpected boss preparation")
                node=nodes["setMaxAutoBattleCountForBossFight"]
                rule=and_node([READY,CONFIRM],box_index=2)
                rule["all_of"].append({k:node[k] for k in ("recognition","roi","template","green_mask","order_by")})
                click("setMaxAutoBattleCountForBossFight",[],rule)
                selected=read("selected","prepare")
                n=before["tickets"]
                need(selected["runs"]==selected["cost"]==n and selected["tier"]==before["tier"],
                     "Mismatch in exact ticket count, tier or price")
                click("confirmBossFightSelfDiscipline",[READY,REWARD_BASIS,
                      (RUNS[0],r"^自律作战次数[：:]\s*"+str(n)+"$"),
                      (PRICE[0],r"^消耗\s*"+str(n)+"$"),CONFIRM])
            else:
                head,tab,button=CLAIMS[phase]
                if phase=="peak-rewards":
                    need(nodes["claimRewards"]["roi"]==button[0],"Changed peak reward layout")
                click(CLAIM_NAMES.get(phase,"DotEarnedReward"),
                      [head,tab,(CLAIM_REGION[phase],"^领取$"),button])
            if phase not in ("drill-battle","frontier-invest"):
                read("reward","reward")
                click("closeResultPage",[OVERLAY,CLOSE])
                read("after","empty" if phase=="boss-sweep" else "clear")
            record["result"]=receipt_result(phase,record)
            failed=record["result"].get("cleared") is False
            record.update(status="battle_failed" if failed else "native_effect_verified",game_action_performed=True)
        except Exception as exc:
            record.update(status="effect_unverified",error=str(exc),do_not_retry=True)
        save(path,record)
        return dict(status=record["status"],phase=phase,result=record.get("result"),error=record.get("error"),
                    receipt=path.relative_to(root).as_posix(),do_not_retry=True)
