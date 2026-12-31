"""Review a still-unclaimed Suomi supply. Optional navigation never presses Claim."""
import argparse
import json
import time
from pathlib import Path

from daily_vision import guest_frame
from gf2_cake_review import checked
from gf2_calendar import RELIC_SUPPLY as ITEM
from gf2_reward_claim import relic_controls
from mumu_guest import stop, utcnow
from project_paths import require_execution, runtime_root
from runner import game_lock
from supervised_evidence import contained, need, save, seal, sha, stamp, verify_record_evidence

STATUS = "reviewed_still_claimable"
NAVIGATION = (("close-unsettled-suomi",[1692,182]),("open-unsettled-suomi",[1650,280]))


def review_path(root, day):
    return contained(root, f"state/gf2-reviews/{day}/{ITEM}.json")


def still_claimable(frame, depth):
    import numpy as np
    frame.reject_prompt()
    for (x,y,w,h), pattern in relic_controls(depth):
        frame.one(pattern, (x,y,x+w,y+h), .86)
    frame.one("每日紧急援助",(824,203,1118,290))
    remaining=frame.one("今日剩余:[0-2]次",(829,456,1116,590)).text
    need(not frame.find("今日已领取|获得道具|确认|取消"), "Review the reward or prompt instead")
    r,g,b=np.asarray(frame.image.crop((589,504,729,543))).transpose(2,0,1)
    need(((r>185)&(g>140)&(b<141)).sum()>3830, "No active supply control")
    return remaining, sha(frame.image.crop((542,302,789,465)).tobytes())


def check_menu(frame, depth):
    frame.reject_prompt()
    frame.one("危区探遗",(24,76,292,189))
    frame.one("探遗深度",(45,239,229,305))
    frame.one(f"{depth:02}",(313,230,422,294))
    frame.one("索米的关怀",(998,131,1206,217),.82)
    frame.one("开始探索",(1013,628,1250,706))


def inspect_return(root, row, delayed_ref, now):
    """Only close and reopen a still-active supply detail on the same guest."""
    import mumu_guest as mg
    from daily_vision import Frame
    from maa_source import verify
    from mumu_daily import period
    require_execution("gf2")
    verify("gf2")
    mg.guard_replay(root)
    before=row["before"]
    depth=before["facts"]["depth"]
    folder=contained(root,"state/guest-steps")
    last=checked(mg.unresolved(root))
    first,origin=guest_frame(root,before["guest_proof"]["path"],"gf2",now,archive=True)
    post,hit=guest_frame(root,last["after_probe"],"gf2",now,archive=True)
    key=first["integrity_sha256"]
    latch=checked(folder/(key+".json"))
    need(last==seal(dict(latch,status="captured_unverified",after_probe=last["after_probe"]))
         and latch["probe_sha256"]==key and latch["item"]==ITEM and latch["action"]=="source-free-claim"
         and last["game"]=="gf2" and not (folder/(key+"-dismiss.json")).exists()
         and first["identity"]==before["guest_identity"]==post["identity"]
         and first["frame"]["raw_size"]==[1920,1080],"Not the original Suomi claim")
    prior=still_claimable(origin,depth)
    need(still_claimable(hit,depth)==prior,"The first return is different")
    guest=mg.Guest(root,"gf2",mg.config("gf2"))
    ref=delayed_ref
    for name,xy in NAVIGATION:
        doc,reviewed=guest_frame(root,ref,"gf2",utcnow())
        stop(root)
        current=guest.capture()
        need(doc["identity"]==current[0]==first["identity"] and current[3]==[1920,1080]
             and (stamp(doc["captured_at"])-stamp(post["captured_at"])).total_seconds()>=30
             and (current[2]-stamp(first["captured_at"])).total_seconds()<=800,"Wait or review the original session")
        for frame in (reviewed,Frame(current[1],"gf2")):
            if name==NAVIGATION[0][0]:
                need(still_claimable(frame,depth)==prior,"Changed reward")
            else:
                check_menu(frame,depth)
        latest=mg.record_frame(root,current)
        path=folder/("supervised-"+Path(ref).stem+".json")
        stop(root)
        need(guest.identity()==first["identity"] and checked(mg.unresolved(root))==last
             and period(ITEM,utcnow())==row["period"] and 0<=(utcnow()-current[2]).total_seconds()<15,
             "Changed guest or daily reset")
        save(path,dict(action=name,probe=ref,latest=latest["probe"],xy=xy,original=key,
                       status="reserved_no_replay"),exclusive=True)
        guest.adb("shell","input","tap",*map(str,xy))
        time.sleep(2.7)
        after=guest.capture()
        need(after[0]==first["identity"],"Guest changed")
        ref=mg.record_frame(root,after)["probe"]
        save(path.with_suffix(".result"),dict(status="input_sent_effect_unverified",probe=ref),exclusive=True)


def build(root, row, delayed_ref, now):
    from mumu_daily import period
    day=row["period"]
    before=row["before"]
    facts=before["facts"]
    depth=facts["depth"]
    need(row==seal(row) and row["status"]=="reserved" and row["game"]=="gf2"
         and row["item"]==ITEM and day==period(ITEM,now)==before["day"] and facts["price"]==0
         and facts["control"]=="领取" and before["maa_version"]=="v2.8.6","Not a current Suomi attempt")
    folder=contained(root,"state/guest-steps")
    last=checked(folder/"gf2-last.json")
    ref=before["guest_proof"]["path"]
    key=checked(contained(root,ref))["integrity_sha256"]
    latch=folder/(key+".json")
    daily=folder/f"gf2-{day}-{ITEM}.json"
    action=checked(latch)
    need(action==checked(daily) and action["probe_sha256"]==key and action["game"]=="gf2"
         and action["action"]=="source-free-claim" and action["item"]==ITEM
         and action["source"]==dict(item=ITEM,controls=[p for _,p in relic_controls(depth)])
         and action["status"]=="reserved_no_replay" and not (folder/(key+"-dismiss.json")).exists()
         and last==seal(dict(action,status="captured_unverified",after_probe=last["after_probe"])),
         "Review the sole native attempt before other input")
    files=[latch,daily]
    refs=[ref,last["after_probe"],delayed_ref]
    # Both navigation receipts must be tied to this attempt. Neither can be a claim.
    for name,xy in NAVIGATION:
        path=folder/("supervised-"+Path(refs[-1]).stem+".json")
        result=path.with_suffix(".result")
        step,end=checked(path),checked(result)
        need(step["action"]==name and step["xy"]==xy and step["probe"]==refs[-1]
             and step["original"]==key and step["status"]=="reserved_no_replay"
             and end["status"]=="input_sent_effect_unverified","Invalid Suomi page return")
        files.extend([path,result])
        refs.extend([step["latest"],end["probe"]])
    pairs=[guest_frame(root,r,"gf2",now,archive=True) for r in refs]
    times=[stamp(doc["captured_at"]) for doc,_ in pairs]
    need(all(a<b for a,b in zip(times,times[1:])) and times[-1]<=now
         and times[0]<=stamp(before["at"])<=stamp(action["submitted_at"])<times[1]
         and (times[2]-times[1]).total_seconds()>=30 and (times[-1]-times[0]).total_seconds()<=900
         and all(period(ITEM,t)==day for t in times),"Unexpected Suomi timeline")
    need(pairs[0][0]["frame"]["sha256"]==before["screens"]["primary"]["sha256"]
         and sha(contained(root,ref).read_bytes())==before["guest_proof"]["sha256"]
         and all(doc["identity"]==before["guest_identity"] for doc,_ in pairs),"Different guest")
    for _,frame in pairs[4:6]:
        check_menu(frame,depth)
    states=[still_claimable(pairs[i][1],depth) for i in (0,1,2,3,6)]
    need(len(set(states))==1, "Supplies or assistance changed")
    for r,(doc,_) in zip(refs,pairs):
        files.extend([contained(root,r),contained(root,doc["frame"]["path"])])
    return dict(original=row["integrity_sha256"],status=STATUS,day=day,item=ITEM,last_input=last,
                reward_verified=False,do_not_retry=True,depth=depth,
                evidence=[dict(path=p.relative_to(root).as_posix(),sha256=sha(p.read_bytes())) for p in files])


def reviewed(root, row):
    path=review_path(root,row["period"])
    if not path.is_file():
        return False
    result=checked(path)
    need(result["original"]==row["integrity_sha256"] and result["status"]==STATUS
         and result["day"]==row["period"] and result["item"]==ITEM and result["reward_verified"] is False
         and result["do_not_retry"] is True and result["depth"]==row["before"]["facts"]["depth"]
         and result["last_input"]==seal(result["last_input"]) and result["last_input"]["item"]==ITEM
         and len(result["evidence"])==20,"Invalid unclaimed Suomi review")
    verify_record_evidence(root,result)
    return True


if __name__=="__main__":
    from mumu_daily import load_record
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before-close",required=True)
    parser.add_argument("--record",action="store_true")
    parser.add_argument("--execute",action="store_true",help="Inspect the same page by closing and reopening once")
    args=parser.parse_args()
    root=runtime_root()
    with game_lock(root,"gf2"):
        now=utcnow()
        original=load_record(root,"gf2",ITEM,now)
        need(original and original["status"]=="reserved","No pending Suomi supply")
        if args.execute:
            inspect_return(root,original,args.before_close,now)
        record=build(root,original,args.before_close,utcnow())
        if args.record:
            from mumu_daily import period
            require_execution("gf2")
            stop(root)
            need(period(ITEM,utcnow())==record["day"],"Period changed")
            path=review_path(root,record["day"])
            path.parent.mkdir(parents=True,exist_ok=True)
            save(path,record,exclusive=True)
        print(json.dumps(dict(status=STATUS,recorded=args.record,do_not_retry=True,
                              reward_verified=False,game_action_performed=False,navigation_sent=args.execute)))
