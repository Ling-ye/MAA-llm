"""One reviewed MuMu attack ticket. Never refresh, edit defense, or change the squad."""
import argparse
import json
import time

import mumu_guest as mg
from daily_coverage import profile
from daily_vision import Frame, guest_frame
from gf2_coverage import attack_list, exercise_squad, opponent_detail
from gf2_garden_daily import native
from gf2_locked import no_pending
from gf2_native import cycle_game_day, journal_root, native_session
from maa_source import verify
from project_paths import require_execution, runtime_root
from runner import game_lock
from supervised_evidence import Blocked, need, save, seal, stamp


def opponent(page, limit):
    need(type(limit) is int and limit>0, "Set a local opponent power limit")
    need(page["tickets"]>0 and len(page["targets"])+len(page["finished"])==5,
         "No ticket or incomplete list")
    choices = [c for c in page["targets"] if 0<c["power"]<=limit]
    need(choices, "No available opponent within limit")
    return min(choices,key=lambda c:(-c["points"],c["power"]))


def promotion(frame):
    rank=frame.find(r"您已晋升至.+",(348,425,949,606))
    if not rank:
        return None
    need(len(rank)==1,"Ambiguous promotion")
    frame.one("点击屏幕任意位置继续",(396,603,872,710))
    return rank[0].text


def victory(frame, *, score=False):
    frame.reject_prompt()
    if score:
        frame.one("对战胜利",(867,302,1160,413))
        frame.one("伤害统计",(39,583,255,694))
        return frame.one(r"积分:\d+/\d+",(782,364,1160,437)).text
    frame.one("任务完成",(815,53,1211,156))
    frame.one("实兵演习",(839,136,1190,206))
    frame.one(r"指挥官等级\d+",(15,573,405,704))
    need(not frame.find("确认|重新挑战"), "Not the first victory page")


def monitor(root, key):
    """Called synchronously under the parent visit's game lock, after deployment."""
    from gf2_bonus import monitor_battle, native_nodes
    need(key in ("1","2","3"),"Invalid ticket id")
    require_execution("gf2")
    day=cycle_game_day()
    path=journal_root(root)/day/f"exercise-{key}.json"
    row=mg.load(path)
    guest=mg.Guest(root,"gf2",mg.config("gf2"))
    need(row==seal(row) and row["day"]==day and row["status"]=="reserved_no_replay"
         and row["ticket"]==int(key) and row["actions"]==["ticket","start"]
         and 0<=(mg.utcnow()-stamp(row["started"])).total_seconds()<60,
         "Require the current attack deployment")
    def check():
        mg.stop(root)
        need(guest.identity()==row["guest"] and cycle_game_day()==day, "Guest or day changed")
    check()
    source=verify("gf2")
    ctl,res,tasker,_=native_session(root,source,guest)
    save(path.with_suffix(".monitor"),dict(attack=row["integrity_sha256"]),exclusive=True)
    return dict(job=monitor_battle(tasker,native_nodes(source),check))


def run(root, ref):
    from workflow import observe_handoff
    require_execution("gf2")
    verify("gf2")
    limit=profile("gf2").get("exercise_attack_limit",0)
    guest=mg.Guest(root,"gf2",mg.config("gf2"))
    with game_lock(root,"gf2"):
        no_pending(root)
        need(observe_handoff("gf2")["status"]=="clear","Review GF2 ownership")
        doc,screen=guest_frame(root,ref,"gf2",mg.utcnow())
        day=cycle_game_day(stamp(doc["captured_at"]))
        before=attack_list(screen)
        selected=opponent(before,limit)
        ticket=before["tickets"]
        path=journal_root(root)/day/f"exercise-{ticket}.json"
        need(not path.exists(),"Inspect the existing ticket receipt")
        path.parent.mkdir(parents=True,exist_ok=True)
        row=dict(day=day,phase="exercise",guest=doc["identity"],reviewed=ref,ticket=ticket,
                 target_slot=round((selected["center"][0]-88)/248)+1,
                 target=selected["power"],frames={},actions=[],status="reserved_no_replay")

        def check():
            mg.stop(root)
            need(guest.identity()==doc["identity"] and cycle_game_day()==day,"Guest or day changed")

        def capture(label, delay=0):
            time.sleep(delay)
            for i in range(4):
                try:
                    snap=guest.capture()
                    break
                except Blocked as error:
                    if "guest PNG flat or blank" not in str(error) or i==3:
                        raise
                    time.sleep(1)
            need(snap[0]==doc["identity"] and cycle_game_day()==day,"Changed exercise session")
            row["frames"][label]=mg.record_frame(root,snap)
            return Frame(snap[1],"gf2")

        def tap(point,label):
            check()
            seen=stamp(row["frames"][label]["captured_at"])
            need(0<=(mg.utcnow()-seen).total_seconds()<15,"Stale exercise control")
            guest.adb("shell","input","tap",*(str(round(p*1.5)) for p in point))

        need(attack_list(capture("list"))==before and
             mg.proof(root,ref,"gf2",guest.cfg,mg.utcnow())==doc,"Review current attack list")
        tap(selected["center"],"list")
        quote=opponent_detail(capture("offer",2),selected["power"])
        need(opponent_detail(capture("checked"),selected["power"])==quote,"Changed attack cost")
        row["actions"].append("ticket")
        save(path,row,exclusive=True)
        try:
            tap(quote,"checked")
            team,start=exercise_squad(capture("formation",14))
            need(exercise_squad(capture("ready"))==(team,start),"Squad changed")
            row.update(team=team,started=mg.utcnow().isoformat())
            row["actions"].append("start")
            save(path,row)
            tap(start,"ready")
            row["monitor"]=native("gf2_exercise.py","--monitor",str(ticket),"--execute")
            victory(capture("victory",1.6))
            save(path,row)
            tap((920,676),"victory")
            result=capture("result",4)
            rank=promotion(result)
            if rank:
                row["promotion"]=rank
                save(path,row)
                tap((906,481),"result")
            final=capture("score",3)
            row["score"]=victory(final,score=True)
            close=final.one("确认",(872,607,1141,698)).center
            save(path,row)
            tap(close,"score")
            after=attack_list(capture("return",13))
            card=row["target_slot"]
            need(after["tickets"]==ticket-1 and sorted(after["finished"])==sorted([card,*before["finished"]]),
                 "Ticket or opponent result mismatch")
            row.update(status="verified",remaining=after["tickets"])
            return dict(status="verified",tickets_used=1,remaining=after["tickets"],score=row["score"],
                        promotion=rank,probe=row["frames"]["return"]["probe"])
        finally:
            save(path,row)


def audit(root, now):
    day=cycle_game_day(now)
    wins=[]
    for path in sorted((journal_root(root)/day).glob("exercise-[123].json"),reverse=True):
        row=mg.load(path)
        ticket=int(path.stem[-1])
        need(row==seal(row) and row["day"]==day and row["ticket"]==ticket
             and row["phase"]=="exercise","Changed exercise receipt")
        if row["status"]!="verified":
            return dict(status="unresolved_no_replay",verified_wins=wins)
        need(row["actions"]==["ticket","start"] and row["remaining"]==ticket-1,
             "Invalid exercise actions")
        original,reviewed=guest_frame(root,row["reviewed"],"gf2",now,archive=True)
        previous=stamp(original["captured_at"])
        pages={}
        for role in ("list","offer","checked","formation","ready","victory","result","score","return"):
            entry=row["frames"][role]
            doc,pages[role]=guest_frame(root,entry["probe"],"gf2",now,archive=True)
            at=stamp(doc["captured_at"])
            need(doc["frame"]==entry["frame"] and row["guest"]==doc["identity"]==original["identity"]
                 and at==stamp(entry["captured_at"]) and cycle_game_day(at)==day and at>previous,
                 "Invalid attack guest or time")
            previous=at
        start,end=attack_list(pages["list"]),attack_list(pages["return"])
        slots=[round((card["center"][0]-88)/248)+1 for card in start["targets"] if card["power"]==row["target"]]
        slot=row.get("target_slot",slots[0] if len(slots)==1 else None)
        need(start==attack_list(reviewed) and start["tickets"]==ticket and end["tickets"]==ticket-1
             and slot in slots and sorted(start["finished"]+[slot])==sorted(end["finished"]),
             "Unverified ticket or opponent")
        need(opponent_detail(pages["checked"],row["target"])==opponent_detail(pages["offer"],row["target"])
             and exercise_squad(pages["ready"])[0]==exercise_squad(pages["formation"])[0]==row["team"],
             "Unexpected exercise cost or deployment")
        victory(pages["victory"])
        need(promotion(pages["result"])==row.get("promotion") and victory(pages["score"],score=True)==row["score"],
             "Unexpected exercise result")
        wins.append(dict(ticket=ticket,score=row["score"],remaining=row["remaining"]))
    return dict(status="verified" if wins else "unattempted",verified_wins=wins)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe-proof")
    parser.add_argument("--monitor",choices=("1","2","3"))
    parser.add_argument("--execute",action="store_true")
    args=parser.parse_args()
    if not args.execute:
        print(json.dumps(dict(phase="exercise-attack",max_tickets=1,game_action_performed=False)))
    else:
        try:
            need(bool(args.probe_proof)!=bool(args.monitor),"Specify a single exercise step")
            result=monitor(runtime_root(),args.monitor) if args.monitor else run(runtime_root(),args.probe_proof)
            print(json.dumps(result,ensure_ascii=False))
        except (Blocked,ValueError,KeyError,RuntimeError,OSError) as exc:
            print(json.dumps(dict(status="review_required",reason=str(exc),do_not_retry=True),ensure_ascii=False))
            raise SystemExit(2)
