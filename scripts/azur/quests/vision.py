"""Local-only matcher for the installed AzurAssistant manifest and ok-ap feature image."""

import re
from functools import cache
import json
import cv2
import numpy as np

from .resources import source_root
from azur_session_stages import cooking_action, quest_text, similar_quest_title


@cache
def quest_ocr():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(use_cls=False, intra_op_num_threads=2, inter_op_num_threads=2)


def world_quest_marker(frame, rows, title, ranges, *, ocr=None):
    """Match the tracked journal glyph above a distance label in this same frame."""
    if not title:
        return None
    # A flying mount can cover only the letter m. Accept bare digits only
    # through the same positive match to the tracked quest glyph below.
    ranges = list(ranges)
    for text,(x,y) in rows:
        if 270 < x < 1160 and 70 < y < 610 and re.fullmatch(r"[1-9]\d{0,3}",text.strip()):
            candidate = (int(text),x,y)
            if candidate not in ranges:
                ranges.append(candidate)
    if not ranges and ocr is None:
        return None
    headers = [
        round(y)
        for t, (x, y) in rows
        if x < 290 and 130 < y < 288 and similar_quest_title(t, title)
    ]
    if len(headers) != 1:
        return None
    rgb = cv2.resize(np.asarray(frame.convert("RGB")), (1280, 720))

    def layers(rgb_crop):
        hsv = cv2.cvtColor(rgb_crop, cv2.COLOR_RGB2HSV).astype(np.float32)
        h, s, v = cv2.split(hsv)
        blue = (
            np.exp(-(((h - 100) / 11) ** 2))
            * np.clip((s - 22) / 58, 0, 1)
            * np.clip((v - 125) / 60, 0, 1)
        )
        white = ((s < 55) & (v > 216)).astype(np.float32)
        return np.dstack([blue, white])

    y = headers[0]
    header = rgb[y-10:y+11,22:45]
    glyph = layers(header)
    if np.count_nonzero(glyph[:,:,0]>.55)<12:
        return None
    templates=[]
    for size in (20,24,28,32):
        color=cv2.resize(header,(size,size))
        h,s,v=cv2.split(cv2.cvtColor(color,cv2.COLOR_RGB2HSV).astype(np.float32))
        mask=(((np.abs(h-100)<12)&(s>33)&(v>160))|((s<55)&(v>216))).astype(np.uint8)
        templates.append((size,cv2.resize(glyph,(size,size)),color,mask))
    hits=[]
    for distance,x,y in ranges:
        cx,cy=round(x),round(y)
        left,top=max(0,cx-29),max(0,cy-49)
        patch=rgb[top:cy-5,left:min(1280,cx+30)]
        if not patch.size:
            continue
        roi=layers(patch)
        for size,tpl,color,mask in templates:
            if min(roi.shape[:2])<size:
                continue
            _,score,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(roi,tpl,cv2.TM_CCOEFF_NORMED))
            if not (score>=.61 and abs(left+u+size/2-x)<=8 and 18<=y-(top+v+size/2)<=36):
                # A white mount wing behind the glyph changes the background.
                # Under the stricter foreground match it contributes no pixels.
                if mask.sum()<24:
                    continue
                scores=cv2.matchTemplate(patch,color,cv2.TM_CCOEFF_NORMED,mask=mask)
                scores[~np.isfinite(scores)]=-1
                _,score,_,(u,v)=cv2.minMaxLoc(scores)
                if not (score>=.70 and abs(left+u+size/2-x)<=8 and 18<=y-(top+v+size/2)<=36):
                    continue
            hits.append((distance,x))
            break
    if len(hits)>1 and title=="斩尽妖影" and any(
            "招揽观众0/2" in quest_text(t) and x<320 and 135<y<300 for t,(x,y) in rows):
        # Both spectators have the same quest glyph. Only a unique nearest
        # spectator is actionable, and F still requires the recruitment prompt.
        hits = [hit for hit in hits if hit[0]==min(d for d,_ in hits)]
    if hits or ocr is None:
        return hits[0] if len(hits)==1 else None
    # The tiny metre label often vanishes in full-screen OCR. Locate the
    # bright strokes inside the blue emblem first, then read only below it.
    # The red channel separates white strokes from cyan even against pale sky.
    cy=headers[0]-1
    core=rgb[cy-7:cy+8,26:41,0]
    field=rgb[75:610,155:1170,0]
    points=[]
    for size in (20,22,24):
        scores=cv2.matchTemplate(field,cv2.resize(core,(size,size)),cv2.TM_CCOEFF_NORMED)
        if np.count_nonzero(scores>=.72)>120:
            return None
        for v,u in zip(*np.where(scores>=.72)):
            x,y=int(u)+155+size//2,int(v)+75+size//2
            if any(abs(x-a)<10 and abs(y-b)<10 for a,b in points):
                continue
            if np.count_nonzero(layers(rgb[y-11:y+12,x-11:x+12])[:,:,0]>.55)<35:
                continue
            points.append((x,y))
            if len(points)>1:
                return None
    if len(points)==1:
        x,y=points[0]
        detail=labels(frame,(x-42,y-25,x+48,y+61),ocr,3.5)
        distances=[int(m[1]) for t,(a,b) in detail if abs(a-x)<=8 and 18<=b-y<=36
                   and (m:=re.fullmatch(r"([1-9]\d{0,3})[mM米]",t))]
        if len(distances)==1:
            return distances[0],x
    return None



@cache
def assets():
    ROOT = source_root()
    AA = ROOT / "AzurAssistant/AzurAssistant/assets/realtime"
    rows = json.loads((AA / "manifest.json").read_text("utf-8-sig"))["Templates"]
    selected = {}
    for row in rows:
        if row["Id"] in {
            "dialogue-skip-label",
            "dialogue-auto-label",
            "dialogue-prompt-question",
            "interact-key",
            "interact-key-bright",
            "talk-icon",
            "pickup-icon",
        }:
            box = row["Search"]
            selected[row["Id"]] = (
                cv2.imdecode(np.fromfile(AA / row["File"], np.uint8), 0),
                tuple(box[k] for k in ("X", "Y", "Width", "Height")),
                row["Threshold"],
            )
    path = next((ROOT / "ok-ap/assets/templates").glob("skip_dialog_1920x1080_*.png"), None)
    if path is not None:
        x, y = map(int, path.stem.split("_")[-2:])
        tpl = cv2.imdecode(np.fromfile(path, np.uint8), 0)
        if tpl is not None:
            selected["ok-skip"] = (
                tpl,
                (x - 32, y - 20, tpl.shape[1] + 64, tpl.shape[0] + 40),
                0.80,
            )
    return selected


def focus_direction(rows, goal):
    """A shop can have focus while the quest action sits one row above it."""
    from azur_session_stages import quest_interaction

    keys=[y for t,(x,y) in rows if t=="F" and 707<x<750 and 340<y<510]
    targets=[y for t,(x,y) in rows if 786<x<1020 and 340<y<510
             and quest_interaction(goal,t,at_pin=True)]
    if len(keys)==len(targets)==1 and 29<=abs(keys[0]-targets[0])<=43:
        return 1 if keys[0]>targets[0] else -1
    return 0


def interact_prompt(frame, ocr, goal=None, *, at_pin=False):
    from azp.screen_semantics import read_interact_prompt
    from azur_session_stages import quest_interaction

    native = read_interact_prompt(frame)
    if native.get("has_interact_f") and native.get("primary"):
        if at_pin and len(native["primary"])==1:
            # An overlapping nameplate may precede the actual first F row.
            row = [quest_text(r["text"]) for r in native.get("raw", ())
                   if 1190<r["center"][0]<1530 and 559<r["center"][1]<580 and r["score"]>.90]
            if len(row)==1 and quest_interaction(goal,row[0],at_pin=True):
                return dict(native,primary=row[0],basis="focused first F row")
        return dict(native,primary=quest_text(native["primary"]))
    gray = cv2.resize(np.asarray(frame.convert("L")), (1920, 1080))

    def locate(key, row_y=None, threshold=None):
        tpl, (x, y, w, h), minimum = assets()[key]
        if row_y is not None:
            y = max(y, round(row_y - 22))
            h = 44
        _, score, _, (dx, dy) = cv2.minMaxLoc(
            cv2.matchTemplate(gray[y : y + h, x : x + w], tpl, cv2.TM_CCOEFF_NORMED)
        )
        return (
            (x + dx + tpl.shape[1] / 2, y + dy + tpl.shape[0] / 2)
            if score >= (minimum if threshold is None else threshold)
            else None
        )

    key = locate("interact-key") or locate("interact-key-bright")
    if goal:
        # A quest action can have its own emblem in place of a talk/pickup icon.
        # Confirm the key, highlighted control, and task-specific text on the same row.
        row_key = key or locate("interact-key", threshold=0.68)
        if row_key:
            y = round(row_key[1] / 1.5)
            small = cv2.resize(gray, (1280, 720))
            bar = np.median(small[y - 7 : y + 7, 848:918])
            outside = max(
                np.median(small[y - 20 : y - 17, 848:918]),
                np.median(small[y + 17 : y + 20, 848:918]),
            )
            if bar > 150 and bar - outside > 24:
                candidates = labels(frame, (680, y - 39, 1040, y + 68), ocr, 3.5)
                values = {
                    quest_text(text)
                    for text, (x, cy) in candidates
                    if x >= 800 and abs(cy - y) <= 6 and quest_interaction(goal, text, at_pin=at_pin)
                }
                if len(values) == 1:
                    text = values.pop()
                    return dict(
                        native,
                        has_interact_f=True,
                        primary=text,
                        options=[text],
                        basis="focused quest action",
                    )
    if not key:
        return native
    icon = locate("talk-icon", key[1]) or locate("pickup-icon", key[1])
    if not icon or abs(key[1] - icon[1]) > 7:
        return native
    x, y = icon
    names = labels(
        frame,
        tuple(round(v / 1.5) for v in (x + 33, y - 22, x + 318, y + 22)),
        ocr,
        2.8,
    )
    if not names:
        return native
    name = quest_text(names[0][0])
    return dict(
        native,
        has_interact_f=True,
        primary=name,
        options=[name],
        basis="AzurAssistant key and interaction row",
    )


def story_skip_point(frame):
    """Recognize the top-right SKIP and its same-row AUTO companion without OCR."""
    gray = cv2.resize(np.asarray(frame.convert("L")), (1920, 1080))

    def find(key):
        try:
            tpl, (x, y, w, h), minimum = assets()[key]
        except (OSError, KeyError):
            return None
        if tpl is None:
            return None
        _, score, _, (dx, dy) = cv2.minMaxLoc(
            cv2.matchTemplate(gray[y : y + h, x : x + w], tpl, cv2.TM_CCOEFF_NORMED)
        )
        return (
            ((x + dx + tpl.shape[1] / 2) / 1.5, (y + dy + tpl.shape[0] / 2) / 1.5)
            if score >= minimum
            else None
        )

    skip = find("dialogue-skip-label") or find("ok-skip")
    auto = find("dialogue-auto-label") if skip else None
    if auto and 35 <= skip[0] - auto[0] <= 105 and abs(auto[1] - skip[1]) <= 7:
        return skip
    return None


def story_skip_confirmation(words):
    """Accept only a named story-skip question and its unique confirmation button."""
    if any(cooking_action(t) or re.search("购买|支付|充值|兑换|复苏|付费|消耗|放弃任务|重置任务|影响结局|选择分支|不可逆", t) for t, _ in words):
        return None
    if any(t=="剧情梗概" and 545<x<735 and 175<y<242 for t,(x,y) in words):
        buttons=[p for t,p in words if t=="跳过剧情"]
        back=[p for t,p in words if t=="继续观看"]
        if (len(buttons)==len(back)==1 and 736<buttons[0][0]<970 and 480<buttons[0][1]<580
                and 295<back[0][0]<580 and abs(back[0][1]-buttons[0][1])<10
                and any(t=="本次登录不再提示" and 710<x<960 and 440<y<508 for t,(x,y) in words)):
            return buttons[0]
        return None
    question = any(
        "".join(t.split()).rstrip("？?") == "是否确认跳过本段剧情"
        and 320 < x < 960 and 235 < y < 460
        for t, (x, y) in words
    )
    buttons = [p for t, p in words if t in {"确认", "确定"} and 640 < p[0] < 970 and 330 < p[1] < 600]
    return buttons[0] if question and len(buttons) == 1 else None


def labels(image, box, ocr, zoom=1.5):
    normalized = cv2.resize(np.asarray(image.convert("RGB")), (1280, 720))
    x, y, u, v = box
    rows, _ = ocr(cv2.resize(normalized[y:v, x:u], None, fx=zoom, fy=zoom))
    return [
        (
            "".join(text.split()),
            (
                x + float(np.mean(corners, axis=0)[0]) / zoom,
                y + float(np.mean(corners, axis=0)[1]) / zoom,
            ),
        )
        for corners, text, score in rows or []
        if score >= 0.55
    ]
