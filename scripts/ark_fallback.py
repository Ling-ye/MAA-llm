"""CN chip-pack rotation, limited to the reviewed MAA supplies stages."""
from datetime import date,timedelta
import json
import re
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


def makeup_journal(root, day):
    return root / "state" / f"arknights-{day}.chip-makeup.json"


def makeup_source(root, proof, digest, now):
    """Bound the explicitly requested second natural batch to a complete first batch.

    Original journal and all receipts stay in place. A fresh visible balance must be
    consistent with the previous natural-only batch plus elapsed natural recovery.
    """
    day = game_day(now)
    original = root / "state" / f"arknights-{day}.json"
    need(original.is_file() and sha(original.read_bytes()) == digest,
         "Original chip receipt changed or absent")
    result = audit(root, now)
    need(result["status"] == "drops_verified", "Original batch must have verified drops")
    row = json.loads(original.read_bytes())
    check_parent(proof, row, result, day)
    return dict(proof, makeup_of=digest)


def check_parent(proof, row, result, day):
    from supervised_evidence import stamp
    previous = row["stage_review"]
    seen = stamp(proof["captured_at"])
    finish = stamp(row["ended"])
    start = stamp(row["started"])
    need(previous["stage"] == proof["stage"] and previous["group"] == proof["group"]
         and game_day(seen) == day and finish <= seen and start <= finish,
         "Previous stage/day changed or new home predates settlement")
    maximum = previous["sanity"] - result["sanity_cost"] + 1 + int((seen-start).total_seconds()//360)
    need(proof["sanity"] <= maximum and proof["runs"] == runs_for(proof["sanity"]),
         "Fresh sanity exceeds plausible natural recovery")


def audit_makeup(root, now):
    """Independently verify a requested second batch; never mask original results."""
    day=game_day(now)
    journal=makeup_journal(root,day)
    if not journal.exists():
        return {"status":"unattempted"}
    row=json.loads(journal.read_bytes())
    proof=row["stage_review"]
    need(makeup_source(root, proof, proof["makeup_of"], now) == proof, "Wrong parent batch")
    return check_supplement(root, day, row, proof)


def check_supplement(root, day, row, proof):
    need(row["game"]=="arknights" and row["day"]==day
         and sha(contained(root,proof["frame"]["path"]).read_bytes())==proof["frame"]["sha256"],
         "Makeup receipt or reviewed frame changed")
    if row["status"]!="automation_completed_unverified":
        return dict(status="unresolved_no_replay",do_not_replay=True,makeup_of=proof["makeup_of"])
    folder=contained(root/"runs",row["run_dir"])
    config=folder/"config.json"
    events=folder/"00-Fight/events.jsonl"
    need(sha(config.read_bytes())==row["config_sha256"]
         and json.loads(config.read_bytes())["fallback_review"]==proof
         and sha(events.read_bytes())==row["chip_events_sha256"]
         and len(row["tasks"])==1 and row["tasks"][0]["type"]=="Fight"
         and row["tasks"][0]["status"]=="maa_completed", "Makeup raw receipt changed")
    result=chip_results([json.loads(line) for line in events.read_bytes().splitlines()],proof["group"],proof["runs"])
    need(result==row["chip_result"],"Makeup chip result changed")
    return dict(result,stage=proof["stage"],do_not_replay=True,makeup_of=proof["makeup_of"])


def dot_journal(root, day, intent):
    need(re.fullmatch(r"[a-f0-9]{64}", intent), "Invalid Dot intent")
    # Keep headroom for the atomic writer's suffix on Windows. Verify the full ID in the receipt.
    return root / "state" / f"arknights-{day}.chip-dot-{intent[:32]}.json"


def latest_chip(root, now, *, before_intent=None):
    """Validate every link. A fork, missing parent or unfinished fight blocks all new fights."""
    from dot_daily import load_day
    day = game_day(now)
    path = root / "state" / f"arknights-{day}.json"
    result = audit(root, now)
    manual = makeup_journal(root, day)
    if manual.is_file():
        result, path = audit_makeup(root, now), manual
    data = load_day(root, day)
    journal = data.get("dot", {}).get("runs", {}).get("arknights", [])
    expected = set()
    for run in journal:
        for event in run["events"]:
            if event["item"] != "chip-packs" or "chip_makeup_of" not in event:
                continue
            token = event["intent_id"]
            child = dot_journal(root, day, token)
            if token == before_intent:
                if child.exists():
                    expected.add(child)
                continue
            need(result["status"] == "drops_verified" and path.is_file()
                 and sha(path.read_bytes()) == event["chip_makeup_of"] and child.is_file(),
                 "Missing chip settlement or changed parent")
            row = json.loads(child.read_bytes())
            proof = row["stage_review"]
            need(proof["dot_intent"] == token and proof["makeup_of"] == event["chip_makeup_of"]
                 and proof["runs"] == event["count"] and proof["frame"]["sha256"] == event["before"]["sha256"],
                 "Dot intent/settlement differs")
            check_parent(proof, json.loads(path.read_bytes()), result, day)
            result = check_supplement(root, day, row, proof)
            expected.add(child)
            path = child
    need(expected == set((root/"state").glob(f"arknights-{day}.chip-dot-*.json")),
         "Unlinked supplementary chip receipt")
    need(result["status"] in ("drops_verified", "unattempted"), "Unresolved chip batch")
    return path, result


def bind_dot_chip(root, now, proof, token, parent):
    from dot_daily import live_intent
    from supervised_evidence import stamp
    row = live_intent(root, now, "arknights", token, "chip-packs")
    need(row.get("chip_makeup_of") == parent and row["step"]["target"] == proof["stage"]
         and row["count"] == proof["runs"] and row["quote"]["remaining"] == proof["sanity"]
         and row["before"]["sha256"] == proof["frame"]["sha256"],
         "Current chip quote differs from the Dot intent")
    need(0 <= (now-stamp(row["at"])).total_seconds() <= 60, "Expired chip intent")
    if parent:
        prior, result = latest_chip(root, now, before_intent=token)
        need(sha(prior.read_bytes()) == parent, "Dot chip grant is not bound to the last settlement")
        check_parent(proof, json.loads(prior.read_bytes()), result, game_day(now))
        proof = dict(proof, makeup_of=parent)
    return dict(proof, dot_intent=token)


def prepare(root,config,ref,now,makeup_of=None,dot_intent=None):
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
    proof = dict(choice,probe=ref,identity=doc["identity"],frame=doc["frame"],sanity=value,runs=runs)
    from dot_daily import followup_intent
    active_intent = followup_intent(root, "arknights", "chip-packs", now)
    if active_intent:
        need(dot_intent == active_intent["intent_id"], "Wrong Dot chip scope")
    if dot_intent:
        return bind_dot_chip(root, now, dict(proof, captured_at=doc["captured_at"]), dot_intent, makeup_of)
    if makeup_of:
        need(not list((root/"state").glob(f"arknights-{game_day(now)}.chip-dot-*.json")),
             "Existing Dot chip batches must not be replayed by manual makeup")
        return makeup_source(root, dict(proof,captured_at=doc["captured_at"]), makeup_of, now)
    return proof


def check_live(root,proof):
    from runner import load_config
    from mumu_guest import Guest,config,utcnow,stop
    from daily_vision import Frame
    stop(root)
    current=prepare(root,load_config(config_path("arknights.json")),proof["probe"],utcnow(),proof.get("makeup_of"),proof.get("dot_intent"))
    if proof.get("makeup_of") or proof.get("dot_intent"):
        if not proof.get("makeup_of"):
            journal = root / "state" / ("arknights-" + proof["game_day"] + ".json")
        elif proof.get("dot_intent"):
            journal = dot_journal(root, proof["game_day"], proof["dot_intent"])
        else:
            journal = makeup_journal(root, proof["game_day"])
        need(journal.is_file(), "Missing makeup reservation")
        entry=json.loads(journal.read_bytes())
        need(entry.get("status")=="running" and entry.get("stage_review")==proof,
             "Makeup reservation does not match current proof")
    need(current==proof,"Policy, reviewed frame or instance changed")
    who,raw,at,_=Guest(root,"arknights",config("arknights")).capture()
    need(who==proof["identity"] and home_sanity(Frame(raw,"arknights"))==proof["sanity"]
         and (utcnow()-at).total_seconds()<15 and game_day(at)==game_day(),"Stage or sanity changed")
    stop(root)
