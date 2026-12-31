"""Fill one explicitly reviewed empty boss squad. Never press Confirm or spend a ticket."""
import argparse
import json
import time

import mumu_guest as mg
from daily_vision import Frame, guest_frame
from gf2_coverage import boss_roster
from gf2_locked import no_pending
from maa_source import verify
from project_paths import require_execution, runtime_root
from runner import game_day, game_lock
from supervised_evidence import Blocked, contained, need, save, stamp


def approved_slots(view, squad, powers):
    need(type(squad) is int and 1<=squad<=len(view["squads"]) and view["active"]==squad,
         "Select the intended squad first")
    need(view["squads"][squad-1]==[None]*4,"Existing squad must be preserved")
    need(len(powers)==4 and all(type(v) is int and v>0 for v in powers) and len(set(powers))==4,
         "Exactly four distinct reviewed powers required")
    taken={v for row in view["squads"] for v in row if v is not None}
    slots=[]
    for power in powers:
        matches=[card for card in view["cards"] if card["power"]==power]
        need(len(matches)==1 and not matches[0]["selected"] and power not in taken,
             "Missing, duplicate or already deployed unit")
        slots.append(matches[0]["center"])
    return slots


def check_progress(before, current, squad, powers, count):
    need(current["mode"]==before["mode"] and len(current["squads"])==len(before["squads"])
         and (count==4 or current["active"]==squad),"Active boss squad changed")
    for i,group in enumerate(current["squads"],1):
        expected=powers[:count]+[None]*(4-count) if i==squad else before["squads"][i-1]
        need(group==expected,"Unexpected lineup or card order")
    need(len(before["cards"])==len(current["cards"])==12,"Incomplete visible roster")
    for old,new in zip(before["cards"],current["cards"]):
        need(old["power"]==new["power"] and old["center"]==new["center"],"Cards moved")
        if current["active"]==squad:
            need(new["selected"]==(old["selected"] or old["power"] in powers[:count]),
                 "Selection tick does not match the new squad")


def fill(root,ref,squad,powers):
    from workflow import observe_handoff
    require_execution("gf2")
    verify("gf2")
    guest=mg.Guest(root,"gf2",mg.config("gf2"))
    with game_lock(root,"gf2"):
        mg.stop(root)
        no_pending(root)
        need(observe_handoff("gf2")["status"]=="clear","Review GF2 controller ownership")
        doc,frame=guest_frame(root,ref,"gf2",mg.utcnow())
        day=game_day()
        before=boss_roster(frame)
        slots=approved_slots(before,squad,powers)
        path=contained(root,"state/guest-steps/"+doc["integrity_sha256"]+"-boss-select.json")
        record=dict(game="gf2",phase="boss-team",squad=squad,powers=powers,reviewed=ref,frames=[],
                    status="review_team_before_continuing",ticket_submitted=False)
        for index in range(5):
            mg.stop(root)
            live=guest.capture()
            need(live[0]==doc["identity"] and live[3]==[1920,1080] and game_day()==day,"Changed guest")
            proof=mg.record_frame(root,live)
            current=boss_roster(Frame(live[1],"gf2"))
            check_progress(before,current,squad,powers,index)
            record["frames"].append(proof)
            if index==4:
                record["status"]="squad_selected"
                save(path,record)
                return dict(status=record["status"],squad=squad,powers=powers,probe=proof["probe"],
                            mode=current["mode"],ticket_submitted=False)
            if not index:
                need(mg.proof(root,ref,"gf2",guest.cfg,mg.utcnow())==doc,"Probe changed")
            need(guest.identity()==doc["identity"] and 0<=(mg.utcnow()-live[2]).total_seconds()<15,
                 "Stale boss squad")
            point=slots[index]
            need(56<=point[0]<=526 and 139<=point[1]<=496,"Only the unit grid is allowed")
            record["attempted_count"]=index+1
            save(path,record,exclusive=not index)
            mg.stop(root)
            guest.adb("shell","input","tap",*(str(round(n*1.5)) for n in point))
            time.sleep(1.6)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--probe-proof")
    p.add_argument("--squad",type=int,choices=(1,2,3))
    p.add_argument("--powers",type=int,nargs=4)
    p.add_argument("--execute",action="store_true")
    args=p.parse_args()
    if not args.execute:
        print(json.dumps(dict(game_action_performed=False,ticket_submitted=False)))
    else:
        try:
            need(args.probe_proof and args.squad and args.powers,"Review the current empty squad first")
            print(json.dumps(fill(runtime_root(),args.probe_proof,args.squad,args.powers)))
        except (Blocked,ValueError,KeyError,TypeError,OSError,RuntimeError) as exc:
            print(json.dumps(dict(status="review_required",reason=str(exc),do_not_retry=True),ensure_ascii=False))
            raise SystemExit(2)
