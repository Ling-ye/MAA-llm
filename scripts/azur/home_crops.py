"""Exact one-touch crop seed replenishment, using existing inventory only."""
from azur_cloud import ScreenTimeout, words
from .daily_tasks import daily_field, exit_to_field, home_actions, home_hub_ready, open_home_hub

TITLES = {"耕作小屋","作物种植","种植管理","耕作管理"}
BUTTONS = {"一键补充","一键补充种子","一键补充作物种子","一键补种","一键添加"}
CLEARED = {"补充成功","种子补充成功","作物种子补充成功","所有作物已补充",
           "无需补充种子","没有需要补充的作物","暂无需要补充的种子","全部种子已补充"}
PAID = ("充值","付费","源晶","星珀","晶体购买","家园硬币","购买种子","花费")


def text(frame, box):
    out = {}
    for row in words(frame,box):
        item=row["text"].strip()
        if item and row.get("score",0)>=.85:
            out.setdefault(item,[]).append(row["center"])
    return out


def panel(frame):
    return bool(TITLES & text(frame,(12,8,620,270)).keys())


def one_button(rows, choices):
    hits=[p for name in choices for p in rows.get(name,())]
    return hits[0] if len(hits)==1 else None


def warehouse(frame):
    return "种子仓库" in text(frame,(730,235,1165,345))


WAREHOUSE_X = (568,724,881,1036,1192,1348)
WAREHOUSE_Y = (514,674)


def warehouse_counts(frame):
    """Read the fixed count strips, not the full OCR detector's tiny text boxes."""
    import cv2
    import numpy as np
    from azp.ocr_engine import get_ocr
    image = np.asarray(frame.convert("RGB").resize((1920,1080)))
    gray = np.asarray(frame.convert("L").resize((1920,1080)))
    result, slots, strips = {}, [], []
    for row, y in enumerate(WAREHOUSE_Y):
        for col, x in enumerate(WAREHOUSE_X):
            slot = row, col
            icon = image[y-96:y-26,x-37:x+37]
            band = gray[y-9:y+9,x-25:x+25]
            # A pale, low-saturation placeholder has no dark quantity plate.
            if (icon.min() >= 130 and np.ptp(icon,axis=2).max() < 65
                    and 195 < band.mean() < 235 and 6 < band.std() < 22):
                result[slot] = 0
            elif icon.min() < 90 and 110 < band.mean() < 190 and band.std() > 16:
                slots.append(slot)
                for crop in (band, np.clip((band.astype(float)-166)*3,0,255).astype("uint8")):
                    enlarged = cv2.resize(255-crop, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
                    strips.append(cv2.cvtColor(enlarged, cv2.COLOR_GRAY2BGR))
    if strips:
        readings, _ = get_ocr().text_rec(strips)
        for slot, (a, ca), (b, cb) in zip(slots, readings[::2], readings[1::2], strict=True):
            if a == b and a.isascii() and a.isdigit() and 0 < len(a) <= 6 and min(ca,cb) >= .85:
                result[slot] = int(a)
    return result


def matching_slot_icon(before, after, slot):
    from PIL import ImageChops, ImageStat
    row,col=slot
    x,y=WAREHOUSE_X[col],WAREHOUSE_Y[row]
    box=(x-32,y-97,x+32,y-26)
    left=before.convert("RGB").resize((1920,1080)).crop(box)
    right=after.convert("RGB").resize((1920,1080)).crop(box)
    return max(ImageStat.Stat(ImageChops.difference(left,right)).mean)<12


def warehouse_increases(before, after, old=None):
    """Operators can sow concurrently; only bind positive deltas to same seed icons."""
    if not warehouse(before) or not warehouse(after):
        return {}
    old = warehouse_counts(before) if old is None else old
    new = warehouse_counts(after)
    return {f"{r+1}:{c+1}":[old[(r,c)],count] for (r,c),count in new.items()
            if (r,c) in old and count>old[(r,c)] and (old[(r,c)] == 0 or matching_slot_icon(before,after,(r,c)))}


def apply_crop_refill(frame):
    controls=text(frame,(1600,900,1790,1040))
    exact=one_button(controls,BUTTONS)
    if exact:
        return exact
    a=controls.get("一键",[])
    b=controls.get("添加",[])
    if len(a)==len(b)==1 and abs(a[0][0]-b[0][0])<=20 and 7<=b[0][1]-a[0][1]<=36:
        return (b[0][0],(a[0][1]+b[0][1])/2)
    return None


def open_crop_panel(client):
    current=client.frame()
    if panel(current):
        return current
    before=open_home_hub(client)
    label=home_actions(before).get("耕作小屋")
    if label is None or not (1200<=label[0]<=1400 and 960<=label[1]<=1050):
        raise RuntimeError("No exact cultivation hut control")
    client.click((label[0],label[1]-47))
    return client.wait(panel,timeout=12,description="exact crop management heading")


def crop_reward_close(frame):
    labels=text(frame,(755,310,1170,446))
    if any("收获物品" in item for item in labels) and "耕作小屋" in labels:
        # This dedicated receipt has its own X; the usual small rewards
        # popup uses a different location on the screen.
        return (1856,265)
    return None


def home_rank_receipt(frame):
    labels=text(frame,(760,324,1150,594))
    return (any("家园等级提升" in name for name in labels)
            and any("升级奖励" in name for name in labels))


def crop_return_scene(client):
    ready=lambda im:panel(im) or home_hub_ready(im) or daily_field(im)
    observed=client.wait(lambda im:home_rank_receipt(im) or ready(im),
                         description="recognized scene after actual crop harvest")
    if home_rank_receipt(observed):
        if not home_rank_receipt(client.frame()):
            raise RuntimeError("Home rank receipt changed before closing")
        client.key("esc")
        observed=client.wait(ready,timeout=12,description="home rank reward closed")
    return observed


def crop_collect_target(frame):
    if not panel(frame):
        return None
    choices={"一键收取","一键收获"}
    labels=text(frame,(1260,820,1500,940))
    if not choices.intersection(labels):
        labels=text(frame,(1200,790,1540,966))
    target=one_button(labels,choices)
    return (target[0],target[1]+91) if target else None


def same_crop_bag(first, second):
    return (first is not None and second is not None
            and all(1260 <= x <= 1500 and 911 <= y <= 1031 for x,y in (first,second))
            and abs(first[0]-second[0]) <= 2 and abs(first[1]-second[1]) <= 2)


def empty_crop_box(frame):
    labels=text(frame,(380,928,1260,1030))
    return any(label.replace("，",",") == "收获箱空空如也,暂时还没有产物哦"
               for label in labels)


def crop_harvest(client,journal):
    key="home-crop-harvest"
    journal.require_resolved(key)
    if journal.rows.get(key,{}).get("status")=="verified":
        return {**journal.rows[key],"already_recorded":True}
    frame=open_crop_panel(client)
    target=crop_collect_target(frame)
    def settled(im):
        nonlocal target,frame
        frame=im
        current=crop_collect_target(im)
        stable=same_crop_bag(target,current)
        target=current
        return stable
    try:
        frame=client.wait(settled,timeout=15,description="stable crop collection bag")
    except ScreenTimeout:
        if not panel(frame):
            raise
        labels=text(frame,(20,105,1900,1000))
        empty=not target and (bool({"暂无可收取作物","暂无可收获作物","所有作物已收取"} & labels.keys())
                              or empty_crop_box(frame))
        result=journal.observe(key,frame,status="nothing_available" if empty else "partial",
                               reason=None if empty else "No stable crop collect button; not assumed empty",
                               input_sent=False)
        end_panel(client)
        return result
    def collect():
        client.click(target)
        observed=client.wait(lambda im:crop_reward_close(im),timeout=15,
                             description="exact crop-hut harvest receipt")
        modal=crop_reward_close(observed)
        if modal:
            from pathlib import Path
            from .state import frame_file
            frame_file(observed,Path(journal.rows[key]["evidence"])/"harvest.png")
            client.click(modal)
            observed=crop_return_scene(client)
        if crop_collect_target(observed):
            raise RuntimeError("Crop collect marker remains after claim")
        return {"status":"verified","crop_collect_control_cleared":True},observed
    result=journal.submit(key,frame,collect)
    end_panel(client)
    return result


def refill_view(frame):
    if not (panel(frame) or warehouse(frame)):
        return {"state":"unknown"}
    options=text(frame,(160,160,1880,1060))
    if CLEARED & options.keys():
        return {"state":"cleared"}
    if any("种子不足" in label for label in options):
        return {"state":"insufficient"}
    target=apply_crop_refill(frame) if warehouse(frame) else one_button(options,BUTTONS)
    if target and not any(x in label for label in options for x in PAID):
        return {"state":"ready","target":target}
    return {"state":"unknown"}


def refill_confirm(frame):
    rows=text(frame,(410,345,1510,805))
    commands="".join(rows)
    if any(x in commands for x in PAID) or not ("补充" in commands or "添加" in commands) or "种子" not in commands:
        return None
    if not ({"取消","返回"} & rows.keys()):
        return None
    return one_button(rows,{"确认","确定","确认补充","补充"})


def end_panel(client):
    frame=client.frame()
    if warehouse(frame):
        client.key("esc")
        frame=client.wait(panel,description="crop hut after closing seed warehouse")
    if panel(frame):
        client.key("esc")
        client.wait(home_hub_ready,description="home hub after crop refill page")
    if home_hub_ready(client.frame()):
        exit_to_field(client)


def open_seed_warehouse(client):
    frame=client.frame()
    if not warehouse(frame):
        frame=open_crop_panel(client)
        manage=one_button(text(frame,(1470,930,1690,1075)),{"种子管理"})
        if manage:
            client.click((manage[0],manage[1]-45))
            frame=client.wait(warehouse,timeout=10,description="verified seed warehouse")
    return frame


def refill_seeds(client,journal):
    key="home-refill-seeds"
    journal.require_resolved(key)
    if journal.rows.get(key,{}).get("status")=="verified":
        return {**journal.rows[key],"already_recorded":True}
    frame=open_seed_warehouse(client)
    ready=refill_view(frame)
    if ready["state"] in {"cleared","insufficient","unknown"}:
        status="nothing_available" if ready["state"]=="cleared" else "partial"
        record=journal.save(key,status=status,observation=ready["state"],input_sent=False)
        end_panel(client)
        return record
    old_counts=warehouse_counts(frame) if warehouse(frame) else {}
    if warehouse(frame):
        from time import sleep
        # Background sowing can shift every slot between two frames.
        for _ in range(5):
            sleep(.45)
            fresh = client.frame()
            if not warehouse(fresh):
                raise RuntimeError("Seed warehouse closed before refill")
            if refill_view(fresh) != ready:
                raise RuntimeError("One-touch seed control changed before refill")
            latest = warehouse_counts(fresh)
            if old_counts and latest.keys() == old_counts.keys():
                if any(new > old_counts[slot] or (new < old_counts[slot] and
                        not matching_slot_icon(frame, fresh, slot)) for slot,new in latest.items()):
                    raise RuntimeError("Seed warehouse changed before refill")
                break
            frame, old_counts = fresh, latest
        else:
            raise RuntimeError("Seed warehouse still loading or changing; review before refill")
        old_counts = latest
        frame = fresh

    def increase(image):
        if not old_counts or not warehouse(image):
            return False
        return warehouse_increases(frame,image,old_counts)
    def terminal(image):
        return refill_view(image)["state"] in {"cleared","insufficient"} or increase(image)
    def operation():
        client.click(ready["target"])
        after=client.wait(lambda im:terminal(im) or refill_confirm(im),
                          timeout=12,description="seed refill result or exact inventory confirmation")
        confirm=refill_confirm(after)
        if confirm:
            client.click(confirm)
            after=client.wait(terminal,
                              timeout=12,description="verified seed refill result")
        final=refill_view(after)["state"]
        deltas = increase(after)
        if final!="cleared" and not deltas:
            raise RuntimeError("Refill effect unknown or not complete, preserve original attempt")
        return {"status":"verified","inventory_only":True,"refill_cleared":final=="cleared",
                "warehouse_stock_increased":bool(deltas), "warehouse_seed_deltas":deltas},after
    result=journal.submit(key,frame,operation)
    end_panel(client)
    return result
