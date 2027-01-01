"""Offline readers for pinned 1280x720 CN CloudWeb frames. No game SDK."""
from functools import lru_cache
import json
import re
import time
from pathlib import Path

from endfield_extra_audit import sha


def fresh(path):
    path = Path(path)
    # Some local volumes round the write time up to the next even second.
    age = time.time() - path.stat().st_mtime
    if -2.1 <= age < 0:
        time.sleep(.05 - age)
    if not 0 <= time.time() - path.stat().st_mtime < 300:
        raise ValueError("Fresh CloudWeb evidence required")
    return path


@lru_cache(maxsize=1)
def engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(use_cls=False, intra_op_num_threads=2, inter_op_num_threads=1)


def frame(path):
    import numpy as np
    from PIL import Image
    with Image.open(path) as image:
        if image.size != (1280, 720) or image.format != "PNG":
            raise ValueError("需要原始 1280×720 PNG")
        return np.asarray(image.convert("RGB"))[:, :, ::-1].copy()


def words(image):
    import numpy as np
    if isinstance(image,np.ndarray) and image.dtype==np.uint8 and image.shape==(720,1280,3):
        return list(_frame_words(image.tobytes()))
    return list(_recognize_words(image))


@lru_cache(maxsize=12)
def _frame_words(pixels):
    # Audit can visit the same terminal via multiple ledgers. Bind the cache
    # to the actual pixels, never a filename or mutable receipt.
    import numpy as np
    return _recognize_words(np.frombuffer(pixels,dtype=np.uint8).reshape(720,1280,3).copy())


def _recognize_words(image):
    rows, _ = engine()(image)
    return tuple((int(box[0][0]),int(box[0][1]),text.replace(" ",""))
                 for box,text,score in rows or [] if score>=.85)


def read_number(image, boxes, pattern):
    import cv2
    crops = [cv2.resize(image[y:t, x:r], (width, height), interpolation=cv2.INTER_CUBIC)
             for x,y,r,t,width,height in boxes]
    readings, _ = engine().text_rec(crops)
    values = {text for text, score in readings if score >= .90 and re.fullmatch(pattern, text)}
    if len(values) == 1 and all(score >= .90 and text in values for text,score in readings):
        return int(values.pop())
    raise ValueError("数字两次识别不一致或置信度不足")


def node_frames(run, report, filename, nodes):
    trace = run / filename
    bound = report.get("node_traces")
    if trace.resolve().parent != run or (bound is not None and bound.get(filename) != sha(trace)):
        raise ValueError("节点日志校验失败")
    first, last = [(run / f).stat().st_mtime for f in ("before.png", "after.png")]
    found = []
    for line in trace.read_text("utf8").splitlines():
        row = json.loads(line)
        if row["node"] not in nodes:
            continue
        name = f'{int(row["reco_id"])}-{row["node"]}.png'
        path = run / name
        if (row.get("screen") != name or path.resolve().parent != run
                or not first-2 <= row["at"] <= last+2 or abs(path.stat().st_mtime-row["at"]) > 3
                or (bound is not None or "sha256" in row) and row.get("sha256") != sha(path)):
            raise ValueError("节点截图与原任务不符")
        found.append((row, path))
    if not found:
        raise ValueError("缺少节点截图")
    return found


def terminal(image):
    lines = words(image)
    if not any("环境监测终端" in t and x < 240 and y < 50 for x,y,t in lines):
        raise ValueError("非监测终端")
    tabs = [image[67:116,x:x+120].mean() for x in (75,345)]
    if min(tabs) >= 115 or max(tabs) <= 160:
        raise ValueError("无法区分终端")
    role = "outskirts" if tabs[0] > tabs[1] else "marker_stone"
    cards = []
    for left in (60,450,840):
        column = [(y,t) for x,y,t in lines if left <= x < left+380]
        titles = [t.removeprefix("“").removesuffix("”") for y,t in column
                  if 202 <= y <= 230 and re.fullmatch(r"(?:[\u4e00-\u9fff]{2,18}|“[\u4e00-\u9fff]{2,18}”)",t)]
        done = any(309 <= y <= 346 and t == "已收录" for y,t in column)
        pending = any(600 <= y <= 663 and ("前往" in t or "接取" in t) for y,t in column)
        if len(titles) != 1 or done and pending:
            raise ValueError("卡名或状态冲突")
        cards.append({"name":titles[0], "outcome":"already_recorded" if done else "pending" if pending else "unknown"})
    if len({c["name"] for c in cards}) != 3:
        raise ValueError("卡名重复")
    return role, cards


def monitor(run, report):
    result = {}
    for row, path in node_frames(run, report, "regional-nodes.jsonl", {"EnvironmentMonitoringTerminalFinish"}):
        role, cards = terminal(frame(path))
        if role in result:
            raise ValueError("同一终端出现多份结束画面")
        result[role] = {"cards":cards, "screen":{"path":str(path), "sha256":sha(path)}}
    return result


def recycle(run, report):
    pairs = node_frames(run,report,"recycle-nodes.jsonl",{"ResourceRecycleClickCollectBtn","ResourceRecycleConfirm"})
    if (len(pairs) != 2 or pairs[0][0]["node"] != "ResourceRecycleClickCollectBtn"
            or pairs[1][0]["node"] != "ResourceRecycleConfirm"
            or pairs[0][0]["task_id"] != pairs[1][0]["task_id"] or pairs[0][0]["at"] >= pairs[1][0]["at"]):
        raise ValueError("回收弹窗不唯一")
    image = frame(pairs[1][1])
    lines = words(image)
    if not any(575 <= x <= 635 and 72 <= y <= 104 and t == "获得奖励" for x,y,t in lines):
        raise ValueError("未见奖励标题")
    result = {}
    for cx, label in ((583,"高级航天建材"),(698,"基础航天建材")):
        if not any(cx-55 <= x <= cx-25 and 400 <= y <= 420 and t == label for x,y,t in lines):
            raise ValueError("奖励物品与数量位置不符")
        result[label] = read_number(image, [(cx-24,y,cx+24,t,144,(t-y)*3) for y,t in ((379,404),(380,401))],
                                    r"[1-9]\d{0,2}")
    return result


def tail(report, run):
    hits = node_frames(run,report,"tail-nodes.jsonl",{"SceneNoticeRewardsConfirmClick"})
    if len(hits) != 1:
        raise ValueError("尾款奖励弹窗不唯一")
    lines = words(frame(hits[0][1]))
    if not any(575 <= x <= 635 and 72 <= y <= 104 and t == "获得奖励" for x,y,t in lines):
        raise ValueError("缺少尾款奖励页")
    result = {}
    for left in (528,643):
        names = [t for x,y,t in lines if left<=x<left+100 and 400<=y<=420 and t in ("武陵调度券","谷地调度券")]
        values = [t for x,y,t in lines if left<=x<left+100 and 375<=y<=390 and re.fullmatch(r"\d+(?:\.\d+)?万",t)]
        if len(names)!=1 or len(values)!=1 or names[0] in result:
            raise ValueError("币种与奖励数量不能唯一配对")
        result[names[0][:2]] = values[0]
    if len(result)!=2:
        raise ValueError("缺少双区奖励金额")
    return result


def recovered_activity(image):
    """Verify the five checkmarks, independently of the textual claim summary."""
    import cv2
    import numpy as np
    lines = words(image)
    if not (any("行动手册" in t and x < 100 and y < 50 for x,y,t in lines)
            and any(t=="日常" and 125<=y<=170 for _,y,t in lines)):
        raise ValueError("未识别行动手册日常页")
    boxes = [(228,550,298,579)] + [(251,223+64*i,302,249+64*i) for i in range(5)]
    crops = [cv2.resize(image[y:b,x:r],None,fx=scale,fy=scale)
             for x,y,r,b in boxes for scale in (3,4)]
    values,_ = engine().text_rec(crops)
    expected = [str(n) for n in (100,100,80,60,40,20) for _ in range(2)]
    if len(values)!=len(expected) or any(v!=want or not c>=.90 for (v,c),want in zip(values,expected)):
        raise ValueError("未核实满活跃及五档数值")
    white = np.min(image,axis=2)>190
    for y in range(236,493,64):
        # Both arms of the white tick plus the dark interior, never the gift icon.
        if not (all(white[y+dy-1:y+dy+2,x-1:x+2].mean()>.45
                    for x,dy in ((197,0),(202,5),(208,1),(214,-5)))
                and white[y-7:y-3,199:205].mean()<.25):
            raise ValueError("未核实五档领取勾选")
    return {"activity":100,"claimed_tiers":[20,40,60,80,100]}


def activity(image):
    lines = words(image)
    title, confidence = engine().text_rec([image[15:45,52:139].copy()])[0][0]
    if not (title == "行动手册" and confidence >= .9
            and any(t=="日常" and 125 <= y <= 170 for _,y,t in lines)):
        raise ValueError("未识别行动手册日常页")
    value = read_number(image,[(226,526,299,565,200,100),(224,530,278,565,200,100)],r"100|[1-9]?\d")
    pending = []
    for tier in range(20,101,20):
        y = 462 - round((tier-20)*2.88)
        if not any(t == str(tier) and 240 <= x <= 282 and abs(top-y)<17 for x,top,t in lines):
            raise ValueError("日活档位位置不符")
        if tier <= value:
            area = image[y-19:y+20,170:236]
            yellow = (area[:,:,2]>190) & (area[:,:,1]>180) & (area[:,:,0]<125)
            if min(yellow[:,8:20].mean(), yellow[:,48:56].mean()) > .10:
                pending.append(tier)
    return {"activity":value, "pending":pending}


def friend(image):
    lines = words(image)
    if (any("拜访好友" in t and y<46 for _,y,t in lines)
            and any("结束拜访" in t and y>615 for _,y,t in lines)
            and re.fullmatch(r"0/5[|｜]?0/5", "".join(t for x,y,t in sorted(lines) if x>=1110 and 56<=y<=85))):
        return {"remaining":[0,0]}
    raise ValueError("缺少两项剩余次数或好友页面标志")


def sold_out_cultural(image, *, discount_y=None):
    """Read each slot independently on the two rows of the Valley sold-out shelf."""
    import cv2
    from endfield_extras import policy
    names = {v[0]:k for k,v in policy()["gifts"].items()}
    offers = {}
    for regular,y in enumerate((175,390) if discount_y is None else (discount_y,)):
        for i in range(7):
            x = 68+round(153.5*i)
            boxes = [(0,178,140,198),(73,136,141,162),(89,0,140,27),(45,93,98,119),(1,27,50,47)]
            crops = [cv2.resize(image[y+b:y+d,x+a:x+c],None,fx=4,fy=4) for a,b,c,d in boxes]
            (name,n),(price,p),(badge,q),(sold,s),(stock,t) = engine().text_rec(crops)[0]
            if (name not in names or min(n,p)<.9 or price != ("30000" if regular else "6000")
                    or not sold.startswith("售") or not stock.startswith("库存")
                    or (regular and badge) or (not regular and (badge!="-80%" or q<.90))):
                raise ValueError(f"Ambiguous sold-out slot {i+1}, row {regular+1}")
            # A narrow divider before the red zero can look like a leading 1.
            # Require a single red ring, not a white digit or a multi-digit count.
            _,g,r = cv2.split(crops[4])
            mask = cv2.threshold(cv2.subtract(r,g),14,255,cv2.THRESH_BINARY)[1]
            parts = [c for c in cv2.findContours(mask[:70],cv2.RETR_CCOMP,cv2.CHAIN_APPROX_SIMPLE)[0]
                     if cv2.contourArea(c)>35]
            if len(parts)!=2:
                raise ValueError("Unconfirmed red zero on " + name)
            outer,inner = sorted(parts,key=cv2.contourArea,reverse=True)
            a,b,w,h = cv2.boundingRect(outer)
            cx,cy = cv2.minEnclosingCircle(inner)[0]
            if (not (148<=a<=165 and 29<=w<=38 and 36<=h<=46)
                    or abs(cx-a-w/2)>5 or abs(cy-b-h/2)>5 or cv2.pointPolygonTest(outer,(cx,cy),False)<=0):
                raise ValueError("Ambiguous zero on " + name)
            step = ("gift-regular-" if regular else "gift-")+names[name]
            if step in offers:
                raise ValueError("Repeated offer")
            offers[step]=dict(unit=names[name],title=name,unit_price=int(price),discount=badge or None,
                              full_price_reviewed=bool(regular),stock=0,card_roi=[x,y,140,198],
                              red_zero_box=[a,b,w,h],title_confidence=float(n),price_confidence=float(p))
    return offers


def max_pass_daily(image, tasks):
    """Only the level-60 layout with all 15 visible ticks and the daily XP receipt."""
    import cv2
    import numpy as np
    labels=words(image)
    if (not any(x<185 and y<55 and t=="通行证奖励" for x,y,t in labels)
            or not any(x>1000 and 155<y<218 and t=="已满级" for x,y,t in labels)
            or not any(x>850 and y>550 and t=="查看配给" for x,y,t in labels)
            or any("一键领取" in t for _,_,t in labels)):
        raise ValueError("需检查通行证奖励入口")
    progress=[int(t.split("/")[0]) for x,y,t in labels if 894<x<990 and 170<y<220
              and re.fullmatch(r"\d+/6500",t)]
    if len(progress)!=1 or progress[0]>=6500:
        raise ValueError("未核实循环奖励进度")
    gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
    mask=np.zeros((39,39),np.uint8)
    cv2.polylines(mask,[np.array([[11,19],[17,25],[32,10]])],False,255,2)
    for x in (324,406,489,571,654):
        for y in (305,399,493):
            crop=gray[y-23:y+24,x-23:x+24]
            if cv2.matchTemplate(crop,mask,cv2.TM_CCORR_NORMED).max()<.35:
                raise ValueError("需核实通行证勾选")
    if not any(175<x<280 and 579<y<637 and t=="已领取日常任务的通行证经验奖励"
               for x,y,t in words(tasks)):
        raise ValueError("未核实通行证日常经验")
    return f"日常经验已领，满级末五档已勾选，循环进度 {progress[0]}/6500"


def reward_page(page, image):
    lines = words(image)
    if page == "mail":
        title = any(x < 260 and y < 92 and ("邮件" in t or "收件箱" in t) for x,y,t in lines)
        empty = any(t in {"暂无附件","暂无邮件","没有可领取的附件"} for _,_,t in lines)
        pending = any(t in {"收取邮件","收取附件","全部领取","全部收取"} for _,_,t in lines)
    elif page == "pass":
        title = any("通行证" in t and y < 120 for _,y,t in lines)
        empty = any(t in {"暂无可领取奖励","奖励已全部领取","暂无可领取的奖励"} for _,_,t in lines)
        pending = any("一键领取" in t for _,_,t in lines)
    else:
        raise ValueError("未知奖励页")
    if not title or pending == empty:
        raise ValueError("未见明确空状态或领取入口")
    return "当前页无可领提示" if empty else "出现领取入口，需复核免费范围"
