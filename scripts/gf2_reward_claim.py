"""Narrow GF2 native actions for daily claims and the reviewed event-ticket batch."""
import re

from supervised_evidence import need, stamp
from gf2_calendar import RELIC_SUPPLY

BOX = "daily-free-box"
REST = "commission-rest-rewards"
WEEK_BOX = "weekly-free-box"
ITEMS = (BOX, WEEK_BOX, REST, RELIC_SUPPLY)
CAKE = "tea-cake-earned"
GLORY = "glory-signin"
RELIC_REWARD = (([24,300,295,90], "^获得道具$"), ([490,567,300,93], "^点击空白区域关闭$"))


TITLE = ([372, 117, 238, 74], "^每日补给箱$")
WEEK_TITLE = ([365, 117, 316, 74], "^周周乐补给箱$")
WEEK_LIMIT = ([165, 309, 161, 64], r"^周限购\s*1\s*/\s*1$")
FREE = ([1036, 121, 145, 74], "^免费$")
LIMIT = ([165, 309, 161, 64], r"^日限购\s*1\s*/\s*1$")
BUY = ([764, 557, 188, 94], "^购买$")
BALANCE = [1140, 12, 124, 57]
ORDERS = ([496, 12, 235, 77], "^每日订单$")
ACTIVITY = ([16, 91, 226, 64], "^日活跃度报酬$")
WATER = "^在活动层中绿意栽培浇水一次$"


def relic_controls(depth):
    need(type(depth) is int and 1 <= depth <= 3, "Unsupported Suomi depth")
    return [([495,95,320,85], "^索米的关怀$"),
            ([512,166,343,54], rf"^当前探遗深度{depth}[，,]可获取以下权益$"),
            ([553,222,203,62], "^每日补给$"), ([545,484,235,75], "^领取$")]


def claim_controls(item, scan):
    def matches(anchor):
        return len(scan(*anchor)) == 1
    if item in (BOX, WEEK_BOX):
        title, limit = (TITLE, LIMIT) if item == BOX else (WEEK_TITLE, WEEK_LIMIT)
        anchors = [title, FREE, limit, BUY]
        amounts = scan(BALANCE, r"^[0-9]+\s*[+＋]?$")
        if all(matches(a) for a in anchors) and len(amounts) == 1:
            amount = int(re.match(r"[0-9]+", amounts[0])[0])
            return [title, FREE, limit, (BALANCE, rf"^{amount}\s*[+＋]?$"), BUY]
    elif item == REST and matches(ORDERS) and matches(ACTIVITY):
        # Each claim must share its row with the exact watering task and the 1/1 marker.
        rows = []
        for y in (206, 306, 406, 506):
            anchors = [([482, y+30, 362, 40], WATER),
                       ([397, y+16, 88, 51], r"^1\s*/\s*1$"),
                       ([1045, y+9, 192, 62], "^领取$")]
            if all(matches(a) for a in anchors):
                rows.append([ORDERS, ACTIVITY, *anchors])
        if len(rows) == 1:
            return rows[0]
    return []


def material_controls(units):
    digit = rf"^{units}$"
    return [([510,87,260,83], "^自律准备$"), ([510,207,269,77], "^自律作战次数$"),
            ([594,255,95,64], digit), ([554,407,89,74], "^消耗$"),
            ([669,426,45,43], digit), ([414,526,155,76], "^取消$"),
            ([761,526,158,76], "^确认$")]


def material_node(units):
    from gf2_native import and_node
    anchors = material_controls(units)
    node = and_node(anchors, box_index=len(anchors)-1)
    # Batch text detection drops isolated single-digit costs. Read exactly the two
    # digit regions while retaining both amount checks and the original button target.
    for index, roi in ((2, [628,274,24,28]), (4, [676,430,21,30])):
        node["all_of"][index].update(only_rec=True, roi=roi)
    return node


def preflight_material(tasker, root, units):
    """Run the exact final AND on a fresh capture, without arming the click."""
    from gf2_native import poll
    node = material_node(units)
    node.update(action="DoNothing", next=[], on_error=[], timeout=1000)
    job = tasker.post_task("MaterialPreflight", {
        "MaterialPreflight": {"timeout": 2000, "next": ["ReadMaterialQuote"], "on_error": []},
        "ReadMaterialQuote": node})
    try:
        poll(job, root, 12)
    finally:
        if not job.done:
            tasker.post_stop().wait()


def prepare(guest, item, before, expected, check):
    from gf2_cycle import click_once
    from gf2_native import native_session
    from maa_source import verify
    from supervised_evidence import contained
    src = verify("gf2")
    root = guest.root
    path = contained(root, expected["frame"]["path"])
    classifier = claim_controls
    material = item not in ITEMS
    if material:
        from gf2_zero_stamina import daily_material_scope, destiny_scope, material_terms, scope_key
        from mumu_guest import checked_png, utcnow
        from mumu_daily import game_day
        facts = before["facts"]
        day = game_day(utcnow())
        scope = facts["activity_scope"]
        units = facts["selected_runs"]
        need(scope in (daily_material_scope(day), destiny_scope(day)) and item == scope_key(scope)
             and 1 <= units <= facts["quota_remaining"] <= 6 and facts["ticket"] == material_terms(scope)[0]
             and facts["stamina_cost"] == 0, "Wrong daily material reservation")
        anchors = material_controls(units)
        # Include the actual ticket icon, not just a numeric cost. The opaque
        # cost panel must match the reviewed full-frame reservation pixel for pixel.
        cost_panel = [856,630,1062,700]
        _, reviewed_cost = checked_png(path.read_bytes(), cost_panel, "exact")
    if item == RELIC_SUPPLY:
        anchors = relic_controls(before["facts"]["depth"])
    if material or item == RELIC_SUPPLY:
        def classifier(phase, scan):
            return anchors if all(len(scan(*anchor)) == 1 for anchor in anchors) else []
    _, _, _, replay = native_session(root, src, frame=path, classifier=classifier)
    controls = replay(item)
    need(controls, "No exact eligible reward on the reserved frame")
    if item in (BOX, WEEK_BOX):
        need(controls[-2][1] == rf"^{before['facts']['paid_balance']}\s*[+＋]?$",
             "Paid balance differs from the reviewed offer")
    ctl, resource, tasker, live = native_session(root, src, guest, classifier=classifier)
    need(live(item) == controls, "Live page, price, balance, eligibility or row changed")
    if material:
        check()
        preflight_material(tasker, root, units)
    def submit():
        # Bind recognition and the single final click in one native node.
        if material:
            ident, image, _, _ = guest.capture()
            need(ident == expected["identity"] and checked_png(image, cost_panel, "exact")[1] == reviewed_cost,
                 "Reviewed material cost or guest changed")
        return click_once(tasker, root, "SubmitReviewedDailyItem", controls, check,
                          recognition=material_node(units) if material else None)
    return submit, {"item":item,"controls":[pattern for _,pattern in controls]}


def check_event_submission(item, before, last, source):
    from gf2_calendar import check_event_reward
    need(item in (CAKE, GLORY), "Unsupported event overlay")
    check_event_reward(item, before["facts"], stamp(before["at"]))
    need(last.get("action") == "tap" and last.get("item") == item
         and last["probe_sha256"] == source["integrity_sha256"]
         and source["identity"] == before["guest_identity"]
         and source["frame"]["sha256"] == before["screens"]["primary"]["sha256"]
         and not source.get("navigation_anchor"), "Require original free event submission")


def finish_reward(item, *, action="dismiss"):
    """Close only the reward overlay of a submitted, still-reserved daily item."""
    from gf2_cycle import click_once
    from gf2_native import native_session
    from gf2_zero_stamina import MATERIAL_SCOPE, daily_material_scope, destiny_scope, scope_key
    from maa_source import verify
    from mumu_daily import load_record
    from mumu_guest import Guest, config, load, record_frame, stop, unresolved, utcnow, WEEKLY_DISPATCH_X
    from project_paths import require_execution, runtime_root
    from runner import game_lock, game_day
    from supervised_evidence import contained, save, seal
    root = runtime_root()
    require_execution("gf2")
    day = game_day()
    daily_maps = {scope_key(s):s["stage"].split()[0] for s in (daily_material_scope(day), destiny_scope(day))}
    weekly = item in {f"dispatch-weekly-{tier}" for tier in WEEKLY_DISPATCH_X}
    sweep = item == "breakthrough-sweep"
    need(((weekly or sweep) and action == "dismiss") or item in (*ITEMS, *daily_maps, scope_key(MATERIAL_SCOPE), CAKE, GLORY, "squad-daily-supply", "squad-duty-supply", "tea", "cooking", "targeted-study"),
         "Unsupported reward dismissal")
    with game_lock(root, "gf2"):
        row = load_record(root, "gf2", item, utcnow())
        need(row and row["status"] == "reserved", "No matching reserved claim")
        last = load(unresolved(root))
        need(last == seal(last) and last.get("game") == "gf2" and last.get("item") == item
             and (last["status"] == "captured_unverified" or (item == "cooking" and last["status"] == "acknowledged_no_replay" and last.get("reason","").startswith("reviewed-meal-scene:"))) and row["before"]["day"] == day,
             "Need the original submitted action")
        guest = Guest(root, "gf2", config("gf2"))
        ident = row["before"]["guest_identity"]
        def check():
            stop(root)
            need(game_day() == day and guest.identity() == ident, "Different game day or guest")
        check()
        if last["status"]=="acknowledged_no_replay":
            transition=load(contained(root,f"state/guest-steps/{last['probe_sha256']}-meal-transition.json"))
            need(transition==seal(transition) and transition["status"]=="scene_reviewed_no_replay"
                 and transition["original"]["probe_sha256"]==last["probe_sha256"]
                 and transition["reviewed"]["identity"]==ident, "Missing original meal scene review")
        latch = contained(root, f"state/guest-steps/{last['probe_sha256']}-dismiss.json")
        if action in ("finish-story","finish-meal-after-choice"):
            from mumu_guest import proof
            before=row["before"]
            origin=proof(root,before["guest_proof"]["path"],"gf2",guest.cfg,stamp(before["at"]))
            need(item in ("tea","cooking") and last["action"]=="tap" and last["probe_sha256"]==origin["integrity_sha256"]
                 and origin["identity"]==ident, "Need original submitted meal or tea")
            controls = [([1034,16,100,52], "^自动$"), ([1149,16,108,52], "^跳过$")]
            tag = "story-skip"
            if action=="finish-meal-after-choice":
                need(item=="cooking" and contained(root,f"state/guest-steps/{last['probe_sha256']}-meal-story-choice.json").is_file(),"Need known meal choice")
                controls.insert(0,([435,575,395,60],"^不错的工作餐[。.]?$"))
                tag="story-skip-after-choice"
            story_latch=contained(root,f"state/guest-steps/{last['probe_sha256']}-{tag}.json")
            need(not story_latch.exists(),"Story skip already requested")
            def story(phase, scan):
                return all(len(scan(*a))==1 for a in controls)
            ctl,res,tasker,observe=native_session(root,verify("gf2"),guest,classifier=story)
            need(observe(item),"No exact story controls")
            snap=record_frame(root,guest.capture())
            save(story_latch,{"item":item,"original_probe":last["probe_sha256"],"story":snap},exclusive=True)
            click_once(tasker,root,"SkipSubmittedRefreshmentStory",controls,check)
            return {"status":"story_skip_sent","game_action_performed":False}
        if action == "meal-story-choice":
            need(item=="cooking" and contained(root,f"state/guest-steps/{last['probe_sha256']}-story-skip.json").is_file(),"Need original meal scene")
            controls=[([795,390,260,65],"^来得很及时.*$"),([795,452,260,65],"^分量十足.*$")]
            def dialogue(phase,scan):
                return all(len(scan(*a))==1 for a in controls)
            ctl,res,tasker,observe=native_session(root,verify("gf2"),guest,classifier=dialogue)
            need(observe(item),"Known meal dialogue choices not recognized")
            snap=record_frame(root,guest.capture())
            save(contained(root,f"state/guest-steps/{last['probe_sha256']}-meal-story-choice.json"),{"item":item,"original_probe":last["probe_sha256"],"scene":snap},exclusive=True)
            click_once(tasker,root,"SelectMealStoryResponse",controls,check)
            return {"status":"meal_dialogue_response_sent"}
        if action == "confirm-refreshment":
            from mumu_guest import proof
            before=row["before"]
            origin=proof(root,before["guest_proof"]["path"],"gf2",guest.cfg,stamp(before["at"]))
            need(item in ("tea","cooking") and last["action"]=="tap" and last["probe_sha256"]==origin["integrity_sha256"]
                 and origin["identity"]==ident, "Need original submitted refreshment")
            controls=([([480,192,218,49],"^饮品加成$"),([252,350,180,70],"^红枣茶$"),([837,491,213,62],"^确认$")] if item=="tea" else [([550,85,180,53],"^用餐效果$"),([480,203,210,50],"^芝士烤土豆$"),([837,500,213,62],"^确认$")])
            def result_page(phase, scan):
                return all(len(scan(*a))==1 for a in controls)
            ctl,res,tasker,observe=native_session(root,verify("gf2"),guest,classifier=result_page)
            need(observe(item),"No same named refreshment result")
            snap=record_frame(root,guest.capture())
            rp=contained(root,f"state/guest-steps/{last['probe_sha256']}-refreshment-result.json")
            save(rp,{"item":item,"original_probe":last["probe_sha256"],"result":snap},exclusive=True)
            click_once(tasker,root,"ConfirmRefreshmentEffect",controls,check)
            return snap
        if action == "dismiss-refreshment-level":
            need(item in ("tea","cooking") and contained(root,f"state/guest-steps/{last['probe_sha256']}-refreshment-result.json").is_file(),"Need the original confirmed refreshment effect")
            controls=[([530,178,225,51],"^活动层等级提升$"),([525,653,235,56],"^点击空白处关闭$")]
            def level(phase,scan):
                return all(len(scan(*a))==1 for a in controls)
            ctl,res,tasker,observe=native_session(root,verify("gf2"),guest,classifier=level)
            need(observe(item),"No activity floor level-up overlay")
            snap=record_frame(root,guest.capture())
            save(contained(root,f"state/guest-steps/{last['probe_sha256']}-refreshment-level.json"),{"item":item,"original_probe":last["probe_sha256"],"result":snap},exclusive=True)
            click_once(tasker,root,"CloseActivityFloorLevel",controls,check)
            return snap
        need(item not in ("tea","cooking"),"Only the original story skip is allowed")

        if action != "dismiss":
            need(latch.is_file(), "Review the original reward first")
            from supervised_evidence import verify_record_evidence
            dismissal = load(latch)
            need(dismissal == seal(dismissal) and dismissal.get("item") == item and dismissal["original_probe"] == last["probe_sha256"],
                 "Different reward submission")
            verify_record_evidence(root,dismissal)
            if action == "review-study-home":
                need(item=="targeted-study", "Only return from the exact submitted study")
                controls=[([65,95,240,70],"^定向精研$"),([125,480,540,80],r"^定向[·・.]?突击与霰弹枪VII$"),([845,560,300,60],"^消耗.*30$")]
                ctl,res,tasker,observe = native_session(root,verify("gf2"),guest)
                click_once(tasker,root,"ReturnAfterTargetedStudy",controls,check,target=[118,42,4,4])
                return {"status":"study_home_requested","game_action_performed":False}
            if action in ("review-quota", "review-stamina"):
                need(item in daily_maps, "Review only today's material batch")
                controls = [([540,24,195,75],"^物资模式$"), ([746,311,130,75],rf"^{daily_maps[item]}$")]
                if action == "review-quota":
                    controls.append(([868,185,165,71],"^挑战目标$"))
                    target = [45,43,1,1]
                else:
                    target = [121,43,1,1]
                ctl,res,tasker,observe = native_session(root,verify("gf2"),guest)
                click_once(tasker,root,"ReturnFromMaterialReview",controls,check,target=target)
                return {"status":"review_page_requested"}
            need(action == "review-box" and item == BOX, "Expected the free box")
            # The game switches to a paid bundle after the free draw. Only the
            # free tab at the top is a navigation target on this page.
            controls = [([376,123,240,70],"^每日晶条礼包$"),
                        ([1020,124,170,65],r"^[￥¥]\s*6(?:\.00)?$"),
                        ([100,28,190,67],"^每日补给箱$")]
            ctl,res,tasker,observe = native_session(root,verify("gf2"),guest)
            click_once(tasker,root,"ReturnToFreeBoxTab",controls,check,target=[192,63,1,1])
            return {"status":"free_tab_requested"}
        need(not latch.exists(), "Reward dismissal already requested")
        overlay = ([465,55,355,95], "^获得道具$")
        close = ([470,573,360,99], "^点击空白处关闭$")
        if item in (RELIC_SUPPLY, CAKE, GLORY):
            from mumu_guest import proof
            before = row["before"]
            source = proof(root, before["guest_proof"]["path"], "gf2", guest.cfg, stamp(before["at"]))
            if item in (CAKE, GLORY):
                check_event_submission(item, before, last, source)
            else:
                need(last["probe_sha256"] == source["integrity_sha256"] and last["action"] == "source-free-claim",
                     "Require the original native Suomi submission")
                overlay, close = RELIC_REWARD
        if weekly or sweep or item in ("squad-daily-supply", "squad-duty-supply", "targeted-study"):
            from mumu_guest import proof
            before=row["before"]
            original=proof(root,before["guest_proof"]["path"],"gf2",guest.cfg,stamp(before["at"]))
            need(last["action"] == "tap" and last["probe_sha256"] == original["integrity_sha256"]
                 and original["identity"] == ident and original["frame"]["sha256"] == before["screens"]["primary"]["sha256"],
                 "Require original individual submission")
            if weekly:
                from mumu_guest import weekly_dispatch_target
                from mumu_daily import period
                need(row["period"] == period(item,utcnow())
                     and before["facts"]["confirm_xy"] == weekly_dispatch_target(item,before["facts"]),
                     "Dispatch tier or period changed")
            if sweep:
                from gf2_study_review import sweep_evidence
                facts = before["facts"]
                need(sweep_evidence(facts.get("stage"),before["screens"])
                     and facts["cost_per_run"]==20 and facts["cost"]==20*facts["runs"]<=facts["stamina"],
                     "Unrecognized sweep or mismatched cost")
        def is_reward(phase, scan):
            return all(len(scan(*anchor)) == 1 for anchor in (overlay,close))
        ctl, res, tasker, observe = native_session(root,verify("gf2"),guest,classifier=is_reward)
        need(observe(item), "No matching reward dialog")
        reward = record_frame(root, guest.capture())
        save(latch, {"reward":reward, "item":item, "original_probe":last["probe_sha256"]}, exclusive=True)
        click_once(tasker,root,"DismissReviewedReward",[overlay,close],check)
        return reward


if __name__ == "__main__":
    import argparse
    import json
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=("dismiss","review-box","review-study-home","review-quota","review-stamina","finish-story","confirm-refreshment","dismiss-refreshment-level","meal-story-choice","finish-meal-after-choice"))
    p.add_argument("--item",required=True)
    p.add_argument("--execute",action="store_true")
    args = p.parse_args()
    if not args.execute:
        p.error("Dismissing a live reward needs --execute")
    print(json.dumps(finish_reward(args.item,action=args.action),ensure_ascii=False))
