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
        return True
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
    if kind=="crop" and "耕作小屋" not in labels:
        # Aggregate building collection can contain a second crop section.
        return any(row["text"].strip()=="耕作小屋" and row.get("score",0)>=.85
                   for row in words(frame,(740,500,1200,683)))
    return bool(labels & {"building":{"生产建筑"}, "ranch":{"牧场","奇波牧场"},
                          "crop":{"耕作小屋"}}[kind])


def building_collect_target(frame):
    from .home_production import building_management, label
    if not building_management(frame):
        return None
    button = label(frame,(16,680,410,900),"一键收取","一键收获")
    if button and 55<=button[0]<=160 and 760<=button[1]<=835:
        # Actual occupancy bag is below the exact label in this panel.
        return (button[0]-10,button[1]+86)
    return None


def home_hub_empty(frame, kind):
    labels={row["text"].strip() for row in words(frame,(20,100,1910,960)) if row.get("score",0)>=.85}
    return bool(labels & {
        "building":{"暂无生产建筑产出","无可领取生产建筑产出","生产建筑产出已全部收取"},
        "ranch":{"暂无牧场产出","无可领取牧场产出","牧场产出已全部收取"},
    }[kind])


def harvest(client, journal):
    from pathlib import Path
    from .home_production import building_management, open_buildings
    from .state import frame_file
    key="harvest"
    journal.require_resolved(key)
    scopes = {}
    for kind in ("building","ranch"):
        seen = []
        # The credits/output figures can change while the underlying pin stays
        # in place. Use independent scopes; seeing one never verifies the other.
        def target(im):
            if kind=="building" and building_management(im):
                return building_collect_target(im)
            return home_yield_targets(im).get(kind)
        for cycle in range(4):
            receipt_key=f"home-output/{kind}/sweep-{cycle}"
            journal.require_resolved(receipt_key)
            old=journal.rows.get(receipt_key,{})
            if old.get("status")=="verified":
                seen.append(old)
                continue
            frame=open_home_hub(client)
            one=target(frame)
            time.sleep(.35)
            frame=client.wait(home_hub_ready,description="stable house hub")
            two=target(frame)
            if kind=="building" and not one and not two:
                # The left hub pin can be misread. Check the production
                # building panel's aggregate bag directly before declaring empty.
                try:
                    frame=open_buildings(client)
                    one=target(frame)
                    time.sleep(.35)
                    frame=client.wait(building_management,description="stable production building pane")
                    two=target(frame)
                except (ScreenTimeout, RuntimeError) as exc:
                    from azur_cloud import CloudDisconnected, InputPaused
                    from .session import Sighting
                    if isinstance(exc,(CloudDisconnected,InputPaused,Sighting)):
                        raise
                    if not home_hub_ready(client.frame()):
                        raise
                    scopes[kind]={"status":"unverified","claims":len(seen),"reason":str(exc)}
                    break
            if not one and not two:
                if home_hub_empty(frame,kind) or seen:
                    scopes[kind]={"status":"collected" if seen else "nothing_available","claims":len(seen)}
                else:
                    scopes[kind]={"status":"unverified","claims":0,"reason":"No positively verified aggregate bag or empty state"}
                break
            if not one or not two or sum(abs(a-b) for a,b in zip(one,two))>18:
                scopes[kind]={"status":"unverified","claims":len(seen),"reason":"Aggregate collection marker did not settle"}
                break

            def collect():
                client.click(two)
                reward=client.wait(lambda im:harvest_receipt(im,kind),timeout=15,
                                   description="exact "+kind+" harvest receipt")
                directory=Path(journal.rows[receipt_key]["evidence"])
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
                return {"status":"verified","kind":kind,"cycle":cycle,"crop_included":crop_included},after

            settled=journal.submit(receipt_key,frame,collect)
            if settled.get("crop_included") and journal.rows.get("home-crop-harvest",{}).get("status") not in {
                "verified","pending","unknown"
            }:
                journal.save("home-crop-harvest",status="verified",source="combined_building_crop_receipt",
                             evidence=settled["evidence"],source_key=receipt_key)
            seen.append(settled)
            frame=client.frame()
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

    def claim():
        nonlocal frame
        claimed = []
        while True:
            ready, unknown = view(frame)
            if not ready:
                chests, chest_ready = activity_chest_review(frame, period, layout)
                cleared = len(chests)==5 and not chest_ready and "unknown" not in chests.values()
                return {"status": "partial" if unknown or not cleared else "verified" if claimed else "nothing_available",
                        "claimed": claimed, "unread_slots": unknown,
                        "activity_chests": chests, "claimable_activity_chests_cleared": cleared,
                        "visible_claim_actions_remaining": None if unknown else 0}, frame
            # A claimed row can be re-sorted. Resolve the last visible claim
            # first so a different claim cannot slide into the same row index.
            rows = [slot for slot in ready if slot.startswith("row-")]
            slot = max(rows, key=lambda x:int(x.split("-")[1])) if rows else next(iter(ready))
            client.click(ready[slot])

            def progressed(im):
                current = view(im)
                return current and slot not in current[0] and slot not in current[1]

            frame = client.wait(lambda im: progressed(im) or close_receipt_point(im),
                                description=f"{period} {slot} reward")
            if not progressed(frame):
                client.click(close_receipt_point(frame))
                frame = client.wait(progressed)
            claimed.append(slot)
            # A live re-sort can hide a different completed row briefly.
            # Read the fully rendered tab again before choosing the next item.
            time.sleep(.45)
            frame = client.wait(settled_view,timeout=10,description=f"{period} activity after claim")

    result = journal.submit(key, frame, claim)
    exit_to_field(client)
    return result
