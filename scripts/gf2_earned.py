"""Collect earned GF2 rewards from a reviewed page. No purchases or team edits."""
import argparse
import json
import re
import time

import mumu_guest as mg
from daily_vision import Frame, guest_frame
from gf2_locked import no_pending
from gf2_native import cycle_game_day, journal_root
from gf2_coverage import achievements, boss_goals, destiny_goals, orders, plant_rewards, exercise_progress, squad_second_day
from gf2_coverage import array_goals, morph_goals, MORPH_TASKS, frontier_bounty, frontier_goals, frontier_orders, RAID_TASKS
from gf2_coverage import training_rewards, travel, voyage, voyage_track
from maa_source import verify
from project_paths import require_execution, runtime_root
from runner import game_day, game_lock
from supervised_evidence import Blocked, need, save, seal, sha, stamp


def yellow(frame, point):
    x, y = point
    pixels = frame.image.crop((x-38, y-12, x+38, y+12))
    data = getattr(pixels, "get_flattened_data", pixels.getdata)()
    need(sum(r>185 and 116<g<218 and b<98 for r,g,b in data) > 720, "Disabled reward")
    return point


def assessment(frame):
    frame.reject_prompt()
    frame.one("调度考核", (140,82,365,158))
    frame.one("考核清单", (440,136,763,206))
    frame.one("考核进度", (152,308,322,375))
    name = frame.one("[一-龥·]{2,8}", (279,181,437,247)).text
    count = frame.one("[0-3]/3", (346,306,453,377)).text
    done = int(count[0])
    rows = []
    for i, title in enumerate(("等级提升", "心意赠礼", "作战记录")):
        y = 234 + 102*i
        frame.one(title, (440,y-30,649,y+26))
        visible = frame.find("领取", (917,y-24,1096,y+43))
        if visible:
            need(len(visible) == 1, "Ambiguous assessment row")
            a,b = map(int, frame.one("[0-9]+/[1-9][0-9]*", (663,y-25,782,y+26)).text.split("/"))
            need(a == b, "Assessment objective incomplete")
            yellow(frame, visible[0].center)
            rows.append(title)
    need(done + len(rows) <= 3, "Inconsistent assessment")
    total = frame.find("领取", (167,471,433,562))
    claimed = frame.find("已领取", (167,471,433,562))
    need(len(total) + len(claimed) <= 1, "Conflicting assessment reward controls")
    return dict(name=name, completed=done, rows=rows, total=bool(total), claimed=bool(claimed))


def assessment_claim(frame):
    state = assessment(frame)
    if state["total"]:
        need(state["completed"] == 3 and not state["rows"], "Complete the assessment first")
        frame.one("已完成",(276,250,442,315))
        frame.one("考核奖励",(149,367,345,418))
        return state, yellow(frame, frame.one("领取",(167,471,433,562)).center)
    need(state["rows"], "No earned assessment rewards")
    hit = frame.one("一键领取", (833,479,1139,582))
    return state, yellow(frame,hit.center)


def reward_close(frame):
    frame.reject_prompt()
    frame.one("获得道具", (440,45,875,170))
    return frame.one("点击空白处关闭", (410,553,892,707)).center


def verify_assessment(before, after):
    if before["total"]:
        need(before["name"]==after["name"] and after["completed"]==3 and after["claimed"]
             and not after["total"] and not after["rows"], "Check the final assessment reward")
        return
    need(before["rows"] and before["name"] == after["name"]
         and after["completed"] == before["completed"] + len(before["rows"])
         and not after["rows"], "Review assessment progression on the same member")


def earned_orders(frame):
    frame.reject_prompt()
    state = orders(frame)
    need(any(row["claimable"] for row in state["visible_rows"]), "No completed, unclaimed order in view")
    control = frame.one("一{1,2}键领取",(934,608,1222,688))
    return state, control.center


def achievement_claim(frame):
    state = achievements(frame)
    need(state["available"] and state["claim_all"], "Select an earned achievement category first")
    return state, frame.one("一{1,2}键领取",(968,615,1256,711)).center


def boss_goal_claim(frame):
    state=boss_goals(frame)
    if "branch_boss" in state:
        need(state["participation"] and state["amount"]==100,"Only the branch participation reward")
    need(state["available"] and not state["claimed"],"No completed boss rating to claim")
    return state,frame.one("领取",(954,147,1149,241)).center


def destiny_claim(frame):
    state=destiny_goals(frame)
    need(state["earned"],"No completed upper challenge missions")
    return state,frame.one("一{1,2}键领取",(971,605,1259,713)).center


def sports_panel(frame):
    frame.reject_prompt()
    frame.one("奖励详情",(487,39,796,135))
    tabs=("擂台挑战","运动转播站")
    for name,x in zip(tabs,(369,932)):
        frame.one(name,(x-157,133,x+164,216))
    active=[]
    for name,x in zip(tabs,(200,777)):
        r,g,b=frame.image.getpixel((x,175))
        if g>164 and r>125 and g-b>100:
            active.append(name)
    need(len(active)==1,"Review active sports tab")
    return active[0]


def sports_claim(frame):
    tab=sports_panel(frame)
    rows=[]
    for control in frame.find("领取",(1053,231,1199,571)):
        x,y=control.center
        title=frame.one(r".+\([1-9]\d*/[1-9]\d*\)",(118,y-26,809,y+26))
        name,count=title.text[:-1].rsplit("(",1)
        value,goal=count.split("/")
        need(value==goal and name not in rows and (
             (tab=="擂台挑战" and re.fullmatch(r"训练.{1,9}一次|(?:卧推|跑步|拳击)挑战中挑战.{1,10}一次|任意海伦娜在.{2,4}挑战中同时战胜.{2,18}",name))
             or (tab=="运动转播站" and re.fullmatch(r"已转播不同比赛3次|转播环节中触发任意道具[35]次",name))),
             "Check sports objective and completed count")
        rows.append(name)
    need(rows,"No earned sports objectives")
    return dict(tab=tab,rows=rows),frame.one("一{1,2}键领取",(834,557,1196,668)).center


def tea_levels(frame,*,settled=False):
    """Only the top four fully visible tiers with independently verified point thresholds."""
    import numpy as np
    frame.reject_prompt()
    frame.one("美味等级满级奖励",(435,49,849,143))
    need(not frame.find("确认|消耗.*|选择.*|取消"),"Support amount dialog is not a reward")
    # The rank-change arrow is sometimes joined to the score by full-frame OCR.
    score=frame.one(r"\d{4}[个↑↓]?",(1083,279,1199,319),.85).text
    if not score.isdigit():
        score=frame.read((1112,287,1170,317),score[:4],threshold=.88)
    points=int(score)
    limits=(1200,3000,5400,8400)
    need(points in limits,"Review later tiers or progress between thresholds")
    ready=[]
    for n,(limit,y) in enumerate(zip(limits,(185,277,369,461)),1):
        frame.one(r"美味等级Lv\."+str(n),(207,y-23,434,y+23))
        rect=(885,y-22,1029,y+23)
        buttons=frame.find("领取",rect)
        if limit>points:
            frame.one("未完成",rect)
            need(not buttons,"Locked level has a button")
            continue
        r,g,b=np.asarray(frame.image.crop((888,y-18,1025,y+18)),dtype=int).transpose(2,0,1)
        orange=((r>175)&(r-g>51)&(g-b>38)&(b<94)).sum()
        if buttons:
            need(not settled and len(buttons)==1 and orange>3350,"Review orange reward control")
            ready.append(n)
        else:
            badge=(r-g>26)&(g-b>25)&(r>131)&(b<140)
            need(orange<60 and 445<=badge.sum()<=715 and not frame.find("未完成",rect),
                 "Missing claimed level badge")
    need(len(frame.find("领取"))==len(ready),"Check all visible level claims")
    # Portrait strip stays fixed when the claim footer disappears.
    portrait=sha(frame.image.crop((68,126,120,540)).tobytes())
    return dict(points=points,portrait=portrait,tiers=ready)


def array_claim(frame):
    before=array_goals(frame)
    # The first two unlock new units. Their separate introduction screens require review.
    need(before["available"] and all(before["tasks"][k]["status"]=="已领取" for k in "一二"),
         "Review initial armament unlocks before collecting array upgrades")
    point=frame.one("一{1,2}键领取",(1037,627,1140,677)).center
    yellow(frame,(999,point[1]))
    return before,point


def morph_claim(frame):
    state=morph_goals(frame)
    if not state["available"]:
        need(set(state["tasks"].values())=={"已领取"} and not frame.find("已领取",(892,584,1252,687)),
             "Review the four individual growth goals")
        point=frame.one("领取",(981,597,1163,676)).center
        yellow(frame,(978,point[1]))
        return dict(state,total=True),point
    key=state["available"][0]
    y=frame.one(MORPH_TASKS[key],(31,162,453,504)).center[1]
    frame.one("20",(535,y+6,601,y+43))
    return state,frame.one("领取",(695,y-16,844,y+26)).center


def travel_xp(frame):
    state=travel(frame)
    need(state["tab"]=="goals" and state["available"] and state["cap"]==800,
         "Review travel goals and XP per level")
    return state,frame.one("全部领取",(921,619,1235,708)).center


def travel_free(frame):
    state=travel(frame)
    need(state["tab"]=="treasure" and state["ready"],"Review free treasure")
    return state,(759,frame.one(str(state["level"]),(464,400,591,482)).center[1])


def mileage_claim(frame):
    state=voyage(frame)
    need(state["minimum"]>0 and state["claim_all"],"Show at least one complete mileage row")
    return state,frame.one("一{1,2}键领取",(921,631,1223,702)).center


def voyage_resource(frame):
    view=voyage_track(frame)
    frame.one("一{1,2}键领取",(932,611,1237,704))
    for col in view.pop("slots"):
        if col["status"]=="available" and col["amount"] in (200,300,400,5000,6000,7000,8000,9000,10000):
            x=col["x"]
            # The quantity alone cannot distinguish a material from a different reward.
            stripe=frame.image.crop((x-28,357,x+28,366))
            pixels=getattr(stripe,"get_flattened_data",stripe.getdata)()
            need(125<=sum(g>125 and g-r>48 and g-b>26 for r,g,b in pixels)<=265,
                 "Review free material colour")
            frame.read((x-23,344,x+23,361),str(col["amount"]),threshold=.86)
            return dict(view,tier=col["tier"],amount=col["amount"]),(x,331)
    raise Blocked("Show an unlocked, marked free material with a verified quantity")


def training_claim(frame):
    state=training_rewards(frame)
    need(state["marked"]==[state["stage"]] and state["tiers"]==["领取"]*3,
         "Review partial or multiple training rewards manually")
    frame.read((820,316,845,333),"50")
    return state,frame.one("一{1,2}键领取",(885,548,1166,634)).center


def tea_claim(frame):
    before=tea_levels(frame)
    need(before["tiers"],"No earned tea tiers")
    return before,frame.one("一{1,2}键领取",(796,547,1068,648)).center


def drill_rows(frame,*,settled=False):
    frame.reject_prompt()
    frame.one("实练奖励",(480,40,795,118))
    need(not frame.find("激化实练奖励|兑换|购买|选择奖励|消耗.*"),"Check the ordinary drill panel")
    rows=[]
    bounds=(310,149,441,608 if settled else 513)
    for progress in sorted(frame.find(r"\d+/\d+",bounds),key=lambda p:p.center[1]):
        y=progress.center[1]
        total,tier=map(int,progress.text.split("/"))
        need(0<=total<=40 and tier in range(4,41,4),"Wrong drill counter")
        controls=frame.find("领取|未达成",(855,y-22,1029,y+22))
        tick=frame.green_tick(940,y,11)
        need(len(controls)+int(tick)==1,"Missing or conflicting drill marker")
        state="已领取" if tick else controls[0].text
        need((total<tier)==(state=="未达成"),"Drill row conflicts with its count")
        need(not rows or (rows[-1][1]+4==tier and 122<=y-rows[-1][3]<=134),"Check consecutive drill rows")
        rows.append((total,tier,state,y))
    need(len(rows)>=2 and len({r[0] for r in rows})==1,"Conflicting drill rows")
    return rows


def drill_claim(frame):
    rows=drill_rows(frame)
    active=[(n,y) for _,n,state,y in rows if state=="领取"]
    need(active,"No visible earned drill tier")
    total,first=rows[0][0],active[0][0]
    need(first==4 or any(n==first-4 and state=="已领取" for _,n,state,_ in rows),
         "Show the last claimed tier above the new reward")
    tiers=list(range(first,total+1,4))
    need([n for n,y in active]==[n for n in tiers if n<=rows[-1][1]],"Unexpected drill reward order")
    for n,y in active:
        frame.one("50",(575,y+4,654,y+46))
    button=frame.one("一{1,2}键领取",(780,577,1050,646))
    return dict(total=total,tiers=tiers),button.center


def influence_claim(frame):
    state=frontier_goals(frame)
    need(len(state["available"])==5,"Review the five unlocked influence rewards")
    return state,frame.one("一{1,2}键领取",(942,633,1253,702)).center


def raid_orders(frame):
    state=frontier_orders(frame)
    tasks=state["tasks"]
    need(tasks.keys()==RAID_TASKS.keys(),"Review both suppression tasks")
    key=next((k for k in RAID_TASKS if tasks[k]=="claimable"),None)
    need(key,"No earned suppression task")
    y=frame.one(RAID_TASKS[key],(188,202,630,505)).center[1]-15
    return dict(key=key,tasks=tasks),frame.one("领取",(893,y-32,1080,y+32)).center


def bounty_claim(frame):
    state=frontier_bounty(frame)
    need(state["available"] and state["claim_all"], "Review the visible bounty rows")
    return state,frame.one("一{1,2}键领取",(986,621,1265,709)).center


def growth_card(frame, *, single=False):
    """A random growth item resolves to an individual card with a class badge, no count."""
    import numpy as np
    x=640 if single else 700
    card=np.asarray(frame.image.crop((x-50,311,x+50,408)),dtype=int)
    badge=card[:28,:27]
    art=card[21:77,13:85]
    foot=card[77:90,7:93]
    edge=card[91:,1:]
    need(135 <= (badge.max(axis=2)<96).sum() <= 440 and (badge.min(axis=2)>185).sum()>22
         and art.std(axis=(0,1)).min()>22 and (foot.max(axis=2)<96).sum()<235
         and (edge.max(axis=2)-edge.min(axis=2)>38).sum()>350
         and not frame.find(r"\d+",(x-53,360,x+59,424)),"Review unstacked growth card")
    if single:
        red,green,blue=edge.transpose(2,0,1)
        need(((red>180)&(green>115)&(blue<95)).sum()>350,"Expected gold growth card")


def check_amounts(phase,before,frame):
    if phase=="travel-free":
        frame.one(str(before["amount"]),(585,358,698,421))
    if phase=="voyage-resource":
        frame.one(str(before["amount"]),(583,364,694,421))
    if phase=="training-rewards":
        frame.one("50",(199,362,521,425))
        frame.one("10000",(287,362,688,425))
    if phase=="morph-goals":
        if before.get("total"):
            growth_card(frame,single=True)
            return
        frame.one("20",(525,360,632,424))
        if before["available"][0] in "一三":
            frame.one("100",(647,360,759,424))
        else:
            growth_card(frame)
    if phase=="array-goals":
        frame.one(str(20*len(before["available"])),(132,351,1145,424))
    if phase=="tea-level-rewards":
        crystals=sum(10 if n<4 else 15 for n in before["tiers"])
        frame.one(str(crystals),(112,356,1171,423))
    if phase=="drill-rewards":
        frame.one(str(50*len(before["tiers"])),(101,352,1185,424))
    if phase=="frontier-raid-orders":
        frame.one("15",(453,361,849,425))
        frame.one("400" if before["key"]=="raid" else "50",(453,361,849,425))
    if phase=="frontier-goals":
        for n in (100,1500,30000):
            frame.one(str(n),(177,351,1105,424))
    if phase=="frontier-bounty":
        coins={6000:150,12000:200,18000:250,25000:350,31000:500}
        tiers=before["available"]
        frame.one(str(10*len(tiers)),(410,363,908,421))
        frame.one(str(sum(coins[t] for t in tiers)),(410,363,908,421))
    if phase=="boss-goals":
        frame.one(str(before["amount"]),(561,358,737,425))
    if phase=="destiny-goals":
        n=len(before["earned"])
        for x,quantity in ((520,6000*n),(640,1000*n),(760,6000*n)):
            frame.one(str(quantity),(x-49,365,x+49,418))


def order_change(before, frame):
    frame.reject_prompt()
    after = orders(frame)
    available = sum(row["claimable"] for row in before["visible_rows"])
    need(available and after["total"] == before["total"]
         and after["completed"] >= before["completed"] + available
         and after["activity"] > before["activity"], "Orders or activity did not increase")
    return after


def plant_claim(frame):
    rows = plant_rewards(frame)
    tier = next((n for n in (7,30,60) if rows[n]["control"]),None)
    need(tier is not None, "No earned plant reward")
    return dict(tier=tier,value=rows[tier]["value"]), rows[tier]["control"]


def second_daily(frame):
    state = squad_second_day(frame)
    return state,(1125,392)


def second_duty(frame):
    return squad_second_day(frame,duty=True),(1121,253)


def check_first_supply(root, who, view, now, duty):
    from mumu_daily import load_record
    from gf2_coverage import squad_daily_button
    from supervised_evidence import contained
    old = load_record(root,"gf2","squad-duty-supply" if duty else "squad-daily-supply",now)
    need(old and old["status"]=="verified" and
         old["before"]["guest_identity"]==old["after"]["guest_identity"]==who,
         "Verify the preceding day's supply on the same guest first")
    pre = old["before"]
    shot = pre["screens"]["primary"]
    original = Frame(contained(root,shot["path"]).read_bytes(),"gf2")
    need(original.digest==shot["sha256"], "Changed first supply")
    if duty:
        squad_second_day(original,duty=True,original=True)
    else:
        need(squad_daily_button(original)==[1688,864],"Need the original third-row offer")
        original.one(r"(?:[01]?\d|2[0-3]):[0-5]\d:[0-5]\d",(1030,519,1221,564))
    earned = old["after"]["screens"]["primary"]
    post = Frame(contained(root,earned["path"]).read_bytes(),"gf2")
    need(post.digest==earned["sha256"] and squad_second_day(post,duty=duty)==squad_second_day(view,duty=duty),
         "Need a checked predecessor and a distinct second offer")


def exercise_claim(frame):
    import numpy as np
    frame.reject_prompt()
    info = exercise_progress(frame)
    targets = []
    for n,x in ((2,159),(4,289),(6,425)):
        if info["tiers"][n]!="review":
            continue
        icon = np.asarray(frame.image.crop((x+10,598,x+37,628)),dtype=int)
        r,g,b = icon.transpose(2,0,1)
        need(120 <= ((r>205)&(g<170)&(g>77)&(b<90)).sum() <= 235,"Missing exercise marker")
        targets.append((n,x))
    need(targets,"No earned exercise chest")
    return dict(points=info["points"],tickets=info["tickets"],tiers=[n for n,x in targets]), (targets[0][1],636)


def medal_tier(f):
    f.one("流亡战纪",(28,369,251,411))
    count,limit=map(int,f.one(r"\d+/\d+",(45,399,198,438)).text.split("/"))
    name=f.one(r".+[IVX]+",(305,201,768,246)).text
    amount=int(f.one(r"\d+",(952,256,1040,300)).text)
    goal=f.one(r"\d+/\d+",(736,202,948,247)).text
    n,target=map(int,goal.split("/"))
    need(n==target>0 and amount>0 and count<=limit,"Check completed medal goal")
    f.one("领取",(1065,229,1250,291))
    return (name.rstrip("IVX"),name,target,count,limit,amount)


def result_for(phase, before, frame, *, source=None, prize=None):
    if phase in ("travel-xp","travel-free"):
        after=travel(frame)
        need(after["tab"]==before["tab"] and before["cap"]==after["cap"],"Travel tab changed")
        if phase=="travel-xp":
            gain=(after["level"]-before["level"])*800+after["xp"]-before["xp"]
            need(not after["available"] and gain==200*len(before["available"]) and after["gems"]==before["gems"]
                 and not set(before["available"]).intersection(after["tasks"]),"Review earned travel XP")
            return dict(after,gain=gain)
        need(before["ready"] and after==dict(before,ready=False,gems=before["gems"]+before["amount"]),
             "Verify free treasure tick and balance")
        return after
    if phase=="voyage-resource":
        view=voyage_track(frame)
        slot=next((s for s in view.pop("slots") if s["tier"]==before["tier"]),None)
        need(all(before[k]==v for k,v in view.items()) and slot and slot["status"]=="checked",
             "Verify unchanged balance and the same free voyage slot")
        return dict(view,tier=slot["tier"],claimed=True)
    if phase=="voyage-mileage":
        after=voyage(frame)
        gain=(after["level"]-before["level"])*100+after["xp"]-before["xp"]
        need(before["minimum"]>0 and gain>=before["minimum"] and after["gems"]==before["gems"]
             and after["tab"]==before["tab"] and not after["visible"] and not after["claim_all"],
             "Verify increased mileage, same currency and no remaining claims")
        return dict(after,gain=gain,track_rewards_verified=False)
    if phase=="training-rewards":
        after=training_rewards(frame)
        need(after==dict(stage=before["stage"],tiers=["已领取"]*3,marked=[])
             and not frame.find("一{1,2}键领取"),"Verify the three ticks on the original training tab")
        return after
    if phase=="morph-goals":
        after=morph_goals(frame)
        if before.get("total"):
            frame.one("已领取",(1000,594,1213,684))
            need(after["tasks"]==before["tasks"] and frame.green_tick(1030,633,14)
                 and not frame.find("领取"),"Check the independent growth reward")
            return dict(after,total_claimed=True)
        expected=before["tasks"].copy()
        expected[before["available"][0]]="已领取"
        need(after["tasks"]==expected,"Review each growth goal after reordering")
        return after
    if phase=="array-goals":
        after=array_goals(frame)
        expected={k:dict(row,status="已领取") if k in before["available"] else row
                  for k,row in before["tasks"].items()}
        need(before["available"] and after==dict(tasks=expected,available=[]),
             "Check earned array goals by name after the list reorders")
        return after
    if phase=="tea-level-rewards":
        after=tea_levels(frame,settled=True)
        need(before["tiers"] and after==dict(before,tiers=[]) and not frame.find("一{1,2}键领取"),
             "Check the same participant, points and claimed badges")
        return after
    if phase=="drill-rewards":
        rows=drill_rows(frame,settled=True)
        marked=[n for _,n,s,_ in rows if s=="已领取" and n in before["tiers"]]
        need(rows[0][0]==before["total"] and marked and not frame.find("领取|一{1,2}键领取"),
             "Review remaining drill claims")
        return dict(total=before["total"],claimed=before["tiers"],visible_ticks=marked)
    if phase=="sports-rewards":
        need(sports_panel(frame)==before["tab"] and not frame.find("领取|一{1,2}键领取")
             and frame.find(r".+\(\d+/\d+\)",(107,218,813,621)),"Check remaining sports rewards")
        return dict(tab=before["tab"],cleared_rows=before["rows"])
    if phase=="frontier-goals":
        after=frontier_goals(frame)
        need(before["available"]==after["claimed"] and not after["available"],
             "Verify every influence reward")
        return after
    if phase=="frontier-raid-orders":
        after=frontier_orders(frame)
        expected=dict(before["tasks"])
        expected[before["key"]]="claimed"
        need(after["tasks"]==expected,"Check the exact suppression task and other row")
        return after
    if phase=="frontier-bounty":
        after=frontier_bounty(frame)
        need(all(before[k]==after[k] for k in ("zone","points","target"))
             and before["available"] and not after["claim_all"] and not after["available"]
             and set(before["claimed"]+before["available"])==set(after["claimed"]),
             "Verify separate same-district bounty checks")
        return after
    if phase=="destiny-goals":
        after=destiny_goals(frame)
        need(before["earned"] and not after["earned"] and set(after["visible"]) & set(before["visible"]),
             "Check LT chapter rewards")
        return after
    if phase=="boss-goals":
        after=boss_goals(frame)
        need(before.get("branch_boss")==after.get("branch_boss"),"Boss or challenge mode changed")
        need(before["goal"]!=after["goal"] or after["claimed"], "Boss goal still available")
        return after
    if phase=="achievements":
        after = achievements(frame)
        if after["available"]:
            # A completed successor can immediately take over the same button.
            need(source is not None and prize is not None and before["title"]==after["title"]=="战勋记录"
                 and before["available"]==after["available"]==1 and before["limit"]==after["limit"]
                 and before["claim_all"] and after["claim_all"],"Review the replacement medal goal")
            base,old,target,n,limit,amount=medal_tier(source)
            group,new,next_target,m,new_limit,_=medal_tier(frame)
            need(base and base==group and old!=new and next_target>target and limit==new_limit
                 and m==n+1 and after["score"]==before["score"]+amount,"Unconfirmed medal advancement")
            prize.one(str(amount),(583,364,694,421))
            return dict(after,claimed=old,next_goal=new)
        need(after["title"]==before["title"] and after["limit"]==before["limit"]
             and after["score"]>=before["score"]+before["available"]
             and not after["claim_all"] and not after["available"], "Review the same achievement tab")
        return after
    if phase in ("squad-second-daily","squad-second-duty"):
        return squad_second_day(frame,after=True,duty=phase=="squad-second-duty")
    if phase=="plant-rewards":
        after = plant_rewards(frame)[before["tier"]]
        need(after["claimed"] and after["value"]==before["value"] and not after["control"],
             "Check the same planting reward")
        return after
    if phase=="exercise-chests":
        after = exercise_progress(frame)
        need(before["points"]==after["points"] and before["tickets"]==after["tickets"]
             and all(after["tiers"][n]=="claimed" for n in before["tiers"]),
             "Review remaining exercise markers")
        return after
    after = assessment(frame)
    verify_assessment(before,after)
    return after


READERS = {"assessment":assessment_claim,"earned-orders":earned_orders,"achievements":achievement_claim,
           "array-goals":array_claim,
           "morph-goals":morph_claim,
           "training-rewards":training_claim,
           "voyage-mileage":mileage_claim,
           "voyage-resource":voyage_resource,
           "travel-xp":travel_xp,"travel-free":travel_free,
           "sports-rewards":sports_claim,"drill-rewards":drill_claim,"tea-level-rewards":tea_claim,
           "frontier-goals":influence_claim,"frontier-raid-orders":raid_orders,
           "boss-goals":boss_goal_claim,"destiny-goals":destiny_claim,"frontier-bounty":bounty_claim,
           "plant-rewards":plant_claim,"exercise-chests":exercise_claim,
           "squad-second-daily":second_daily, "squad-second-duty":second_duty}


def pending_result(root, day, key, who, phase):
    need(re.fullmatch("[0-9a-f]{24}",key), "Invalid assessment id")
    path = journal_root(root)/day/(phase+"-"+key+".json")
    record = mg.load(path)
    need(record == seal(record) and record["phase"] == phase
         and record["status"] == "effect_unverified" and record["game_day"] == day
         and record["identity"] == who and record["reward"]["probe"]
         and sha(json.dumps(record["before"],sort_keys=True).encode("utf8"))[:24] == key,
         "Original submitted assessment required")
    first, before = guest_frame(root, record["current"]["probe"], "gf2", mg.utcnow(), archive=True)
    hit, reward = guest_frame(root, record["reward"]["probe"], "gf2", mg.utcnow(), archive=True)
    need(first["identity"] == who == hit["identity"]
         and READERS[phase](before)[0] == record["before"]
         and stamp(first["captured_at"]) < stamp(hit["captured_at"])
         and hit["frame"] == record["reward"]["frame"], "Assessment evidence changed")
    if record.get("dismiss_requested"):
        settled=record["settled_reward"]
        doc,shown=guest_frame(root,settled["probe"],"gf2",mg.utcnow(),archive=True)
        need(doc["identity"]==who and doc["frame"]==settled["frame"]
             and stamp(doc["captured_at"])>=stamp(hit["captured_at"]), "Changed reward after submission")
        reward_close(shown)
        check_amounts(phase,record["before"],shown)
    return path, record, reward


def run(root, ref, resume=None, *, expected=None, phase="assessment"):
    need(phase in READERS,"Unsupported reward")
    daily = phase=="earned-orders"
    immediate = daily or phase in ("voyage-mileage","travel-xp")
    need(not (immediate and resume),"Immediate results cannot replay or dismiss a reward overlay")
    require_execution("gf2")
    verify("gf2")
    options = {"exercise-chests":"exercise_rewards","plant-rewards":"plant_rewards","achievements":"achievements",
               "sports-rewards":"sports_rewards","drill-rewards":"drill_rewards",
               "tea-level-rewards":"tea_level_rewards","array-goals":"array_goals",
               "morph-goals":"morph_goals",
               "training-rewards":"training_rewards",
               "voyage-mileage":"voyage_mileage",
               "voyage-resource":"voyage_resource",
               "travel-xp":"travel_rewards","travel-free":"travel_rewards",
               "frontier-goals":"frontier_rewards","frontier-raid-orders":"frontier_rewards",
               "boss-goals":"boss_goals","destiny-goals":"destiny_goals","frontier-bounty":"frontier_rewards",
               "squad-second-daily":"squad_second_daily","squad-second-duty":"squad_second_duty"}
    supply = phase in ("squad-second-daily","squad-second-duty")
    duty = phase=="squad-second-duty"
    if phase in options and not resume:
        from daily_coverage import profile
        option = options[phase]
        need(profile("gf2").get(option) is True,"Enable this reward in the private profile")
    guest = mg.Guest(root,"gf2",mg.config("gf2"))
    with game_lock(root,"gf2"):
        day = game_day()
        doc, reviewed = guest_frame(root,ref,"gf2",mg.utcnow())
        who = doc["identity"]
        cycle = cycle_game_day(stamp(doc["captured_at"]))
        need(not immediate or cycle == cycle_game_day(), "Check the current order period")

        def check():
            mg.stop(root)
            need(game_day()==day and guest.identity()==who, "Day or guest changed")
            need(not immediate or cycle == cycle_game_day(), "Daily reset during visit")
            if phase=="tea-level-rewards":
                from gf2_calendar import check_open
                check_open("tea-treasure",mg.utcnow())
            if phase.startswith("frontier-"):
                from gf2_modes import frontier_phase
                need(frontier_phase(mg.utcnow())[0]=="征讨期","Review the current Frontier phase")
            if phase=="sports-rewards":
                from gf2_modes import review_modes
                need("sports" in review_modes(mg.utcnow()),"Sports event closed")

        def capture(delay=0):
            time.sleep(delay)
            shot = guest.capture()
            need(shot[0]==who and day==game_day(), "Game changed during capture")
            evidence = mg.record_frame(root,shot)
            return evidence, Frame(shot[1],"gf2")

        def press(xy, image):
            check()
            need(0 <= (mg.utcnow()-stamp(image["captured_at"])).total_seconds() < 15, "Stale control")
            guest.adb("shell","input","tap", *(str(round(p*1.5)) for p in xy))

        if resume:
            path, record, hit = pending_result(root,day,resume,who,phase)
            before = record["before"]
            if not record.get("dismiss_requested"):
                reward_close(reviewed)
                prize, frame = capture()
                cards = (372,290,910,420)
                need(hit.image.crop(cards).tobytes() == reviewed.image.crop(cards).tobytes()
                     == frame.image.crop(cards).tobytes(), "Original reward changed")
        else:
            no_pending(root)
            inspect = READERS[phase]
            before, point = inspect(reviewed)
            if supply:
                check_first_supply(root,who,reviewed,mg.utcnow(),duty)
            need(expected is None or before == expected, "Assessment member changed")
            current, live = capture()
            fresh, xy = inspect(live)
            if supply:
                from supervised_evidence import contained
                old=contained(root,doc["frame"]["path"]).read_bytes()
                new=contained(root,current["frame"]["path"]).read_bytes()
                mg.check_first_daily_supply(old,old,new,[1682,380] if duty else [1688,588],duty=duty)
            need(fresh == before and max(abs(a-b) for a,b in zip(xy,point)) <= 4, "Reward changed")
            need(mg.proof(root,ref,"gf2",guest.cfg,mg.utcnow())==doc,"Review changed")
            key = sha(json.dumps(before,sort_keys=True).encode("utf8"))[:24]
            if daily:
                key = str(before["completed"])
            path = journal_root(root)/(cycle if daily else day)/(phase+"-"+key+".json")
            path.parent.mkdir(parents=True, exist_ok=True)
            record = dict(phase=phase, game_day=day, identity=who, status="reserved_no_replay",
                          reviewed=ref, before=before, current=current)
            check()
            save(path,record,exclusive=True)
            press(xy,current)
            prize, frame = capture(4.5 if phase in ("voyage-mileage","travel-xp") else 2.6)
            record.update(reward=prize,status="effect_unverified")
            save(path,record)
            if immediate:
                check()
                after = order_change(before,frame) if daily else result_for(phase,before,frame)
                record.update(status="verified",after=after)
                save(path,record)
                return dict(status="verified",before=before,after=after,probe=prize["probe"])
        if not record.get("dismiss_requested"):
            if not frame.find("获得道具",(440,45,875,170)):
                prize, frame = capture(1)
            dismiss = reward_close(frame)
            check_amounts(phase,before,frame)
            record.update(dismiss_requested=True, settled_reward=prize)
            save(path,record)
            press(dismiss,prize)
        check()
        # The timed gift shortcut covers the first tea checkmark. Do not press it.
        post, frame = capture(5.5 if phase in ("tea-level-rewards","array-goals","morph-goals") else 1.5)
        if "after_image" in record:
            record.setdefault("previous_reads",[]).append(record["after_image"])
        record["after_image"] = post
        save(path,record)
        if phase=="achievements":
            _,source=guest_frame(root,record["current"]["probe"],"gf2",mg.utcnow(),archive=True)
            _,prize_frame=guest_frame(root,record["settled_reward"]["probe"],"gf2",mg.utcnow(),archive=True)
            after=result_for(phase,before,frame,source=source,prize=prize_frame)
        else:
            after = result_for(phase,before,frame)
        if supply:
            from gf2_coverage import supply_log_change
            _,claim = guest_frame(root,record["current"]["probe"],"gf2",mg.utcnow(),archive=True)
            after["log_amounts"]=supply_log_change(claim,frame)
        record.update(after=after,status="verified")
        save(path,record)
        return dict(status="verified", before=before, after=after, probe=post["probe"])


def collect(root, ref, resume=None):
    result = run(root,ref,resume)
    if not resume and result["after"]["total"] and result["after"]["completed"] == 3:
        total = run(root,result["probe"],expected=result["after"])
        total["objectives"] = result["before"]["rows"]
        return total
    return result


def audit_claim(root, path, phase, now):
    """Re-read the page and its return. Never infer completion from a tap."""
    row=mg.load(path)
    need(row==seal(row) and row["phase"]==phase, "Changed claim receipt")
    if row["status"]!="verified":
        return None
    first,source=guest_frame(root,row["current"]["probe"],"gf2",now,archive=True)
    origin,reviewed=guest_frame(root,row["reviewed"],"gf2",now,archive=True)
    daily=phase=="earned-orders"
    immediate=daily or phase in ("voyage-mileage","travel-xp")
    before=READERS[phase](source)[0]
    # The initial assessment receipt covered earned rows only. Never infer a total claim.
    legacy=(phase=="assessment" and set(row["before"])=={"name","completed","rows"})
    if legacy:
        need(before["rows"] and not before["total"] and not before["claimed"]
             and "settled_reward" not in row and row["dismiss_requested"] is True,
             "Unexpected early assessment shape")
    recorded={k:before[k] for k in ("name","completed","rows")} if legacy else before
    key=str(before["completed"]) if daily else sha(json.dumps(recorded,sort_keys=True).encode("utf8"))[:24]
    at=stamp(first["captured_at"])
    day=cycle_game_day(at) if daily else game_day(at)
    need(first["identity"]==row["identity"]==origin["identity"] and row["game_day"]==game_day(at)
         and first["frame"]==row["current"]["frame"] and stamp(origin["captured_at"])<=at
         and path==journal_root(root)/day/f"{phase}-{key}.json"
         and before==READERS[phase](reviewed)[0] and recorded==row["before"], "Claim origin changed")
    overlay="reward" if legacy else "settled_reward"
    prize_frame=None
    for role in (("reward",) if immediate else (overlay,"after_image")):
        shot=row[role]
        doc,frame=guest_frame(root,shot["probe"],"gf2",now,archive=True)
        t=stamp(doc["captured_at"])
        need(doc["identity"]==first["identity"] and doc["frame"]==shot["frame"] and at<t
             and stamp(shot["captured_at"])==t and game_day(t)==row["game_day"]
             and (not immediate or cycle_game_day(t)==cycle_game_day(at)),"Changed GF2 reward, day or guest")
        at=t
        if not immediate and role==overlay:
            prize_frame=frame
            reward_close(frame)
            check_amounts(phase,before,frame)
    after=order_change(before,frame) if daily else result_for(phase,before,frame,source=source,prize=prize_frame)
    if legacy:
        after={k:after[k] for k in recorded}
    if phase in ("squad-second-duty","squad-second-daily"):
        from gf2_coverage import supply_log_change
        amounts=supply_log_change(source,frame)
        # Early daily supply receipts recorded only the two ticks. Still verify both log rows.
        if phase!="squad-second-daily" or row["after"]!={"checked":2}:
            after["log_amounts"]=amounts
    need(json.loads(json.dumps(after))==row["after"],"Claim result changed for "+phase)
    return after


def audit(root, now):
    results={}
    for phase in READERS:
        day=cycle_game_day(now) if phase=="earned-orders" else game_day(now)
        files=sorted((journal_root(root)/day).glob(phase+"-*.json"))
        rows=[audit_claim(root,p,phase,now) for p in files]
        state="unattempted" if not rows else "unresolved_no_replay" if None in rows else "verified"
        name="dispatch-assessment" if phase=="assessment" else phase
        results[name]=dict(status=state,verified=sum(r is not None for r in rows))
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--probe-proof")
    p.add_argument("--phase",choices=READERS,default="assessment")
    p.add_argument("--review-result", help="Review a submitted reward without repeating its claim")
    p.add_argument("--execute",action="store_true")
    args = p.parse_args()
    if not args.execute:
        print(json.dumps(dict(phase=args.phase,game_action_performed=False)))
    else:
        try:
            need(args.probe_proof,"Review the current reward page first")
            if args.phase!="assessment":
                result = run(runtime_root(),args.probe_proof,args.review_result,phase=args.phase)
            else:
                result = collect(runtime_root(),args.probe_proof,args.review_result)
            print(json.dumps(result,ensure_ascii=False))
        except (Blocked, RuntimeError, ValueError, KeyError, OSError) as exc:
            print(json.dumps(dict(status="review_required",reason=str(exc),do_not_retry=True),ensure_ascii=False))
            raise SystemExit(2)
