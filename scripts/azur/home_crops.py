"""Exact one-touch crop seed replenishment, using existing inventory only."""
from azur_cloud import words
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


WAREHOUSE_X = (563,720,877,1035,1191,1350)
WAREHOUSE_Y = (516,673)


def warehouse_counts(frame):
    """Read the two visible slot rows; missing counts are not treated as zero."""
    import re
    result={}
    for row,y in enumerate(WAREHOUSE_Y):
        for col,x in enumerate(WAREHOUSE_X):
            labels=text(frame,(x-47,y-22,x+47,y+24))
            hits=[int(label) for label in labels if re.fullmatch(r"[0-9]{1,6}",label)]
            if len(hits)==1:
                result[(row,col)]=hits[0]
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
            if (r,c) in old and count>old[(r,c)] and matching_slot_icon(before,after,(r,c))}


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
    target=one_button(text(frame,(1260,820,1500,940)),{"一键收取","一键收获"})
    return (target[0],target[1]+91) if target else None


def crop_harvest(client,journal):
    key="home-crop-harvest"
    journal.require_resolved(key)
    if journal.rows.get(key,{}).get("status")=="verified":
        return {**journal.rows[key],"already_recorded":True}
    frame=open_crop_panel(client)
    target=crop_collect_target(frame)
    if target is None:
        labels=text(frame,(20,105,1900,1000))
        empty={"暂无可收取作物","暂无可收获作物","所有作物已收取"} & labels.keys()
        result=journal.save(key,status="nothing_available" if empty else "partial",
                            reason=None if empty else "No recognized crop collect button; not assumed empty")
        end_panel(client)
        return result
    if crop_collect_target(client.frame())!=target:
        raise RuntimeError("Crop bag changed before collection")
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
    if warehouse(frame) and not old_counts:
        raise RuntimeError("Cannot positively read any seed warehouse amount before refill")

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
        if final!="cleared" and not increase(after):
            raise RuntimeError("Refill effect unknown or not complete, preserve original attempt")
        return {"status":"verified","inventory_only":True,"refill_cleared":final=="cleared", "warehouse_stock_increased":bool(increase(after)), "warehouse_seed_deltas":increase(after)},after
    result=journal.submit(key,frame,operation)
    end_panel(client)
    return result
