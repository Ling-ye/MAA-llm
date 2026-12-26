"""Select the next authorized game stage from local time and verified receipts."""

from datetime import date, datetime, time, timedelta, timezone
import re


BEIJING = timezone(timedelta(hours=8))


def next_stage(day: date, now: datetime, state: dict):
    """Return (stage, earliest wake time). Never count an attempt as quest completion."""
    if now.utcoffset() is None:
        raise ValueError("Local execution time must have a UTC offset")
    if state.get("sighting_for_review"):
        return "sighting_review", None
    gates = [(3,"navigation_test",state.get("pilot_started_at")),
             (4,"relogin",state.get("world_after_relogin")),
             (4,"side_quests",state.get("side_quests_verified")),
             (4,"map_puzzles",state.get("map_puzzles_verified")),
             (9,"special_search",state.get("special_search_finished"))]
    for hour, stage, done in gates:
        if done:
            continue
        gate = datetime.combine(day, time(hour), tzinfo=BEIJING)
        if now <= gate:
            return "wait", gate + timedelta(seconds=1)
        return stage, None
    return "complete", None


def record_blocker(state: dict, stage: str, reason: str, observed: datetime):
    if observed.utcoffset() is None:
        raise ValueError("Blocker observation needs a UTC offset")
    state.pop("retry_after", None)
    state.update(blocked_stage=stage, blocker=reason, blocked_at=observed.isoformat())


def quest_text(text):
    # Limit substitutions to observed proper names, never a verb or quantity.
    text = re.sub(r"[票栗]{2}花", "栗栗花", "".join(text.split()).replace("源干代", "源千代"))
    return re.sub(r"招揽观众[-—]?(?:（|\()?([01])[/／]2[）)]?", r"招揽观众\1/2", text)


def cooking_action(text):
    # Quest actions cannot submit production. Only the dedicated cookie stages
    # verify a recipe, quantity, material quote and the shared daily allowance.
    return bool(re.search(r"烹饪|料理铺|料理台|料理锅|做菜|做饭|开始生产|制作|烹调", "".join(text.split())))


def match_quest_step(steps, tracker):
    def clean(text):
        return quest_text(text).translate(str.maketrans("（）／","()/"))
    shown=clean(tracker)
    matches=[(key,goal) for key,goal in steps if clean(goal) in shown]
    if not matches:return None
    longest=max(len(clean(g)) for _,g in matches)
    matches=[(key,goal) for key,goal in matches if len(clean(goal))==longest]
    goals={g for _,g in matches}
    if len(goals)!=1:return None
    # Separate occurrences can display exactly the same instruction.
    return (matches[0][0] if len(matches)==1 else None,matches[0][1])


def match_journal_hud_goal(goal, tracker):
    """Pair a field reading with the already selected journal instruction."""
    if goal.startswith("护送") and len(goal)>3:
        # The outlined HUD confuses 扌 with 马. Require the journal verb and
        # the entire actor name; this correction cannot authorize a different act.
        tracker=tracker.replace("驴送"+goal[2:],goal)
    return match_quest_step([(None,goal)],tracker)


def known_field_goal(title, tracker):
    """Some live quests lack a catalog. Never infer a next step by order."""
    goals = {
        "斩尽妖影": ("和源千代交谈", "招揽观众0/2", "招揽观众1/2", "回去表演", "带驮驮龙吃大餐"),
        "骑士之宴·二": ("前往夏恩糖果屋", "前往丰饶平原上的农场寻找玛茜玛", "与夏儿交谈",
                     "向栗栗花交付菜肴", "安慰夏儿"),
        "修行之道·一": ("陪源千代买书", "买下书本", "把书送给源千代", "找个地方看书",
                       "陪源千代修行", "寻找对手", "击败凶兽"),
    }
    matches = [g for g in goals.get(title, ()) if g in quest_text(tracker)]
    return (None, matches[0]) if len(matches)==1 else None


def combat_subject(goal):
    m=re.fullmatch(r"与(.+?)作战|(?:击败|打败|赶走|阻止|制服)(.+?)",goal)
    return next((s for s in m.groups() if s),None) if m else None


def waiting_for_game_time(goal):
    return bool(re.fullmatch(r"(?:等到|等待|在附近等待)(?:第二天(?:清晨)?|夜晚降临|早上)",goal))


def journal_instruction(rows,title):
    """Read the right-hand selected entry, including an optional in-game hour window."""
    if not title or not any(title in t and x>480 and 88<y<145 for t,(x,y) in rows):return None
    lines=[t for t,(x,y) in rows if x>490 and 196<y<242]
    if len(lines)!=1:return None
    raw=lines[0].strip().lstrip("Oo〇○●·）) ")
    timed=re.search(r"[（(]在(\d{1,2})点到(\d{1,2})点继续[）)]",raw)
    goal=quest_text(raw[:timed.start()] if timed else raw)
    if not goal:return None
    return {"goal":goal,"display":raw,"hours":[int(timed[1]),int(timed[2])] if timed else None}


def quest_handover(rows, titles, *, pending=None):
    """Recognize the named quest material panel, including its selected/required quantity."""
    if any(re.search("支付|付费|充值|购买|兑换|补充|消耗|放弃任务|重置任务", t) for t,_ in rows):
        return None
    if sum(t in titles and x>900 and 100<y<160 for t,(x,y) in rows) != 1:return None
    instructions=[quest_text(t) for t,(x,y) in rows if x>895 and 165<y<240]
    if any(cooking_action(t) for t,_ in rows):return None
    if pending and pending.get("label") in ("赠送书本", "请栗栗花品尝美食"):
        required = 1
        if pending.get("quest") not in titles:return None
        if pending["label"] == "赠送书本":
            if pending["quest"] != "修行之道·一" or pending.get("goal") != "把书送给源千代":return None
            if instructions != ["把《剑刃与爪牙，决战祈云群山之巅！》送给源千代"]:return None
        else:
            if pending["quest"] != "骑士之宴·二" or not feast_delivery(pending.get("goal","")):return None
            if instructions != ["请栗栗花品尝美食"]:return None
            required = 3
        slots = sorted(x for t,(x,y) in rows if 900<x<1230 and 520<y<560 and t=="1/1")
        if len(slots)!=required or any(abs(x-(1065+69*(i-(required-1)/2)))>14 for i,x in enumerate(slots)):
            return None
    elif not any(re.search("提交|交给|交付|展示", t) for t in instructions):return None
    counts=[re.fullmatch(r"(\d+)\s*[/／]\s*(\d+)",t) for t,(x,y) in rows
            if x>900 and 485<y<570 and re.search(r"[0-9/／]",t)]
    if not counts or not all(m and int(m[1]) == int(m[2]) > 0 for m in counts):return None
    buttons=[p for t,p in rows if t=="提交" and p[0]>900 and 575<p[1]<655]
    return buttons[0] if len(buttons)==1 else None


def similar_quest_title(text, candidate):
    punctuation=str.maketrans("","","，,、·！？!?")
    shown=text.translate(punctuation)
    if shown=="新尽妖影" and candidate=="斩尽妖影":
        return True
    expected=candidate.translate(punctuation)
    if re.search(r"·[一二三四五六七八九十]+$",candidate) and shown!=expected:
        return shown==candidate.rsplit("·",1)[0]
    changed_one=len(shown)==len(expected) and sum(a!=b for a,b in zip(shown,expected))==1
    return shown==expected or (len(expected)>=5 and (shown==expected[:-1] or changed_one))


def hud_confirms_quest(rows,title,goal,known_titles):
    if not title:return False
    left=[t for t,(x,y) in rows if x<320 and 108<y<302]
    if title in left:return True
    if not goal:return False
    # A moving HUD can lose the last glyph or substitute one. The goal must
    # still match and the visible title must identify just one journal entry.
    matches=set()
    for t,(x,y) in rows:
        if x>=320 or not 108<y<302:continue
        nearby=sorted((round(yy/7),xx,text) for text,(xx,yy) in rows
                      if xx<320 and y+6<yy<min(302,y+45))
        if not match_quest_step([(None,goal)],"".join(text for _,_,text in nearby)):continue
        for candidate in known_titles:
            if similar_quest_title(t,candidate):
                matches.add(candidate)
    return matches=={title}


def feast_delivery(goal):
    return bool(re.fullmatch(r"向栗栗花交付菜肴(?:[（(]?0[/／]3[）)]?)?",quest_text(goal)))


def quest_interaction(goal,label,at_pin=False):
    """Match the actual focused F prompt to the instruction on the HUD."""
    if not label or len(label)<2 or not goal:return False
    goal,label=quest_text(goal),quest_text(label)
    if cooking_action(goal) or cooking_action(label):return False
    if re.search("购买|付费|支付|充值|兑换|放弃任务|重置任务|出售|消耗", label):return False
    if feast_delivery(goal):
        return at_pin and label=="请栗栗花品尝美食"
    prompts = {
        "把书送给源千代": "赠送书本", "陪源千代买书": "柳德米拉",
        "回去表演": "开始表演", "带驮驮龙吃大餐": "交谈",
        "前往夏恩糖果屋": "夏恩", "招揽观众0/2": "招揽顾客", "招揽观众1/2": "招揽顾客",
    }
    if goal in prompts:
        return at_pin and label == prompts[goal]
    if goal=="安慰夏儿" and label=="夏儿":
        return at_pin
    if goal=="和源千代交谈" and label=="交谈":
        return at_pin
    if label in ("浇灌", "商量办法"):
        return at_pin and label in goal
    for verb in ("展示", "交付", "安慰"):
        if label.startswith(verb):
            subject = label[len(verb):]
            return at_pin and bool(subject) and verb in goal and subject in goal
    if "分享" in goal and label == "品尝"+goal.split("分享",1)[1]:
        return True
    if "发传单" in goal and label in ("伊冬游客","分发传单","发传单","递上传单"):
        return True
    if "上药" in goal and re.fullmatch(r"给[\u4e00-\u9fff]{2,12}上药",label):
        return True
    if (
        at_pin
        and re.fullmatch(r"帮艾[妮尼][丝斯]找到种子", goal)
        and label in ("调查", "查看种子", "调查种子", "拾取种子")
    ):
        return True
    if at_pin and "调查" in goal and label.startswith(("调查","查看","观察")):
        return True
    if at_pin and (("果园附近调查" in goal and "绒毛" in label)
                   or ("麦田附近调查" in goal and ("毛绒团" in label or label=="触摸"))):
        return True
    verbs=("调查","查看","观察","交谈","对话","聊聊","询问","打听","提交","交给","交付","分享","布置","拾取",
           "收集","摸摸","安抚","治疗","上药","告知","帮助","报告","寻找","找到","看望","探望")
    if not any(v in goal for v in verbs):return False
    if label in goal:return True
    if ("交谈" in label or "对话" in label) and any(v in goal for v in ("交谈","对话","聊聊","询问","打听")):
        name=re.sub(r"与|和|交谈|对话|[·：: ]","",label)
        return len(name)>=2 and name in goal
    if "调查" in goal:
        suffix=re.split("岸上的|附近的|的",goal)[-1].removeprefix("调查")
        return len(suffix)>=2 and suffix in label
    return False


def side_quest_total(rows):
    """Use a named category counter. A selected quest's own step count cannot prove completion."""
    counts = set()
    for text in rows:
        match = re.fullmatch(r"长路余音(?:完成度|已完成)?[（(]?(\d+)[/／](\d+)[）)]?", "".join(text.split()))
        if match:
            done, total = map(int, match.groups())
            if 0 <= done <= total and total > 0:
                counts.add((done, total))
    return counts.pop() if len(counts)==1 else None


def world_ranges(rows):
    """World labels can be left of centre, including immediately below the quest tracker."""
    marks=[]
    for text,(x,y) in rows:
        m=re.fullmatch(r"[↑↓↕]?\s*(\d{1,4})\s*[mM米]\s*[↑↓↕]?",text)
        if m and 65<x<1190 and 85<y<630 and not (x<320 and 130<y<302):
            marks.append((int(m[1]),x,y))
    return marks


def tracked_distance(rows):
    """Pair an explicitly displayed tracker distance with the same range in the world."""
    ranges=[]
    for text,(x,y) in rows:
        m=re.search(r"(?<!\d)(\d{1,4})\s*(?:[mM米])(?![a-zA-Z])",text)
        if m and x<320 and 108<y<302:
            ranges.append(int(m[1]))
    if len(set(ranges))!=1:
        return None
    plausible=[(r,x) for r,x,y in world_ranges(rows) if abs(r-ranges[0])<=1]
    return plausible[0] if len(plausible)==1 else None


def added_quest_ranges(off, on, again):
    def present(mark, marks):
        r,x,y=mark
        return any(abs(rr-r)<=2 and abs(xx-x)<=12 and abs(yy-y)<=14 for rr,xx,yy in marks)
    return [m for m in on if not present(m,off) and present(m,again)]


def track_change(off, on, again):
    added=added_quest_ranges(off,on,again)
    return added[0] if len(added)==1 else None


def quest_waypoint(tracker, maps):
    """Resolve a named quest destination to a unique matching node; map hints disambiguate."""
    destinations=set(re.findall(r"(?:前往|抵达|到达)([\u4e00-\u9fff]{2,18})",tracker))
    if not destinations:
        return None
    named_maps={m["Id"] for m in maps if m["Name"] in destinations}
    candidates=[(m["Id"],node) for m in maps if not named_maps or m["Id"] in named_maps
                for node in m["Teleports"] if node["ArrivalMapId"]==m["Id"]
                and node["Name"].split("·")[0] in destinations]
    return candidates[0] if len(candidates)==1 else None


def journal_tabs(image, rows):
    """Find the named active category and visible icon tabs in the quest journal footer."""
    import cv2
    import numpy as np

    # The journal pictogram immediately left of 任务 sometimes joins its OCR box.
    # Its footer still has to resolve to a selected caption and separate icon tabs.
    if not any(t.endswith("任务") and len(t)<=4 and x<145 and y<65 for t,(x,y) in rows):
        return None
    active=[(t,x,y) for t,(x,y) in rows if 260<x<1030 and 641<y<674
            and re.fullmatch(r"[\u4e00-\u9fff]{2,10}",t)]
    if len(active)!=1:
        return None
    name,ax,ay=active[0]
    rgb=cv2.resize(np.asarray(image.convert("RGB")),(1280,720))
    gray=cv2.cvtColor(rgb[625:700],cv2.COLOR_RGB2GRAY)
    joined=cv2.dilate(cv2.Canny(gray,45,110),np.ones((4,4),np.uint8))
    _,_,boxes,_=cv2.connectedComponentsWithStats(joined)
    icons=[(float(x+w/2),float(y+h/2+625)) for x,y,w,h,size in boxes[1:]
           if 16<=w<=47 and 17<=h<=40 and size>=180 and 260<x+w/2<1030
           and abs(y+h/2+625-ay)<10 and abs(x+w/2-ax)>55]
    tabs=sorted([(ax,ay),*icons])
    if not 2<=len(tabs)<=6 or any(b[0]-a[0]<56 for a,b in zip(tabs,tabs[1:])):
        return None
    return name,tabs.index((ax,ay)),tabs


def journal_entries(rows, known=()):
    """Read only the quest list column; region subtitles identify unindexed titles."""
    regions={"新芽山谷","弗利斯城邦","夏露露村","家园海岛","家园"}
    left=sorted(((t,p) for t,p in rows if 130<p[0]<471 and 68<p[1]<575),key=lambda r:r[1][1])
    found=[]
    def index_text(text):
        return re.sub(r"(.)\1+",r"\1",text.translate(str.maketrans("","","，,「」")))
    normalized={t:index_text(t) for t in known}
    for i,(name,point) in enumerate(left):
        if name in regions:
            continue
        paired=(i+1<len(left) and left[i+1][0] in regions and 9<=left[i+1][1][1]-point[1]<=25)
        if name not in known and paired:
            shown=index_text(name)
            matches=[t for t,key in normalized.items() if key==shown]
            if not matches and len(shown)>=6:
                matches=[t for t,key in normalized.items()
                         if key[:3]==shown[:3] and key[-1:]==shown[-1:] and len(key)==len(shown)
                         and sum(a!=b for a,b in zip(key,shown))==1]
            if len(matches)==1:
                name=matches[0]
        if name in known or (paired and re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9·，,！？「」]{2,24}",name)):
            found.append((name,point))
    return found
