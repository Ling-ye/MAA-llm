"""CN weekly commission and reception. Match pinned MAA nodes, never use a refill path."""
from datetime import date, timedelta
from functools import lru_cache
import json
import re

from ark_infrast import TASKS_SHA, pinned_bytes
from daily_vision import read_pair
from project_paths import config_path, install_path
from runner import game_day
from supervised_evidence import contained, need, seal, sha

# Load the exact stock templates. The normal Fight graph also has retry and
# refill branches. Only these positive matches are used by the weekly route.
TEMPLATES = {
    "UsePrts-Annihilation": ("Battle/UsePrts", "b9d0eed11adcb6ce30e0a8bad6025b4cd67bcf53c290b3c4c4dd1ebe0da1dda2"),
    "UsePrts-AnnihilationSuccess": ("Battle/UsePrts", "48c59f2e7d6eeb4751937fee932c3c2f98bf5d575abb97ae8df3bc1d0e6125ab"),
    "AnnihilationConfirm": ("StageNavigation/Annihilation", "daafc68157c3b140f3a54b961a323549a54dbe516e5d67c3006b4c0bce464569"),
    "EndOfActionAnnihilation": ("Battle/BattleFlag", "682e68a9f6fc3ecd3265fe8afd55ed51feaa0d2ffbe73ff72ac5991cf8e1d4d1"),
    "UnlockClues": ("InfrastPic/Clue", "b4d3b4d7a3242702613d29543ce474a9031c7c3446a69aabb1aca9cb352bbf42"),
    "InfrastClueQuickInsert": ("InfrastPic/Clue", "de5874ce5a8b532964978af395b127350f8828761814bfd308e7eca267a69fb9"),
}


@lru_cache(maxsize=2)
def definitions(root):
    need(not (root/"tasks.json").exists(), "Legacy task override")
    return json.loads(pinned_bytes(root/"tasks/tasks.json", TASKS_SHA))


def template(frame, key):
    import cv2
    import numpy as np
    root = install_path("arknights")/"resource"
    source = definitions(root)[key]
    folder, digest = TEMPLATES[key]
    raw = pinned_bytes(root/"template"/folder/(key+".png"), digest)
    ref = cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
    x,y,w,h = source["roi"]
    sample = np.asarray(frame.image)[y:y+h,x:x+w,::-1].copy()
    scores = cv2.matchTemplate(sample,ref,cv2.TM_CCOEFF_NORMED)
    _,score,_,(dx,dy) = cv2.minMaxLoc(scores)
    if score < max(.91,source.get("templThreshold",0)):
        return None
    th,tw = ref.shape[:2]
    scores[max(0,dy-th//2):dy+th//2+1,max(0,dx-tw//2):dx+tw//2+1] = 0
    need(float(scores.max()) < .90, "Ambiguous MAA template: "+key)
    return x+dx+tw//2, y+dy+th//2


def commission(frame, *, settlement=False):
    frame.reject_prompt()
    frame.one("每周报酬合成玉",(60,590,340,665))
    weekly = frame.one(r"[0-9]+/[0-9]+",(65,640,300,710)).text
    need(weekly == frame.read((92,640,255,692),r"[0-9]+/[0-9]+"),"Weekly counter disagreement")
    done,limit = read_pair(weekly)
    need(1200<=limit<=2000,"Unrecognized weekly cap")
    frame.one("剿灭委托",(150,75,335,126))
    info = dict(earned=done,cap=limit,remaining=limit-done)
    if done == limit and not settlement:
        return dict(info,status="weekly_cap")
    frame.one(".+剿灭委托",(923,63,1250,113))
    name = frame.one(r"[\u4e00-\u9fff·]{2,12}",(944,115,1260,157)).text
    frame.one(re.escape(name),(165,116,377,163))
    frame.one("阶段8/8",(540,645,743,710))
    sanity,maximum = map(int,frame.one("[0-9]+/[0-9]+",(1100,0,1280,70)).text.split("/"))
    need(0<maximum<=999 and sanity<=9999,"Unexpected sanity")
    tickets = int(frame.read((982,15,1038,61),r"[0-9]{1,2}"))
    info.update(stage=name,sanity=sanity,sanity_max=maximum,tickets=tickets)
    if done == limit:
        return dict(info,status="weekly_cap")
    start = frame.one("开始行动",(1010,625,1270,682))
    if not tickets or sanity < 25:
        return dict(info,status="no_tickets" if not tickets else "insufficient_sanity")
    if not template(frame,"UsePrts-AnnihilationSuccess"):
        toggle=template(frame,"UsePrts-Annihilation")
        need(toggle,"Full commission not available")
        return dict(info,status="select_prts",target=list(toggle))
    need(frame.read((1091,663,1237,704),r"-1-25")=="-1-25","Wrong commission price")
    return dict(info,status="ready",target=list(start.center))


def settle(before, after):
    need(before["status"]=="ready" and before["cap"]==after["cap"]
         and before["earned"]<after["earned"]<=before["cap"]
         and after["remaining"]==after["cap"]-after["earned"],"Weekly rewards did not increase")
    need(after.get("stage")==before["stage"] and after.get("tickets")==before["tickets"]-1
         and after.get("sanity_max")==before["sanity_max"]
         and before["sanity"]-after["sanity"] in (24,25),"Commission debit not proved")
    return dict(gained=after["earned"]-before["earned"],remaining=after["remaining"],
                weekly_complete=after["remaining"]==0)


def reception(frame):
    frame.reject_prompt()
    frame.one(r"会客室.*",(335,0,620,77))
    active = frame.find(r".*(?:线索交流中|正在进行线索交流|交流剩余).*")
    timer = frame.find(r"(?:剩余)?[0-9]{1,2}:[0-5][0-9]:[0-5][0-9]",(210,475,1030,718))
    if len(active)==1 and len(timer)==1:
        h,m,s = map(int,timer[0].text.removeprefix("剩余").split(":"))
        need(0<3600*h+60*m+s<=86400, "Invalid exchange timer")
        return dict(status="exchange_active",seconds=3600*h+60*m+s)
    counter = frame.one(r"[0-7]/7解锁线索",(220,582,865,715))
    placed=int(counter.text[0])
    if frame.find(r"自有库.*",(950,0,1180,70)):
        inventory = frame.one(r"自有库[0-9]+/[0-9]+",(950,0,1180,70)).text
        return dict(status="inventory_open",placed=placed,owned=read_pair(inventory[3:]),
                    selected_empty=bool(frame.find("暂无线索",(890,160,1280,575))))
    need(counter.center[0]>=510,"Close the clue inventory first")
    if placed==7:
        point=template(frame,"UnlockClues")
        need(point,"UnlockClues not available")
        return dict(status="ready",placed=7,node="UnlockClues",target=list(point))
    missing=[int(t.text) for t in frame.find("[1-7]",(262,125,1090,567))
             if t.box[3]-t.box[1]>=42]
    quick=template(frame,"InfrastClueQuickInsert")
    info=dict(placed=placed,missing=sorted(missing) if len(set(missing))==len(missing)==7-placed else None)
    if quick and frame.find("快捷置入",(1090,599,1280,707)):
        rule=definitions(install_path("arknights")/"resource")["InfrastClueQuickInsertConfirm"]
        x,y,w,h=rule["roi"]
        # Follow InfrastReceptionTask's vacancy comparison without removing placed clues.
        from supervised_evidence import Blocked
        try:
            available=int(frame.read((x,y,x+w,y+h),r"[1-7]"))
        except Blocked:
            return dict(info,status="availability_unknown")
        if info["missing"] and available==len(missing):
            dx,dy,width,height=rule["rectMove"]
            return dict(info,status="can_insert",node="InfrastClueQuickInsert",
                        target=[x+dx+width//2,y+dy+height//2])
        return dict(info,status="missing_clues",available=available)
    return dict(info,status="missing_clues")


def week(now):
    day=date.fromisoformat(game_day(now))
    return (day-timedelta(days=day.weekday())).isoformat()


def settings():
    return json.loads(config_path("daily-coverage.json").read_text(encoding="utf-8-sig"))["arknights"]


def allowance(row, policy, used):
    if row["status"] not in ("ready","select_prts"):
        return row["status"]
    if policy.get("annihilation") is not True or policy.get("stage")!=row["stage"]:
        return "stage_not_authorized"
    limit=policy.get("weekly_tickets")
    keep=policy.get("reserve_sanity")
    need(type(limit) is int and 1<=limit<=10 and type(keep) is int and 0<=keep<=999,"Invalid weekly limits")
    if used>=limit:
        return "configured_limit"
    return row["status"] if row["sanity"]-25>=keep else "sanity_reserved"


def history(root,now,action):
    from mumu_guest import proof
    from mumu_daily import binding
    from supervised_evidence import stamp
    period=week(now) if action=="annihilation" else game_day(now)
    folder=contained(root, f"state/ark-weekly/{period}/{action}")
    rows=[]
    for index,path in enumerate(sorted(folder.glob("*.json")),1):
        row=json.loads(path.read_bytes())
        need(path.name==f"{index:02}.json" and row==seal(row) and row["period"]==period
             and row["action"]==action and row["index"]==index,"Invalid weekly journal")
        previous=None
        for ref in row["frames"]:
            at=stamp(ref["captured_at"])
            doc=proof(root,ref["probe"],"arknights",binding("arknights"),at)
            need(at<=now and (previous is None or previous<at) and game_day(at)==row["day"]
                 and (week(at) if action=="annihilation" else game_day(at))==period
                 and doc["identity"]==row["session"] and "navigation_anchor" not in doc
                 and ref==dict(doc["frame"],probe=ref["probe"],captured_at=doc["captured_at"]),
                 "Invalid weekly session or frame order")
            previous=at
        if row["status"]=="verified":
            expected=4+int("selection" in row) if action=="annihilation" else 3 if row["before"]["status"]=="can_insert" else 2
            need(len(row["frames"])==len({f["sha256"] for f in row["frames"]})==expected,
                 "Missing or duplicated weekly evidence")
            if action=="annihilation":
                need(settle(row["before"],row["after"])==row["result"],"Invalid commission result")
                if "selection" in row:
                    need(row["selection"]["status"]=="select_prts" and all(
                         row["before"][key]==row["selection"][key] for key in
                         ("stage","cap","earned","tickets","sanity","sanity_max")),"Mismatched PRTS receipt")
            else:
                need(row["after"]["status"]=="exchange_active" and row["after"]["seconds"]>0
                     and row["result"]==dict(exchange_remaining_seconds=row["after"]["seconds"]),
                     "Missing exchange countdown")
        rows.append(row)
    return folder,rows
