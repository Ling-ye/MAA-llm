"""Read-only recovery of an EW victory when the original observer expected the loot page."""
import argparse
import json

import mumu_guest as mg
from gf2_bonus import DEPLOY, classify
from gf2_native import cycle_game_day, journal_root
from maa_source import PINS
from runner import game_day, game_lock
from supervised_evidence import contained, need, save, seal, sha, stamp, verify_record_evidence


def read_frame(raw, native):
    from daily_vision import Frame
    frame = Frame(raw,"gf2",native_gf2=native)
    frame.reject_prompt()
    def scan(roi,pattern):
        x,y,w,h = roi
        return [v.text for v in frame.find(pattern,(x,y,x+w,y+h),.88)]
    return classify("drill-battle",scan)


def validate(row, stage, day, doc):
    frames = row["frames"]
    ready = dict(state="ready",stage=stage)
    need(row == seal(row) and row["phase"]=="drill-battle" and row["status"]=="effect_unverified"
         and row["error"]=="Missing settled after action; do not replay" and row["do_not_retry"] is True
         and row["source_commit"]==PINS["gf2"][2] and row["daily_gate_updated"] is False
         and row["game_day"]==day and set(frames)=={"first","before","deployed"}
         and row["reviewed"]==frames["first"]["facts"]==frames["before"]["facts"]==ready
         and frames["deployed"]["facts"]=={"state":"deployed"}, "Not the original unconfirmed drill")
    need([a["node"] for a in row["actions"]]==["DotDrillEnter",DEPLOY,"DotAwaitBattle"]
         and all(type(a["job"]) is int and a["job"]>0 for a in row["actions"]),
         "Require completed combat observation, not just deployment")
    times = [stamp(frames[k]["at"]) for k in ("first","before","deployed")]+[stamp(doc["captured_at"])]
    need(doc["identity"]==row["guest"] and "navigation_anchor" not in doc
         and doc["frame"]["raw_size"]==[1920,1080]
         and all(game_day(t)==day==cycle_game_day(t) for t in times)
         and all(a<b for a,b in zip(times,times[1:])) and (times[-1]-times[0]).total_seconds()<=550,
         "Require the original same-session battle result")


def checked(root,path,row,ref,recheck):
    from mumu_daily import binding
    from gf2_bonus import drill_receipts
    stage = row["reviewed"]["stage"]
    need(drill_receipts(path.parent).get(stage)==path and path.stem=="drill-battle-"+stage,
         "Check unique stage receipt")
    end = stamp(mg.load(contained(root,ref))["captured_at"])
    bound = binding("gf2")
    doc = mg.proof(root,ref,"gf2",bound,end)
    validate(row,stage,path.parent.name,doc)
    frames = row["frames"]
    original = mg.proof(root,row["probe"],"gf2",bound,stamp(frames["first"]["at"]))
    need(original["identity"]==row["guest"] and "navigation_anchor" not in original,"Original guest changed")
    verify_record_evidence(root,frames)
    folder = contained(root,frames["before"]["path"]).parent
    need(folder.parent==path.parent and all(contained(root,f["path"]).parent==folder for f in frames.values()),
         "Foreign battle evidence")
    # The fifth and final post-battle frame was captured by the original native observer.
    last = contained(root,folder/"after-4.png").read_bytes()
    if recheck:
        for role in ("before","deployed"):
            need(read_frame(contained(root,frames[role]["path"]).read_bytes(),True)==frames[role]["facts"],
                 "Changed stage or deployment")
        victory = dict(state="settled",stage=stage,cleared=True,summary=True)
        need(read_frame(last,True)==read_frame(contained(root,doc["frame"]["path"]).read_bytes(),False)==victory,
             "Both observers must show the same completed EW stage")
    return dict(original=row["integrity_sha256"],native=sha(last),probe=ref,digest=doc["integrity_sha256"],
                result=dict(stage=stage,cleared=True,retry=False,all_objectives_verified=False))


def resolution(root,path,row,*,recheck=False):
    marker = path.with_suffix(".victory")
    if not marker.is_file():
        return None
    saved = mg.load(marker)
    need(saved==seal(checked(root,path,row,saved["probe"],recheck)), "Changed victory record")
    return saved["result"]


def review(root,ref):
    from mumu_daily import binding
    with game_lock(root,"gf2"):
        mg.stop(root)
        now = mg.utcnow()
        doc = mg.proof(root,ref,"gf2",binding("gf2"),stamp(mg.load(contained(root,ref))["captured_at"]))
        need(stamp(doc["captured_at"])<=now,"Future probe")
        view = read_frame(contained(root,doc["frame"]["path"]).read_bytes(),False)
        need(view.get("summary") is True,"Require victory, stage and commander XP")
        path = journal_root(root)/game_day(now)/("drill-battle-"+view["stage"]+".json")
        data = checked(root,path,mg.load(path),ref,True)
        mg.stop(root)
        save(path.with_suffix(".victory"),data,exclusive=True)
        return dict(status="reviewed_victory",result=data["result"],game_action_performed=False)


if __name__=="__main__":
    from project_paths import runtime_root,require_execution
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe-proof",required=True)
    args = parser.parse_args()
    try:
        require_execution("gf2")
        print(json.dumps(review(runtime_root(),args.probe_proof)))
    except (ValueError,KeyError,TypeError,RuntimeError,OSError) as exc:
        raise SystemExit(str(exc))
