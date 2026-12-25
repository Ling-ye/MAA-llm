"""Single-purpose daily stages on the already-bound CloudShell window."""
import json
import time

from azur_cloud import ScreenTimeout, close_receipt_point, observed_hud, world, words
from .assets import aa_dir, point


def wait_point(client, group, key):
    frame = client.wait(lambda im: point(im, group, key), description=f"{group}/{key}")
    return frame, point(frame, group, key)


def click_point(client, group, key):
    _, target = wait_point(client, group, key)
    client.click(target)


def daily_field(frame):
    if world(frame):
        # Commission artwork can match the upstream world HUD detector.
        return not any(row["text"].strip() in {"委托", "入门训练", "奇波对决"}
                       for row in words(frame, (0, 0, 340, 105)))
    labels = "".join(row["text"] for row in words(frame, (1580, 675, 1900, 836)))
    return "家园中枢" in labels and "离开家园" in labels


def companion_toggle_state(frame):
    """Read only the normal field's Z shortcut, not names floating in the world."""
    if frame is None:
        return None
    hud = observed_hud(frame)
    if not hud["in_world_hud"] or any(
        hud.get(key) for key in ("loading", "confirm_dialog", "in_combat", "hazard_vignette", "is_flying")
    ):
        return None
    labels = set()
    on_foot = False
    for row in words(frame, (1610, 620, 1895, 830)):
        if row.get("score", 0) < 0.75:
            continue
        label = "".join(row["text"].split())
        if any(cue in label for cue in ("退出骑乘", "提升高度", "降低高度")):
            return None
        # OCR sometimes merges the trailing keycap with the caption.
        _, y = row["center"]
        if 635 <= y <= 667 and label.removesuffix("T") == "骑乘":
            on_foot = True
        if 782 <= y <= 818:
            labels.add(label.removesuffix("Z"))
    stowed, summoned = "召出奇波" in labels, "唤回奇波" in labels
    if on_foot and stowed != summoned:
        return "stowed" if stowed else "summoned"
    return None


def stow_companion_for_daily(client):
    before = companion_toggle_state(client.frame())
    if before == "stowed":
        return {"status": "nothing_available", "reason": "already_stowed", "input_sent": False}
    if before != "summoned" or companion_toggle_state(client.frame()) != "summoned":
        return {"status": "not_verified", "reason": "no_stable_companion_shortcut", "input_sent": False}
    client.key("z")
    try:
        client.wait(lambda frame: companion_toggle_state(frame) == "stowed",
                    timeout=4, description="the 召出奇波 shortcut after stowing")
    except ScreenTimeout:
        # Z toggles both ways; an unconfirmed submission must never be replayed blindly.
        return {"status": "not_verified", "reason": "stow_result_not_seen", "input_sent": True}
    return {"status": "verified", "input_sent": True}


def enter(client, key, page):
    frame = client.frame()
    if page(frame):
        return frame
    if not daily_field(frame):
        raise RuntimeError("Daily stage requires the world HUD or its own page")
    client.key(key)
    return client.wait(page, description="daily stage page")


def exit_to_field(client):
    # Closing a panel may first return to the game's main menu.
    client.key("esc")
    frame = client.wait(lambda im: daily_field(im) or point(im, "daily", "menu-home"))
    if not daily_field(frame):
        client.key("esc")
        client.wait(daily_field)


HOME_ACTIONS = {"耕作小屋", "奇波餐桌", "订单看板", "奇波牧场", "奇波管理"}


def home_actions(frame):
    labels = {}
    for item in words(frame,(1220,932,1875,1055)):
        label = item["text"].strip()
        if label in HOME_ACTIONS and item.get("score",0)>=.80:
            labels[label] = item["center"]
    return labels


def home_hub_ready(frame):
    title = any(row["text"].strip()=="家园中枢" and row.get("score",0)>=.80
                for row in words(frame,(0,0,340,240)))
    actions = home_actions(frame)
    if title and (len(actions)>=3 or point(frame,"ok-ap","home_kibo_manage")):
        return True
    # On cloud compression the four-character title can miss its last glyph.
    # Require two exact hub-only controls plus the fixed ordered action panel.
    left = {r["text"].strip() for r in words(frame,(16,680,530,910)) if r.get("score",0)>=.86}
    return len(actions)>=4 and {"建筑管理","货品出售"}<=left

def open_home_hub(client):
    frame=client.frame()
    if not home_hub_ready(frame):
        labels = {r["text"] for r in words(frame,(1580,675,1900,836))}
        if {"家园中枢","离开家园"} <= labels:
            client.key("g")
        else:
            enter(client,"esc",lambda im:point(im,"daily","menu-home"))
            click_point(client,"daily","menu-home")
    return client.wait(home_hub_ready,timeout=14,description="loaded home hub")


def ranch_basket(frame, label):
    """Current ranch reward pin, tied to the OCR-identified ranch label only."""
    import numpy as np
    x,y=map(round,label)
    if not (1570<=x<=1755 and 980<=y<=1050):
        return None
    pane=frame.convert("RGB").resize((1920,1080))
    a=np.asarray(pane.crop((x-36,y-176,x+36,y-116))).astype("int16")
    r,g,b=a.transpose((2,0,1))
    white=((r>205)&(g>205)&(b>196)).mean()
    basket=((r>g+19)&(g>b+10)&(r>110)).mean()
    produce=((g>r+18)&(b>r+9)).mean()
    if .19<=white<=.55 and .075<=basket<=.32 and .025<=produce<=.30:
        return (x,y-144)
    return None


def home_yield_targets(frame):
    if not home_hub_ready(frame):
        return {}
    targets={}
    building=point(frame,"ok-ap","home_building_claim",(65,160,1320,900))
    if building:
        targets["building"]=building
    labels=home_actions(frame)
    ranch=point(frame,"ok-ap","home_ranch_claim")
    if "奇波牧场" in labels:
        ranch=ranch or ranch_basket(frame,labels["奇波牧场"])
    if ranch:
        targets["ranch"]=ranch
    return targets


def harvest_receipt(frame, kind):
    labels = {row["text"].strip().strip("~～ ") for row in words(frame,(735,315,1200,448))
              if row.get("score",0)>=.85}
    if "收获物品" not in labels:
        return False
    expected={"building":{"生产建筑","家园采集"}, "ranch":{"牧场","奇波牧场"},
              "crop":{"耕作小屋"}}[kind]
    if labels & expected:
        return True
    # The order depends on which sources currently have output. In particular,
    # collection can follow crops even with no production-building section.
    return kind in ("building","crop") and any(
        r["text"].strip() in expected and r.get("score",0)>=.85
        for r in words(frame,(740,450,1200,880))
    )



def building_collect_target(frame):
    from .home_production import building_management, label
    if not building_management(frame):
        return None
    button = label(frame,(16,680,410,900),"一键收取","一键收获")
    if button and 55<=button[0]<=160 and 760<=button[1]<=835:
        # Actual occupancy bag is below the exact label in this panel.
        return (button[0]-10,button[1]+86)
    return None


def building_yield_state(frame):
    """The bag stays on the building panel; its adjacent EXP badge clears after collection."""
    import numpy as np
    button = building_collect_target(frame)
    if not button:
        return "unknown", None
    x,y = map(round,button)
    rgb = np.asarray(frame.convert("RGB").resize((1920,1080)).crop(
        (x+58,y-57,x+97,y-14))).astype("int16")
    red, green, blue = rgb.transpose(2,0,1)
    gold = (red-blue>32) & (green-blue>12) & (red<236)
    if gold.mean() > .30:
        return "available", button
    means = rgb.mean(axis=(0,1))
    if rgb.std(axis=(0,1)).max() < 8 and all(abs(means-[218,212,202]) < 18):
        return "empty", None
    return "unknown", None


def home_hub_empty(frame, kind):
    labels={row["text"].strip() for row in words(frame,(20,100,1910,960)) if row.get("score",0)>=.85}
    return bool(labels & {
        "building":{"暂无生产建筑产出","无可领取生产建筑产出","生产建筑产出已全部收取"},
        "ranch":{"暂无牧场产出","无可领取牧场产出","牧场产出已全部收取"},
    }[kind])


def stable_ranch_target(client, frame):
    # The reward pin can disappear a frame after the receipt closes.
    previous = home_yield_targets(frame).get("ranch")
    missing = not previous and "奇波牧场" in home_actions(frame)
    for _ in range(4):
        time.sleep(.35)
        frame = client.wait(home_hub_ready,description="stable house hub")
        current = home_yield_targets(frame).get("ranch")
        absent = not current and "奇波牧场" in home_actions(frame)
        if missing and absent:
            return frame, None, True
        if previous and current and sum(abs(a-b) for a,b in zip(previous,current)) <= 18:
            return frame, current, True
        previous,missing = current,absent
    return frame, None, False


def particle_capacity_prompt(frame):
    """Only the partial particle collection warning, never a generic confirmation."""
    rows = words(frame,(473,403,1455,709))
    expected = {"上限已满", "部分元素微粒存储上限已满，是否仍要领取？",
                "只能领取未达到存储上限的元素微粒", "取消", "确认"}
    if (len(rows) != len(expected) or any(x.get("score",0)<.85 for x in rows)
            or {x["text"].strip() for x in rows} != expected):
        return None
    x,y = next(row["center"] for row in rows if row["text"].strip()=="确认")
    return (round(x),round(y)) if abs(x-1260)<10 and abs(y-662)<10 else None


def harvest(client, journal):
    from pathlib import Path
    from .home_production import building_management, open_buildings
    from .state import frame_file
    key="harvest"
    journal.require_resolved(key)
    scopes = {}
    for kind in ("building","ranch"):
        prefix=f"home-output/{kind}/sweep-"
        previous=[(int(k[len(prefix):]),v) for k,v in journal.rows.items()
                  if k.startswith(prefix) and k[len(prefix):].isdigit()]
        for cycle,_ in previous:
            journal.require_resolved(prefix+str(cycle))
        seen=[v for _,v in previous if v.get("status")=="verified"]
        first=max((i for i,_ in previous),default=-1)+1
        for cycle in range(first,first+4):
            receipt_key=prefix+str(cycle)
            if kind=="building":
                frame=open_buildings(client)
                previous_state=building_yield_state(frame)
                def settled(im):
                    nonlocal previous_state
                    state=building_yield_state(im)
                    same=state[0]!="unknown" and (state==previous_state or (
                        state[0]==previous_state[0]=="available" and
                        sum(abs(a-b) for a,b in zip(state[1],previous_state[1]))<=18))
                    previous_state=state
                    return same
                try:
                    frame=client.wait(settled,timeout=5,description="stable aggregate yield badge")
                except ScreenTimeout:
                    scopes[kind]={"status":"unverified","claims":len(seen),"reason":"Building yield badge unreadable"}
                    break
                state,two=building_yield_state(frame)
                if state=="empty":
                    scopes[kind]={"status":"collected" if seen else "nothing_available","claims":len(seen)}
                    break
                if state!="available":
                    scopes[kind]={"status":"unverified","claims":len(seen),"reason":"Building yield badge unreadable"}
                    break
            else:
                frame=open_home_hub(client)
                frame,two,stable=stable_ranch_target(client,frame)
                if not stable:
                    scopes[kind]={"status":"unverified","claims":len(seen),"reason":"Aggregate collection marker did not settle"}
                    break
                if not two:
                    if home_hub_empty(frame,kind) or seen:
                        scopes[kind]={"status":"collected" if seen else "nothing_available","claims":len(seen)}
                    else:
                        scopes[kind]={"status":"unverified","claims":0,"reason":"No positively verified aggregate bag or empty state"}
                    break

            def collect():
                client.click(two)
                reward=client.wait(lambda im:harvest_receipt(im,kind) or
                                   (kind=="building" and particle_capacity_prompt(im)),timeout=15,
                                   description="exact "+kind+" harvest receipt")
                directory=Path(journal.rows[receipt_key]["evidence"])
                limited = kind=="building" and not harvest_receipt(reward,kind)
                if limited:
                    first=particle_capacity_prompt(reward)
                    live=client.frame()
                    target=particle_capacity_prompt(live)
                    if not first or not target or max(abs(a-b) for a,b in zip(first,target))>5:
                        raise RuntimeError("Particle limit prompt changed, keep the original receipt")
                    frame_file(live,directory/"capacity-notice.png")
                    client.click(target)
                    reward=client.wait(lambda im:harvest_receipt(im,"building"),timeout=15,
                                       description="building receipt after capacity warning")
                frame_file(reward,directory/"harvest.png")
                crop_included = kind=="building" and harvest_receipt(reward,"crop")
                client.click((1856,265))
                from .home_crops import home_rank_receipt
                if kind=="building":
                    ready=lambda im:building_management(im) or home_hub_ready(im)
                else:
                    ready=lambda im:home_hub_ready(im) or building_management(im)
                after=client.wait(lambda im:ready(im) or home_rank_receipt(im),timeout=16,
                                  description="return from "+kind+" harvest receipt")
                if home_rank_receipt(after):
                    client.key("esc")
                    after=client.wait(ready,description="close home rank-up receipt")
                # A visible new bag is not assumed mistaken. A later sweep
                # independently waits for a fresh exact same-scope receipt.
                result={"status":"verified","kind":kind,"cycle":cycle,"crop_included":crop_included}
                if kind=="building":
                    result["particle_capacity_limited"] = limited
                    result["empty_after_receipt"] = building_yield_state(after)[0]=="empty"
                return result,after

            settled=journal.submit(receipt_key,frame,collect)
            if settled.get("crop_included") and journal.rows.get("home-crop-harvest",{}).get("status") not in {
                "verified","pending","unknown"
            }:
                journal.save("home-crop-harvest",status="verified",source="combined_building_crop_receipt",
                             evidence=settled["evidence"],source_key=receipt_key)
            seen.append(settled)
            if settled.get("particle_capacity_limited"):
                scopes[kind]={"status":"capacity_limited","claims":len(seen),"reason":"元素微粒存储已满"}
                break
            if settled.get("empty_after_receipt"):
                scopes[kind]={"status":"collected","claims":len(seen)}
                break
            frame=client.frame()
            if kind=="building" and building_management(frame) and building_yield_state(frame)[0]=="empty":
                time.sleep(.35)
                if building_yield_state(client.frame())[0]=="empty":
                    scopes[kind]={"status":"collected","claims":len(seen)}
                    break
            if building_management(frame):
                client.key("esc")
                client.wait(home_hub_ready,description="return to house hub")
        else:
            scopes[kind]={"status":"unverified","claims":len(seen),"reason":"Aggregate bag remained at the sweep bound"}
        frame=client.frame()
        if building_management(frame):
            client.key("esc")
            client.wait(home_hub_ready,description="return before inspecting the other scope")
    complete=all(s["status"] in ("collected","nothing_available") for s in scopes.values())
    collected=[kind for kind,state in scopes.items() if state["claims"]]
    result=journal.save(key,status=("verified" if collected else "nothing_available") if complete else "partial",
                        scopes=scopes,collected=collected,drained_confirmed=complete)
    exit_to_field(client)
    return result

def free_gift(client, journal):
    key = "free-gift"
    journal.require_resolved(key)
    frame = enter(client, "f6", lambda im: point(im, "shop", "title") and point(im, "shop", "close"))
    # A horizontally scrolled tab row may hide the requested tab.
    for tab, selected, y in (
        ("featured-tab", lambda im: point(im, "shop", "featured-tab-selected"), 1033),
        ("limited-tab", limited_selected, 149),
    ):
        for step in range(7):
            if selected(frame):
                break
            target = point(frame, "shop", tab)
            if target:
                client.click(target)
                frame = client.wait(selected, description=tab)
                break
            if step == 6:
                raise RuntimeError(f"Shop tab not visible: {tab}")
            start, end = (1590, 810) if step < 3 else (810, 1590)
            client.check()
            if not client.backend.drag(start, y, end, y, gw=client.window):
                raise RuntimeError("Shop tab drag failed")
            frame = client.wait(lambda im: point(im, "shop", "title"))

    def listing(im):
        if not limited_selected(im):
            return None
        title, free, paid = (point(im, "shop", k) for k in ("gift-title", "gift-free", "price-yuan"))
        if title and free and not paid:
            return "free"
        if paid and not title and not free:
            return "paid"
        return None

    frame = client.wait(listing, description="first limited gift slot")
    if listing(frame) == "paid":
        result = journal.save(key, status="nothing_available", reason="paid_first_slot")
    else:
        client.click(point(frame, "shop", "gift-free"))
        detail = client.wait(lambda im: point(im, "shop", "detail-title") and point(im, "shop", "detail-free"))

        def claim():
            client.click(point(detail, "shop", "detail-free"))
            reward = client.wait(lambda im: point(im, "shop", "reward-title") and point(im, "shop", "reward-dismiss")
                                 or close_receipt_point(im), description="free gift receipt")
            client.click(point(reward, "shop", "reward-dismiss") or close_receipt_point(reward))
            client.wait(lambda im: listing(im) == "paid", description="free slot removed")
            return {"status": "verified"}, reward

        result = journal.submit(key, detail, claim)
    exit_to_field(client)
    return result


def limited_selected(frame):
    if not point(frame, "shop", "title") or not point(frame, "shop", "close"):
        return None
    tab = point(frame, "shop", "limited-tab")
    if tab and point(frame, "shop", "featured-tab-selected"):
        x = round(tab[0])
        return point(frame, "shop", "selected-marker", (x-21, 160, x+22, 187))


def weekly_go_row(frame, y):
    """Confirm a disabled weekly row, never generate a reward click from this fallback."""
    import re
    if not isinstance(getattr(frame, "size", None), tuple):
        return False
    progress = [re.fullmatch(r"([0-9]+)/([0-9]+)", v["text"].strip())
                for v in words(frame,(957,y-54,1390,y+46)) if v.get("score",0)>=.9]
    pairs = [m.groups() for m in progress if m]
    if len(pairs) != 1 or int(pairs[0][0]) >= int(pairs[0][1]):
        return False
    from PIL import ImageOps
    import numpy as np
    from azp.ocr_engine import get_ocr
    im = frame.convert("L").resize((1280,720))
    mid = int(y/1.5)
    crops = []
    for height in (12,14,17):
        crop = ImageOps.invert(ImageOps.autocontrast(im.crop((1100,mid-height,1143,mid+height))))
        crops.append(np.asarray(crop.resize((crop.width*4, crop.height*4)).convert("RGB")))
    labels, _ = get_ocr().text_rec(crops)
    return len(labels) == 3 and all(score >= .80 and text.strip().rstrip("›>》") == "前往"
                                   for text,score in labels)


def activity_view(frame, period, layout):
    if not point(frame, "activity", period+"-tab") or not point(frame, "activity", "close"):
        return None
    other = "day" if period == "week" else "week"
    if point(frame, "activity", other+"-tab"):
        return None
    ready, unknown = {}, []
    for i, y in enumerate(layout["RowCenters"]):
        box = (1625, y-30, 1768, y+35)
        target = point(frame, "activity", "row-claim-"+period, box)
        labels = [r for r in words(frame, box) if r.get("score",0) >= .80]
        claim_buttons = [r["center"] for r in labels if r["text"].strip() == "领取" and r.get("score",0) >= .90]
        if target or len(claim_buttons)==1:
            ready[f"row-{i}"] = target or claim_buttons[0]
        elif not any(point(frame, "activity", s, box) for s in
                     ("row-claimed", "row-go", "row-progress", "row-locked", "row-go-highlighted",
                      *(("row-go-day",) if period == "day" else ()))) and not any(
                          r["text"].strip().strip("›>》").strip() in {"已领取","前往","进行中","未解锁"}
                          for r in labels):
            if period != "week" or not weekly_go_row(frame, y):
                unknown.append(f"row-{i}")
    chests, chest_ready = activity_chest_review(frame, period, layout)
    ready.update(chest_ready)
    unknown.extend(slot for slot, status in chests.items() if status=="unknown")
    return ready, unknown


def activity_chest_review(frame, period, layout):
    states, ready = {}, {}
    for i, x in enumerate(layout["ChestCenters"]):
        slot = f"chest-{i}"
        roi = layout["ChestAlertSearch"]
        left = roi["X"] + x - layout["ChestCenters"][0]
        alert = point(frame, "activity", "chest-alert" if period == "day" else "chest-alert-week",
                      (left, roi["Y"], left+roi["Width"], roi["Y"]+roi["Height"]))
        box = (x-57, 935, x+63, 1022)
        if alert and red_badge(frame, alert):
            offset = layout["ChestAlertOffset"]
            ready[slot] = (alert[0]+offset["X"], alert[1]+offset["Y"])
            states[slot] = "claimable"
            continue
        claimed = any(point(frame,"activity",name,box) for name in
                      ("chest-open", *(("chest-open-week",) if period=="week" else ())))
        locked = bool(point(frame,"activity","chest-locked",box))
        states[slot] = "claimed" if claimed and not locked else "locked" if locked and not claimed else "unknown"
    return states, ready


def red_badge(frame, center):
    # AzurAssistant also checks the red ink around the exclamation mark. A
    # grayscale outline on a locked chest can have a high template score.
    im = frame.convert("RGB").resize((1920, 1080))
    x, y = map(round, center)
    return sum(r >= 160 and r-g >= 45 and r-b >= 30
               for r, g, b in im.crop((x-5, y-6, x+5, y+6)).getdata()) >= 20


def activity_recovery_surface(frame):
    """Read-only positive evidence before independent reward navigation."""
    hud = observed_hud(frame)
    if (any(hud.get(key) for key in ("loading", "confirm_dialog", "in_combat",
                                      "hazard_vignette"))
            or close_receipt_point(frame)):
        return None
    if point(frame, "activity", "close"):
        daily = bool(point(frame, "activity", "day-tab"))
        weekly = bool(point(frame, "activity", "week-tab"))
        if daily != weekly:
            return "day" if daily else "week"
    # The home HUD can remain visible beneath the seed warehouse overlay.
    # Do not use that background as navigation proof after a pending refill.
    from .home_crops import panel, warehouse
    if not (warehouse(frame) or panel(frame)) and daily_field(frame):
        if hud.get("is_flying"):
            controls = {row["text"].strip() for row in words(frame,(1570,580,1905,855))
                        if row.get("score",0) >= .8}
            if hud.get("in_world_hud") and {"提升高度","降低高度","退出骑乘"} <= controls:
                return "mounted_field"  # F5 is available here; this does not authorize movement.
            return None
        return "field"
    return None


def activity_recovery_ready(client):
    first = activity_recovery_surface(client.frame())
    return first is not None and activity_recovery_surface(client.frame()) == first


def activity(client, journal, key):
    journal.require_resolved(key)
    layout = json.loads((aa_dir() / "activity/layout.json").read_text("utf-8-sig"))
    period = "day" if key == "daily-activity" else "week"
    frame = enter(client, "f5", lambda im: point(im, "activity", "day-tab") or point(im, "activity", "week-tab"))
    if not point(frame, "activity", period+"-tab"):
        click_point(client, "activity", "week-label" if period == "week" else "day-label-inactive")
    view = lambda im: activity_view(im, period, layout)
    def settled_view(im):
        state = view(im)
        if state is None:
            return None
        ready, unknown = state
        slots = len(layout["RowCenters"]) + len(layout["ChestCenters"])
        return state if ready or len(unknown) < slots else None

    # The animated overlay shows its selected tab and close glyph before
    # any of the claims or chests are rendered. A tuple of unknown slots
    # is not a ready page and must never become the terminal journal frame.
    frame = client.wait(settled_view, timeout=15, description=f"{period} activity content")

    def outcome(im, unknown, claimed):
        chests, chest_ready = activity_chest_review(im, period, layout)
        cleared = len(chests)==5 and not chest_ready and "unknown" not in chests.values()
        return {"status": "partial" if unknown or not cleared else "verified" if claimed else "nothing_available",
                "claimed":claimed, "unread_slots":unknown, "activity_chests":chests,
                "claimable_activity_chests_cleared":cleared,
                "visible_claim_actions_remaining":None if unknown else 0}

    def confirmed_end(im, claimed):
        # Animations can briefly remove a red badge. Accept a terminal observation
        # only on consecutive frames with the same five chest states and row readout.
        previous = None
        def stable(current):
            nonlocal previous
            surface = settled_view(current)
            if not surface:
                previous = None
                return False
            ready, unknown = surface
            if ready:
                return True
            state = outcome(current, unknown, claimed)
            same = state == previous
            previous = state
            return same
        if stable(im):
            return im
        return client.wait(stable, timeout=12, description=f"stable {period} activity readout")

    if not view(frame)[0]:
        frame = confirmed_end(frame, [])
        ready, unknown = view(frame)
        if not ready:
            result = journal.observe(key, frame, **outcome(frame, unknown, []))
            exit_to_field(client)
            return result

    def claim():
        nonlocal frame
        claimed = []
        while True:
            ready, unknown = view(frame)
            if not ready:
                frame = confirmed_end(frame, claimed)
                ready, unknown = view(frame)
                if not ready:
                    return outcome(frame, unknown, claimed), frame
            # A claimed row can be re-sorted. Resolve the last visible claim
            # first so a different claim cannot slide into the same row index.
            rows = [slot for slot in ready if slot.startswith("row-")]
            slot = max(rows, key=lambda x:int(x.split("-")[1])) if rows else next(iter(ready))
            client.click(ready[slot])

            def progressed(im):
                current = view(im)
                return current and slot not in current[0] and slot not in current[1]

            # The server can update the row before the reward overlay fades in.
            # Observe both surfaces after the initial change; dismiss at most one
            # positively identified reward overlay, and never repeat the claim.
            frame = client.wait(lambda im: close_receipt_point(im) or progressed(im),
                                description=f"{period} {slot} reward")
            dismissed = False
            for _ in range(2):
                close = close_receipt_point(frame)
                if close:
                    if dismissed:
                        raise RuntimeError(f"{period} reward overlay did not close")
                    client.click(close)
                    dismissed = True
                time.sleep(.55)
                frame = client.wait(
                    lambda im: close_receipt_point(im) or (progressed(im) and settled_view(im)),
                    timeout=12, description=f"{period} activity after claim",
                )
            close = close_receipt_point(frame)
            if close:
                if dismissed:
                    raise RuntimeError(f"{period} reward overlay did not close")
                client.click(close)
                frame = client.wait(lambda im: progressed(im) and settled_view(im), timeout=12,
                                    description=f"{period} activity after late receipt")
            claimed.append(slot)

    result = journal.submit(key, frame, claim)
    exit_to_field(client)
    return result
