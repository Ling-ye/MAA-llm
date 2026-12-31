"""Read an already submitted free box when the shop advances to a paid neighbour."""
import argparse
import json

from gf2_cake_review import checked
from gf2_reward_claim import BOX, BUY, FREE, LIMIT, TITLE
from mumu_guest import stop, utcnow
from project_paths import require_execution, runtime_root
from runner import game_day, game_lock
from supervised_evidence import contained, need, save, seal, sha, stamp, verify_record_evidence


def path(root, day):
    return contained(root, f"state/gf2-reviews/{day}/daily-free-box.json")


def inspect_frames(before, hit, reward, final):
    for roi, label in (TITLE, FREE, LIMIT, BUY):
        x,y,w,h = roi
        before.one(label,(x,y,x+w,y+h))
    opening = before.one(r"\d+\+?",(1140,12,1264,69)).text.rstrip("+")
    final.one("每日晶条礼包",(371,115,636,190))
    final.one("每日补给箱",(70,32,315,86))
    final.one("购买",(764,557,952,651))
    final.one(opening+r"\+?",(1140,12,1264,69))
    reward.one("获得道具",(490,53,795,155))
    reward.one("点击空白处关闭",(423,573,848,682))
    amount = reward.one("[1-9][0-9]*",(544,362,731,417),.95).text
    hit.one(amount,(544,362,731,417),.95)
    return int(opening), int(amount)


def build(root, row, final_probe, now):
    from daily_vision import guest_frame
    before = row["before"]
    day = row["period"]
    need(row["status"]=="reserved" and row["game"]=="gf2" and row["item"]==BOX
         and before["day"]==day and before["maa_version"]=="v2.8.6"
         and row==seal(row) and game_day(now)==day, "Original same-day free box required")
    folder = contained(root,"state/guest-steps")
    last = checked(folder/"gf2-last.json")
    key = last["probe_sha256"]
    if not isinstance(key,str) or len(key)!=64 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("Invalid native key")
    latch = folder/(key+".json")
    daily = folder/f"gf2-{day}-{BOX}.json"
    dismissed = folder/(key+"-dismiss.json")
    action = checked(latch)
    close = checked(dismissed)
    need(action==checked(daily) and action["item"]==BOX and action["game"]=="gf2"
         and action["status"]=="reserved_no_replay" and action["action"]=="source-free-claim"
         and last==seal(dict(action,status="captured_unverified",after_probe=last["after_probe"]))
         and close["original_probe"]==key and close["item"]==BOX, "Not a single bound native claim")
    refs = [before["guest_proof"]["path"],last["after_probe"],close["reward"]["probe"],final_probe]
    pairs = [guest_frame(root,ref,"gf2",now,archive=True) for ref in refs]
    orig,post,reward,final = [doc for doc,_ in pairs]
    need(orig["integrity_sha256"]==key and orig["frame"]["sha256"]==before["screens"]["primary"]["sha256"]
         and sha(contained(root,refs[0]).read_bytes())==before["guest_proof"]["sha256"]
         and all(doc["identity"]==before["guest_identity"] for doc,_ in pairs)
         and close["reward"]["frame"]==reward["frame"], "Mismatched free-box session")
    a,b,c,d = [stamp(doc["captured_at"]) for doc,_ in pairs]
    need(a<=stamp(before["at"])<=stamp(action["submitted_at"])<b<c<d<=now
         and (d-a).total_seconds()<=300 and game_day(a)==day==game_day(d),
         "Wrong free-box timeline")
    opening,amount = inspect_frames(*(f for _,f in pairs))
    facts = before["facts"]
    need(facts["product"]=="每日补给箱" and facts["paid_balance"]==opening and facts["price"]==0
         and facts["price_text"]=="免费" and facts["limit"]=="日限购1/1"
         and action["source"]==dict(item=BOX,controls=[TITLE[1],FREE[1],LIMIT[1],
             rf"^{opening}\s*[+＋]?$",BUY[1]]), "Unexpected box, balance or native controls")
    files = [latch,daily,dismissed]
    for ref,(doc,_) in zip(refs,pairs):
        files.extend([contained(root,ref),contained(root,doc["frame"]["path"])])
    return dict(item=BOX,day=day,original=row["integrity_sha256"],last_input=last,
                status="reviewed_effect",reward_amount=amount,sold_out_verified=False,
                evidence=[dict(path=p.relative_to(root).as_posix(),sha256=sha(p.read_bytes())) for p in files])


def reviewed(root, row):
    file = path(root,row["period"])
    if not file.exists():
        return False
    record = checked(file)
    need(record["original"]==row["integrity_sha256"] and record["day"]==row["period"]
         and record["item"]==BOX and record["status"]=="reviewed_effect"
         and record["sold_out_verified"] is False and record["reward_amount"]>0
         and record["last_input"]==seal(record["last_input"])
         and record["last_input"]["item"]==BOX and len(record["evidence"])==11,
         "Invalid reviewed free-box evidence")
    verify_record_evidence(root,record)
    return True


if __name__=="__main__":
    from mumu_daily import load_record
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--after",required=True)
    parser.add_argument("--record",action="store_true")
    args = parser.parse_args()
    root = runtime_root()
    with game_lock(root,"gf2"):
        now = utcnow()
        row = load_record(root,"gf2",BOX,now)
        need(row and row["status"]=="reserved","No pending free box")
        result = build(root,row,args.after,now)
        if args.record:
            require_execution("gf2")
            stop(root)
            need(game_day(utcnow())==row["period"], "Day changed")
            file = path(root,row["period"])
            file.parent.mkdir(parents=True,exist_ok=True)
            save(file,result,exclusive=True)
        print(json.dumps(dict(status=result["status"],amount=result["reward_amount"],
                              sold_out_verified=False,recorded=args.record,game_action_performed=False)))
