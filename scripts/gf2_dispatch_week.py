"""Read all four dispatch milestones together, including a grouped reward."""
import argparse
import json
import re
import time

import mumu_daily as ledger
import mumu_guest as mg
from daily_vision import guest_frame
from gf2_garden_daily import desktop_state, native
from gf2_locked import no_pending
from maa_source import verify
from project_paths import require_execution, runtime_root
from runner import game_day, game_lock
from supervised_evidence import Blocked, need, stamp


def read(frame):
    import numpy as np
    frame.reject_prompt()
    frame.one("调度收益", (716,603,957,697))
    frame.one("调度考核", (440,602,692,692))
    line = frame.one(r"本周派遣次数[0-9]{1,2}/25", (12,471,302,531)).text
    progress = int(re.search(r"([0-9]+)/",line)[1])
    need(progress <= 25, "Invalid dispatch count")
    tiers = {}
    for tier, raw_x in mg.WEEKLY_DISPATCH_X.items():
        x = round(raw_x/1.5)
        frame.one(str(tier), (x-24,568,x+24,611))
        box = frame.image.crop((x-19,522,x+27,569))
        r,g,b = np.asarray(box,dtype=int).transpose(2,0,1)
        tick = ((g>145)&(g-r>39)&(g-b>20))[18:41,7:32].sum()
        badge = ((r>211)&(g>74)&(g<185)&(b<99))[:20,27:46].sum()
        if tier>progress:
            need(tick<4 and badge<5, "Locked tier has a conflicting marker")
            tiers[tier] = "locked"
        elif tick>=30 and badge<5:
            tiers[tier] = "claimed"
        else:
            need(tick<4 and badge>=130,"Unclear reward marker")
            tiers[tier] = "ready"
    return progress, tiers


def next_tier(tiers):
    return next((t for t in mg.WEEKLY_DISPATCH_X if tiers[t]=="ready"), None)


def check_change(before, after, selected):
    count, tiers = before
    progress, current = after
    need(count==progress and tiers[selected]=="ready" and current[selected]=="claimed"
         and all(current[k]==v or (v=="ready" and current[k]=="claimed") for k,v in tiers.items()),
         "Weekly progress changed or selected tier did not turn green")


def evidence(doc):
    return dict(**doc["frame"],captured_at=doc["captured_at"])


def record(root, tier, progress, action, ref, doc, reward=None):
    now = mg.utcnow()
    item = f"dispatch-weekly-{tier}"
    facts = dict(tier=tier,progress=progress,exact_weekly_tier_only=True)
    period = ledger.period(item,now)
    need(period == ledger.period(item,stamp(doc["captured_at"])), "New dispatch week")
    review = dict(game="gf2",item=item,day=game_day(now),transport="mumu",supervised=True,
                  package=doc["identity"]["package"],maa_version=ledger.VERSIONS["gf2"],
                  desktop_state=desktop_state(),exact_mumu_instance_reviewed=True,
                  adb_device=True,official_package_reviewed=True,decoded_fresh_guest_frame=True,
                  no_unhandled_prompt=True,cross_transport_history_reviewed=True,
                  correct_account_home_reviewed=True,expected_foreground_package_reviewed=True,
                  actual_weekly_cycle_reviewed=True,reviewed_period=period,facts=facts,
                  probe_proof=ref,screens=dict(primary=evidence(doc)),**ledger.binding("gf2"))
    if action=="reserve":
        facts.update(current_exact_item_eligible=True,confirm_xy=mg.weekly_dispatch_target(item,facts))
    elif action=="verify":
        facts.update(selected_tier_claim_verified=True, green_check=True)
        review["screens"]["reward"] = evidence(reward)
    elif progress<tier:
        facts.update(exact_ineligibility_visually_confirmed=True)
        review.update(observation="ineligible",reason="tier_not_yet_unlocked")
    else:
        facts.update(prior_completion_visually_confirmed=True,selected_tier_claim_verified=True,green_check=True)
        review.update(observation="already_done")
    return ledger.mutate(root,"gf2",item,action,review,None,now)


def run(root, ref):
    from gf2_earned import reward_close
    require_execution("gf2")
    verify("gf2")
    guest = mg.Guest(root,"gf2",mg.config("gf2"))
    with game_lock(root,"gf2"):
        no_pending(root)
        day = game_day()
        doc, frame = guest_frame(root,ref,"gf2",mg.utcnow())
        who = doc["identity"]
        before = read(frame)
        fresh = guest.capture()
        need(fresh[0]==who and game_day()==day,"Dispatch visit changed")
        current = mg.record_frame(root,fresh)["probe"]
        live, screen = guest_frame(root,current,"gf2",mg.utcnow())
        need(read(screen)==before, "Review new dispatch progress")
    progress, tiers = before
    prior = {t:ledger.load_record(root,"gf2",f"dispatch-weekly-{t}",mg.utcnow()) for t in tiers}
    for t,row in prior.items():
        if row and row["status"]!="observed_ineligible":
            need(row["status"] in ("verified","observed_already_done") and tiers[t]=="claimed",
                 "Weekly marker and receipt disagree")
    tier = next_tier(tiers)
    if tier is not None:
        item = f"dispatch-weekly-{tier}"
        record(root,tier,progress,"reserve",current,live)
        result = mg.gesture(root,guest,"tap",current,[mg.WEEKLY_DISPATCH_X[tier],827],
                            reviewed=True,navigation=False,item=item)
        need(result["status"]=="input_sent_effect_unverified","Inspect weekly submission")
        time.sleep(2)
        prize = native("gf2_reward_claim.py","dismiss","--item",item,"--execute")
        reward, overlay = guest_frame(root,prize["probe"],"gf2",mg.utcnow())
        need(reward["identity"]==who, "Guest changed during claim")
        reward_close(overlay)
        time.sleep(1.5)
        with game_lock(root,"gf2"):
            post = guest.capture()
            need(post[0]==who and game_day()==day,"Original guest and day required")
            current = mg.record_frame(root,post)["probe"]
            live, screen = guest_frame(root,current,"gf2",mg.utcnow())
            after = read(screen)
        check_change(before,after,tier)
        progress, tiers = after
        record(root,tier,progress,"verify",current,live,reward)
    for t, state in tiers.items():
        if t!=tier and state!="ready" and (not prior[t] or prior[t]["status"]=="observed_ineligible"):
            record(root,t,progress,"observe",current,live)
    return dict(status="review_remaining" if next_tier(tiers) else "checked",
                progress=progress,tiers=tiers,selected=tier,probe=current,game_action_performed=tier is not None)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe-proof")
    parser.add_argument("--execute",action="store_true")
    args = parser.parse_args()
    if not args.execute:
        print(json.dumps(dict(tiers=list(mg.WEEKLY_DISPATCH_X),game_action_performed=False)))
    else:
        try:
            need(args.probe_proof,"Review current week and guest first")
            print(json.dumps(run(runtime_root(),args.probe_proof),ensure_ascii=False))
        except (Blocked,ValueError,KeyError,OSError,RuntimeError) as exc:
            print(json.dumps(dict(status="review_required",reason=str(exc),do_not_retry=True),ensure_ascii=False))
            raise SystemExit(2)
