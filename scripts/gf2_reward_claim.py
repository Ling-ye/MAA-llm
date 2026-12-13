"""Narrow GF2 native actions for daily claims and the reviewed event-ticket batch."""
import re

from supervised_evidence import need

BOX = "daily-free-box"
REST = "commission-rest-rewards"
ITEMS = (BOX, REST)
TITLE = ([372, 117, 238, 74], "^每日补给箱$")
FREE = ([1036, 121, 145, 74], "^免费$")
LIMIT = ([165, 309, 161, 64], r"^日限购\s*1\s*/\s*1$")
BUY = ([764, 557, 188, 94], "^购买$")
BALANCE = [1140, 12, 124, 57]
ORDERS = ([496, 12, 235, 77], "^每日订单$")
ACTIVITY = ([16, 91, 226, 64], "^日活跃度报酬$")
WATER = "^在活动层中绿意栽培浇水一次$"


def claim_controls(item, scan):
    def matches(anchor):
        return len(scan(*anchor)) == 1
    if item == BOX:
        anchors = [TITLE, FREE, LIMIT, BUY]
        amounts = scan(BALANCE, r"^[0-9]+\s*[+＋]?$")
        if all(matches(a) for a in anchors) and len(amounts) == 1:
            amount = int(re.match(r"[0-9]+", amounts[0])[0])
            return [TITLE, FREE, LIMIT, (BALANCE, rf"^{amount}\s*[+＋]?$"), BUY]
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
        from gf2_zero_stamina import daily_material_scope, scope_key
        from mumu_guest import checked_png, utcnow
        from mumu_daily import game_day
        facts = before["facts"]
        scope = daily_material_scope(game_day(utcnow()))
        units = facts["selected_runs"]
        need(item == scope_key(scope) and facts["activity_scope"] == scope and
             1 <= units <= facts["quota_remaining"] <= 6 and facts["ticket"] == "真爱勋章"
             and facts["stamina_cost"] == 0, "Wrong daily medal reservation")
        anchors = material_controls(units)
        def classifier(phase, scan):
            return anchors if all(len(scan(*anchor)) == 1 for anchor in anchors) else []
        # Include the actual ticket icon, not just a numeric cost. The opaque
        # cost panel must match the reviewed full-frame reservation pixel for pixel.
        cost_panel = [856,630,1062,700]
        _, reviewed_cost = checked_png(path.read_bytes(), cost_panel, "exact")
    _, _, _, replay = native_session(root, src, frame=path, classifier=classifier)
    controls = replay(item)
    need(controls, "No exact eligible reward on the reserved frame")
    if item == BOX:
        need(controls[-2][1] == rf"^{before['facts']['paid_balance']}\s*[+＋]?$",
             "Paid balance differs from the reviewed offer")
    ctl, resource, tasker, live = native_session(root, src, guest, classifier=classifier)
    need(live(item) == controls, "Live page, price, balance, eligibility or row changed")
    def submit():
        # Bind recognition and the single final click in one native node.
        if material:
            ident, image, _, _ = guest.capture()
            need(ident == expected["identity"] and checked_png(image, cost_panel, "exact")[1] == reviewed_cost,
                 "Reviewed material cost or guest changed")
        return click_once(tasker, root, "SubmitReviewedDailyItem", controls, check)
    return submit, {"item":item,"controls":[pattern for _,pattern in controls]}


def finish_reward(item, *, action="dismiss"):
    """Close only the reward overlay of a submitted, still-reserved daily item."""
    from gf2_cycle import click_once
    from gf2_native import native_session
    from gf2_zero_stamina import MATERIAL_SCOPE, daily_material_scope, scope_key
    from maa_source import verify
    from mumu_daily import load_record
    from mumu_guest import Guest, config, load, record_frame, stop, unresolved, utcnow
    from project_paths import require_execution, runtime_root
    from runner import exclusive_lock, game_day
    from supervised_evidence import contained, save, seal
    root = runtime_root()
    require_execution("gf2")
    day = game_day()
    need(item in (*ITEMS, scope_key(daily_material_scope(day)), scope_key(MATERIAL_SCOPE)),
         "Unsupported reward dismissal")
    with exclusive_lock(root/"state/pipeline.lock"):
        row = load_record(root, "gf2", item, utcnow())
        need(row and row["status"] == "reserved", "No matching reserved claim")
        last = load(unresolved(root))
        need(last == seal(last) and last.get("game") == "gf2" and last.get("item") == item
             and last["status"] == "captured_unverified" and row["before"]["day"] == day,
             "Need the original submitted action")
        guest = Guest(root, "gf2", config("gf2"))
        ident = row["before"]["guest_identity"]
        def check():
            stop(root)
            need(game_day() == day and guest.identity() == ident, "Different game day or guest")
        check()
        latch = contained(root, f"state/guest-steps/{last['probe_sha256']}-dismiss.json")
        if action != "dismiss":
            need(latch.is_file(), "Review the original reward first")
            from supervised_evidence import verify_record_evidence
            dismissal = load(latch)
            need(dismissal == seal(dismissal) and dismissal.get("item") == item and dismissal["original_probe"] == last["probe_sha256"],
                 "Different reward submission")
            verify_record_evidence(root,dismissal)
            if action in ("review-quota", "review-stamina"):
                need(item == scope_key(daily_material_scope(day)), "Review only today's material batch")
                controls = [([540,24,195,75],"^物资模式$"), ([746,311,130,75],"^KF-1-5$")]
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
    p.add_argument("action", choices=("dismiss","review-box","review-quota","review-stamina"))
    p.add_argument("--item",required=True)
    p.add_argument("--execute",action="store_true")
    args = p.parse_args()
    if not args.execute:
        p.error("Dismissing a live reward needs --execute")
    print(json.dumps(finish_reward(args.item,action=args.action),ensure_ascii=False))
