"""CN chip-pack rotation, limited to the reviewed MAA supplies stages."""
from datetime import date,timedelta
import json
from pathlib import Path

from ark_rerun import rerun_plan
from project_paths import config_path,install_path
from supervised_evidence import need,sha,contained
from runner import game_day

WEEKS=("ABDCABC","ABDCABD","ABDCACD","ABDCBCD")
ANCHOR=date(2026,12,21)
CHIPS={
    "A":{"3232":"重装","3262":"医疗"},
    "B":{"3242":"狙击","3252":"术师"},
    "C":{"3212":"先锋","3272":"辅助"},
    "D":{"3222":"近卫","3282":"特种"},
}
OPEN=("AB","BD","CD","AC","AB","BCD","ACD")
COST=36
TERMINAL_SHA="2d9622694845951922c319690e221d0cf0912135305cc6d4b2c84a1eca8c609d"


def terminal_resource(maa_dir, directory):
    """Keep chip navigation in Terminal even when the home theme differs."""
    from ark_infrast import TASKS_SHA, pinned_bytes
    root = Path(maa_dir) / "resource"
    need(not (root / "tasks.json").exists(), "Legacy MAA task override")
    pinned_bytes(root / "tasks/tasks.json", TASKS_SHA)
    pinned_bytes(root / "tasks/UiTheme/Terminal.json", TERMINAL_SHA)
    overlay = Path(directory) / "chip-navigation"
    tasks = overlay / "resource/tasks"
    tasks.mkdir(parents=True, exist_ok=False)
    nodes = {
        "Terminal-Entry": {"next":["TerminalDefault","ReviewedTerminalLabel"], "onErrorNext":[]},
        "ReviewedTerminalLabel": {
            "algorithm":"OcrDetect", "text":["终端","TERMINAL","TERMiNAL"], "fullMatch":True,
            "roi":[850,70,394,135], "action":"ClickSelf", "postDelay":3000,
            "maxTimes":1, "next":["Stop"], "onErrorNext":[],
        },
    }
    (tasks / "chip-entry.json").write_text(json.dumps(nodes, ensure_ascii=False), encoding="utf8")
    return overlay


def rotation(day):
    current=date.fromisoformat(day)
    monday=current-timedelta(days=current.weekday())
    index=((monday-ANCHOR).days//7)%len(WEEKS)
    week=WEEKS[index]
    group=week[current.weekday()]
    need(group in OPEN[current.weekday()],"Chip timetable inconsistent")
    return dict(game_day=day,week=index+1,week_start=monday.isoformat(),group=group,
                stage=f"PR-{group}-2",classes=list(CHIPS[group].values()),cost=COST,
                schedule=[f"PR-{letter}-2" for letter in week])


def plan(now=None):
    cfg=json.loads(config_path("daily-coverage.json").read_text(encoding="utf-8-sig"))["arknights"]
    result=rotation(game_day(now))
    if rerun_plan(now)["status"] not in ("disabled","outside_battle_window"):
        return dict(result,status="event_priority",enabled=False)
    if cfg.get("chip_packs") is not True:
        return dict(result,status="not_enabled",enabled=False)
    return dict(result,status="review_required",enabled=True,natural_only=True,
                command="runner.py --chip-home-probe <probe> --stage-reviewed")


def home_sanity(frame):
    frame.reject_prompt()
    frame.one("(?i)TERMINAL",(850,70,1244,205))
    frame.one("(?i)OPERATOR",(975,288,1266,415))
    frame.one("采购中心",(730,383,981,485))
    frame.one(r"理智/[1-9]\d{1,2}",(695,208,944,289))
    value=frame.one(r"[0-9]{1,3}",(700,112,885,221),.93)
    box=(746,131,872,222) if len(value.text)==3 else value.box
    need(frame.read(box,r"[0-9]{1,3}")==value.text,"Sanity readings disagree")
    return int(value.text)


def check_resources(choice):
    root=install_path("arknights")/"resource"
    rows=json.loads((root/"stages.json").read_bytes())
    match=[v for v in rows if v["code"]==choice["stage"]]
    group=choice["group"]
    need(len(match)==1 and match[0]["apCost"]==COST and match[0]["stageId"]==f"pro_{group.lower()}_2"
         and {v["itemId"] for v in match[0]["dropInfos"] if v["dropType"]=="NORMAL_DROP"}==set(CHIPS[group]),
         "Pinned MAA chip stage, cost or drops changed")


def chip_results(events,group,limit):
    counts={name:0 for name in CHIPS[group].values()}
    for event in events:
        info=event.get("details",{})
        if info.get("what")!="StageDrops":
            continue
        data=info["details"]
        level=data["stage"]
        need(event.get("msg")==20003 and info.get("taskchain")=="Fight" and data["stars"]==3
             and level["stageCode"]==f"PR-{group}-2" and level["stageId"]==f"pro_{group.lower()}_2",
             "Wrong chip stage or incomplete clear")
        chips=[v for v in data["drops"] if v["itemId"] in CHIPS[group]]
        need(len(chips)==1 and type(chips[0]["quantity"]) is int and chips[0]["quantity"]==1,
             "Missing or ambiguous chip-pack drop")
        counts[CHIPS[group][chips[0]["itemId"]]]+=1
    n=sum(counts.values())
    need(n<=limit,"Unexpected duplicate settlements")
    return dict(status="drops_verified" if n==limit and n else "partial",runs=n,requested=limit,
                sanity_cost=n*COST,drops=counts)


def audit(root,now):
    day=game_day(now)
    file=root/"state"/f"arknights-{day}.json"
    if not file.exists():
        return dict(status="unattempted")
    row=json.loads(file.read_bytes())
    proof=row.get("stage_review") or {}
    if not proof.get("group"):
        return dict(status="other_daily_attempt",do_not_replay=True)
    choice=rotation(day)
    need(row["day"]==day and all(proof[k]==v for k,v in choice.items()),"Unexpected chip run")
    need(proof["runs"]==runs_for(proof["sanity"])>0 and
         sha(contained(root,proof["frame"]["path"]).read_bytes())==proof["frame"]["sha256"],
         "Chip count or home frame changed")
    if row["status"]!="automation_completed_unverified":
        return dict(status="unresolved_no_replay")
    folder=contained(root/"runs",row["run_dir"])
    config=folder/"config.json"
    events=folder/"00-Fight/events.jsonl"
    need(sha(config.read_bytes())==row["config_sha256"] and json.loads(config.read_bytes())["fallback_review"]==proof
         and sha(events.read_bytes())==row["chip_events_sha256"] and row["tasks"][0]["status"]=="maa_completed",
         "Changed chip evidence")
    result=chip_results([json.loads(line) for line in events.read_bytes().splitlines()],choice["group"],proof["runs"])
    need(result==row["chip_result"],"Changed chip result")
    return dict(result,stage=choice["stage"],do_not_replay=True)


def runs_for(sanity):
    need(type(sanity) is int and 0<=sanity<=999,"Invalid natural sanity")
    return sanity//COST


def prepare(root,config,ref,now):
    from daily_vision import guest_frame
    from supervised_evidence import stamp
    from mumu_daily import load_record
    from runner import check_ark_instance
    from ark_weekly import history
    choice=plan(now)
    need(choice["enabled"] and config.get("ready") is True and not config.get("fight",{}).get("enabled")
         and config["expected_version"]=="v6.22.0","Review the fallback opt-in and base config")
    check_ark_instance(config)
    for item in ("sanity-event-stage","sanity-tl9"):
        row=load_record(root,"arknights",item,now)
        need(not row or row["status"]=="observed_ineligible","Review prior sanity transaction")
    need(all(row["status"]=="verified" for row in history(root,now,"annihilation")[1]),
         "Review weekly commission first")
    doc,pic=guest_frame(root,ref,"arknights",now)
    need(game_day(stamp(doc["captured_at"]))==game_day(now),"Earlier day")
    check_resources(choice)
    value=home_sanity(pic)
    runs=runs_for(value)
    need(runs>0,"Natural sanity insufficient")
    return dict(choice,probe=ref,identity=doc["identity"],frame=doc["frame"],sanity=value,runs=runs)


def check_live(root,proof):
    from runner import load_config
    from mumu_guest import Guest,config,utcnow,stop
    from daily_vision import Frame
    stop(root)
    current=prepare(root,load_config(config_path("arknights.json")),proof["probe"],utcnow())
    need(current==proof,"Policy, reviewed frame or instance changed")
    who,raw,at,_=Guest(root,"arknights",config("arknights")).capture()
    need(who==proof["identity"] and home_sanity(Frame(raw,"arknights"))==proof["sanity"]
         and (utcnow()-at).total_seconds()<15 and game_day(at)==game_day(),"Stage or sanity changed")
    stop(root)
