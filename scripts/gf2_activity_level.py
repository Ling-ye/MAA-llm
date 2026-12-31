"""Finish a submitted daily chest when a commander level-up covers the reward."""
import argparse
import json
import time

import mumu_guest as mg
from daily_vision import Frame, guest_frame
from gf2_native import ROOT_NODES, cycle_game_day, phase_path
from maa_source import PINS, verify
from project_paths import require_execution, runtime_root
from runner import game_day, game_lock
from supervised_evidence import Blocked, contained, need, save, seal, sha, stamp, verify_record_evidence


PHASE="daily-rewards"
STATUS="activity_verified_after_level"


def read_chests(frame, claimed):
    import numpy as np
    frame.reject_prompt()
    frame.one("每日订单",(475,0,782,87))
    frame.one("日活跃度报酬",(11,82,353,154))
    points=int(frame.one(r"\d+/80",(137,137,334,216)).text.split("/")[0])
    need(points>=80,"Activity below 80")
    frame.one("已全部领取" if claimed else "领取全部",(28,270,388,337))
    r,g,b=np.asarray(frame.image,dtype=int).transpose(2,0,1)
    for tier,x in zip((20,40,60,80),(68,149,229,309)):
        frame.one(str(tier),(x-23,212,x+24,248))
        orange=((r>187)&(g>56)&(g<166)&(b<135))[245:274,x-13:x+14]
        white=((r>225)&(g>216)&(b>208))[251:269,x-10:x+11]
        if claimed:
            need(305<=orange.sum()<=412 and 50<=white.sum()<=106,"Missing individual activity check")
    return points


def read_level(frame, expected):
    frame.reject_prompt()
    frame.one("指挥官等级提升",(462,394,852,493))
    frame.one("情报拼图[+]30",(479,499,828,614))
    frame.one(str(expected),(480,182,815,393))
    need(not frame.find("确认|领取|购买|领取全部|取消"),"Unexpected level-up control")


def continued_reward(prize, frame, level):
    import numpy as np
    frame.reject_prompt()
    frame.one("获得道具",(427,38,880,174))
    frame.one(f"Lv[.]{level+1}",(297,151,543,237))
    frame.one("[+]300",(769,164,954,239))
    close=frame.one("点击空白处关闭",(428,558,872,695))
    # The originally captured loot can be mid-fade. Match all five cards separately.
    for x in (399,519,639,759,879):
        box=(x-43,319,x+43,403)
        a,b=[np.asarray(im.image.crop(box),dtype=float).ravel() for im in (prize,frame)]
        need(a.std()>15 and b.std()>15 and np.corrcoef(a,b)[0,1]>.79,
             "Different daily reward after level-up")
    return close.center


def validate_original(root,path,row):
    day=path.parent.name
    entry,close=ROOT_NODES[PHASE][1]
    events=[name for job,name in row["events"] if type(job) is int and job>0]
    need(row==seal(row) and row["status"]=="effect_unverified" and row["phase"]==PHASE
         and row["game_day"]==day and row["source_commit"]==PINS["gf2"][2]
         and row["do_not_retry"] is True and row["before"]["state"]=="ready"
         and len(events)==len(row["events"]) and events.count("DotGF2Scope0")==1
         and events.count(entry)==1 and events.count(close)<=1
         and events.index("DotGF2Scope0")<events.index(entry)
         and (close not in events or events.index(close)>events.index(entry))
         and all(name in ("DotGF2Scope0","DotGF2ReadOnly","DotGF2CloseReward",entry,close)
                 for name in events),"Need one unresolved native activity claim")
    shots=[row["before_image"],row["result_image"]]
    need(all(contained(root,s["path"]).parent==path.with_name(path.stem+"-evidence")
             and game_day(stamp(s["captured_at"]))==day
             and cycle_game_day(stamp(s["captured_at"]))==row["activity_cycle"] for s in shots)
         and stamp(shots[0]["captured_at"])<stamp(shots[1]["captured_at"])
         and shots[0]["sha256"]!=shots[1]["sha256"],"Invalid original frame sequence")
    verify_record_evidence(root,shots)


def resolution(root,path,row):
    proof=path.with_suffix(".level")
    if not proof.is_file():
        return None
    data=mg.load(proof)
    validate_original(root,path,row)
    need(data==seal(data) and data["original"]==row["integrity_sha256"]
         and data["guest"]==row["guest"] and data["status"]==STATUS
         and data["activity"]==row["before"]["activity"]>=80 and data["claimed_tiers"]==[20,40,60,80]
         and data["commander_after"]==data["commander_before"]+1 and data["stamina_gain"]==30,
         "Invalid commander upgrade settlement")
    verify_record_evidence(root,data)
    need(("continued" in data)==("loot_close" in data)==path.with_suffix(".loot-dismiss").exists(),
         "Missing continued reward evidence")
    for note,suffix,role,shot in (("dismissal",".level-dismiss","level","level"),
                                 ("loot_close",".loot-dismiss","reward","continued")):
        if note not in data:
            need(note=="loot_close","Missing level evidence")
            continue
        ref=contained(root,data[note]["path"])
        latch=mg.load(ref)
        need(ref==path.with_suffix(suffix) and latch==seal(latch) and latch["status"]=="reserved_no_replay"
             and latch["original"]==row["integrity_sha256"] and latch[role]==data[shot],
             "Mismatched level or reward acknowledgement")
    last=stamp(row["result_image"]["captured_at"])
    for k in ("level","continued","after"):
        if k not in data:
            continue
        evidence=data[k]
        ref=contained(root,evidence["probe"])
        doc=mg.load(ref)
        at=stamp(evidence["captured_at"])
        need(ref.parent==contained(root,"evidence/guest") and doc==seal(doc)
             and doc["identity"]==row["guest"] and doc["frame"]==evidence["frame"]
             and stamp(doc["captured_at"])==at and at>last and game_day(at)==row["game_day"]
             and cycle_game_day(at)==row["activity_cycle"],"Invalid level-up frame sequence")
        last=at
    return data


def complete(root,ref, *, native=None):
    require_execution("gf2")
    verify("gf2")
    guest=mg.Guest(root,"gf2",mg.config("gf2"))
    with game_lock(root,"gf2"):
        now=mg.utcnow()
        path=phase_path(root,PHASE,now)
        row=mg.load(path)
        validate_original(root,path,row)
        need(not path.with_suffix(".level").exists(),"Already resolved")
        mg.stop(root)
        if native is not None:
            need(ref is None and seal(native)==row and guest.identity()==row["guest"]
                 and not path.with_suffix(".level-dismiss").exists(),"Inspect the original upgrade first")
            current=guest.capture()
            need(current[0]==row["guest"],"Different activity session")
            ref=mg.record_frame(root,current)["probe"]
        frames=[Frame(contained(root,row[k]["path"]).read_bytes(),"gf2",native_gf2=True)
                for k in ("before_image","result_image")]
        score=read_chests(frames[0],False)
        need(score==row["before"]["activity"],"Changed activity")
        prize=frames[1]
        prize.one("获得道具",(427,38,880,174))
        prize.one("点击空白处关闭",(428,558,872,695))
        prize.one("[+]300",(769,164,954,239))
        level=int(prize.one(r"Lv[.]\d+",(297,151,543,237)).text.split(".")[1])
        doc,reviewed=guest_frame(root,ref,"gf2",mg.utcnow())
        def check():
            mg.stop(root)
            need(guest.identity()==doc["identity"]==row["guest"] and game_day()==row["game_day"]
                 and cycle_game_day()==row["activity_cycle"] and row==mg.load(path),
                 "Different guest, original receipt or day")
        check()
        need(doc["frame"]["raw_size"]==[1920,1080]
             and 0<(stamp(doc["captured_at"])-stamp(row["result_image"]["captured_at"])).total_seconds()<900,
             "Not the current upgrade")
        latch=path.with_suffix(".level-dismiss")
        if not latch.exists():
            read_level(reviewed,level+1)
            current=guest.capture()
            read_level(Frame(current[1],"gf2"),level+1)
            check()
            need(current[0]==row["guest"] and 0<=(mg.utcnow()-current[2]).total_seconds()<15,
                 "Changed level frame")
            at=mg.record_frame(root,current)
            save(latch,dict(original=row["integrity_sha256"],reviewed=ref,level=at,
                            status="reserved_no_replay"),exclusive=True)
            guest.adb("shell","input","tap","1460","720")
            time.sleep(2)
        else:
            original=mg.load(latch)
            need(original==seal(original) and original["original"]==row["integrity_sha256"],
                 "Original level-up dismissal required")
            at=original["level"]
            past,level_frame=guest_frame(root,at["probe"],"gf2",mg.utcnow(),archive=True)
            need(past["identity"]==row["guest"] and past["frame"]==at["frame"]
                 and stamp(at["captured_at"])<stamp(doc["captured_at"]),"Different level-up session")
            read_level(level_frame,level+1)
            if reviewed.find("获得道具"):
                continued_reward(prize,reviewed,level)
        post=guest.capture()
        check()
        record=mg.record_frame(root,post)
        need(post[0]==row["guest"] and post[2]>stamp(at["captured_at"]),"Changed result guest")
        second=path.with_suffix(".loot-dismiss")
        same=Frame(post[1],"gf2")
        if same.find("获得道具"):
            target=continued_reward(prize,same,level)
            check()
            need((mg.utcnow()-post[2]).total_seconds()<15,"Review latest reward")
            save(second,dict(original=row["integrity_sha256"],reward=record,status="reserved_no_replay"),exclusive=True)
            guest.adb("shell","input","tap",*(str(round(p*1.5)) for p in target))
            time.sleep(2)
            post=guest.capture()
            check()
            need(post[0]==row["guest"],"Different guest after closing loot")
            record=mg.record_frame(root,post)
        need(read_chests(Frame(post[1],"gf2"),True)==score,"Check the original four chests")
        result=dict(status=STATUS,original=row["integrity_sha256"],guest=row["guest"],
                    activity=score,claimed_tiers=[20,40,60,80],commander_before=level,
                    commander_after=level+1,stamina_gain=30,level=at,after=record,
                    dismissal=dict(path=latch.relative_to(root).as_posix(),sha256=sha(latch.read_bytes())))
        if second.is_file():
            extra=mg.load(second)
            need(extra==seal(extra) and extra["original"]==row["integrity_sha256"],"Different loot")
            result.update(continued=extra["reward"],loot_close=dict(path=second.relative_to(root).as_posix(),
                          sha256=sha(second.read_bytes())))
        save(path.with_suffix(".level"),result,exclusive=True)
        resolution(root,path,row)
        return dict(status=STATUS,phase=PHASE,activity=score,claimed_tiers=result["claimed_tiers"],
                    probe=record["probe"],game_action_performed=True,do_not_retry=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--probe-proof")
    p.add_argument("--execute",action="store_true")
    args=p.parse_args()
    if not args.execute:
        print(json.dumps(dict(phase=PHASE,game_action_performed=False)))
    else:
        try:
            need(args.probe_proof,"Review the commander upgrade")
            print(json.dumps(complete(runtime_root(),args.probe_proof),ensure_ascii=False))
        except (Blocked,OSError,ValueError,KeyError,RuntimeError) as exc:
            print(json.dumps(dict(status="review_required",reason=str(exc),do_not_retry=True)))
            raise SystemExit(2)
