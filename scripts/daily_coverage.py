"""Read-only, deterministic supplement to the existing MAA ledgers. Never sends input."""
import argparse
import datetime as dt
import json
from pathlib import Path

from daily_vision import Frame, guest_frame
from project_paths import config_path, runtime_root
from runner import game_day
from supervised_evidence import Blocked, contained, need, stamp

PAGES={
    "arknights":("annihilation","reception","chip-home"),
    "gf2":("orders","achievements","periodic","hunter-array","array-goals","morph-goals",
           "simulation","drill","training","training-rewards","voyage","voyage-track","travel","boss","boss-roster","boss-deployment",
           "boss-score","boss-goals","peak","exercise","exercise-progress","attack-list","plant-rewards","leisure",
           "frontier","frontier-bounty","cake","cake-pickup","frontline","frontline-full","echo","relic-warehouse","destiny-goals","dispatch-level"),
    "endfield":("medicine-notice","clue-storage","transfers","wallet","site","activity","weekly","overflow-card","signin-mail","quick-quote","gift-shelf"),
}


def profile(game):
    return json.loads(config_path("daily-coverage.json").read_text(encoding="utf-8-sig"))[game]


def plan(game):
    if game not in PAGES:
        return None
    p=profile(game)
    commands=[]
    if game=="arknights":
        commands=[dict(item=k,enabled=p.get(k) is True,
                       command=f"ark_operations_v2.py --weekly-action {k} --page-probe <probe>")
                  for k in ("annihilation","reception")]
        import ark_fallback
        chips=ark_fallback.plan()
        commands.append(dict(item="chip-packs",enabled=p.get("chip_packs") is True and chips["enabled"],
                             stage=chips["stage"],schedule=chips["schedule"],cost=chips["cost"],
                             command="runner.py --chip-home-probe <probe> --stage-reviewed"))
    if game=="gf2":
        from gf2_bonus import PHASES,enabled
        commands=[dict(item=k,enabled=enabled(k,p),
                       command=f"gf2_native.py run --phase {k} --probe-proof <probe>") for k in (*PHASES,"conquest-turn")]
        commands.append(dict(item="frontline",enabled=p.get("frontline_claims") is True,
                             command="mumu_guest.py frontline-claim --game gf2 --probe-proof <probe> --reviewed-frame --reviewed-account-and-history"))
        limit=p.get("exercise_attack_limit")
        commands.append(dict(item="exercise-attack",enabled=type(limit) is int and limit>0,
                             command="workflow.py step --game gf2 --step exercise-attack --probe-proof <probe>"))
        for name, key in (("frontier-bounty","frontier_rewards"),("frontier-goals","frontier_rewards"),
                          ("sports-rewards","sports_rewards"),("drill-rewards","drill_rewards"),
                          ("tea-level-rewards","tea_level_rewards"),("array-goals","array_goals"),
                          ("morph-goals","morph_goals"),
                          ("training-rewards","training_rewards"),
                          ("voyage-mileage","voyage_mileage"),
                          ("voyage-resource","voyage_resource"),
                          ("travel-xp","travel_rewards"),("travel-free","travel_rewards"),
                          ("frontier-raid-orders","frontier_rewards"),("destiny-goals","destiny_goals"),
                          ("boss-goals","boss_goals"),("achievements","achievements"),
                          ("plant-rewards","plant_rewards"),("exercise-chests","exercise_rewards"),
                          ("squad-second-daily","squad_second_daily"),("squad-second-duty","squad_second_duty")):
            commands.append(dict(item=name,enabled=p.get(key) is True,
                                 command=f"workflow.py step --game gf2 --step {name} --probe-proof <probe>"))
    if game=="endfield":
        commands=[dict(item="signin-mail",enabled=p.get("signin_mail") is True,
                       command="endfield_cloud.py signin-mail --home-evidence <frame>"),
                  dict(item="weekly-rewards",enabled=p.get("weekly_rewards") is True,
                       command="endfield_cloud.py weekly-rewards --home-evidence <frame>"),
                  dict(item="expiring-medication",enabled=p.get("expiring_medication",{}).get("enabled") is True,
                       command="endfield_cloud.py expiring-medication --home-evidence <frame>")]
    return dict(readers=list(PAGES[game]),inspect=f"daily_coverage.py read --game {game} --page <page> --frame <PNG>",
                audit=f"daily_coverage.py audit --game {game}",execution_flag="--execute",
                actions=commands,requires_current_authorization=True,game_action_performed=False)


def restricted_review(game,page,data,policy):
    """Only propose an exact locally configured target. No gesture or implicit unlock."""
    if game=="gf2" and page=="orders":
        orders=data["visible_goals"]
        n,target=orders.get("契合度",(0,0))
        gift=policy.get("gift",{})
        recipient,item,limit=(gift.get(k) for k in ("recipient","item","limit"))
        result=dict(premium_purchase=False,remaining_gifts=target-n if target else None)
        if target==5 and n<target and type(limit) is int and 1<=limit<=5 and all(
                isinstance(v,str) and v.strip() and v==v.strip() for v in (recipient,item)):
            result["review_gift"]=dict(recipient=recipient,item=item,count=max(0,min(target,limit)-n))
        return result
    if game=="gf2" and page=="echo" and data.get("status")=="choice_required":
        choice=policy.get("echo_choice")
        return dict(review_choice=choice if choice and data["choices"].count(choice)==1 else None)
    if game=="gf2" and page=="frontier" and data.get("status")=="region_review":
        target=policy.get("frontier_region")
        match=(data["available"] and not data["invested"] and data["influence"]>0 and target==data["region"])
        return dict(review_region=target if match else None)
    if game=="endfield" and page=="clue-storage":
        gift=policy.get("clue_gift",{})
        name,limit=gift.get("recipient"),gift.get("limit")
        if (data["free_slots"]==0 and isinstance(name,str) and name.strip()==name and name
                and type(limit) is int and 1<=limit<=data["owned"]):
            return dict(review_recipient=name,maximum=limit)
    return {}


def audit(root,game,now):
    day=game_day(now)
    items={}
    if game=="arknights":
        from ark_weekly import history
        import ark_fallback
        items["chip-packs"]=ark_fallback.audit(root,now)
        makeup=ark_fallback.audit_makeup(root,now)
        if makeup["status"]!="unattempted":
            items["chip-packs-makeup"]=makeup
        for action in ("annihilation","reception"):
            _,rows=history(root,now,action)
            pending=any(r["status"]!="verified" for r in rows)
            items[action]=dict(status="unresolved_no_replay" if pending else "verified" if rows else "unattempted",
                               verified=sum(r["status"]=="verified" for r in rows),
                               latest=rows[-1].get("result") if rows else None)
    if game=="gf2":
        from gf2_bonus import PHASES, audit as verify_phase
        from gf2_earned import audit as verify_claims
        from gf2_exercise import audit as verify_attacks
        from gf2_native import cycle_game_day
        day=cycle_game_day(now)
        items={k:verify_phase(root,day,k,now) for k in PHASES}
        items.update(verify_claims(root,now))
        items["exercise-attack"]=verify_attacks(root,now)
    if game=="endfield":
        from endfield_extras import audit_extra
        from maa_source import checkout
        items={k:audit_extra(root,checkout("endfield"),day,k) for k in ("weekly-rewards","expiring-medication","signin-mail")}
    hold=[k for k,v in items.items() if v["status"] in ("unresolved_no_replay","battle_failed","partial")]
    return dict(status="hold" if hold else "audit",game_day=day,items=items,do_not_replay=hold,
                daily_gate_updated=False,ledger_updated=False)


def analyse(frame,page,now):
    game=frame.game
    need(page in PAGES[game],"Wrong game for this screen")
    if game=="arknights":
        import ark_weekly as a
        if page=="chip-home":
            import ark_fallback
            current=ark_fallback.plan(now)
            sanity=ark_fallback.home_sanity(frame)
            return dict(current,sanity=sanity,affordable_runs=ark_fallback.runs_for(sanity))
        return (a.commission if page=="annihilation" else a.reception)(frame)
    if game=="gf2":
        import gf2_coverage as g
        frame.reject_prompt()
        return getattr(g,page.replace("-","_"))(frame)
    import endfield_coverage as e
    if page=="overflow-card":
        from endfield_valley_overflow import locate_card
        return locate_card(frame)
    if page=="medicine-notice":
        return e.medicine_notice(frame,now)
    if page=="activity":
        from endfield_cloud_vision import activity
        import numpy as np
        return activity(np.asarray(frame.image)[:,:,::-1].copy())
    return getattr(e,page.replace("-","_"))(frame)


def evidence(root,game,ref,now,archive):
    if game!="endfield":
        doc,f=guest_frame(root,ref,game,now,archive=archive)
        return f,stamp(doc["captured_at"]),doc["identity"]
    path=contained(root,ref)
    need(path.is_file() and path.suffix.lower()==".png" and path.stat().st_size<=20*1024**2
         and any(path.is_relative_to(root/d) for d in ("evidence","runs")),"Use original cloud evidence")
    at=dt.datetime.fromtimestamp(path.stat().st_mtime,dt.timezone.utc)
    need(0 <= (now-at).total_seconds() and (archive or (now-at).total_seconds()<=300),"Cloud frame expired")
    return Frame(path.read_bytes(),game),at,None


def verify_reward(root,game,page,refs,now):
    import gf2_coverage as g
    need(game=="gf2" and page in ("frontier","exercise","peak","cake","boss") and len(refs)==3,
         "Use three full GF2 probes in order")
    before,reward,after=[evidence(root,game,k,now,True) for k in refs]
    need(before[2]==reward[2]==after[2] and before[1]<reward[1]<after[1]
         and len({x[0].digest for x in (before,reward,after)})==3
         and (after[1]-before[1]).total_seconds()<=300
         and game_day(before[1])==game_day(after[1]),"Changed guest, day, duplicate or stale frames")
    from gf2_native import cycle_game_day
    need(cycle_game_day(before[1])==cycle_game_day(after[1]),"GF2 reset during claim")
    reward[0].reject_prompt()
    reward[0].one("获得道具|获得奖励",(444,43,869,171))
    reward[0].one("点击空白处关闭",(412,553,892,707))
    readings=[analyse(row[0],page,row[1]) for row in (before,after)]
    if page=="boss":
        a,b=readings
        need(a["status"]=="prepare" and b["mode"]=="standard" and b["tier"]==a["tier"]
             and b["tickets"]==a["tickets"]-a["runs"],"Boss tier or ticket mismatch")
        return dict(tickets_used=a["runs"],tickets_left=b["tickets"],objectives=b["objectives"])
    if page=="cake":
        a,b=readings
        n=a["earned"]
        need(n>0 and b["earned"]==0 and b["balance"]==a["balance"]+n,"Cake debit or reward discrepancy")
        reward[0].one(str(n),(551,315,733,441))
        return dict(earned=n)
    return g.check_free_rewards(page,*readings)


def trade_review(root,refs,now):
    from endfield_coverage import wallet,site,allocation
    from endfield_outposts import authorize
    need(len(refs)==8,"Two wallets then six different sites required")
    screens={}
    wallets=[]
    sites=[]
    for i,ref in enumerate(refs):
        frame,when,_=evidence(root,"endfield",ref,now,False)
        need(game_day(when)==game_day(now),"Trade evidence from another day")
        if i<2:
            data=wallet(frame)
            wallets.append(data)
            name=data["region"]
        else:
            data=site(frame)
            sites.append(data)
            name=data["site"]
        need(name not in screens,"Duplicate site or wallet")
        screens[name]=dict(path=str(contained(root,ref)),sha256=frame.digest)
    info=allocation(wallets,sites,profile("endfield")["valley_reserve"])
    if info["mode"]=="hold":
        return dict(status="hold",limits=info)
    regions={k:{field:v[field] for field in ("balance","cap","quota")} for k,v in info["regions"].items()}
    review=dict(game_day=game_day(now),supervised=True,exact_balances_and_quotas=True,
                screens=screens,regions=regions,wuling_only=info["mode"]=="wuling_only")
    try:
        authorize(root,game_day(now),review)
    except (ValueError,RuntimeError,OSError,KeyError) as reason:
        return dict(status="hold",limits=info,reason=str(reason))
    return dict(status="review_required",limits=info,review=review)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("plan","read","probe","verify-reward","trade-review","audit","verify-duty"))
    parser.add_argument("--game",required=True,choices=PAGES)
    parser.add_argument("--page")
    parser.add_argument("--frame",type=Path)
    parser.add_argument("--evidence",nargs="+")
    args=parser.parse_args(argv)
    game=args.game
    now=dt.datetime.now(dt.timezone.utc)
    root=runtime_root().resolve()
    try:
        if args.action=="plan":
            out=plan(game)
        elif args.action=="audit":
            out=audit(root,game,now)
        elif args.action=="verify-duty":
            from gf2_recovery import verify_duty
            need(game=="gf2" and args.evidence and not args.frame,"Two original GF2 probes required")
            out=dict(status="verified_effect",result=verify_duty(root,args.evidence,now),ledger_updated=False)
        elif args.action=="trade-review":
            need(game=="endfield" and not args.frame and args.evidence,"Eight original receipts required")
            out=trade_review(root,args.evidence,now)
        elif args.action=="verify-reward":
            need(args.evidence and not args.frame,"Use original guest receipts")
            out=dict(status="verified_effect",result=verify_reward(root,game,args.page,args.evidence,now),
                     evidence=args.evidence,ledger_updated=False)
        else:
            if args.action=="read":
                p=args.frame
                need(p and not args.evidence and p.is_file() and p.stat().st_size<=24*1024**2,"One saved PNG required")
                pic,at=Frame(p.read_bytes(),game),now
            else:
                need(args.evidence and len(args.evidence)==1 and not args.frame,"One live receipt required")
                pic,at,_=evidence(root,game,args.evidence[0],now,False)
            out=dict(status="observation",page=args.page,sha256=pic.digest,readings=analyse(pic,args.page,at),
                     live_receipt=args.action=="probe",ledger_updated=False)
            if args.action=="probe":
                restrictions=restricted_review(game,args.page,out["readings"],profile(game))
                if restrictions:
                    out["manual_review"]=dict(restrictions,auto_submit=False)
        print(json.dumps(dict(out,game=game,game_action_performed=False),ensure_ascii=False))
        return 2 if out.get("status")=="hold" else 0
    except (Blocked,ValueError,OSError,RuntimeError,ImportError,KeyError,TypeError,AttributeError) as error:
        print(json.dumps(dict(status="blocked",game=game,reason=str(error),game_action_performed=False),ensure_ascii=False))
        return 2


if __name__=="__main__":
    raise SystemExit(main())
