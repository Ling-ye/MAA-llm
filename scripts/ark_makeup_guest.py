"""Fixed, reviewed Arknights navigation and new reward collection for a claimed makeup."""
import argparse
import json
from pathlib import Path
import re
import time

from daily_vision import Frame
from project_paths import install_path, require_execution, runtime_root
from runner import game_day, game_lock
from supervised_evidence import contained, need, save, seal, sha, stamp
from mumu_guest import Guest,config,load,proof,record_frame,stop,utcnow
from scheduled_makeup import digest,paths,original_entry,active_original

TEMPLATES={
    "return":("ReturnButton/Return.png","97046a424ed209bda8311c7faac8000bf2b4a5fc48ef8578e434db6b21b76d46"),
    "return-white":("ReturnButton/Return-White.png","dd35400fea62bdd232836ea625723223bf8646ec2e0183cdef4ca5865e9e65df"),
    "collect":("Award/ReceiveAward.png","f5efc6c2ee696d9df95787e4585ef3927fd39b1b57d33735cfd791990c2e9422"),
}
ACTIONS=("mission","base","mail","back","daily-tab","weekly-tab","task-scroll-down","task-scroll-up","daily-collect","close-reward")


def template_match(frame,name,roi):
    import cv2
    import numpy as np
    path,checksum=TEMPLATES[name]
    raw=(install_path("arknights")/"resource/template"/path).read_bytes()
    need(sha(raw)==checksum,"Pinned MAA template changed")
    image=cv2.imdecode(np.frombuffer(raw,dtype=np.uint8),cv2.IMREAD_COLOR)
    x,y,r,b=roi
    search=np.asarray(frame.image.crop(roi))[:,:,::-1].copy()
    match=cv2.matchTemplate(search,image,cv2.TM_CCOEFF_NORMED)
    _,score,_,loc=cv2.minMaxLoc(match)
    need(score>=.90,"Pinned MAA control not recognized")
    return (x+loc[0]+image.shape[1]//2,y+loc[1]+image.shape[0]//2)


def home(frame):
    for pattern,region in ((r"(?i)terminal",(850,70,1244,205)),(r"(?i)operator",(975,288,1266,415)),
                           (r"(?i)mission",(760,570,930,665)),(r"(?i)base",(995,575,1155,675))):
        frame.one(pattern,region)


def task_page(frame,daily=False,overlay=False):
    import numpy as np
    for label,region in (("日常任务",(470,10,670,65)),("周常任务",(680,10,870,65)),
                         ("主线任务",(870,10,1070,65)),("特勤任务",(1080,10,1275,65))):
        frame.one(label,region)
    is_overlay=bool(frame.find(r"报酬已领取",(580,260,1000,540),threshold=.90))
    need(is_overlay==overlay,"Reward overlay requires its exact dismiss action")
    if daily:
        a=np.asarray(frame.image.crop((480,14,500,55))).mean()
        b=np.asarray(frame.image.crop((685,14,705,55))).mean()
        need(a<100 and b>150,"Daily tab not selected")


def resolve(frame,action):
    frame.reject_prompt()
    if action in ("mission","base","mail"):
        home(frame)
        if action=="mission": return (850,610)
        if action=="base": return (1100,635)
        # Header envelope position is stable only on the reviewed homepage.
        # Check its white envelope against its actual icon footprint, not a badge.
        import numpy as np
        p=np.asarray(frame.image.crop((169,22,219,60)))
        need((p.min(axis=2)>220).mean()>.60,"Home envelope not recognized")
        return (194,40)
    if action=="back":
        need(not frame.find(r"报酬已领取",(580,260,1000,540),threshold=.90),"Dismiss the reviewed reward overlay first")
        for marker in ("return","return-white"):
            try:return template_match(frame,marker,(0,0,180,80))
            except (ValueError,RuntimeError):pass
        raise ValueError("No reviewed MAA return control")
    if action=="close-reward":
        task_page(frame,daily=True,overlay=True)
        return (630,660)  # pinned MAA CloseTaskAward, not a new claim
    task_page(frame,daily=action in ("daily-collect","task-scroll-down","task-scroll-up"))
    if action=="daily-tab": return (596,34)
    if action=="weekly-tab": return (796,34)
    if action=="task-scroll-down": return (1120,645,1120,245,420)
    if action=="task-scroll-up": return (1120,245,1120,645,420)
    if action=="daily-collect":
        label=frame.one("收集全部",(950,50,1280,200))
        point=template_match(frame,"collect",(950,50,1280,200))
        need(abs(point[1]-label.center[1])<28 and abs(point[0]-label.center[0])<100,
             "Daily reward OCR and native template disagree")
        return point
    raise ValueError("Unknown reviewed navigation")


def authorization(root,day):
    source_path,makeup_path=paths(root,day)
    source=load(source_path); makeup=load(makeup_path)
    entry=original_entry(source,"arknights",day)
    row=makeup["records"]["arknights"]
    need(not active_original(source) and makeup["game_day"]==day and row["status"]=="claimed"
         and row["original_sha"]==digest(entry) and row.get("launch",{}).get("status") in
         ("returned_unverified","unknown_no_replay"),"No claimed dedicated Arknights makeup launch")
    return row


def act(guest,ref,action,reviewed,*,authorize=require_execution,capture=None,inventory=None):
    root=guest.root
    need(reviewed and guest.game=="arknights" and guest.cfg["vm_index"]==0,"Review full current dedicated frame")
    authorize("arknights")
    from scheduled_daily import inventories,target_inventory
    observe=inventory or inventories
    with game_lock(root,"arknights"):
        stop(root); day=game_day(); grant=authorization(root,day)
        host=observe()
        need(not any(r["game"]=="worker" or r["name"]=="maa" for r in host)
             and not any(target_inventory(g,host) for g in ("gf2","endfield","azur")),"Other game/controller active")
        old=proof(root,ref,"arknights",guest.cfg,utcnow())
        need("navigation_anchor" not in old and stamp(old["captured_at"])>=stamp(grant["claimed_at"]),"Fresh full makeup probe required")
        raw=contained(root,old["frame"]["path"]).read_bytes()
        original=resolve(Frame(raw,"arknights"),action)
        caps=capture or guest.capture
        who,pixels,seen,size=caps()
        current=resolve(Frame(pixels,"arknights"),action)
        need(who==old["identity"] and current==original and game_day(seen)==day,
             "Guest or control changed; review the new frame")
        folder=root/"state/ark-makeup-guest"/day
        folder.mkdir(parents=True,exist_ok=True)
        for existing in folder.glob("*.json"):
            prior=load(existing)
            need(prior==seal(prior) and prior.get("status")=="captured_unverified",
                 "Previous makeup gesture is unresolved; inspect rather than replay")
        # A reward claim is once for this makeup; uncertain response never re-arms it.
        key=("daily-collect" if action=="daily-collect" else "nav-"+old["integrity_sha256"])
        latch=folder/(key+".json")
        if action=="daily-collect":
            need(not latch.exists(),"Daily makeup collect already attempted; inspect instead")
        pre=record_frame(root,(who,pixels,seen,size))
        row={"status":"reserved_no_replay","game_day":day,"action":action,"identity":who,
             "old_probe":old["integrity_sha256"],"before_probe":pre["probe"],"request":grant["request"],
             "point":current,"submitted_at":utcnow().isoformat()}
        stop(root); need(guest.identity()==who and game_day()==day,"Guest changed before input")
        save(latch,row,exclusive=True)
        try:
            coords=[int(k*1.5) for k in current[:4]]
            if len(current)==5:
                guest.adb("shell","input","swipe",*map(str,coords+[current[4]]))
            else: guest.adb("shell","input","tap",*map(str,coords))
            time.sleep(2)
            after=caps()
            need(after[0]==who,"Guest identity changed after input")
            result=record_frame(root,after)
            save(latch,{**row,"status":"captured_unverified","after_probe":result["probe"]})
            return {**result,"status":"captured_unverified","action":action,"game_action_performed":True}
        except Exception as exc:
            return {"status":"unknown_no_replay","action":action,"reason":str(exc),"game_action_performed":None}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=ACTIONS)
    p.add_argument("--probe-proof",required=True)
    p.add_argument("--reviewed-frame",action="store_true")
    p.add_argument("--execute",action="store_true")
    a=p.parse_args(argv)
    try:
        need(a.execute,"Explicit supervised execution required")
        result=act(Guest(runtime_root(),"arknights",config("arknights")),a.probe_proof,a.action,a.reviewed_frame)
        print(json.dumps(result,ensure_ascii=False));return 0 if result["status"]=="captured_unverified" else 2
    except (OSError,ValueError,RuntimeError,KeyError,TypeError) as exc:
        print(json.dumps({"status":"blocked","reason":str(exc),"game_action_performed":False},ensure_ascii=False));return 2


if __name__=="__main__":raise SystemExit(main())
