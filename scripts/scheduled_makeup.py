"""Explicit same-day, supervised makeup. Never reopen the original daily batch."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import launch_memory
from project_paths import require_execution, runtime_root
from runner import atomic_json, exclusive_lock, game_day
from scheduled_daily import (ORDER, OBSERVATION_ERRORS, facts, inventories, local_file,
                             options, read, route_ready, target_inventory)
from game_report import report

# This route currently covers only the two games with independently reviewed
# same-day recovery paths. Never launch the original daily opening pipeline.
GAMES = ("arknights", "endfield")


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",", ":")).encode("utf-8")).hexdigest()


def paths(root,day):
    return root/"state/scheduled-daily"/(day+".json"), root/"state/scheduled-makeup"/(day+".json")


def original_entry(original,game,day):
    if original.get("game_day")!=day:
        raise ValueError("Original batch game day mismatch")
    entry=original.get("results",{}).get(game)
    if not entry or not entry.get("reported") or entry.get("evidence",{}).get("status") not in ("partial","blocked") or entry["evidence"].get("exit_verified") is not True:
        raise ValueError("Makeup requires an original partial/blocked report delivered and exit verified")
    return entry


def explicit_request(args,now,day):
    requested=dt.datetime.fromisoformat(args.requested_at)
    if (not re.fullmatch(r"Sentinel_[a-fA-F0-9]+",args.request_id) or requested.tzinfo is None
            or requested>now or game_day(requested)!=day):
        raise ValueError("An explicit current-game-day user request is required")
    return {"message_id":args.request_id,"requested_at":requested.isoformat()}


def active_original(original):
    return bool(original.get("selected") or original.get("active") or original.get("cloud_pair")=="in_progress"
                or set(original.get("results",{}))!=set(ORDER)
                or any(not r.get("reported") for r in original.get("results",{}).values()))


def launch_client(game):
    """Use the published dedicated routes; startup is only a request, not login proof."""
    command=[sys.executable,"-B","-X","utf8",str(Path(__file__).with_name("prepare_game.py")),"--game",game,"--execute"]
    p=subprocess.run(command,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=180)
    return {"returncode":p.returncode,"output":p.stdout[-12000:],"error":p.stderr[-4000:]}


def step(args,root,policy,*,observe=inventories,targets=target_inventory,ready=route_ready,
         memory_sample=launch_memory.snapshot,memory_policy=launch_memory.policy,
         authorize=require_execution,launcher=launch_client,clock=None):
    now=clock or dt.datetime.now(dt.timezone.utc)
    day=game_day(now)
    game=args.game
    if game not in GAMES or not os.environ.get("MAA_RUNTIME_ROOT"):
        raise ValueError("Select a supported game and explicit runtime root")
    request=explicit_request(args,now,day)
    original_path,state_path=paths(root,day)
    if not original_path.is_file():
        raise ValueError("No original batch; use the normal coordinator")
    if args.action=="status":
        original=read(original_path)
        entry=original_entry(original,game,day)
        state=read(state_path) if state_path.exists() else {"game_day":day,"records":{}}
        return {"game_day":day,"game":game,"original_sha":digest(entry),"original_active":active_original(original),"makeup":state["records"].get(game)},0
    if (root/"STOP").exists():
        raise ValueError("STOP prevents makeup")
    state_path.parent.mkdir(parents=True,exist_ok=True)
    # The same original batch lock prevents a race with its normal dispatcher.
    with exclusive_lock(original_path.with_suffix(".lock")):
        with exclusive_lock(state_path.with_suffix(".lock")):
            original=read(original_path)
            if "dot" in original:
                from supervised_evidence import seal
                runs = original["dot"]["runs"].get(game, [])
                if (seal(original) != original or len(runs) != 1
                        or runs[0].get("status") != "closed" or runs[0].get("unresolved")
                        or runs[0].get("queue")):
                    raise ValueError("Inspect automatic follow-up before a manual makeup")
            entry=original_entry(original,game,day)
            source=digest(entry)
            if dt.datetime.fromisoformat(request["requested_at"])<dt.datetime.fromisoformat(entry["evidence"]["reviewed_at"]):
                raise ValueError("Explicit makeup request must follow the original reviewed outcome")
            state=read(state_path) if state_path.exists() else {"game_day":day,"records":{}}
            records=state["records"]
            if state["game_day"]!=day or not isinstance(records,dict) or not set(records)<=set(GAMES):
                raise ValueError("Invalid makeup journal")
            previous=records.get(game)
            if previous and (previous["original_sha"]!=source or previous["request"]!=request):
                raise ValueError("Makeup already belongs to another request or changed original; inspect without replay")
            if args.action in ("preflight","claim"):
                if previous:
                    return {"status":"makeup_already_claimed","game":game,"makeup":previous},0
                if active_original(original) or any(r["status"]!="reported" for r in records.values()):
                    return {"status":"waiting","reason":"Original batch or previous makeup has not handed off and reported"},2
                host=observe()
                occupied={g:targets(g,host) for g in ORDER}
                if any(occupied.values()) or any(r["game"]=="worker" or r["name"]=="maa" for r in host):
                    return {"status":"waiting","reason":"Managed clients/controllers still live","occupancy":occupied},2
                review=ready(game,host)
                if review:
                    return {"status":"waiting","reason":"Target unexpectedly still active"},2
                config=memory_policy()
                sample=memory_sample(root)
                chosen,waiting=launch_memory.choose([(game,False)],config,sample["budget_mib"],
                    occupied=sample["warming"],reserve=sample.get("warming_reserve_mib",0))
                if not chosen or sample["warming"]:
                    return {"status":"waiting","reason":"Memory handoff not ready","waiting":waiting,"memory":sample},2
                if (root/"STOP").exists() or game_day(clock or dt.datetime.now(dt.timezone.utc))!=day:
                    raise ValueError("STOP or game day changed during review")
                result={"status":"makeup_ready","game":game,"game_day":day,"original_sha":source,
                        "original_report":entry["evidence"],"request":request,"memory":sample,
                        "instructions":"Open only the dedicated client. Recheck live screens and original receipts; resume only confirmed missing actions and new natural resources. No full daily replay."}
                if args.action=="preflight":
                    return result,0
                if not args.execute or args.original_sha!=source:
                    raise ValueError("Claim needs --execute and the original report SHA from preflight")
                authorize(game)
                records[game]={"status":"claimed","game":game,"request":request,"original_sha":source,
                               "claimed_at":now.isoformat(),"memory":sample}
                atomic_json(state_path,state)
                return {**result,"status":"makeup_claimed","dispatch_claimed":[game]},0
            if not args.execute or not previous:
                raise ValueError("Only a claimed makeup can be recorded/reported")
            if args.action=="launch":
                if previous["status"]!="claimed" or "launch" in previous:
                    return {"status":"makeup_launch_already_requested","game":game,"launch":previous.get("launch")},0
                if active_original(original):
                    raise ValueError("Original batch unexpectedly active")
                host=observe()
                if any(targets(g,host) for g in ORDER) or any(r["game"]=="worker" or r["name"]=="maa" for r in host):
                    return {"status":"waiting","reason":"Managed client/controller still live"},2
                if ready(game,host):
                    return {"status":"waiting","reason":"Target unexpectedly active"},2
                config=memory_policy(); sample=memory_sample(root)
                chosen,waiting=launch_memory.choose([(game,False)],config,sample["budget_mib"],
                    occupied=sample["warming"],reserve=sample.get("warming_reserve_mib",0))
                if not chosen or sample["warming"]:
                    return {"status":"waiting","reason":"Launch memory handoff changed","waiting":waiting},2
                authorize(game)
                if (root/"STOP").exists() or game_day(clock or dt.datetime.now(dt.timezone.utc))!=day:
                    raise ValueError("STOP or game day changed during launch review")
                previous["launch"]={"status":"requested_no_replay","at":now.isoformat(),"memory":sample}
                atomic_json(state_path,state)
                try:
                    detail=launcher(game)
                    previous["launch"].update(status="returned_unverified",detail=detail)
                except (OSError,subprocess.SubprocessError,RuntimeError) as exc:
                    previous["launch"].update(status="unknown_no_replay",reason=str(exc))
                    atomic_json(state_path,state)
                    return {"status":"makeup_launch_unknown","game":game,"launch":previous["launch"]},2
                atomic_json(state_path,state)
                return {"status":"makeup_launch_returned_unverified","game":game,"launch":previous["launch"]},0 if detail.get("returncode")==0 else 2
            if args.action=="reported":
                if previous["status"]!="recorded":
                    raise ValueError("A recorded makeup needs confirmed delivery, once")
                previous["status"]="reported"
                previous["reported_at"]=now.isoformat()
                atomic_json(state_path,state)
                return {"status":"makeup_report_acknowledged","game":game},0
            if args.action!="record" or previous["status"]!="claimed" or "launch" not in previous or not args.receipt:
                raise ValueError("Record only the active makeup after reviewed exit")
            if active_original(original):
                raise ValueError("Original batch unexpectedly active")
            host=observe()
            if any(targets(g,host) for g in ORDER) or any(r["game"]=="worker" or r["name"]=="maa" for r in host):
                return {"status":"handoff_blocked","game":game},2
            path=local_file(root,args.receipt)
            if path.suffix.lower()!=".json" or not 0<path.stat().st_size<=65536:
                raise ValueError("Local current JSON report required")
            raw=read(path)
            claimed=dt.datetime.fromisoformat(previous["claimed_at"])
            if dt.datetime.fromisoformat(raw["reviewed_at"])<claimed:
                raise ValueError("Makeup report predates the claim; original report cannot be reused")
            evidence=facts(root,raw,game,day,now,policy["max_attempts"])
            for proof in (evidence.get("progress_evidence"),evidence["stamina"].get("evidence"),evidence["activity_rewards"].get("evidence")):
                if proof and dt.datetime.fromtimestamp(local_file(root,proof["path"]).stat().st_mtime,dt.timezone.utc)<claimed:
                    raise ValueError("Makeup proof predates claim")
            if (root/"STOP").exists() or game_day(clock or dt.datetime.now(dt.timezone.utc))!=day:
                raise ValueError("STOP or game day changed during review")
            evidence["exit_verified"]=True
            previous.update(status="recorded",evidence=evidence,recorded_at=now.isoformat(),
                            report=report(policy["games"][ORDER.index(game)]["label"]+" (makeup)",evidence))
            atomic_json(state_path,state)
            return {"status":"makeup_report_pending","game":game,"report":previous["report"]},0


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("status","preflight","claim","launch","record","reported"))
    p.add_argument("--game",required=True,choices=GAMES)
    p.add_argument("--request-id",required=True)
    p.add_argument("--requested-at",required=True)
    p.add_argument("--original-sha")
    p.add_argument("--receipt",type=Path)
    p.add_argument("--execute",action="store_true")
    a=p.parse_args(argv)
    try:
        if ((a.action in ("status","preflight") and (a.execute or a.original_sha or a.receipt))
                or (a.action!="claim" and a.original_sha) or (a.action!="record" and a.receipt)):
            raise ValueError("Unexpected arguments for this action")
        result,code=step(a,runtime_root(),options())
    except OBSERVATION_ERRORS as exc:
        result,code={"status":"blocked","reason":str(exc)},2
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return code


if __name__=="__main__":
    raise SystemExit(main())
