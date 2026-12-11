"""Respond to visible quest controls while the main worker retains the game input lock."""
import json
from pathlib import Path
import re
import time
from runner import atomic_json,exclusive_lock
from azur_session_stages import quest_interaction

import argparse
def read(p):
    # A Windows reader can briefly race the producer's atomic replace.
    until = time.monotonic()+2
    while True:
        try:
            return json.loads(p.read_text("utf-8-sig"))
        except PermissionError as exc:
            if getattr(exc,"winerror",None) not in (5,32,33) or time.monotonic()>=until:
                raise
            time.sleep(.05)


def decide(q,rows,attempt):
    text=[r["text"] for r in rows]
    if q.get("quest"):
        goal=" ".join(r["text"] for r in rows if r["at"][0]<320 and 108<r["at"][1]<302)
        primary=q.get("prompt",{}).get("primary","")
        if q.get("prompt",{}).get("has_interact_f") and quest_interaction(goal,primary):
            return {"action":"interact","text":primary}
        ranges=q.get("ranges",[])
        reference=q.get("target_distance_m")
        if reference is not None:
            plausible=[m for m in ranges if abs(m[0]-reference)<=max(4,min(10,reference*.08))]
            ranges=plausible
        if len(ranges)==1:
            dist,x,y=min(ranges,key=lambda m:(m[0],abs(m[1]-640)))
            row=next((r for r in rows if abs(r["at"][0]-x)<1 and abs(r["at"][1]-y)<1),None)
            if row and (dist>1 or attempt%4==0) and attempt%5!=4:return dict(row,action="approach_range")
        return {"action":("look_left","look_down","look_right","look_up")[attempt%4]}
    for row in rows:
        if re.fullmatch(r"[iI|!>»›\s]*SKIP",row["text"].rstrip(".。"),re.I) and row["at"][1]<80:
            return dict(row,action="select")
    if any("确认跳过本段剧情" in t or "是否传送至目标附近" in t for t in text):
        return next((dict(r,action="select") for r in rows if r["text"]=="确认"),None)
    return None

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path,help="existing quest observation directory")
    parser.add_argument("--since-token", type=int, default=0, help="Accept observations created by this run")
    args=parser.parse_args()
    base=args.directory.resolve()
    if not base.is_dir():
        parser.error("observation directory does not exist")
    with exclusive_lock(base/"quest-operator.lock"):
        last=None;attempt=0;quest=None;best=None;stale=0
        while True:
            ticket=base/"quest-observation.json"
            if not ticket.exists():
                time.sleep(.4)
                continue
            q=read(ticket)
            if (q.get("phase")=="reading" and q.get("token")!=last and int(q["token"])>=args.since_token
                    and 0<=time.time()-int(q["token"])/1e9<150):
                if quest!=q.get("quest"):
                    attempt=0;quest=q.get("quest");best=None;stale=0
                distance=min((m[0] for m in q.get("ranges",[])),default=None)
                if distance is not None and (best is None or distance<best):
                    best=distance;stale=0
                elif quest:stale+=1
                source=Path(q["observation"]).resolve()
                if source.parent != base:
                    raise ValueError("observation outside the selected directory")
                choice=decide(q,read(source),attempt)
                if quest and stale>=5 and choice and choice["action"]!="interact":
                    choice={"action":"hold"};stale=0;best=None
                if choice:
                    atomic_json(base/"quest-selection.json",dict(choice,token=q["token"]))
                    print(q["token"],choice,flush=True)
                    attempt+=1
                last=q["token"]
            time.sleep(.4)


if __name__=="__main__":
    main()
