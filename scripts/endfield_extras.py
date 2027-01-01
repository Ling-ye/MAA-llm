"""Supervised Endfield additions. Preview is offline; no automatic retry."""
from __future__ import annotations
import argparse, copy, datetime as dt, hashlib, json, re, struct, time, unicodedata, uuid
from functools import lru_cache
from pathlib import Path
from endfield_common import (ROOT, APP, VERSION, FRAMEWORK, day, now, instance_id,
    read, digest, atomic_json, exclusive_lock, check_stop, local_versions, request,
    live_versions, idle_states, capture, log_position, collect_log, safety_errors, task_body)
from endfield_safe import state_success


MEDICATION = "__AutoUseSpMedication"


def native_step(tasker, name, graph, check):
    check()
    start="DotReviewedExtra"
    task=tasker.post_task(start,{start:{"next":[name],"timeout":2500,"on_error":[]},**graph})
    deadline=time.monotonic()+15
    try:
        while not task.done:
            check()
            if time.monotonic()>deadline:
                raise RuntimeError("Result unknown, do not repeat")
            time.sleep(.15)
    finally:
        if not task.done:
            tasker.post_stop().wait()
    if not task.succeeded:
        raise RuntimeError("Unconfirmed MaaEnd task")
    check()
    return task.job_id


WEEKLY="DailyEventUnreadWeeklyRoutine"
CLOSE_REWARDS="SceneNoticeRewardsConfirmClick"


def weekly_nodes(src):
    from maa_source import definition
    base=src/"assets/resource/pipeline"
    routine=base/"DailyRewards/Event/WeeklyRoutine.json"
    scene=base/"Interface/Scene.json"
    if (digest(routine)!="5747a30ffb9022f26746453a7d9e6a6590fbdddca4615c7de9dff7b046d406b2"
            or digest(scene)!="9d7cd44b4d29f9e95dd054ca90c7c77cdcd65d546cd8c1d6cd1e675d20489c81"):
        raise ValueError("Pinned weekly nodes changed")
    source=definition(routine)
    graph={}
    for suffix,label in (("PickOne","领取"),("PickAll","一键领取")):
        name=WEEKLY+suffix
        button=source[name]
        graph[name]=dict(recognition="And",all_of=[
            dict(recognition="OCR",roi=[1076,77,184,70],expected=["^每周事务$"]),
            dict(recognition="OCR",roi=button["roi"],expected=["^"+label+"$"])],
            box_index=1,action=button["action"],max_hit=1,timeout=2300,next=[],on_error=[],post_delay=1500)
    graph[CLOSE_REWARDS]={**definition(scene)[CLOSE_REWARDS],"max_hit":1,"timeout":2300,
                          "next":[],"on_error":[],"post_delay":1200}
    return graph


def weekly_effect(views, actions):
    from endfield_coverage import weekly_change, weekly_reward
    source=views["before"]
    result={}
    expected=[]
    if source["claimable"]:
        result.update(weekly_change(source,views["points"],"points"))
        source=views["points"]
        expected.append(WEEKLY+"PickOne")
    if source["milestone"]:
        weekly_reward(views["reward"])
        result.update(weekly_change(source,views["after"],"milestone"))
        expected.extend([WEEKLY+"PickAll",CLOSE_REWARDS])
    if not result or [a["node"] for a in actions]!=expected or not all(
            type(a["id"]) is int and a["id"]>0 for a in actions):
        raise ValueError("Incomplete weekly transaction")
    return result


def mail_nodes(src):
    from maa_source import definition
    file=src/"assets/resource/pipeline/DailyRewards/Emails.json"
    if digest(file)!="32d9282d5d51374966c850d592af0224900fbc2dc87d82bbf043ee0f5c0384c0":
        raise ValueError("Changed mail pipeline")
    close="DailyEmailConfirmEmail"
    def ocr(roi,text):
        return dict(recognition="OCR",roi=roi,expected=["^"+text+"$"])
    return {"DotSigninOnly":dict(recognition="And",all_of=[
        ocr([416,78,461,45],"「每日签到」?奖励发放"),ocr([419,111,265,32],"终末地工业"),
        ocr([423,574,228,60],"邮件附件"),ocr([1095,632,163,58],"收取附件")],
        box_index=3,action="Click",max_hit=1,timeout=1800,next=[],on_error=[],post_delay=1600),
        close:{**definition(file)[close],"max_hit":1,"next":[],"on_error":[],"timeout":2000,"post_delay":1500}}


def mail_effect(views,actions,today):
    from runner import game_day
    before,after=views["before"],views["after"]
    views["reward"].one("邮箱奖励",(480,64,808,136))
    if (not before["claimable"] or after!=dict(before,claimable=False)
            or game_day(dt.datetime.fromisoformat(before["issued"]))!=today
            or [a["node"] for a in actions]!=["DotSigninOnly","DailyEmailConfirmEmail"]
            or not all(type(a["id"]) is int and a["id"]>0 for a in actions)):
        raise ValueError("Unconfirmed sign-in attachment")
    return dict(signin_attachment_received=True,quantity_verified=False)


def run_mail(root,src,reference):
    return run_free_reward(root,src,reference,"signin-mail")


def run_weekly(root,src,reference):
    return run_free_reward(root,src,reference,"weekly-rewards")


def signin_parent(root,day,commit):
    from endfield_cloud import attempt_file
    from supervised_evidence import contained,seal,need
    path=attempt_file(root,day,"signin-mail")
    row=json.loads(path.read_bytes())
    need(row==seal(row) and row["step"]=="signin-mail" and row["controller"]=="CloudWeb"
         and row["game_day"]==day and row["commit"]==commit and row["status"]=="unknown"
         and row["do_not_retry"] is True and set(row["frames"])=={"before","reward"}
         and [a["node"] for a in row["actions"]]==["DotSigninOnly"] and row["actions"][0]["id"]>0,
         "Not a pending sign-in reward")
    run=contained(root/"runs",row["run"])
    for key,value in row["frames"].items():
        need(digest(contained(run,key+".png"))==value,"Changed mail evidence")
    return path,row,run


@lru_cache(maxsize=4)
def signin_effect_from_frames(before,reward,popup,after,claim_id,close_id,day):
    from daily_vision import Frame
    from endfield_coverage import signin_mail
    Frame(popup,"endfield").one("邮箱奖励",(480,64,808,136))
    views=dict(before=signin_mail(Frame(before,"endfield")),reward=Frame(reward,"endfield"),
               after=signin_mail(Frame(after,"endfield")))
    return mail_effect(views,[dict(node="DotSigninOnly",id=claim_id),
                              dict(node="DailyEmailConfirmEmail",id=close_id)],day)


def signin_closed(root,day,commit):
    from endfield_cloud import attempt_file
    from supervised_evidence import contained,seal,need
    child=attempt_file(root,day,"signin-dismiss")
    if not child.exists():
        return None
    path,parent,prior=signin_parent(root,day,commit)
    row=json.loads(child.read_bytes())
    need(row==seal(row) and row["step"]=="signin-dismiss" and row["game_day"]==day
         and row["commit"]==commit and row["controller"]=="CloudWeb" and row["pid"]==parent["pid"]
         and row["parent_sha256"]==digest(path),"Unlinked mail dismissal")
    run=contained(root/"runs",row["run"])
    if row["status"]=="reserved_no_replay" and not row["actions"]:
        return None
    need([a["node"] for a in row["actions"]]==["DailyEmailConfirmEmail"]
         and row["actions"][0]["id"]>0,"Incomplete mail dismissal")
    for key,value in row["frames"].items():
        need(digest(contained(run,key+".png"))==value,"Changed mail result")
    if row["status"]=="reserved_no_replay" and set(row["frames"])=={"popup"}:
        # The mailbox can reorder itself and select yesterday's letter after collection.
        from endfield_acceptance import inspection
        after=inspection(root,day,"signin")
        need(after.stat().st_mtime>child.stat().st_mtime,"Inspect today's original letter again")
    elif row["status"]=="visually_verified" and set(row["frames"])=={"popup","after"}:
        after=run/"after.png"
    else:
        return None
    result=signin_effect_from_frames((prior/"before.png").read_bytes(),(prior/"reward.png").read_bytes(),
        (run/"popup.png").read_bytes(),after.read_bytes(),parent["actions"][0]["id"],row["actions"][0]["id"],day)
    if row["status"]=="visually_verified":
        need(row["result"]==result,"Mail result changed")
    return result


def dismiss_signin(root,src,reference):
    from contextlib import ExitStack
    from daily_coverage import profile
    from daily_vision import Frame
    from endfield_cloud import attempt_file,prior_attempts,capture,bind_source_tasker,window,window_pid,game_day
    from endfield_coverage import signin_mail
    from endfield_mxu_basic import match_review
    from maa_source import catalog,PINS
    from supervised_evidence import contained,save,need
    day=game_day()
    commit=PINS["endfield"][2]
    path,parent,prior=signin_parent(root,day,commit)
    child=attempt_file(root,day,"signin-dismiss")
    need(not child.exists() and prior_attempts(root,day,"signin-mail")==[path],"Unresolved mail or dismissal")
    def view(p): return Frame(p.read_bytes(),"endfield")
    views=dict(before=signin_mail(view(prior/"before.png")),reward=view(prior/"reward.png"))
    need(views["before"]["claimable"] and game_day(dt.datetime.fromisoformat(views["before"]["issued"]))==day,
         "Different sign-in day")
    views["reward"].one("邮箱奖励",(480,64,808,136))
    hwnd=window(src)
    def check():
        need(day==game_day() and not (root/"STOP").exists() and window(src)==hwnd and window_pid(hwnd)==parent["pid"]
             and profile("endfield").get("signin_mail") is True,"Sign-in session changed")
    check()
    run=root/"runs"/("endfield-signin-dismiss-"+uuid.uuid4().hex)
    run.mkdir()
    node="DailyEmailConfirmEmail"
    graph=mail_nodes(src)[node]
    with ExitStack() as stack:
        ctl,_,tasker=bind_source_tasker(src,root,run,catalog("endfield")["controller"],stack,
                                        use_agents=False,expected_window=(hwnd,parent["pid"]))
        popup=capture(ctl,run/"popup.png")
        match_review(popup,contained(root,reference))
        match_review(popup,prior/"reward.png")
        view(popup).one("邮箱奖励",(480,64,808,136))
        check()
        row=dict(step="signin-dismiss",game_day=day,pid=parent["pid"],commit=commit,controller="CloudWeb",
                 status="reserved_no_replay",run=str(run),parent_sha256=digest(path),frames=dict(popup=digest(popup)),actions=[])
        save(child,row,exclusive=True)
        job=native_step(tasker,node,{node:graph},check)
        row["actions"].append(dict(node=node,id=job))
        save(child,row)
        after=capture(ctl,run/"after.png")
        views["after"]=signin_mail(view(after))
        check()
        row["frames"]["after"]=digest(after)
        row.update(status="visually_verified",result=mail_effect(views,parent["actions"]+row["actions"],day))
        save(child,row)
        return row


def run_free_reward(root,src,reference,step):
    from contextlib import ExitStack
    from daily_coverage import profile
    from daily_vision import Frame
    from endfield_cloud import (attempt_file, prior_attempts, bind_source_tasker, capture as snap,
                                window, window_pid, game_day)
    from endfield_coverage import weekly, weekly_reward, signin_mail
    from endfield_mxu_basic import match_review
    from maa_source import catalog,PINS
    from supervised_evidence import contained, save
    mail=step=="signin-mail"
    key=step.replace("-","_")
    reader=signin_mail if mail else weekly
    today=game_day()
    path=attempt_file(root,today,step)
    reference=contained(root,reference)
    if (profile("endfield").get(key) is not True or prior_attempts(root,today,step)
            or reference.suffix.lower()!=".png" or not 0<=time.time()-reference.stat().st_mtime<120):
        raise ValueError("Review free reward scope, prior attempts and current page")
    nodes=mail_nodes(src) if mail else weekly_nodes(src)
    hwnd=window(src)
    owner=(hwnd,window_pid(hwnd))
    run=root/"runs"/("endfield-"+step+"-"+uuid.uuid4().hex)
    run.mkdir()
    row=dict(game_day=today,step=step,status="reserved_no_replay",controller="CloudWeb",pid=owner[1],
             commit=PINS["endfield"][2],run=str(run),frames={},actions=[])
    views={}
    def check():
        if (game_day()!=today or (root/"STOP").exists() or window(src)!=hwnd or window_pid(hwnd)!=owner[1]
                or profile("endfield").get(key) is not True):
            raise RuntimeError("Changed day, STOP, approval or CloudWeb window")
    def capture_view(name):
        check()
        img=snap(ctl,run/(name+".png"))
        picture=Frame(img.read_bytes(),"endfield")
        views[name]=picture if name=="reward" else reader(picture)
        row["frames"][name]=digest(img)
        check()
        return views[name]
    def take(node,previous):
        from endfield_cloud_vision import fresh
        check()
        match_review(snap(ctl,run/(previous+"-check.png")),fresh(run/(previous+".png")))
        job=native_step(tasker,node,{node:nodes[node]},check)
        row["actions"].append(dict(node=node,id=job))
        save(path,row)
    with ExitStack() as stack:
        check()
        ctl,res,tasker=bind_source_tasker(src,root,run,catalog("endfield")["controller"],stack,
                                         use_agents=False,expected_window=owner)
        if set(nodes)-{"DotSigninOnly"}-set(res.node_list):
            raise ValueError("Required reward nodes unavailable")
        first=capture_view("before")
        match_review(run/"before.png",reference)
        if mail and game_day(dt.datetime.fromisoformat(first["issued"]))!=today:
            raise ValueError("Select today's daily sign-in letter")
        if not first["claimable"] and not first.get("milestone"):
            return dict(status="no_visible_claim",game_action_performed=False)
        save(path,row,exclusive=True)
        try:
            if mail:
                take("DotSigninOnly","before")
                reward=capture_view("reward")
                reward.reject_prompt()
                reward.one("邮箱奖励",(480,64,808,136))
                take("DailyEmailConfirmEmail","reward")
                # A claimed letter moves below unclaimed ones. Never take the
                # attachment on the newly selected row, even if its title matches.
                returned=snap(ctl,run/"returned.png")
                panel=Frame(returned.read_bytes(),"endfield")
                if panel.find("暂存区",(20,42,117,79)) and not panel.find(
                        "删除邮件",(1101,634,1250,686)):
                    from endfield_coverage import panel_action
                    select=panel_action("signin",panel)
                    row["return_navigation"]=dict(sha256=digest(returned),node="DotReadSignin")
                    save(path,row)
                    row["return_navigation"]["id"]=native_step(tasker,"DotReadSignin",{"DotReadSignin":select},check)
                capture_view("after")
                row.update(result=mail_effect(views,row["actions"],today),status="visually_verified")
                return row
            current=first
            if first["claimable"]:
                take(WEEKLY+"PickOne","before")
                current=capture_view("points")
                from endfield_coverage import weekly_change
                weekly_change(first,current,"points")
            if current["milestone"]:
                take(WEEKLY+"PickAll","points" if first["claimable"] else "before")
                weekly_reward(capture_view("reward"))
                take(CLOSE_REWARDS,"reward")
                capture_view("after")
            check()
            row.update(result=weekly_effect(views,row["actions"]),status="visually_verified")
        except Exception:
            row.update(status="unknown",do_not_retry=True)
            raise
        finally:
            save(path,row)
    return row


def dose_plan(current, policy):
    """Take at most the shortfall for one normal 80-sanity run."""
    if (not isinstance(policy,dict) or policy.get("enabled") is not True
            or type(policy.get("days")) is not int or policy["days"] not in (1,3,7,10)
            or type(policy.get("limit")) is not int or policy["limit"] not in (1,2)):
        raise ValueError("Enable a reviewed one- or two-dose policy with a finite deadline")
    if type(current) is not int or not 0<=current<80:
        raise ValueError("Use natural sanity first")
    count=(80-current+39)//40
    if count>policy["limit"]:
        raise ValueError("Insufficient approved doses for one clear")
    return dict(current=current,count=count,expected=current+40*count,days=policy["days"])


def medication_nodes(src, plan):
    from maa_source import definition
    folder=src/"assets/resource/pipeline/Common/Private/AutoUseSpMedication"
    tasks=src/"assets/tasks/ProtocolSpace.json"
    for file,expected in ((folder/"Main.json","f7b8b83f954693e9cd1735d41a755fa3e994416fdb930def64e3a6c46b434331"),
                          (folder/"Recognition.json","9e80647c4dc7a11d23de0e11e665f03bf9d0c1ac3920b925ef1fa35ad314a85d"),
                          (tasks,"3147a995033381d46fd4c64522cef9f51e099ca553c42293d044474a70af59af")):
        if hashlib.sha256(file.read_bytes()).hexdigest()!=expected:
            raise ValueError("Pinned MaaEnd medication resources changed")
    cases=definition(tasks)["option"]["ProtocolSpaceSpMedicationExpireWithinDays"]["cases"]
    key=MEDICATION+"OCRRecognitionEmergencySanityBoosterRemainingTime"
    selected=next(v for v in cases if v["name"]=="Days"+str(plan["days"]))
    button=MEDICATION+"SelectEmergencySanityBooster"
    original=definition(folder/"Main.json")
    rule=original[button]
    # Preserve upstream template, color and deadline OCR, but never loop via ProtocolSpace.
    graph={key:selected["pipeline_override"][key],
           button:{**rule,"max_hit":1,"next":[],"on_error":[],"timeout":2200}}
    if plan["count"]==2:
        graph[button]["next"]=[button+"Again"]
        graph[button+"Again"]={**original[button+"Again"],"next":[],"on_error":[],"timeout":2000}
    return graph


def dose_dialog(frame, ocr):
    if not ocr([50,150,330,130],"^恢复理智$"):
        raise ValueError("Expected the restore-sanity dialog")
    values=[ocr(roi,r"^[0-9]{1,3}$") for roi in ([525,245,110,65],[750,245,115,65])]
    if any(not re.fullmatch("[0-9]{1,3}",n or "") for n in values):
        raise ValueError("Missing current or resulting sanity")
    return tuple(map(int,values))


def dose_numbers(path):
    from daily_vision import Frame
    panel=Frame(path.read_bytes(),"endfield")
    if panel.find(".*(?:购买|消耗嵌晶玉|已达上限|兑换|网络异常).*",threshold=.78):
        raise ValueError("Unexpected resource operation")
    def ocr(roi,pattern):
        x,y,w,h=roi
        return panel.one(pattern,(x,y,x+w,y+h)).text
    return dose_dialog(panel,ocr)


def check_dose_effect(plan,remaining):
    if (type(remaining) is not int or remaining!=plan["expected"]
            or remaining-plan["current"]!=40*plan["count"] or not 80<=remaining<120):
        raise ValueError("Sanity gain not proved, do not use another dose")
    return dict(remaining=remaining,consumed=plan["count"],verified_gain=remaining-plan["current"])


def dose_menu(path,plan):
    from daily_vision import Frame
    image=Frame(path.read_bytes(),"endfield")
    image.reject_prompt()
    image.one("地区建设",(956,148,1216,384))
    image.one("行动手册",(941,98,1198,277))
    text=image.one(r"[0-9]+/360",(363,65,613,185)).text
    return check_dose_effect(plan,int(text.split("/")[0]))


def audit_extra(root,src,today,step):
    from daily_vision import Frame
    from endfield_cloud import attempt_file
    from endfield_coverage import weekly
    from maa_source import PINS
    from supervised_evidence import contained,seal,need
    need(step in ("expiring-medication","weekly-rewards","signin-mail"),"Unsupported extra")
    path=attempt_file(root,today,step)
    if not path.exists():
        return dict(status="unattempted")
    row=json.loads(path.read_bytes())
    need(row==seal(row) and row["controller"]=="CloudWeb" and row["game_day"]==today
         and row["step"]==step and row["commit"]==PINS["endfield"][2],"Invalid extra receipt")
    if step=="signin-mail" and row["status"]!="visually_verified":
        result=signin_closed(root,today,PINS["endfield"][2])
        if result:
            return dict(status="visually_verified",result=result,original_preserved=True)
    if step=="weekly-rewards" and row["status"]!="visually_verified":
        from endfield_weekly_recovery import CHILD,CLOSE,validate_child,verify_close
        child=attempt_file(root,today,CHILD)
        if not child.exists():
            from endfield_weekly_recovery import points_only
            result = points_only(root,today,PINS["endfield"][2])
            if result:
                return dict(status="visually_verified",result=result,original_preserved=True)
        if child.exists():
            recovery=json.loads(child.read_bytes())
            if validate_child(root,today,PINS["endfield"][2],recovery,check_pixels=True):
                return dict(status="visually_verified",result=recovery["result"],original_preserved=True)
            close=attempt_file(root,today,CLOSE)
            if close.exists():
                final=json.loads(close.read_bytes())
                if verify_close(root,today,PINS["endfield"][2],final,check_pixels=True):
                    return dict(status="visually_verified",result=final["result"],original_preserved=True)
    if row["status"]!="visually_verified":
        return dict(status="unresolved_no_replay",attempt=row["status"])
    run=contained(root/"runs",row["run"])
    if step in ("weekly-rewards","signin-mail"):
        from endfield_coverage import signin_mail
        mail=step=="signin-mail"
        (mail_nodes if mail else weekly_nodes)(src)
        reader=signin_mail if mail else weekly
        views={}
        for name,value in row["frames"].items():
            file=contained(run,name+".png")
            need(name in ("before","points","reward","after") and digest(file)==value,"Weekly image changed")
            picture=Frame(file.read_bytes(),"endfield")
            views[name]=picture if name=="reward" else reader(picture)
        result=mail_effect(views,row["actions"],today) if mail else weekly_effect(views,row["actions"])
    else:
        plan=row["plan"]
        need(row["selection_graph"]==medication_nodes(src,plan) and row["selection_id"]
             and row["confirmation_id"] and dose_plan(plan["current"],row["policy"])==plan,
             "Medication plan, graph or jobs changed")
        for name in ("before","selected","after"):
            need(digest(contained(run,name+".png"))==row[name+"_sha256"],"Changed medication evidence")
        need(dose_numbers(run/"before.png")== (plan["current"],plan["current"]),"Item already selected")
        dose_confirm(plan,dose_numbers(run/"selected.png"))
        evidence=row["verification_evidence"]
        file=contained(run,evidence["path"])
        need(file.name.startswith("check-") and digest(file)==evidence["sha256"],"Sanity evidence changed")
        result=dose_menu(file,plan)
    need(result==row["result"],"Recorded result disagrees with evidence")
    return dict(status="visually_verified",result=result)


def verify_medication(root,src,reference):
    from endfield_cloud import attempt_file,game_day,controller,capture as snap,window,window_pid
    from endfield_mxu_basic import match_review
    from maa_source import PINS
    from supervised_evidence import contained,seal,save
    step="expiring-medication"
    today=game_day()
    path=attempt_file(root,today,step)
    row=json.loads(path.read_bytes())
    run=contained(root/"runs",row["run"])
    if (row!=seal(row) or row.get("status")!="awaiting_visual_verification" or row["step"]!=step
            or row["game_day"]!=today or row["commit"]!=PINS["endfield"][2]
            or not row["selection_id"] or not row["confirmation_id"]
            or dose_plan(row["plan"]["current"],row["policy"])!=row["plan"]
            or row["selection_graph"]!=medication_nodes(src,row["plan"])):
        raise ValueError("Invalid medication submission")
    for name in ("before","selected","after"):
        if digest(contained(run,name+".png"))!=row[name+"_sha256"]:
            raise ValueError("Changed medication proof")
    plan=row["plan"]
    if dose_numbers(run/"before.png")!=(plan["current"],plan["current"]):
        raise ValueError("Medication was already selected")
    dose_confirm(plan,dose_numbers(run/"selected.png"))
    expected=contained(root,reference)
    owner=(window(src),row["pid"])
    if (window_pid(owner[0])!=owner[1] or not (run/"after.png").stat().st_mtime<expected.stat().st_mtime
            or not 0<=time.time()-(run/"before.png").stat().st_mtime<=300):
        raise ValueError("Need fresh post-dose proof on the same window")
    current=snap(controller(src,expected_window=owner),run/("check-"+uuid.uuid4().hex+".png"))
    match_review(current,expected)
    for file in (expected,current):
        effect=dose_menu(file,plan)
    if game_day()!=today or (root/"STOP").exists() or window(src)!=owner[0] or window_pid(owner[0])!=owner[1]:
        raise RuntimeError("Cloud session changed")
    row.update(status="visually_verified",result=effect,verification_evidence=dict(path=str(current),sha256=digest(current)))
    save(path,row)
    return row


def dose_confirm(plan, displayed):
    if displayed!=(plan["current"],plan["expected"]):
        raise ValueError("Selection differs from the exact approved restoration")
    def exact(roi,value):
        return dict(recognition="OCR",roi=roi,expected=["^"+str(value)+"$"])
    return {MEDICATION+"UseEmergencySpBooster":dict(
        recognition="And",all_of=["AutoUseSpMedicationDialogText",
            exact([525,245,110,65],plan["current"]),exact([750,245,115,65],plan["expected"]),
            exact([860,465,390,120],"确认")],box_index=3,action="Click",max_hit=1,
        timeout=2000,next=[],on_error=[],post_delay=1800)}


def run_medication(root,src,reference):
    """Invoked under CloudWeb's existing game and controller locks, never by a preview."""
    from contextlib import ExitStack
    from daily_coverage import profile
    from endfield_cloud import (attempt_file, prior_attempts, bind_source_tasker, capture as snap,
                                window, window_pid, game_day)
    from endfield_mxu_basic import match_review
    from maa_source import catalog,PINS
    from supervised_evidence import contained, save
    step="expiring-medication"
    today=game_day()
    policy=profile("endfield")["expiring_medication"]
    if (not reference or policy.get("enabled") is not True or prior_attempts(root,today,step)
            or (root/"STOP").exists()):
        raise ValueError("Medication disabled, already attempted, or another step unresolved")
    reference=contained(root,reference)
    if reference.suffix.lower()!=".png" or not 0<=time.time()-reference.stat().st_mtime<120:
        raise ValueError("Review a fresh empty restoration dialog")
    hwnd=window(src)
    owner=(hwnd,window_pid(hwnd))
    path=attempt_file(root,today,step)
    run=root/"runs"/("endfield-dose-"+uuid.uuid4().hex)
    run.mkdir()
    def check():
        if (game_day()!=today or (root/"STOP").exists() or window(src)!=hwnd or window_pid(hwnd)!=owner[1]
                or profile("endfield")["expiring_medication"]!=policy):
            raise RuntimeError("Changed day, STOP, approval or CloudWeb window")
    with ExitStack() as stack:
        ctl,res,tasker=bind_source_tasker(src,root,run,catalog("endfield")["controller"],stack,
                                        use_agents=False,expected_window=owner)
        before=snap(ctl,run/"before.png")
        match_review(before,reference)
        current,projected=dose_numbers(before)
        if current!=projected:
            raise ValueError("Another item is already selected")
        plan=dose_plan(current,policy)
        graph=medication_nodes(src,plan)
        if not set(graph)<=set(res.node_list):
            raise ValueError("Medication action unavailable")
        check()
        match_review(snap(ctl,run/"live.png"),before)
        row=dict(game_day=today,step=step,status="reserved_no_replay",controller="CloudWeb",
                 commit=PINS["endfield"][2],run=str(run),before_sha256=digest(before),plan=plan,
                 selection_graph=graph,pid=owner[1],policy=policy)
        save(path,row,exclusive=True)
        try:
            row["selection_id"]=native_step(tasker,MEDICATION+"SelectEmergencySanityBooster",graph,check)
            selected=snap(ctl,run/"selected.png")
            row["selected_sha256"]=digest(selected)
            numbers=dose_numbers(selected)
            confirm=dose_confirm(plan,numbers)
            match_review(snap(ctl,run/"final-check.png"),selected)
            row.update(status="submitting",displayed=list(numbers))
            save(path,row)
            row["confirmation_id"]=native_step(tasker,MEDICATION+"UseEmergencySpBooster",confirm,check)
            after=snap(ctl,run/"after.png")
            row.update(status="awaiting_visual_verification",after_sha256=digest(after))
        except Exception:
            row.update(status="unknown",do_not_retry=True)
            raise
        finally:
            save(path,row)
        return row


# Exploration is deliberately disjoint from daily transactions and material farming.
EXPLORATION_PROMPTS = {
    "宝箱": r"(?:开启|打开)?(?:协议)?(?:储藏箱|储物箱|宝箱)(?:[·・]?[低中高]级)?",
    "惊喜宝箱": r"(?:开启|打开)?(?:惊喜)?(?:储藏箱|宝箱)",
    "机关宝箱": r"(?:开启|打开)?(?:协议)?(?:储藏箱|宝箱)",
    "电路拼图": r"(?:修复|维修|故障机器人|修复机器人|Delta型机器人|解锁电路)",
    "调查点": r"调查|调查点|搜寻|查看包裹",
    "情报档案": r"阅读|查看记录|收集情报|情报档案|调查",
    "暂存能量淤积点": r"(?:激发|激活)?暂存能量淤积点|激发",
    "能量淤积点": r"(?:激发|激活)?能量淤积点",
    "醚质": r"(?:收集|拾取)?醚质", "塔晶": r"(?:收集|拾取)?塔晶",
    "协议采录桩": r"(?:激活|启动)?协议采录桩(?:[·ⅡII]+)?",
    "装备制造模板": r"(?:收集|获取)?装备制造模板", "维修灵感点": r"维修灵感点|获取灵感",
    "待回收物品": r"待回收物品|回收物品", "压力板": r"启动机关|激活机关",
    "引路蝴蝶": r"跟随|引路蝴蝶", "镇桩台裂隙": r"镇桩台裂隙",
    "木箱": r"打开木箱", "侵蚀核心": r"清除侵蚀核心",
}
EXPENSE = re.compile(r"消耗|理智|付费|购买|消費|建造|建设|放置设施|使用.*(?:道具|回收器|许可|密钥|探测器)|重度能量淤积|源石支付|充值|制作|复活|抽取|提交材料")


def explore_prompt(kind, prompts, dialog):
    """Return one intent only when a single, unambiguous free interaction is shown."""
    texts = [re.sub(r"\s+", "", t) for t in prompts]
    if EXPENSE.search("".join(texts)+dialog):
        return "cost"
    if len(texts) == 1 and re.fullmatch(EXPLORATION_PROMPTS.get(kind, r"(?!)"), texts[0]):
        return "interact"
    return "observe"

POLICY_SHA256 = "8ceb7a90dc4249232fa18ac1948137575f8c16e17b4e8e5ee97c3f807b23bd85"
PHASES = ("gifts", "delivery", "tail", "recycle", "credit-claim", "credit-buy", "credit-refresh", "credit-review")
CREDIT_STOP = ("AutoGetCredits", "CreditShoppingBuyPriority2", "CreditShoppingBuyPriority3",
    "CreditShoppingBuyBlacklist", "CreditShoppingPrudentRefresh",
    "CreditShoppingRefreshCountReached", "CreditShippingCanNotToBuy", "RefreshItem")
OUTCOMES = {
    "gifts": ("purchased", "sold_out", "not_discounted", "unaffordable"),
    "delivery": ("transferred_pending", "already_transferred", "cooldown", "insufficient_stock"),
    "tail": ("claimed", "pending_acceptance", "pending_delivery", "nothing_claimable"),
    "recycle": ("collected", "nothing_collectible"),
    "credit-claim": ("claimed", "nothing_claimable"),
    "credit-buy": ("purchased", "sold_out", "not_on_shelf", "not_discounted", "unaffordable", "item_price_limit", "budget_limit"),
    "credit-refresh": ("refreshed",),
    "credit-review": ("daily_limit_used_up", "budget_limit", "refresh_unaffordable", "refresh_budget_limit", "reviewed_policy_stop"),
}
NO_ACTION = {"sold_out", "not_discounted", "not_on_shelf", "already_transferred", "cooldown",
             "pending_acceptance", "pending_delivery", "nothing_claimable",
             "nothing_collectible", "unaffordable", "daily_limit_used_up", "budget_limit", "item_price_limit", "refresh_unaffordable", "refresh_budget_limit", "reviewed_policy_stop", "insufficient_stock"}

def policy():
    p = Path(__file__).with_name("endfield-extra-policy.json")
    if digest(p) != POLICY_SHA256:
        raise ValueError("Extra policy changed; review code and policy together")
    return read(p)

def credit_min_discount(policy_config=None):
    minimum = (policy_config if policy_config is not None else policy())["limits"]["credit_min_discount_percent"]
    if type(minimum) is not int or not 1 <= minimum <= 100:
        raise ValueError("Invalid credit discount floor")
    return minimum


def credit_discount_pattern(policy_config=None):
    values = "|".join(map(str, range(credit_min_discount(policy_config), 101)))
    return r"^[-−－]\s*(?:" + values + r")\s*[%％]$"


# 1..100 are discount percentages. Never alias an old discounted receipt.
REGULAR_GIFT = 101


def scope(phase, region=None, unit=None, cycle=0, *, cloud=False):
    p = policy()
    if phase not in PHASES or type(cycle) is not int or not 0 <= cycle <= ((REGULAR_GIFT if cloud else 100) if phase=="gifts" else 4):
        raise ValueError("Invalid phase/cycle")
    if phase == "gifts":
        if region != "valleyiv" or unit not in p["gifts"]: raise ValueError("Valley gift required")
    elif phase == "delivery":
        if unit not in p["depots"].get(region, []): raise ValueError("Explicit region/depot required")
    elif phase in ("tail", "recycle"):
        if region not in p["depots"] or unit is not None: raise ValueError("Explicit region required")
    elif phase == "credit-buy":
        if region is not None or unit not in (p["credit_items"] if cloud else ("Oroberyl","ArsenalTicket")):
            raise ValueError("Item is not in this route's allowed credit list")
    elif region is not None or unit is not None:
        raise ValueError("Unexpected region/unit")
    if phase != "gifts" and not phase.startswith("credit-") and cycle != 0: raise ValueError("Unexpected cycle")
    if phase in ("credit-claim", "credit-review") and cycle != 0: raise ValueError("Single daily phase")
    if phase == "credit-refresh" and cycle >= 4: raise ValueError("Four refreshes maximum")
    return ".".join([phase, region or "global", unit or "all", str(cycle)])

def disabled():
    return {"enabled": False, "action": "Custom", "custom_action": "FalseAction", "next": [], "on_error": []}

def gift_discount(label):
    text = unicodedata.normalize("NFKC", str(label)).strip().replace("−", "-")
    match = re.fullmatch(policy()["limits"]["gift_discount_label"], text)
    if not match:
        raise ValueError("A visible percentage off is required for a Valley gift")
    return int(match[1])

def gift_quantity(review, limits):
    regular = review.get("cycle") == REGULAR_GIFT
    if regular and (review.get("discount") is not None or review.get("full_price_reviewed") is not True
                    or review.get("unit_price") != 30000):
        raise ValueError("Full-price cultural gift requires an exact reviewed 30000 price and no badge")
    off = 0 if regular else gift_discount(review.get("discount"))
    price, stock, balance = (review.get(k) for k in ("unit_price", "stock", "balance"))
    if any(type(n) is not int for n in (price, stock, balance)):
        raise ValueError("Gift stock, unit price and balance must be integers")
    if (review.get("currency") != "ValleyIVStockBills" or stock < 0 or balance < 0
            or price < 0 or (price == 0) != (off == 100)):
        raise ValueError("Check Valley currency, stock and actual sale price")
    if "original_unit_price" in review:
        original = review["original_unit_price"]
        if type(original) is not int or original <= price or abs(original * (100-off) - 100*price) >= 100:
            raise ValueError("Gift price disagrees with the displayed discount")
    if limits["gift_purchase_quantity"] != "all_affordable_stock":
        raise ValueError("Unknown gift quantity policy")
    return min(stock, balance // price) if price else stock

def gift_shelf(shelf):
    """Allocate the observed wallet in shelf order. Re-read stock and balance before submission."""
    p = policy()
    balance = shelf.get("balance")
    if (shelf.get("region") != "valleyiv" or shelf.get("currency") != "ValleyIVStockBills"
            or type(balance) is not int or balance < 0):
        raise ValueError("A Valley cultural shelf and its actual bill balance are required")
    offers = shelf["offers"]
    include_regular = shelf.get("include_regular") is True
    if include_regular:
        offers = sorted(offers, key=lambda o: o.get("discount") in (None, "", "0%", "-0%"))
    seen = set()
    discounts = {}
    for offer in offers:
        unit = offer["unit"]
        if unit not in p["gifts"]: raise ValueError("Unknown Valley gift")
        tag = offer.get("discount")
        pct = 0 if tag in (None, "", "0%", "-0%") else gift_discount(tag)
        if (unit,pct) in seen: raise ValueError("Ambiguous repeated offer on one shelf")
        seen.add((unit,pct))
        if pct: discounts.setdefault(unit,[]).append(pct)
    result = []
    for offer in offers:
        unit, tag = offer["unit"], offer.get("discount")
        review = dict(offer, currency=shelf["currency"], balance=balance)
        if tag in (None, "", "0%", "-0%"):
            if not include_regular:
                result.append(dict(unit=unit,outcome="not_discounted",quantity=0));continue
            review.update(cycle=REGULAR_GIFT, full_price_reviewed=True, discount=None)
            cycle = REGULAR_GIFT
        else:
            pct = gift_discount(tag)
            cycle = pct if len(discounts[unit]) > 1 else 0
        qty = gift_quantity(review,p["limits"])
        cost = qty * review["unit_price"]
        group = discounts.get(unit, [])
        result.append(dict(unit=unit,cycle=cycle,offer_discounts=group,discount=tag,
                           stock=review["stock"],unit_price=review["unit_price"],balance_before=balance,
                           quantity=qty,unbought=review["stock"]-qty,cost=cost,
                           outcome="planned" if qty else ("sold_out" if not review["stock"] else "unaffordable")))
        balance -= cost
    return {"game":"endfield","region":"valleyiv","offers":result,"remaining_balance":balance,
            "unreviewed_gifts":sorted(set(p["gifts"])-{unit for unit,_ in seen}),"game_action_performed":False}

def make_plan(phase, region=None, unit=None, cycle=0, instance=None, review=None, *, cloud=False):
    """Construct exact overrides without reading an installed game or making API calls."""
    key = scope(phase, region, unit, cycle, cloud=cloud); p = policy(); review = review or {}
    ps = copy.deepcopy(p["base"])
    guard = {"DotExtraEnd": {"recognition": "DirectHit", "action": "DoNothing", "next": []}}
    entry = ""
    if phase == "gifts":
        # Native 'Any' also selects full-price stock. Require the discount badge itself.
        off = gift_discount(review["discount"]) if review.get("discount") and not review.get("outcome") else None
        number = str(off) if off is not None else "(?:100|[1-9][0-9]?)"
        qty, price = review.get("quantity"), review.get("unit_price")
        if qty is None and "stock" in review and not review.get("outcome"):
            qty = gift_quantity(review,p["limits"])
        total = qty * price if type(qty) is int and type(price) is int else None
        ps.append({"AutoStockInStapleItemNameCultural": {"attach": {
            k: v if k == unit else False for k, v in p["gifts"].items()}}})
        gift_name = "AutoStockStapleGoods" + "".join(word.capitalize() for word in unit.split("_"))
        guard.update({
            "AutoStockStapleValleyIV": {"enabled": True}, "AutoStockStapleWuling": {"enabled": False},
            "AutoStockBuyItemValleyIVTaskDaily": {"enabled": False},
            "AutoStockBuyItemValleyIVTaskIndustrial": {"enabled": False},
            "AutoStockBuyItemValleyIVTaskEngravingPermit": {"enabled": False},
            "AutoStockInStapleItemDiscountsValleyIVCultural": {"recognition": {"param": {
                "expected": [rf"^\s*[-−－]{number}\s*[%％]?\s*$"], "order_by": "Expected"}}},
            "AutoStockBuyItemValleyIVTaskCultural": {"max_hit": 1},
            "AutoStockStapleQuantityControl": {"next": ["DotGiftQuantitySelection"]},
            "DotGiftQuantitySelection": {"recognition": "And", "all_of": [gift_name],
                "next": ["AutoStockStapleQuantityControlConfirmBuy"] if qty == 1 else ["AutoStockStapleBetterSliding"]},
            "AutoStockStapleBetterSliding": {"enabled": True, "attach": {"TargetQuantity": qty or 1}},
            "DotGiftQuantity": {"recognition": "OCR", "roi": [375,508,45,24],
                "expected": [f"^{qty}$" if type(qty) is int else "(?!)"]},
            "DotGiftTotal": {"recognition": "OCR", "roi": [921,470,179,95],
                "expected": [f"^{total}$" if total is not None else "(?!)"]},
            "AutoStockStapleQuantityControlConfirmBuy": {"max_hit": 1, "next": ["DotGiftReceipt"],
                "recognition": {"type":"And", "param":{"all_of":[
                    gift_name,
                    "DotGiftQuantity", "DotGiftTotal", "YellowConfirmButtonType1"], "box_index":3}}},
            "DotGiftReceipt": {"recognition":"And","all_of":["CloseRewardsButton"],"next":[]},
        })
        entry = "AutoStockStapleMain"
    elif phase == "delivery":
        ps.extend(copy.deepcopy(p["delivery"][unit]))
        guard.update({k: disabled() for k in p["blocked_auto_delivery"]})
        guard.update({
            "DeliveryJobsSelectTypeOfGoodsToPackNextStep": {"next": ["DeliveryJobsCargoFillToMax"]},
            "DeliveryJobsDecideQuickTransfer": {"next": ["DeliveryJobsQuickTransfer"]},
            "DeliveryJobsTransferOngoingJob": {"next": ["DeliveryJobsClickTransferJob"]},
            "DeliveryJobsRedistributionBidNextStep": disabled(),
            "DeliveryJobsQuickTransferConfirm": {"max_hit": 1},
            "DeliveryJobsConfirmTaskTransfer": {"max_hit": 1},
            "DeliveryJobsEnter"+unit+"DeliveryJob": {"next": ["DeliveryJobsClickTransferJob"]},
        })
        entry = "DeliveryJobsMain"
    elif phase == "tail":
        reg = "ValleyIV" if region == "valleyiv" else "Wuling"
        guard["DotTailStart"] = {"action": "Custom", "custom_action": "SubTask",
            "custom_action_param": {"sub": ["SceneEnterMenuRegionalDevelopment"+reg+"DepotNode"]},
            "next": ["ClaimDeliveryJobsClickMyTransferredTab"]}
        entry = "DotTailStart"
    elif phase == "recycle":
        guard.update({"ResourceRecycleStationValleyIVSub": {"enabled": region == "valleyiv"},
                      "ResourceRecycleStationWulingSub": {"enabled": region == "wuling"}})
        entry = "ResourceRecycleStationStart"
    else:
        guard.update({k: disabled() for k in CREDIT_STOP})
        guard["CreditShoppingBuyPriority1"] = disabled()
        guard["CreditShoppingClaimConfirmClick"] = {"next": ["DotExtraEnd"]}
        guard["CreditShoppingNoCreditClaim"] = {"next": ["DotExtraEnd"]}
        guard["CreditShoppingScanItem"] = {"next": ["CreditShoppingBuyPriority1", "CreditShoppingNothingToBuy"]}
        if phase == "credit-claim":
            entry = "CreditShoppingMain"
        elif phase == "credit-buy":
            guard["CreditShoppingBuyPriority1"] = {"enabled": True, "action": "Click",
                "all_of": ["CreditShoppingPriority1Item", "CreditShoppingPriority1CanAfford",
                           "CreditShoppingPriority1Discount", "CreditShoppingPriority1ReserveCreditGate"],
                "recognition": "And", "box_index": 0, "max_hit": 1,
                "next": ["CreditShoppingBuyFailed", "CreditShoppingBuyConfirm"], "on_error": []}
            guard["CreditShoppingPriority1Item"] = {"custom_recognition_param": {
                "item_ids": [p["credit_items"][unit]]}, "attach": {
                "IconRecognition.item_ids."+item: item == p["credit_items"][unit]
                for item in list(p["credit_items"].values())+["item_gold"]}}
            guard["CreditShoppingPriority1Discount"] = (
                {"expected": [credit_discount_pattern(p)]} if unit in {"Protoprism","TCreds"}
                else {"recognition": "DirectHit"})
            guard["CreditShoppingPriority1ReserveCreditGate"] = {"recognition": "DirectHit"}
            # Price and balance must match the fresh supervisor review before confirmation.
            price = review.get("price", -1); balance = review.get("balance", -1)
            guard["DotCreditExactPrice"] = {"recognition": "Custom", "custom_recognition": "ExpressionRecognition",
                "custom_recognition_param": {"expression":
                    "{CreditShoppingBuyItemPriceOCR}=="+str(price)+" && {CreditShoppingReserveCreditOCRInternal}=="+str(balance)}}
            guard["CreditShoppingBuyConfirm"] = {"max_hit": 1, "recognition": {"type": "And", "param": {
                "all_of": ["YellowConfirmButtonType1", "DotCreditExactPrice"], "box_index": 0}}}
            entry = "CreditShoppingShopping"
        elif phase == "credit-refresh":
            cost = p["limits"]["refresh_costs"][cycle]
            balance = review.get("balance", -1)
            guard["DotRefreshBudget"] = {"recognition": "Custom", "custom_recognition": "ExpressionRecognition",
                "custom_recognition_param": {"expression": "{RefreshCost}=="+str(cost)+
                    " && {CreditShoppingReserveCreditOCRInternal}=="+str(balance)}}
            guard["DotRefreshOne"] = {"recognition": "And",
                "all_of": ["CreditShoppingScanItemTabSelected", "RefreshText", "DotRefreshBudget"],
                "box_index": 1, "action": "Click", "max_hit": 1, "post_delay": 1500,
                "next": ["CreditShoppingShopping", "[JumpBack]YellowConfirmButtonType1"]}
            guard["CreditShoppingShopping"] = {"next": ["DotExtraEnd"]}
            entry = "DotRefreshOne"
    ps.append(guard)
    tasks = [] if phase == "credit-review" else [{
        "entry": entry, "task_name": "SupervisedExtra-"+phase,
        "selected_task_id": "dot-extra-"+key, "pipeline_override": json.dumps(ps, ensure_ascii=False)}]
    return {"schema": 1, "game": "endfield", "game_day": day(), "phase": phase, "region": region,
        "unit": unit, "cycle": cycle, "scope": key, "instance": instance_id(instance),
        "policy_sha256": POLICY_SHA256, "cloud_policy": cloud, "limits": p["limits"], "supervision_required": True,
        "tasks": tasks, "tail_payment": "pending is not paid",
        "resource_limit_boundary": "Gift/cargo quantities require live review; native fill is not an independent OCR budget meter"}

def evidence(path, sha=None, fresh=False, root=ROOT):
    p = Path(path).resolve(); p.relative_to(Path(root).resolve())
    b = p.read_bytes()
    if len(b) < 24 or not b.startswith(b"\x89PNG\r\n\x1a\n") or struct.unpack("!II", b[16:24]) != (1280,720):
        raise ValueError("Expected current 1280x720 PNG evidence")
    if sha is not None and digest(p) != sha: raise ValueError("Evidence changed")
    if fresh and not -5 <= time.time()-p.stat().st_mtime <= 300: raise ValueError("Evidence older than five minutes")
    return {"path": str(p), "sha256": digest(p), "width": 1280, "height": 720}

def validate_review(plan, review, root=ROOT, fresh=True):
    for k in ("game_day", "phase", "region", "unit", "cycle"):
        if review.get(k) != plan.get(k): raise ValueError("Review mismatch: "+k)
    if review.get("supervised") is not True: raise ValueError("Live supervision required")
    stamp = dt.datetime.fromisoformat(review["reviewed_at"])
    if stamp.tzinfo is None or (fresh and not -5 <= time.time()-stamp.timestamp() <= 300):
        raise ValueError("Review must be timezone-aware and fresh")
    ev = review["evidence"]; evidence(ev["path"], ev["sha256"], fresh, root)
    phase = plan["phase"]; lim = policy()["limits"]
    item_cap = lim["credit_daily_spend"] if plan.get("cloud_policy") else lim["credit_item_max_price"]
    def integer(name, lo, hi):
        v = review.get(name)
        if type(v) is not int or not lo <= v <= hi: raise ValueError("Invalid reviewed "+name)
        return v
    if phase == "delivery":
        if not isinstance(review.get("order_reference"),str) or not review["order_reference"].strip():
            raise ValueError("Record visible depot/cargo/order reference before any packing")
        if review.get("order_state") not in ("ready_to_pack","packed_untransferred","transferred_pending","cooldown","insufficient_stock"):
            raise ValueError("Inspect existing order state; unknown or ongoing shipment must not be repacked")
    if phase == "tail":
        orders=review.get("orders")
        if not isinstance(orders,list):raise ValueError("Record individual transferred order states and expiry text")
        if not orders and review.get("no_orders_visible") is not True:raise ValueError("Explicit empty transferred page review required")
        refs=[]
        for order in orders:
            ref=order.get("order_reference")
            if not isinstance(ref,str) or not ref.strip() or ref in refs:raise ValueError("Unique visible order references required")
            refs.append(ref)
            if order.get("state") not in ("pending_acceptance","pending_delivery","claimable","claimed","unknown"):
                raise ValueError("Invalid transferred order state")
            if not isinstance(order.get("expiry_text"),str) or not order["expiry_text"].strip():
                raise ValueError("Record displayed expiry or explicitly not shown")
            if order["state"]=="unknown":
                raise ValueError("Unknown transferred order; inspect first, never certify tail check or start new packing")
    if phase == "credit-claim" and "opening_public_shelf_sold_out_cost" in review:
        integer("opening_public_shelf_sold_out_cost", 0, lim["credit_daily_spend"])
    if review.get("outcome") in NO_ACTION:
        if review["outcome"] not in OUTCOMES[phase]: raise ValueError("Wrong no-action outcome")
        if review["outcome"] == "not_on_shelf" and review.get("all_shelf_items_reviewed") is not True:
            raise ValueError("Review the entire current credit shelf")
        if phase == "gifts" and review["outcome"] == "sold_out" and review.get("stock") != 0:
            raise ValueError("Verify zero remaining gift stock")
        if phase == "gifts" and review["outcome"] == "unaffordable" and (
                review.get("stock", 0) <= 0 or gift_quantity(review, lim) != 0):
            raise ValueError("Verify gift stock and insufficient Valley bills")
        if phase == "gifts" and review["outcome"] == "not_discounted" and (review.get("full_price_reviewed") is not True
                or review.get("discount") not in (None, "", "0%", "-0%")):
            raise ValueError("Need actual full-price gift evidence")
        if phase == "credit-buy" and review["outcome"] == "not_discounted":
            if plan["unit"] not in {"Protoprism","TCreds"} or review.get("all_matching_offers_checked") is not True:
                raise ValueError("Verify all visible matching offers and their discounts")
            badges = review.get("offer_discounts")
            if (not isinstance(badges,list) or not badges
                    or any(badge is not None and gift_discount(badge) >= credit_min_discount() for badge in badges)):
                raise ValueError(f"An offer discounted by at least {credit_min_discount()}% must be reviewed as a target, not skipped")
        if phase == "credit-buy" and review["outcome"] in {"unaffordable", "item_price_limit"}:
            price = integer("price", 1, 2**53)
            balance = integer("balance", 0, 2**53)
            if review.get("currency") != "Credits":
                raise ValueError("Credit currency required")
            if review["outcome"] == "unaffordable" and balance >= price:
                raise ValueError("Insufficient balance must be supported by visible price and balance")
            if review["outcome"] == "item_price_limit" and price <= item_cap:
                raise ValueError("Item price does not exceed its cap")
        return 0
    if phase == "gifts":
        if plan["cycle"] == REGULAR_GIFT:
            if not plan.get("cloud_policy") or review.get("screen") != "purchase_dialog":
                raise ValueError("Regular stock requires the exact CloudWeb purchase dialog")
        elif plan["cycle"] and (gift_discount(review.get("discount")) != plan["cycle"] or
                plan["cycle"] not in review.get("offer_discounts",[])):
            raise ValueError("Gift offer does not match the reviewed shelf")
        expected = gift_quantity(review, lim)
        qty = integer("quantity", 1, expected)
        if qty != expected: raise ValueError("Use all affordable available stock")
        return qty * review["unit_price"]
    if phase == "delivery":
        qty = integer("quantity", 1, lim["cargo_quantity_per_depot"])
        integer("stock_quantity", qty, 2**53)
        capacity = integer("cargo_capacity", 1, 100000)
        volume = integer("item_volume", 1, 100000)
        if not (qty-1)*volume < capacity <= qty*volume:
            raise ValueError("Reviewed cargo quantity must fill this depot capacity")
        if review.get("order_state") not in ("ready_to_pack","packed_untransferred"):
            raise ValueError("Existing transfer/cooldown cannot start packing")
        if not review.get("item_name") or review.get("cargo_checked") is not True:
            raise ValueError("Inspect each depot material/quantity; do not infer from another depot")
        if review.get("transfer_available") is not True: raise ValueError("Transfer must be visible; no accept/route fallback")
    if phase == "credit-buy":
        if plan["unit"] in {"Protoprism","TCreds"} and gift_discount(review.get("discount")) < credit_min_discount():
            raise ValueError(f"Discounted item requires at least {credit_min_discount()}% off")
        price = integer("price", 1, item_cap)
        integer("balance", price, 2**53)
        if review.get("currency") != "Credits": raise ValueError("Credit currency required")
        return price
    if phase == "credit-refresh":
        cost = lim["refresh_costs"][plan["cycle"]]
        if review.get("price") != cost or review.get("targets_reviewed_first") is not True:
            raise ValueError("Buy affordable gacha resources before this single refresh")
        integer("balance", cost, 2**53)
        if review.get("currency") != "Credits": raise ValueError("Credit currency required")
        return cost
    if phase == "credit-review": raise ValueError("Credit closure is observation only")
    return 0

def legacy_guard(current_day, root=ROOT):
    from endfield_extra_audit import legacy_receipts
    # Existing ad-hoc receipts are attempts, even failed/partial. Never silently import success.
    if legacy_receipts(root,current_day):
        raise ValueError("Existing extra receipts for this day; review history, never replay in a new ledger")

def ledger_path(plan, root=ROOT):
    return Path(root)/"state"/("endfield-extras-"+plan["game_day"]+"-"+plan["scope"]+".attempt.json")

def attempted(plan, root=ROOT):
    legacy_guard(plan["game_day"], root)
    target = ledger_path(plan, root)
    if list(target.parent.glob(target.name+"*")): raise ValueError("Scope already attempted; never delete/reset ledger")
    if plan["phase"]=="gifts":
        prefix = target.name.rsplit(".",3)[0] + "."
        conflicts = list(target.parent.glob(prefix+("0.attempt.json*" if plan["cycle"] else "*.attempt.json*")))
        if conflicts: raise ValueError("A whole-item or per-discount attempt already exists")
    if plan["phase"] == "delivery" and list(target.parent.glob(
        "endfield-regional-"+plan["game_day"]+"-delivery-jobs-"+plan["region"]+".attempt.json*")):
        raise ValueError("Legacy regional delivery already attempted")
    return target

def previous(plan, root=ROOT):
    records = []
    for p in (Path(root)/"state").glob("endfield-extras-"+plan["game_day"]+"-*.attempt.json"):
        v = read(p)
        if v.get("status") != "verified": raise ValueError("Unresolved extra attempt: "+p.name)
        from endfield_extra_audit import validate_record
        records.append(validate_record(p, root, plan["game_day"]))
    return records

def preflight_budget(plan, review, root=ROOT, *, cloud_records=(), cloud_policy=False):
    if plan["phase"] == "gifts" and review.get("outcome") not in NO_ACTION:
        regular = plan["cycle"] == REGULAR_GIFT
        if regular and (type(review.get("quantity")) is not int or type(review.get("total")) is not int
                        or review.get("title") not in policy()["gifts"][plan["unit"]]
                        or review.get("total") != review.get("quantity", 0) * 30000):
            raise ValueError("Exact regular offer and quoted total required")
        if regular or gift_discount(review.get("discount")) != 80:
            from endfield_daily_scope import enabled
            if (not cloud_policy or not plan.get("cloud_policy") or not enabled("all_cultural")
                    or review.get("screen") != "purchase_dialog" or not review.get("exact_product_dialog_reviewed")):
                raise ValueError("Only exact -80% Valley gifts may be purchased without local CloudWeb opt-in")
    cost = validate_review(plan, review, root)
    records = [*previous(plan, root), *cloud_records]
    if plan["phase"] == "delivery" and not any(r["phase"]=="tail" and r["region"]==plan["region"] for r in records):
        raise ValueError("Inspect/claim this region transferred tail payments before new packing")
    if plan["phase"].startswith("credit-"):
        targets = tuple(policy()["credit_items"]) if cloud_policy else ("Oroberyl","ArsenalTicket")
        if not cloud_policy and plan.get("unit") in {"Protoprism","TCreds"}:
            raise ValueError("These offers are enabled only on the reviewed CloudWeb route")
        if any(r["phase"] == "credit-review" for r in records):
            raise ValueError("Credit is already closed for this game day")
        spent = sum(r["reserved_cost"] for r in records if r["phase"].startswith("credit-"))
        spent += sum(r["review"].get("opening_public_shelf_sold_out_cost", 0)
                     for r in records if r["phase"] == "credit-claim" and "review" in r)
        cap=policy()["limits"]["credit_daily_spend"]
        if spent+cost > cap: raise ValueError("Daily credit budget exceeded")
        if plan["phase"]=="credit-buy" and review.get("outcome")=="budget_limit":
            price=review.get("price")
            if type(price) is not int or not 1<=price<=(cap if cloud_policy else policy()["limits"]["credit_item_max_price"]) or spent+price<=cap:
                raise ValueError("Budget-limited item must exceed the remaining recorded daily budget")
        phases = [(r["phase"],r["cycle"],r["unit"]) for r in records]
        if plan["phase"] != "credit-claim" and ("credit-claim",0,None) not in phases:
            raise ValueError("Claim/observe credit first")
        if plan["cycle"] and ("credit-refresh",plan["cycle"]-1,None) not in phases:
            raise ValueError("Previous shelf refresh not verified")
        if plan["phase"] == "credit-refresh":
            if any(("credit-buy",plan["cycle"],u) not in phases for u in targets):
                raise ValueError("Review all allowed items before refresh")
        if plan["phase"] == "credit-review":
            if review.get("targets_reviewed_first") is not True: raise ValueError("Inspect remaining target shelf")
            final_cycle = max((r["cycle"]+1 for r in records if r["phase"]=="credit-refresh"),default=0)
            if any(("credit-buy",final_cycle,u) not in phases for u in targets):
                raise ValueError("Final shelf requires all target records, even when budget is limited")
            outcome = review["outcome"]
            limits = policy()["limits"]
            if outcome in {"refresh_unaffordable", "refresh_budget_limit", "reviewed_policy_stop"}:
                balance = review.get("balance")
                costs = limits["refresh_costs"]
                if (review.get("shelf_cycle") != final_cycle or not 0 <= final_cycle < len(costs)
                        or review.get("currency") != "Credits" or type(balance) is not int or balance < 0
                        or review.get("next_refresh_price") != costs[final_cycle]):
                    raise ValueError("Review the exact current shelf, balance, and next refresh price")
                if outcome == "refresh_unaffordable" and balance >= costs[final_cycle]:
                    raise ValueError("Next refresh is affordable")
                if outcome == "refresh_budget_limit" and spent + costs[final_cycle] <= cap:
                    raise ValueError("Next refresh is within recorded daily budget")
                if outcome == "reviewed_policy_stop":
                    if final_cycle == 0 or review.get("leave_current_shelf") is not True:
                        raise ValueError("A confirmed refresh and explicit decision to preserve the current shelf are required")
                    allowed = {"sold_out", "purchased", "not_on_shelf", "not_discounted", "unaffordable", "item_price_limit", "budget_limit"}
                    if any(r["outcome"] not in allowed for r in records if r["phase"] == "credit-buy" and r["cycle"] == final_cycle):
                        raise ValueError("Unresolved target on final shelf")
    return cost

def verify_recycle_review(region, review, *, empty):
    if (review.get("region_screen_reviewed") != region
            or review.get("gathering_reminders_reviewed") is not True
            or review.get("recycle_available") is not (not empty)):
        raise ValueError("Review the exact region's gathering reminders and current remote collection availability")


def mxu_extra_plan(phase, region, unit, cycle, instance, review, *, cloud=False):
    """Native v3.3.0 credit, Valley gift and regional recycle scopes."""
    if phase not in ("gifts", "recycle") and not (phase or "").startswith("credit-"):
        raise ValueError("This MXU entry supports Valley gifts, credit shopping and regional recycle")
    plan = make_plan(phase,region,unit,cycle,instance,review,cloud=cloud)
    if phase == "recycle" and review:
        verify_recycle_review(region, review, empty=review.get("outcome") == "nothing_collectible")
    if phase == "credit-buy":
        task = plan["tasks"][0]
        patches = json.loads(task["pipeline_override"])
        # v3.3's default offset belongs to its discount icon. We select by the item's own box.
        patches[-1]["CreditShoppingBuyPriority1"]["target_offset"] = [0,0,0,0]
        if review.get("screen") == "purchase_dialog":
            if unit in {"Protoprism","TCreds"} or not review.get("exact_product_dialog_reviewed"):
                raise ValueError("Review the exact product in the purchase dialog")
            task["entry"] = "CreditShoppingBuyConfirm"
        title = {"Oroberyl":"嵌晶玉","ArsenalTicket":"武库配额","Protoprism":"协议棱柱","TCreds":"折金票"}[unit]
        patches[-1]["DotCreditProduct"] = {"recognition":"OCR","roi":[418,122,370,145],"expected":["^"+title+"$"]}
        patches[-1]["CreditShoppingBuyConfirm"]["recognition"]["param"]["all_of"].append("DotCreditProduct")
        task["pipeline_override"] = json.dumps(patches,ensure_ascii=False)
    return plan

def cloud_sell_overrides():
    """Port the established sell policy to the pinned CloudWeb quantity/total pipeline."""
    from endfield_mxu_basic import daily_policy
    from maa_source import checkout, definition

    rules = copy.deepcopy(daily_policy()["native"]["elastic-sell"]["pipeline_override"])
    # The sell and stockpile sliders share a yellow digit strip. Keep the independent
    # price, stock, total and wallet checks before any transaction.
    from endfield_stockpile import slider_patch
    rules.update({k:v for k,v in slider_patch().items() if k.startswith("BetterSliding")})
    # A CloudWeb tab animates before the item labels are legible. Upstream's
    # unconditional empty fallback wins immediately and discards genuine holdings.
    # Let the native recognizer retry until it sees the list or times out.
    rules["AutoSellScanRegionNull"] = {"enabled": False}
    # CloudWeb preserves a 2-pixel green core on a full card (~274-278 pixels);
    # clipped neighboring slivers in the failed recognition had at most 110.
    rules["AutoSellStockRedistributionItemGreenLineRecognition"] = {"count": 230}
    # The yellow current-ship badge is split by compression under the original
    # narrow tolerance. Keep the name column, excluding colorful player portraits.
    rules["AutoSellFriendsPriceCurrentAreaRecognition"] = {
        "roi": [530, 230, 240, 355], "lower": [235, 205, 0], "upper": [255, 255, 70]}

    # Preserve the first-ticket template and connected-component size. The
    # thin yellow marker loses its pure RGB core in compressed CloudWeb frames.
    rules["AutoSellFriendsPricesExpectedGoToHighlightRecognition"] = {
        "roi": "AutoSellFriendsPriceFirstTicketRecognition", "roi_offset": [-254, -13, -8, 16],
        "lower": [230, 205, 0], "upper": [255, 255, 67], "connected": True, "count": 15}

    # The HUD can match the cap OCR box while its animated digits still read zero.
    # Only a positive, cached cap may lead to inventory scanning and later selling.
    for region in ("ValleyIV", "Wuling"):
        prefix = "AutoSellScan" + region
        ready_cap = "CloudSellCapReady" + region
        rules[prefix + "SwitchTabSuccess"] = {"next": [prefix + "ClearCap"]}
        rules[prefix + "ClearCap"] = {"next": [prefix + "TicketCap"]}
        rules[prefix + "TicketCap"] = {"next": [ready_cap, prefix + "TicketCap"], "max_hit": 8, "post_delay": 200}
        rules[ready_cap] = {"recognition":"Custom","custom_recognition":"ItemQuantitySatisfied",
            "custom_recognition_param":{"expression":"{scratch_autosell_ticket_cap}>0"},
            "next":[prefix + "Save"]}
    limit = rules.pop("AutoSellFriendsPricesExpectedBuySlide")["attach"]["TargetQuantity"]
    layout = checkout("endfield") / "assets/resource/pipeline/AutoSell/SlideQuantity.json"
    nodes = definition(layout)
    stock, price = "{scratch_autosell_stock}", "{scratch_autosell_price}"
    balance, cap = "{scratch_autosell_ticket_balance}", "{scratch_autosell_ticket_cap}"
    total = "{scratch_autosell_total}"
    room = f"({cap} - {balance})"
    ready = f"{price}>0 && {balance}>=0 && {cap}>{balance}"
    check_total = ["AutoSellSellPageTotal", "AutoSellSlideSkip"]
    levels = nodes["AutoSellSellPageStock"]["next"]
    # Prefer the old per-item target, clamped to inventory. Keep upstream headroom
    # bands for remaining balances that cannot accommodate that many items.
    rules["AutoSellSellPageStock"] = {"next": ["CloudSellSingleStock", *levels]}
    rules["CloudSellSingleStock"] = {
        "recognition": "Custom", "custom_recognition": "ItemQuantitySatisfied",
        "custom_recognition_param": {"expression": f"{stock}==1 && {ready} && {price}<={room}"},
        "next": check_total,
    }
    fixed = copy.deepcopy(nodes["AutoSellSlideOne"]["action"])
    fixed["param"]["custom_action_param"].update(TargetQuantity=limit, TargetQuantityType="Value")
    rules["AutoSellSlideP100"] = {
        "custom_recognition_param": {"expression": f"{stock}>1 && {ready} && "
            f"(({stock}<{limit} && {stock}*{price}<={room}) || ({stock}>={limit} && {limit}*{price}<={room}))"},
        "action": fixed, "attach": {"TargetQuantity": limit}, "next": check_total,
    }
    for name in levels:
        if name.startswith("AutoSellSlideP") and name != "AutoSellSlideP100":
            percent = nodes[name]["attach"]["TargetQuantity"]
            expr = nodes[name]["custom_recognition_param"]["expression"].replace(f"{cap}-{balance}", f"{cap} - {balance}")
            rules[name] = {"custom_recognition_param": {"expression":
                f"({expr}) && {balance}>=0 && (({stock}*{percent}+50)/100)<={limit}"}, "next": check_total}
    rules["AutoSellSlideOne"] = {"next": check_total}
    # Stock of one normally bypasses both the ticket and total checks in v3.4.
    rules["AutoSellFriendsPricesExpectedBuyDirect"] = {"next": ["AutoSellSellPageTicketBalance", "AutoSellSlideSkip"]}
    rules["AutoSellSellPageTotal"] = {"next": ["AutoSellSellPageTotalFits", "AutoSellSlideSkip"]}
    rules["AutoSellSellPageTotalFits"] = {"custom_recognition_param": {"expression":
        f"{ready} && {stock}>0 && {total}>0 && {total}<={price}*{limit} && "
        f"{total}<={price}*{stock} && {balance}+{total}<={cap}"}}
    return rules


def cloud_sell_recovery_proofs(run, root):
    """Bind region-only continuations to the first request without replacing original receipts."""
    from endfield_extra_audit import sha, within
    traces = []
    files = [run / "valley-scan-recovery.json", run / "valley-card-recognition-recovery.json",
             run / "valley-current-price-recovery.json"]
    for link in files:
        if not link.exists():
            continue
        child = read(link)
        child_run = within(child["run"], root / "runs")
        origin = child["recovery"]
        if (child.get("step") != "elastic-sell" or child.get("controller") != "CloudWeb"
            or origin["original_request_sha256"] != sha(run / "request.json")
            or origin["original_trace_sha256"] != sha(run / "sell-nodes.jsonl")
            or (link in files[1:] and origin.get("previous_scan_sha256") != sha(files[0]))
            or (link == files[2] and origin.get("previous_price_sha256") != sha(files[1]))):
            raise ValueError("Valley recovery has no matching original sell run")
        for key, name in (("request_sha256","request.json"), ("before_sha256","before.png"), ("after_sha256","after.png")):
            if sha(child_run / name) != child.get(key):
                raise ValueError("Valley recovery evidence changed")
        traces.append({"path": str(link), "sha256": sha(link), "status": child["status"]})
    if traces and traces[-1]["status"] != "awaiting_visual_verification":
        raise ValueError("The latest Valley recovery is not ready for visual verification")
    form_link = run / "reviewed-form-sale.json"
    if form_link.is_file():
        form = read(form_link)
        previous = read(Path(traces[-1]["path"])) if traces else read(run / "request.json")
        last_request = previous.get("request_sha256") or sha(run / "request.json")
        if (form["status"] != "awaiting_visual_verification" or form["entry"] != "CloudSellReviewedOnce"
                or form["recovery"]["source_request_sha256"] != last_request):
            raise ValueError("The supervised sale has no matching terminal source receipt")
        form_run = within(form["run"], root / "runs")
        for key, name in (("request_sha256","request.json"),("before_sha256","before.png"),("after_sha256","after.png")):
            if sha(form_run / name) != form[key]:
                raise ValueError("Single-form sale evidence changed")
        traces.append({"path": str(form_link), "sha256": sha(form_link), "status": form["status"]})
    return traces


def verify_cloud_sell(result, day, run, root):
    from endfield_extra_audit import png
    if not isinstance(result, dict) or (result.get("game_day"), result.get("phase"),
            result.get("controller")) != (day, "elastic-sell", "CloudWeb"):
        raise ValueError("Provide the same-day CloudWeb sell result for both regions")
    screens = result["screens"]
    for shot in result.get("supporting_evidence", {}).values():
        png(shot, root)
    form_link = run / "reviewed-form-sale.json"
    if form_link.is_file():
        submitted = read(form_link)["recovery"]["form"]
        fields = result["facts"][submitted["region"]]
        sale = {k: submitted[k] for k in ("item", "quantity", "unit_price", "price_band")}
        if (fields.get("sales") != [sale] or fields.get("balance_before") != submitted["balance"]
                or fields.get("stock_before") != submitted["stock"]
                or fields.get("stock_after") != submitted["stock"] - submitted["quantity"]):
            raise ValueError("Stock and result review must reconcile with the submitted confirmation form")
    if screens["valleyiv"]["sha256"] == screens["wuling"]["sha256"]:
        raise ValueError("Distinct Valley and Wuling screens required")
    for region in ("valleyiv", "wuling"):
        shot = screens[region]
        png(shot, root)
        if Path(shot["path"]).stat().st_mtime < (run / "before.png").stat().st_mtime:
            raise ValueError("Region evidence predates this sell task")
        row = result["facts"][region]
        numbers = [row.get(k) for k in ("balance_before", "balance_after", "quantity")]
        if any(type(v) is not int or v < 0 for v in numbers):
            raise ValueError("Review regional balances and actual sold quantity")
        before, after, quantity = numbers
        if row.get("outcome") == "traded":
            if quantity <= 0 or after <= before:
                raise ValueError("Sold goods must increase the regional ticket balance")
            from endfield_mxu_basic import daily_policy
            rules = daily_policy()["native"]["elastic-sell"]["pipeline_override"]
            params = rules["AutoSellExecute" + ("ValleyIV" if region == "valleyiv" else "Wuling") + "Main"]["custom_action_param"]
            limit = rules["AutoSellFriendsPricesExpectedBuySlide"]["attach"]["TargetQuantity"]
            sales = row.get("sales")
            if not isinstance(sales, list) or not sales:
                raise ValueError("List the actual item quantities and prices sold")
            proceeds = units = 0
            for sale in sales:
                count, price, band = (sale.get(k) for k in ("quantity", "unit_price", "price_band"))
                if (not sale.get("item") or type(count) is not int or not 0 < count <= limit
                        or band not in ("moderate", "large", "massive") or type(price) is not int
                        or price < params[band + "_price"]):
                    raise ValueError("Sold item, quantity or price does not match the reviewed policy")
                units += count
                proceeds += count * price
            if quantity != units or after - before != proceeds:
                raise ValueError("Regional quantity or sale proceeds do not reconcile")
        elif row.get("outcome") not in ("at_threshold", "no_eligible_goods", "quota_used") or quantity or after != before or row.get("sales"):
            raise ValueError("No-sale outcomes require zero sales and unchanged balance")


def cloud_extra(step):
    """Resolve a fixed workflow step to its independently reviewed transaction scope."""
    if step in ("credit-claim", "credit-review"):
        return step, None, None, 0
    if step.startswith("credit-"):
        card = re.fullmatch(r"credit-(Oroberyl|ArsenalTicket|Protoprism|TCreds)-([0-4])-slot([1-9]|1[0-4])", step)
        if card:
            return "credit-buy", None, card[1], int(card[2])
        _, unit, cycle = step.split("-")
        if unit == "refresh":
            return "credit-refresh", None, None, int(cycle)
        return "credit-buy", None, unit, int(cycle)
    if step.startswith("gift-regular-"):
        return "gifts", "valleyiv", step.removeprefix("gift-regular-"), REGULAR_GIFT
    if step.startswith("gift-"):
        return "gifts", "valleyiv", step.removeprefix("gift-"), 0
    if step.startswith("tail-"):
        return "tail", step.removeprefix("tail-"), None, 0
    if step.startswith("recycle-"):
        return "recycle", step.removeprefix("recycle-"), None, 0
    return None


def completed_depots(image):
    from daily_vision import Frame
    from endfield_coverage import transfers
    from endfield_valley_transfer import NODES, WULING
    from endfield_cloud_regions import parse_ticket_display
    panel = Frame(image.read_bytes(),"endfield")
    orders = transfers(panel)["orders"]
    wallet = panel.one(r"[\d,]+万?/[\d,]+万?",(1050,0,1260,56)).text
    if parse_ticket_display("wuling",wallet)["cap"]!=56000000:
        raise ValueError("Check the Wuling entry to the shared order list")
    if set(orders) != set(NODES | WULING):
        raise ValueError("Need exactly five completed deliveries")
    panel.read((1133,652,1204,685),r"一键领取",scales=(3,4))
    result = []
    for node, value in orders.items():
        if value["state"] != "已完成":
            raise ValueError("An order has not been delivered")
        depot = (NODES | WULING)[node]
        y = panel.one(r"\("+depot+r"\)",(550,171,780,638)).center[1]
        expiry = panel.one(r"\d+天\d+小时后奖励过期",(782,y+12,1008,y+45),.90)
        result.append(dict(order_reference=node,state="claimable",expiry_text=expiry.text))
    return result


def posted_tail_proof(root, today, prior, review, image):
    """A newly delivered order is distinct from an earlier empty observation."""
    from endfield_cloud import attempt_file, definition
    from endfield_cloud_audit import checked_step
    from endfield_cloud_vision import node_frames
    from endfield_extra_audit import sha, within
    from endfield_valley_transfer import path, read_record
    from maa_source import PINS
    if (review.get("screen") != "transferred_orders" or review.get("region") != "wuling"
            or len(review.get("orders",[]))!=5 or any(o.get("state")!="claimable" for o in review["orders"])):
        raise ValueError("Review the newly completed shared order list")
    moment = dt.datetime.fromisoformat(today+"T12:00:00+08:00")
    originals = {}
    for area in ("valleyiv","wuling"):
        key = "tail-"+area
        first = attempt_file(root,today,key)
        row = definition(first)
        if (row["status"]!="observed" or row["extra"]["outcome"]!="nothing_claimable"
                or row["extra"]["review"]["orders"] or checked_step(root,today,key,receipt=first)!="verified"):
            raise ValueError("First observation must be empty in both regions")
        originals[key]=first
    if originals["tail-wuling"] not in prior:
        raise ValueError("Original empty observation missing")
    # A terminal field run cannot have claimed any orders. Keep its failures.
    for other in prior:
        if other == originals["tail-wuling"]:
            continue
        data = definition(other)
        if (data.get("step")!="auto-collect" or data.get("status")!="failed"
                or data.get("game_day")!=today or data.get("controller")!="CloudWeb"
                or data.get("commit")!=PINS["endfield"][2] or data.get("entry")!="AutoCollectResetFailures"):
            raise ValueError("Unresolved work before tail claim")
        run = within(data["run"],root/"runs")
        if (not data.get("node_traces",{}).get("auto-collect-nodes.jsonl")
                or any(data[k]!=sha(run/f) for k,f in (("before_sha256","before.png"),
                       ("after_sha256","after.png"),("request_sha256","request.json")))):
            raise ValueError("Incomplete collection evidence")
        node_frames(run,data,"auto-collect-nodes.jsonl",{"AutoCollectFinish"})
    rows = completed_depots(image)
    if rows != review["orders"]:
        raise ValueError("Wrong completed order references")
    latest_empty = max(p.stat().st_mtime for p in originals.values())
    for node in (o["order_reference"] for o in rows):
        name = "transfer-"+node
        target = path(root,node,moment)
        if (checked_step(root,today,name)!="verified" or
                read_record(target,node,moment)["status"]!="manual_transferred_pending"
                or not latest_empty <= target.stat().st_mtime <= image.stat().st_mtime):
            raise ValueError("Only this day's five subsequent posts may be settled")
        originals[name] = target
    return {name:sha(p) for name,p in originals.items()}


def posted_tail_result(root, run, report):
    from daily_vision import Frame
    from endfield_cloud import attempt_file
    from endfield_cloud_vision import node_frames, tail
    from endfield_coverage import transfers
    from endfield_extra_audit import sha
    day = report["game_day"]
    review = report["extra"]["review"]
    first = attempt_file(root,day,"tail-wuling")
    if (report["step"]!="tail-wuling" or report["entry"]!="DotTailStart"
            or report["recovery"]["posted_orders"] != posted_tail_proof(root,day,[first],review,run/"before.png")
            or not report["node_traces"].get("tail-nodes.jsonl")):
        raise ValueError("Review the newly delivered orders and their original evidence")
    clicks = node_frames(run,report,"tail-nodes.jsonl",{"ClaimDeliveryJobsClaimButton"})
    if len(clicks)!=1 or transfers(Frame((run/"after.png").read_bytes(),"endfield"))["orders"]:
        raise ValueError("Check the single claim and empty result list")
    return dict(outcome="claimed", evidence_sha256=sha(run/"after.png"),
                received_orders=[o["order_reference"] for o in review["orders"]],
                amounts=tail(report,run))


def cloud_extra_request(step, review):
    phase, region, unit, cycle = cloud_extra(step)
    if phase == "gifts" and cycle == REGULAR_GIFT:
        empty = (review.get("screen") == "cultural_shelf" and review.get("outcome") == "sold_out"
                 and type(review.get("stock")) is int and review["stock"] == 0
                 and review.get("title") in policy()["gifts"][unit] and review.get("unit_price") == 30000
                 and review.get("discount") is None and review.get("full_price_reviewed") is True)
        if (review.get("cycle") != REGULAR_GIFT or (review.get("screen") != "purchase_dialog" and not empty)
                or review.get("outcome") == "not_discounted"):
            raise ValueError("Use an independently reviewed regular-price cultural dialog")
    args = (phase, region, unit, cycle, None, review)
    plan = make_plan(*args) if phase == "tail" else mxu_extra_plan(*args, cloud=True)
    if not plan["tasks"]:
        return plan, None, {}
    task = plan["tasks"][0]
    # The base contains PC hotkeys. CloudWeb supplies its own controller bindings.
    parts = json.loads(task["pipeline_override"])[len(policy()["base"]):]
    overrides = {}
    for part in parts:
        overrides.update(part)
    if phase == "gifts" and review.get("screen") == "purchase_dialog" and not review.get("outcome"):
        regular = cycle == REGULAR_GIFT
        off = 0 if regular else gift_discount(review["discount"])
        if off != 80:
            from endfield_daily_scope import enabled
            if not enabled("all_cultural"):
                raise ValueError("Expanded cultural purchases require private CloudWeb opt-in")
            if not regular and review.get("original_unit_price") != 30000:
                raise ValueError("Verify the cultural offer against its base price")
        if (review.get("exact_product_dialog_reviewed") is not True
                or not review.get("quantity") or review["quantity"] != gift_quantity(review, policy()["limits"])):
            raise ValueError("Review an exact Valley gift offer and all affordable stock")
        # Start with recognition, never execute a confirmation as an unguarded entry action.
        confirm = "AutoStockStapleQuantityControlConfirmBuy"
        def ocr(roi, expected):
            return {"recognition":"OCR","roi":roi,"expected":["^"+expected+"$"]}
        checks = overrides[confirm]["recognition"]["param"]
        if regular:
            checks["all_of"].append(ocr([1028,227,69,39], str(review["unit_price"])))
        else:
            checks["all_of"].extend([ocr([1031,228,66,39], rf"[-−－]{off}[%％]"),
                                     ocr([972,227,57,38], str(review["unit_price"]))])
        checks["all_of"].extend(["AutoStockStapleQuantityControl",
            ocr([1084,9,116,39], str(review["balance"])),
            ocr([460,227,73,39], r"库存\s*"+str(review["stock"])),
            ocr([970,562,93,45],"确认购买")])
        entry = "DotReviewedGiftDialog"
        overrides[entry] = {"next":[confirm],"timeout":4500,"on_error":[]}
        overrides[confirm]["on_error"] = []
        return plan,entry,overrides
    if (phase == "credit-buy" and unit in {"Protoprism","TCreds"} and not review.get("outcome")
            and review.get("screen") != "shelf"):
        raise ValueError("Discounted CloudWeb offer requires a reviewed exact shelf card")
    if phase == "credit-buy" and review.get("screen") == "shelf":
        # Choose the verified card interior, not a bottom label or a neighboring tile.
        # Match its exact title in the reviewed card and, for prisms, the local badge.
        from endfield_cloud_shopping import shelf_patch
        overrides.update(shelf_patch(unit, review, overrides))
    return plan, task["entry"], overrides


def checked_manifest():
    manifest = local_versions()
    for name, sha in policy()["resource_hashes"].items():
        if digest(APP/name) != sha: raise ValueError("Extra upstream resource changed: "+name)
    return manifest

def execution_enabled():
    # Source checkout uses explicit --execute. Portable checkout also requires local opt-in.
    if (Path(__file__).parent/"project_paths.py").exists():
        from project_paths import require_execution
        require_execution("endfield")

def new_record(plan, review, run, cost):
    return {"schema":"endfield-extras-v1","game":"endfield","game_day":plan["game_day"],
        "maa_version":VERSION,"framework_version":FRAMEWORK,
        **{k:plan[k] for k in ("phase","region","unit","cycle","scope","instance","policy_sha256")},
        "run_dir":str(run),"reserved_cost":cost,"review":review,"status":"submitting",
        "verified":False,"submission_attempted":False,"created_at":now(),
        "tail_payment_scope":"observed claimable rewards only; not all orders settled" if plan["phase"]=="tail" else None}

def execute(plan, review, api=request, root=ROOT):
    if plan.get("phase") == "delivery" and plan.get("region") == "valleyiv":
        raise ValueError("Valley delivery automatic submission is disabled; use endfield_valley_transfer.py supervision. Existing quotes must never be repacked.")
    execution_enabled()
    if plan != make_plan(plan["phase"],plan["region"],plan["unit"],plan["cycle"],plan["instance"],review):
        raise ValueError("Plan differs from canonical policy")
    if review.get("outcome") in NO_ACTION or not plan["tasks"]: raise ValueError("Use observation, not execution")
    check_stop(); manifest = checked_manifest()
    with exclusive_lock(Path(root)/"state/pipeline.lock"):
        check_stop(); target = attempted(plan,root); cost = preflight_budget(plan,review,root)
        live_versions(api); states = idle_states(api); instance = plan["instance"]
        if not all(states.get(instance,{}).get(k) for k in ("connected","resource_loaded")):
            raise ValueError("Bootstrap/login must be reviewed")
        run = Path(root)/"runs"/("endfield-additions-"+time.strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:8])
        run.mkdir(parents=True)
        atomic_json(run/"request.json",plan); atomic_json(run/"review.json",review)
        r = new_record(plan,review,run,cost)
        if plan["phase"]=="delivery":
            r["warehouse"]={"region":plan["region"],"depot":plan["unit"],
                "order_reference":review["order_reference"],"before_state":review["order_state"],
                "state":"not_submitted","tail_payment_received":False}
        r.update(request_sha256=digest(run/"request.json"),review_sha256=digest(run/"review.json"))
        def save():
            atomic_json(run/"summary.json",r)
            if target.exists(): atomic_json(target,{"status":r["status"],"game_day":plan["game_day"],
                "run_dir":str(run),"summary_sha256":digest(run/"summary.json")})
        offset = log_position()
        try:
            r["before"] = capture(instance,run/"before.png",api,required=True)
            if (r["before"]["width"],r["before"]["height"]) != (1280,720): raise ValueError("Wrong capture size")
            check_stop()
            # Reserve before sending, including ambiguous transport errors.
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open("x",encoding="utf8") as f: json.dump({"status":"submitting","run_dir":str(run)},f)
            r["submission_attempted"] = True
            if "warehouse" in r:r["warehouse"]["state"]="submission_unknown"
            save()
            r["response"] = api("/maa/instances/"+instance+"/tasks/start",task_body(plan["tasks"],manifest))
            r["status"] = "running"; save(); deadline = time.monotonic()+600
            while True:
                check_stop()
                if time.monotonic() > deadline: raise TimeoutError("Extra timeout; do not retry")
                time.sleep(2); r["state"] = api("/maa/state")["instances"][instance]; save()
                if not r["state"].get("is_running"): break
            r["after"] = capture(instance,run/"after.png",api,required=True)
            r["safety_errors"] = safety_errors(collect_log(offset,run/"go-service.log"))
            r["automation_succeeded"] = state_success(r["state"],plan["tasks"],r["response"]) and not r["safety_errors"]
            r["status"] = "awaiting_visual_verification" if r["automation_succeeded"] else "failed"
            if "warehouse" in r:r["warehouse"]["state"]="awaiting_visual_review" if r["automation_succeeded"] else "interrupted_unknown"
            save(); return r,0 if r["automation_succeeded"] else 2
        except Exception as e:
            r.update(status="failed",error=str(e),automation_succeeded=False)
            if r["submission_attempted"]:
                try: api("/maa/instances/"+instance+"/tasks/stop",{})
                except Exception as stop: r["stop_error"] = str(stop)
            if r["submission_attempted"]:
                try:r["after"]=capture(instance,run/"failure.png",api)
                except Exception as err:r["capture_error"]=str(err)
                try:r["safety_errors"]=safety_errors(collect_log(offset,run/"go-service.log"))
                except Exception as err:r["log_error"]=str(err)
            if "warehouse" in r:
                r["warehouse"]["state"]="interrupted_unknown" if r["submission_attempted"] else "not_submitted"
                r["recovery"]={"requires_current_order_inspection":True,"retry_permitted":False,
                    "note":"Inspect exact depot/order and partially filled cargo; never restart packing automatically"}
            save(); return r,2

def observe(plan, review, root=ROOT, *, mxu=False):
    if review.get("outcome") not in NO_ACTION: raise ValueError("Observation cannot assert a new purchase/refresh")
    if plan["game_day"] != day(): raise ValueError("Stale plan")
    with exclusive_lock(Path(root)/"state/pipeline.lock"):
        target=attempted(plan,root); cost=preflight_budget(plan,review,root)
        run=Path(root)/"runs"/("endfield-additions-observed-"+uuid.uuid4().hex)
        run.mkdir(parents=True); atomic_json(run/"request.json",plan); atomic_json(run/"review.json",review)
        r=new_record(plan,review,run,cost)
        if mxu:
            from endfield_mxu_basic import VERSION as mxu_version, FRAMEWORK as mxu_framework
            r.update(schema="endfield-extras-mxu-v1", maa_version=mxu_version, framework_version=mxu_framework)
        r.update(status="verified",verified=True,observation_only=True,outcome=review["outcome"],
            request_sha256=digest(run/"request.json"),review_sha256=digest(run/"review.json"),
            verification_evidence=review["evidence"],verified_at=now())
        atomic_json(run/"summary.json",r);target.parent.mkdir(parents=True,exist_ok=True)
        with target.open("x",encoding="utf8") as f:json.dump({"status":"verified","game_day":plan["game_day"],
            "run_dir":str(run),"summary_sha256":digest(run/"summary.json")},f)
        return r

def verify(summary, outcome, png, root=ROOT, *, result_review=None):
    p=Path(summary).resolve();p.relative_to(Path(root).resolve()/"runs")
    r=read(p); plan=read(p.parent/"request.json"); target=ledger_path(plan,root)
    with exclusive_lock(Path(root)/"state/pipeline.lock"):
        if r["game_day"]!=day() or r["status"]!="awaiting_visual_verification" or not r.get("automation_succeeded"):
            raise ValueError("Only current safely completed attempt can be verified")
        if outcome not in OUTCOMES[r["phase"]]: raise ValueError("Wrong phase outcome")
        if digest(p.parent/"request.json")!=r["request_sha256"] or digest(p.parent/"review.json")!=r["review_sha256"]:
            raise ValueError("Changed request/review")
        bound=read(target)
        if Path(bound["run_dir"]).resolve()!=p.parent or bound["summary_sha256"]!=digest(p):
            raise ValueError("Ledger/summary mismatch")
        if not state_success(r["state"],plan["tasks"],r["response"]) or r.get("safety_errors"):
            raise ValueError("Task evidence mismatch")
        ev=evidence(png,fresh=True,root=root)
        if r.get("schema") == "endfield-extras-mxu-v1":
            verify_mxu_effect(r, outcome, result_review, ev)
            r["result_review"] = result_review
        r.update(status="verified",verified=True,outcome=outcome,verification_evidence=ev,verified_at=now())
        if r["phase"]=="delivery":
            r["tail_payment_received"]=False
            r["warehouse"]["state"]=outcome
            r["followup"]="Check my transferred jobs next day; pending acceptance/delivery is not paid"
        atomic_json(p,r)
        atomic_json(target,{"status":"verified","game_day":r["game_day"],"run_dir":str(p.parent),"summary_sha256":digest(p)})
        return r

def verify_mxu_effect(record, outcome, result, evidence_after):
    if not isinstance(result, dict) or result.get("visually_confirmed") is not True:
        raise ValueError("Require a reviewed result, including the actual balance")
    if result.get("evidence_sha256") != evidence_after["sha256"]:
        raise ValueError("Result review refers to a different screen")
    if record["phase"] == "recycle":
        if (outcome != "collected"
                or result.get("region_screen_reviewed") != record["region"]
                or result.get("gathering_reminders_reviewed") is not True
                or result.get("recycle_available") is not False):
            raise ValueError("Verify the same region's gathering reminders and no remaining collectible station")
        if result.get("reward_received_reviewed") is not True:
            raise ValueError("A successful callback or empty list alone does not prove collection")
        return
    before = record["review"]
    balance = result.get("balance_after")
    if type(balance) is not int or balance < 0 or type(before.get("balance")) is not int:
        raise ValueError("Actual balances required")
    if outcome == "claimed":
        awarded = result.get("awarded")
        if type(awarded) is not int or awarded <= 0 or balance != before["balance"] + awarded:
            raise ValueError("Claim amount does not reconcile")
    elif outcome in ("purchased", "refreshed"):
        if balance != before["balance"] - record["reserved_cost"]:
            raise ValueError("Sale or refresh balance delta mismatch")
        if outcome == "purchased" and result.get("unit") != record["unit"]:
            raise ValueError("Purchased item does not match its scope")
        if record["phase"] == "gifts" and (type(result.get("quantity_received")) is not int
                or result["quantity_received"] != before["quantity"]):
            raise ValueError("Actual gift quantity does not match the review")
        if outcome == "refreshed" and result.get("remaining") != 3-record["cycle"]:
            raise ValueError("Verify the new shelf and its remaining refreshes")
    else:
        raise ValueError("Use an observation for a no-action outcome")

def main(argv=None):
    from project_paths import add_native_transport_argument, require_native_pc
    p=argparse.ArgumentParser()
    add_native_transport_argument(p)
    p.add_argument("--phase",choices=PHASES);p.add_argument("--region",choices=["valleyiv","wuling"])
    p.add_argument("--unit");p.add_argument("--cycle",type=int,default=0);p.add_argument("--instance")
    p.add_argument("--review");p.add_argument("--execute",action="store_true");p.add_argument("--observe",action="store_true")
    p.add_argument("--gift-shelf",type=Path,help="Plan all offers from a reviewed Valley shelf without game input")
    p.add_argument("--status",action="store_true");p.add_argument("--verify");p.add_argument("--outcome");p.add_argument("--evidence")
    p.add_argument("--mxu", action="store_true", help="Use the separately reviewed v3.3.0 PC adapter for gifts/credit/recycle")
    p.add_argument("--runtime", type=Path); p.add_argument("--app", type=Path)
    p.add_argument("--hwnd", type=int); p.add_argument("--game-pid", type=int); p.add_argument("--maa-pid", type=int)
    a=p.parse_args(argv)
    try:
        root = a.runtime.resolve(strict=True) if a.runtime else ROOT
        if a.runtime and not a.mxu:
            raise ValueError("--runtime belongs to --mxu; otherwise use MAA_RUNTIME_ROOT")
        if a.execute:
            require_native_pc("endfield",a.transport)
        if a.gift_shelf:
            if a.execute or a.verify or a.observe: raise ValueError("--gift-shelf is read-only")
            result=gift_shelf(read(a.gift_shelf))
        elif a.status:
            from endfield_extra_audit import audit
            result=audit(root,day())
        elif a.verify:
            if a.execute or a.observe: raise ValueError("Verification never executes")
            result=verify(a.verify,a.outcome,a.evidence,root,result_review=read(a.review) if a.review else None)
        else:
            rev=read(a.review) if a.review else {}
            if a.phase=="gifts" and rev and not rev.get("outcome") and "quantity" not in rev:
                rev["quantity"] = gift_quantity(rev,policy()["limits"])
            build = mxu_extra_plan if a.mxu else make_plan
            plan=build(a.phase,a.region,a.unit,a.cycle,a.instance,rev)
            if a.execute and a.observe: raise ValueError("Choose execute or observe")
            if a.mxu and a.execute:
                import endfield_mxu_basic as mxu
                if not all((a.app, a.hwnd, a.game_pid, a.maa_pid, a.review)) or rev.get("outcome") in NO_ACTION:
                    raise ValueError("Require live app, window, process IDs and a current actionable review")
                a.runtime = root
                a.home_evidence = Path(rev["evidence"]["path"])
                result = mxu.run(a, extra=plan, review=rev)
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0 if result["automation_succeeded"] else 2
            if a.execute:
                result,code=execute(plan,rev);print(json.dumps(result,ensure_ascii=False,indent=2));return code
            result=observe(plan,rev,root,mxu=a.mxu) if a.observe else plan
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0
    except Exception as e:
        print(json.dumps({"status":"blocked","error":str(e),"no_replay":True},ensure_ascii=False));return 2
if __name__=="__main__":raise SystemExit(main())
