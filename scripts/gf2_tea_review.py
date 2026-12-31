"""Verify a still active drink after a guest restart. Does not drink or change the original receipt."""
import argparse
import json

from gf2_native import cycle_game_day, journal_root
from supervised_evidence import Blocked, contained, need, save, seal, sha, stamp


def match_account(old, current):
    from PIL import ImageChops, ImageStat
    def account(frame):
        frame.reject_prompt()
        frame.one("智能导航光屏",(466,39,832,113))
        return (frame.one(".{2,24}",(139,97,372,126)).text,
                frame.one(r"Lv\.\d+",(139,126,315,157)).text)
    need(account(old)==account(current),"Review the same commander and level")
    portraits=[p.image.crop((69,103,128,151)) for p in (old,current)]
    need(min(ImageStat.Stat(portraits[0]).stddev)>15 and
         max(ImageStat.Stat(ImageChops.difference(*portraits)).mean)<5,"Commander avatar changed")


def checked(root, row, now, ident, refs, reviewed_at):
    from mumu_guest import proof, load
    from mumu_daily import binding
    prior=row["after"]
    original=prior["guest_identity"]
    day=cycle_game_day(now)
    need(row==seal(row) and row["status"]=="verified" and prior["facts"]["recipe"]=="红枣茶"
         and prior["facts"]["effect_verified"] is True and prior["facts"]["tea_task_progress"]=="1/1"
         and original!=ident and original.get("boot") and ident.get("boot")
         and {**original,"pid":ident["pid"],"boot":ident["boot"]}==ident,
         "Require an earlier verified drink on this same official instance")
    need(set(refs)=={"prior","current","effect"} and reviewed_at<=now
         and cycle_game_day(reviewed_at)==day==cycle_game_day(stamp(prior["at"])),"Wrong review cycle")
    bound=binding("gf2")
    last=stamp(prior["at"])
    evidence={}
    for role in ("prior","current","effect"):
        p=contained(root,refs[role])
        need(p.is_relative_to(contained(root,"evidence/guest")) and p.suffix==".json" and
             p.stat().st_size<=65536,"Use original guest evidence")
        at=stamp(load(p)["captured_at"])
        doc=proof(root,p,"gf2",bound,at)
        need(last<at<=reviewed_at and doc["identity"]==(original if role=="prior" else ident)
             and "navigation_anchor" not in doc and doc["frame"]["raw_size"]==[1920,1080]
             and (role=="prior" or (reviewed_at-at).total_seconds()<=(60 if role=="effect" else 300)),
             "Check guest and time order")
        evidence[role]=dict(probe=doc["integrity_sha256"],image=doc["frame"]["sha256"])
        last=at
    need(len({v["image"] for v in evidence.values()})==3,"Distinct original views required")
    return dict(original=row["integrity_sha256"],guest=ident,probes=refs,images=evidence,
                reviewed_at=reviewed_at.isoformat(),status="active_drink_reviewed")


def review_file(root,now,ident):
    key=sha(json.dumps(ident,sort_keys=True).encode())[:24]
    return journal_root(root)/cycle_game_day(now)/("active-drink-"+key+".review")


def active_review(root,row,now,ident):
    from mumu_guest import load
    path=review_file(root,now,ident)
    if not path.is_file():
        return None
    result=load(path)
    at=stamp(result["reviewed_at"])
    need(result==seal(checked(root,row,now,ident,result["probes"],at)),"Changed tea review")
    return at


def drink(frame):
    frame.reject_prompt()
    frame.one("菜品档案",(495,55,789,132))
    frame.one("用餐完成后可获取",(223,183,633,257))
    frame.one("饮用效果",(182,255,455,316))
    frame.read((244,318,322,352),"红枣茶")
    frame.one("每消耗10情报拼图,可获取2~3数据链路",(251,352,767,416))
    frame.one("增益效果将于每日05:00重置",(420,576,882,646))


def review(root,refs):
    import mumu_guest as mg
    from daily_vision import guest_frame
    from gf2_locked import no_pending
    from mumu_daily import load_record
    from runner import game_lock
    with game_lock(root,"gf2"):
        mg.stop(root)
        no_pending(root)
        now=mg.utcnow()
        row=load_record(root,"gf2","tea",now)
        need(row and row["status"]=="verified" and not load_record(root,"gf2","cooking",now),
             "Only review between a verified tea and the first meal")
        old,a=guest_frame(root,refs["prior"],"gf2",now,archive=True)
        new,b=guest_frame(root,refs["current"],"gf2",now,archive=True)
        live,c=guest_frame(root,refs["effect"],"gf2",now)
        ident=live["identity"]
        result=checked(root,row,now,ident,refs,now)
        need([d["integrity_sha256"] for d in (old,new,live)]==
             [v["probe"] for v in result["images"].values()],"Original frames changed")
        match_account(a,b)
        drink(c)
        need(mg.Guest(root,"gf2",mg.config("gf2")).identity()==ident,"Session changed")
        path=review_file(root,now,ident)
        path.parent.mkdir(exist_ok=True,parents=True)
        mg.stop(root)
        save(path,result,exclusive=True)
        return dict(status=result["status"],game_action_performed=False)


if __name__=="__main__":
    from project_paths import runtime_root,require_execution
    parser=argparse.ArgumentParser(description=__doc__)
    for field in ("prior","current","effect"):
        parser.add_argument("--"+field,required=True)
    parser.add_argument("--reviewed-same-account",action="store_true",required=True)
    args=parser.parse_args()
    try:
        require_execution("gf2")
        print(json.dumps(review(runtime_root(),{k:getattr(args,k) for k in ("prior","current","effect")})))
    except (Blocked,KeyError,ValueError,TypeError,OSError,RuntimeError) as exc:
        raise SystemExit(str(exc))
