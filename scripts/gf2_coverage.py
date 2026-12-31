"""GF2 CN non-LLM readings. A visible claim, a green tick and a battle clear are distinct."""
import re

from daily_vision import read_pair
from supervised_evidence import need
from gf2_modes import encounter_preview

TASKS = {"explore":"在任意区域进行1次拓荒行动","dig":"在拓荒时采集2个挖掘资源点",
         "rank_s":"以S级或以上评价完成1次拓荒行动"}
RAID_TASKS = {"raid":"完成任意1次征讨行动","experience":"在1次征讨行动中获得1200点以上的开拓经验"}


def dispatch_level(f):
    f.reject_prompt()
    f.one(r".?当前等级",(124,96,471,209),.84)
    level=int(f.one(r"Lv\.\d+",(175,314,415,384)).text.split(".")[1])
    # Exceeding the unlock threshold is valid. It is not the total capacity.
    data,needed=map(int,f.one(r"\d+/[1-9]\d*",(189,365,405,427)).text.split("/"))
    cap=f.one(r"同调数据上限\d+/\d+",(475,587,936,699)).text
    have,cost=map(int,f.one(r"\d+/[1-9]\d*",(126,529,414,607)).text.split("/"))
    need(read_pair(cap.removeprefix("同调数据上限"))[0]==data,"Check the sync total")
    action=f.one("升级|升级预览",(118,599,448,702)).text
    ready=data>=needed and have>=cost
    need(not ready or action=="升级","Unexpected dispatch upgrade control")
    return dict(level=level,data=data,materials=have,required=cost,missing_data=max(0,needed-data),
                missing_materials=max(0,cost-have),can_preview_upgrade=ready)


def stored_puzzle(f, *, after=False):
    """Only the dispatch-room stock, never a refill key or the premium option."""
    import numpy as np
    f.one("情报拼图补充",(501,107,788,190))
    f.one("快速取出调度室储存情报拼图",(385,350,883,410))
    f.one("取消",(349,501,608,589))
    f.one("确认",(711,504,944,588))
    n,total=read_pair(f.one(r"\d+/\d+",(964,3,1135,88)).text)
    paid=int(f.one(r"\d+",(1143,4,1270,82)).text)
    stock,cap=read_pair(f.one(r"\d+/\d+",(30,395,225,463)).text)
    if after:
        need(stock==0,"Storage withdrawal did not empty the reviewed stock")
    else:
        need(stock>0 and n+stock<=total,"Empty storage or insufficient capacity")
        f.one(str(stock),(356,297,458,352))
    f.one("取出数量"+str(stock),(494,399,765,459))
    f.one(str(paid),(793,292,956,354))
    image=np.asarray(f.image,dtype=int)
    r,g,b=image.transpose(2,0,1)
    orange=(r>188)&(g>73)&(g<170)&(b<103)
    need(orange[230:342,337:352].sum()>170 and orange[230:342,461:474].sum()>170,
         "First storage option is not selected")
    return dict(stored=stock,storage_capacity=cap,stamina=n,stamina_capacity=total,paid_balance=paid)


def orders(f):
    f.one("每日订单",(482,7,721,76))
    f.one("日活跃度报酬",(20,75,320,161))
    goals = f.one(r".?每日指标\d+/\d+",(350,85,690,155)).text
    count = read_pair(goals.split("指标")[-1])
    activity = int(f.one(r"\d+/80",(145,139,339,208)).text.split("/")[0])
    claimed = bool(f.find("已全部领取",(31,255,341,332)))
    need(not claimed or activity>=80,"Rewards disagree with activity")
    goals, rows = {}, []
    for label in f.find("每日指标:.+",(455,148,895,625)):
        y=label.center[1]
        name = label.text.split(":",1)[1]
        if name == "活动层":
            if f.find(".*美味烹调.*",(458,y+12,941,y+51)):
                name = "美味烹调"
            elif f.find(".*栽培浇水.*",(458,y+12,941,y+51)):
                name = "绿意栽培浇水"
        counters = f.find(r"\d+/\d+",(370,y-29,489,y+45))
        # The fixed footer can leave just the next title visible at the scroll edge.
        if not counters and (y<181 or y>=578):
            continue
        need(len(counters)==1,"Unrecognized daily order counter")
        progress = read_pair(counters[0].text)
        claimable = bool(f.find("领取",(1032,y-26,1245,y+49)))
        need(not claimable or progress[0]==progress[1],"Incomplete order with a claim button")
        rows.append(dict(name=name,progress=progress,claimable=claimable))
        if name not in goals:
            goals[name] = progress
    unknown=count[1]-count[0]-sum(row["progress"][0]<row["progress"][1] or row["claimable"] for row in rows)
    need(unknown>=0,"Daily count and visible rows disagree")
    return dict(completed=count[0],total=count[1],activity=activity,claimed_all=claimed,
                visible_goals=goals,visible_rows=rows,unaccounted=unknown)


def smart_screen_button(f):
    """Animated background and moving character make whole-frame matching unreliable."""
    import numpy as np
    f.reject_prompt()
    f.one("战役推进",(964,43,1240,151))
    f.one("委托",(770,623,901,712))
    f.one("班组",(891,629,997,700))
    need(not f.find("智能导航光屏|邮件|公告|确认|取消"), "Not the closed home screen")
    return smart_icon(np.asarray(f.image),mail=False)


def smart_icon(rgb, *, mail):
    import numpy as np
    need(rgb.shape==(720,1280,3),"Only canonical GF2 screenshots")
    if mail:
        # The envelope has a bright top and base separated by a dark V-shaped seam.
        r,g,b=rgb[131:160,953:989].astype(int).transpose(2,0,1)
        light=(r>151)&(g>169)&(b>170)
        need(236<=light.sum()<=477 and light[7:10,12:23].sum()>=23
             and light[17:22,10:27].sum()>=61 and light[14:16,15:21].sum()<=6
             and not light[:3].any() and not light[26:].any(),"Envelope is missing or changed")
        return (970,145)
    r,g,b=rgb[494:584,60:127].astype(int).transpose(2,0,1)
    cyan=(g>170)&(b>180)&(b-r>35)
    y,x=np.where(cyan)
    need(218<=len(x)<=482 and 27<=x.mean()<=39 and 30<=y.mean()<=46
         and 144<=cyan[22:58,18:47].sum()<=350, "Smart navigation icon unavailable")
    return (92,532)


def achievements(f):
    """All-claim applies to the current tab, even when other categories are off screen."""
    f.reject_prompt()
    f.one("危途见证",(891,9,1068,84))
    f.one("征程丰碑",(1071,9,1269,84))
    title=f.one("里程碑|战勋记录",(17,98,286,168)).text
    score=f.one(r"\.?\d+/\d+",(1072,104,1267,169)).text
    # The medal can merge into the numeral. Confirm the digits without the icon.
    if score.startswith("."):
        need(title=="战勋记录" and f.read((1106,122,1246,154),r"\d+/\d+")==score[1:],
             "Review medal and score separately")
        score=score[1:]
    points,limit=read_pair(score)
    buttons=f.find("领取",(1061,190,1248,607))
    for label in buttons:
        y=label.center[1]-(25 if title=="里程碑" else 35)
        done,total=read_pair(f.one(r"\d+/\d+",(627,y-19,957,y+20)).text)
        need(done==total,"Achievement progress incomplete")
    batch=f.find("一{1,2}键领取",(968,615,1256,711))
    need(len(batch)<=1 and not (buttons and not batch),"Unclear achievement action")
    return dict(title=title,score=points,limit=limit,available=len(buttons),claim_all=bool(batch))


def hunter_array(f):
    f.reject_prompt()
    f.one("外围战场",(60,92,423,216))
    n,_=read_pair(f.one(r"\d+/4",(901,586,1010,639)).text,4)
    for i,x in enumerate((319,573,827,1081)):
        # Locked cards also say 挑战. Only the prefix of completed cards says 回顾.
        f.one("烽火联调.+",(x-176,219,x-20,287),.78)
        label=f.one("回顾|挑战",(x-55,461,x+56,527)).text
        need((label=="回顾")==(i<n),"Hunter card and counter disagree")
    state=f.one("考评进度|可领取|奖励已领取",(904,630,1090,675)).text
    need((state=="考评进度")==(n<4),"Check hunter completion reward")
    return dict(completed=n,next_stage=n+1 if n<4 else None,reward=state)


def array_goals(f):
    f.reject_prompt()
    f.one("兵蚁莫莫",(21,492,187,573))
    f.one("支援学者",(193,302,352,374))
    need(not f.find("点击使用|.*自选.*|确认|取消|购买.*|兑换.*"),"Unexpected array prompt")
    tasks={}
    for i in range(5):
        y=164+i*100
        title=f.one("协同阵列:引导任务[一二三四五]",(426,y-23,715,y+20)).text
        name=title[-1]
        progress=read_pair(f.one(r"\d+/\d+",(739,y-20,848,y+21)).text,3 if name=="五" else 1)
        buttons=f.find("领取|前往",(1078,y,1228,y+44))
        tick=f.green_tick(1152,y+20,14)
        need(name not in tasks and int(tick)+len(buttons)==1,"Check five distinct array rows")
        status="已领取" if tick else buttons[0].text
        need((progress[0]<progress[1])==(status=="前往"),"Check array goal completion")
        tasks[name]=dict(progress=progress,status=status)
    available=sorted(name for name,row in tasks.items() if row["status"]=="领取")
    batch=f.find("一{1,2}键领取",(931,612,1253,691))
    need(len(batch)==int(bool(available)),"Check batch button against earned goals")
    return dict(tasks=tasks,available=available)


MORPH_TASKS={"一":"将任意人形培养至55级","二":"为任意人形的拟态核心装备1个生长数据",
             "三":"为任意人形的拟态核心激活1个显像形态","四":"将任意拟态核心提升至20级"}


def morph_goals(f):
    f.reject_prompt()
    f.one("完成所有任务可领取活动专属生长数据",(26,78,650,146))
    need(not f.find("点击使用|.*自选.*|确认|取消|购买.*|兑换.*"),"Unexpected growth reward prompt")
    tasks={}
    for y in (158,258,358,458):
        # The trailing 一 can blend into the row. Identify by the objective as well.
        goal=f.one("|".join(MORPH_TASKS.values()),(31,y+10,453,y+46)).text
        name=next(k for k,text in MORPH_TASKS.items() if text==goal)
        f.one(".?拟态图谱:性能拓研"+name+"?",(30,y-16,345,y+17))
        done=f.one("[01]/1",(440,y-15,527,y+16)).text=="1/1"
        buttons=f.find("前往|领取",(695,y+5,844,y+50))
        tick=f.green_tick(770,y+26,14)
        need(name not in tasks and len(buttons)+int(tick)==1,"Review all four growth goals")
        state="已领取" if tick else buttons[0].text
        need(done==(state!="前往"),"Incomplete growth goal")
        tasks[name]=state
    return dict(tasks=tasks,available=[k for k,v in tasks.items() if v=="领取"])


def travel(f):
    """Adventure XP and free treasure have separate tabs and independent payouts."""
    f.reject_prompt()
    f.one("游历记录",(44,116,319,221))
    f.one("寻宝奖励",(861,54,1050,136))
    f.one("冒险任务",(1056,54,1243,136))
    f.one("探险等级",(83,277,274,369))
    need(not f.find("确认|取消|购买.*|.*选择.*项|.*消耗.*晶条.*"),"Review travel dialog")
    level=int(f.one(r"\d+",(87,395,292,535)).text)
    xp,cap=read_pair(f.one(r"\d+/\d+",(74,536,294,591)).text)
    gems=int(f.one(r"\d+",(1080,11,1216,74)).text)
    summary=dict(level=level,xp=xp,cap=cap,gems=gems)
    if f.find("浅层宝藏",(610,112,887,184)):
        import numpy as np
        f.one("隐匿密宝",(925,110,1234,182))
        f.one("解锁.*",(966,200,1241,672))
        row=f.one(str(level),(464,400,591,482))
        y=row.center[1]
        f.one(str(level-1),(464,y-125,591,y-72))
        f.one(str(level+1),(464,y+72,591,y+125))
        r,g,b=np.asarray(f.image.crop((776,y-48,810,y-16)),dtype=int).transpose(2,0,1)
        alert=((r>215)&(g>72)&(g<165)&(b<95)).sum()
        r,g,b=np.asarray(f.image.crop((741,y-14,780,y+16)),dtype=int).transpose(2,0,1)
        tick=((g>150)&(g-r>52)&(g-b>20)).sum()
        ready=138<=alert<=264 and tick<55
        need(ready or (alert<25 and 118<=tick<=247),"Check free travel marker")
        amount=int(f.one("50|150",(697,y+8,805,y+44)).text)
        return dict(summary,tab="treasure",amount=amount,ready=bool(ready))
    tasks={}
    for stage in f.find(r"完成战役推进困难DF-\d+-\d+",(453,140,874,612)):
        y=stage.center[1]
        key=stage.text.removeprefix("完成战役推进困难")
        state=f.one("前往|领取",(1039,y-32,1244,y+33)).text
        f.one("1/1" if state=="领取" else "0/1",(375,y-23,468,y+24))
        f.one(r"\+200",(872,y-8,1001,y+39))
        need(key not in tasks,"Duplicate travel goal")
        tasks[key]=state
    available=[k for k,v in tasks.items() if v=="领取"]
    need(tasks and len(f.find("领取",(1041,139,1247,611)))==len(available)
         and len(f.find("全部领取",(921,619,1235,708)))==int(bool(available)),
         "Review all visible travel tasks")
    return dict(summary,tab="goals",tasks=tasks,available=available)


def voyage(f):
    """Only the mileage task tab. Never infer a free track payout from a level increase."""
    f.reject_prompt()
    f.one("远航巡录",(417,6,647,72))
    f.one("沿途行动",(659,6,843,72))
    need(not f.find("航线解锁|前往解锁|领取奖励|确认|取消|下一个|.*选择.*项|购买.*|消耗.*晶条.*"),
         "Leave track unlocks and reward choices for review")
    level=int(f.one(r"里程Lv\.\d+",(28,78,287,146)).text.split(".")[1])
    xp,_=read_pair(f.one(r"\d+/100",(1072,83,1268,151)).text,100)
    gems=f.one(r"\d+[+十]?",(1056,5,1236,71)).text.rstrip("+十")
    panels=[]
    for name,y,value in (("每日行动",222,75),("每周行动",307,120),("航标校准",390,150)):
        f.one(name,(76,y-31,330,y+30))
        if max(f.image.getpixel((261,y)))<121:
            panels.append((name,value))
    need(len(panels)==1,"Check mileage tab")
    tab,value=panels[0]
    ready=[]
    for button in f.find("领取",(1007,227,1193,569)):
        y=button.center[1]
        progress=f.one(r"\d+K?/\d+K?",(369,y-19,464,y+19)).text
        actual,target=progress.split("/")
        need(actual==target and int(actual.rstrip("K"))>0,"Incomplete mileage task")
        f.one(str(value),(889,y+8,995,y+48))
        ready.append(progress)
    batch=f.find("一{1,2}键领取",(921,631,1223,702))
    need(len(batch)<=1 and not (ready and not batch),"Check mileage batch button")
    return dict(tab=tab,level=level,xp=xp,gems=int(gems),visible=ready,minimum=len(ready)*value,
                claim_all=bool(batch))


def voyage_track(f):
    """Inspect fully visible free slots only. Paid slots and the pinned preview are separate."""
    import numpy as np
    f.reject_prompt()
    f.one("远航巡录",(401,90,838,183))
    f.one("通行证",(425,230,554,284))
    f.one("航线解锁",(91,609,351,695))
    need(not f.find("领取奖励|前往解锁|确认|取消|下一个|.*选择.*项|.*购买.*"),"Unexpected voyage dialog")
    level=int(f.one(r"里程Lv\.\d+",(427,173,624,219)).text.split(".")[1])
    gems=int(f.one(r"\d+[+十]?",(1049,3,1249,73)).text.rstrip("+十"))
    points=read_pair(f.one(r"\d+/100",(1045,167,1191,228)).text,100)[0]
    slots=[]
    columns=sorted(f.find(r"\d+",(595,230,1071,285)),key=lambda v:v.center[0])
    need(4<=len(columns)<=6,"Review visible voyage levels")
    for col in columns:
        n,x=int(col.text),col.center[0]
        if slots:
            need(n==slots[-1]["tier"]+1 and 85<=x-slots[-1]["x"]<=95,"Verify adjacent voyage slots")
        r,g,b=np.asarray(f.image.crop((x+17,294,x+40,316)),dtype=int).transpose(2,0,1)
        alert=((r>218)&(84<g)&(g<164)&(b<88)).sum()
        r,g,b=np.asarray(f.image.crop((x-13,321,x+14,345)),dtype=int).transpose(2,0,1)
        green=((g>165)&(g-r>57)&(g-b>21)&(r<155)).sum()
        need(alert<16 or (85<=alert<=184 and n<=level),"Review free voyage marker")
        label=f.find(r"\d+",(x-28,339,x+29,367))
        amount=int(label[0].text) if len(label)==1 else None
        status=("locked" if n>level else "available" if alert>=85
                else "checked" if 74<=green<=140 else "unknown")
        slots.append(dict(tier=n,x=x,amount=amount,status=status))
    return dict(level=level,xp=points,gems=gems,slots=slots)


def training(f):
    import numpy as np
    f.reject_prompt()
    f.one("模拟习练",(36,84,345,183))
    f.one("推荐角色",(856,68,1227,150))
    f.one("前往挑战",(920,610,1235,699))
    f.one("关卡奖励",(48,611,241,702))
    r,g,b=np.asarray(f.image,dtype=int).transpose(2,0,1)
    gold=(r>205)&(g>132)&(g<215)&(b<116)

    def earned(n):
        need(n<15 or 125<=n<=250,"Check training goal icon")
        return int(n>=125)

    selected=[]
    stars=[]
    for stage,y in enumerate((222,294,366,438,510),1):
        f.one("模拟习练.*",(57,y-25,224,y+26),.74)
        if min(f.image.getpixel((225,y)))>165 and min(f.image.getpixel((69,y)))>165:
            selected.append(stage)
        stars.append(sum(earned(gold[y-13:y+13,x-10:x+11].sum()) for x in (257,279,301)))
    need(len(selected)==1,"Check highlighted training stage")
    goals=[earned(gold[y-13:y+14,899:922].sum()) for y in (287,321,352)]
    need(sum(goals)==stars[selected[0]-1],"Selected training stage and objectives disagree")
    alert=((r>210)&(g>71)&(g<159)&(b<79))[623:658,202:239].sum()
    need(alert<20 or 90<=alert<=228,"Unclear training reward marker")
    return dict(stage=selected[0],stars=stars,goals=goals,inspect_rewards=bool(alert>=90),rewards="unknown")


def training_rewards(f):
    """The Roman suffixes I and II are often indistinguishable in the row labels."""
    import numpy as np
    f.reject_prompt()
    f.one("关卡奖励",(462,51,858,131))
    need(not f.find("购买.*|消耗.*|确认|取消|.*自选.*"),"Unexpected training prompt")
    active=[]
    marked=[]
    r,g,b=np.asarray(f.image,dtype=int).transpose(2,0,1)
    for stage,y in enumerate((180,264,348,432,516),1):
        f.one("模拟习练.*",(119,y-26,309,y+28),.74)
        arrow=(slice(y-19,y+20),slice(319,347))
        gold=((r[arrow]>201)&(g[arrow]>101)&(g[arrow]<205)&(b[arrow]<104)).sum()
        dark=max(f.image.getpixel((127,y)))<114 and max(f.image.getpixel((288,y)))<114
        need((dark and 55<=gold<=158) or (not dark and gold<12),"Review training tab")
        if dark:
            active.append(stage)
        area=(slice(y-49,y-17),slice(332,374))
        orange=((r[area]>210)&(g[area]>71)&(g[area]<159)&(b[area]<79)).sum()
        need(orange<24 or 126<=orange<=310,"Unclear training reward marker")
        if orange>=126:
            marked.append(stage)
    need(len(active)==1,"Review selected training stage")
    rows=[]
    for tier,y in enumerate((194,304,414),1):
        f.one(str(tier)+"星通关模拟习练.*",(385,y-24,758,y+26),.83)
        labels=f.find("领取|未完成",(976,y-25,1168,y+25))
        tick=f.green_tick(1067,y,16)
        need(int(tick)+len(labels)==1,"Missing or conflicting training tier")
        rows.append("已领取" if tick else labels[0].text)
    need(rows==sorted(rows,key=("已领取","领取","未完成").index)
         and (active[0] in marked)==("领取" in rows),"Inconsistent training goals")
    return dict(stage=active[0],tiers=rows,marked=marked)


def simulation(f):
    """Return only fully visible cards. A badge never proves a reward is available."""
    f.reject_prompt()
    for label,x in (("剧情战役",595),("往期活动",777),("补给作战",960),("模拟作战",1141)):
        f.one(label,(x-70,7,x+70,80))
    cards = {}
    for name in ("心智勘测","首领挑战","实兵演习","峰值推定","扩编实练","靶机测定"):
        found = f.find(name,(26,564,1251,617))
        if not found:
            continue
        need(len(found)==1,"Duplicate mode card")
        x = found[0].center[0]
        timer = f.one(r"全天开放|(?:\d+天)?(?:\d+小时)?后(?:本轮结束|结算|重置)",
                      (x-85,618,x+142,673)).text
        cards[name] = dict(window=timer,rewards="unknown")
    need(cards,"No complete simulation card")
    return cards


def leisure(f):
    import numpy as np
    f.reject_prompt()
    f.one("逸趣事件",(62,20,276,116))
    f.one("今日逸趣值",(474,117,820,201))
    total = read_pair(f.one(r"\d+/400",(342,97,478,194)).text,400)
    today = read_pair(f.one(r"\d+/100",(1044,109,1225,202)).text,100)
    r,g,b=np.asarray(f.image,dtype=int).transpose(2,0,1)
    green=(g>145)&(g-r>45)&(g-b>15)
    badge=(r>185)&(g>81)&(g<171)&(b<91)
    tiers={}
    for h in f.find("80|160|240|320|400",(88,254,193,648)):
        threshold,y=int(h.text),h.center[1]
        tick=green[y-15:y+16,401:433].sum()
        mark=badge[y-45:y-17,441:473].sum()
        need(threshold not in tiers and not (tick>=69 and mark>=95),"Conflicting leisure tier")
        if threshold>total[0]:
            need(tick<20 and mark<30,"Premature leisure reward")
            tiers[threshold]="locked"
        elif 69<=tick<=163:
            tiers[threshold]="claimed"
        else:
            tiers[threshold]="ready" if 95<=mark<=225 else "unknown"
    need(tiers,"No visible leisure milestones")
    return dict(total=total,today=today,tiers=tiers)


def periodic(f):
    f.one("周期订单",(690,5,917,80))
    f.one("扩编实练",(20,86,286,148))
    f.one("首领挑战",(20,184,280,236))
    f.one("峰值推定",(20,260,277,323))
    f.one("逸趣导算",(20,355,270,416))
    rows = dict(drill=read_pair(f.one(r"\d+/40",(20,139,230,180)).text,40),
                boss=read_pair(f.one(r"已挑战次数:\d+/3",(22,222,286,264)).text.partition(":")[2],3),
                leisure=read_pair(f.one(r"逸趣导算进度:\d+/400",(22,399,308,450)).text.partition(":")[2],400))
    if f.find("当期实练奖励",(300,186,678,264)):
        need(read_pair(f.one(r"\d+/40",(300,238,610,273)).text,40)==rows["drill"],"Inconsistent drill counter")
        f.one("激化实练奖励",(300,265,666,314))
        rows["enhanced"]=read_pair(f.one(r"\d+/48",(300,306,556,359)).text,48)
    # The sidebar sometimes renders the label and the coloured fraction as separate OCR runs.
    level=f.find(r"激化等级:(?:\d+/\d+)?",(20,302,289,365))
    if level:
        need(len(level)==1,"Ambiguous extreme peak level")
        y=level[0].center[1]
        values=f.find(r"\d+/\d+",(145,y-12,289,y+13))
        inline=level[0].text.partition(":")[2]
        need(bool(inline)+len(values)==1,"Missing or conflicting extreme peak level")
        rows["peak_level"]=read_pair(inline or values[0].text,120)
    if f.find("极限峰值",(308,412,652,472)):
        f.one("推定进度",(309,490,575,535))
        for i,y in enumerate((547,581,615),1):
            rows[f"extreme_{i}"]=read_pair(f.one(r"\d+/\d+",(317,y-15,573,y+16)).text,40)
        total=sum(rows[f"extreme_{i}"][0] for i in range(1,4))
        need(rows.get("peak_level")==[total,120],"Extreme peak groups disagree with sidebar")
    if f.find("周期报酬",(300,265,690,310)):
        rows["peak"]=read_pair(f.one(r"\d+/35",(300,305,610,358)).text,35)
    elif f.find(r"周期报酬:\d+/35",(20,302,289,365)):
        rows["peak"]=read_pair(f.one(r"周期报酬:\d+/35",(20,302,289,365)).text.partition(":")[2],35)
    return {k:dict(progress=v,remaining=v[1]-v[0],rewards="unknown") for k,v in rows.items()}


def drill_mark(image,y):
    import numpy as np
    r,g,b=np.asarray(image.crop((1172,y-14,1200,y+14)),dtype=int).transpose(2,0,1)
    # The squad animation shines through the result panel, including the hollow centre.
    border=np.concatenate((r[:3].ravel(),r[-3:].ravel(),r[:, :3].ravel(),r[:, -3:].ravel()))
    gold=(r-b>60)&(r>160)&(g>115)
    gray=(r<200)&(r>max(70,np.median(border)+35))&(abs(r-b)<30)
    for mask,other,low,high,limit,passed in ((gold,gray,121,200,45,True),(gray,gold,125,210,10,False)):
        if (low<=mask.sum()<=high and other.sum()<limit and mask[5:12,6:22].sum()>=43
                and mask[15:22,6:22].sum()>=43 and mask[12:15,12:16].sum()<=2):
            return passed
    need(False,"Indeterminate challenge mark")


def drill(f):
    if f.find("扩编实练"):
        f.one("当期实练奖励")
        progress={tuple(read_pair(x.text,40)) for x in f.find(r"\d+/40")}
        need(len(progress)==1,"Conflicting drill progress")
        a,b=progress.pop()
        enhanced=None
        if f.find("激化实练奖励"):
            enhanced=read_pair(f.one(r"\d+/48").text,48)
        return dict(status="overview",current=a,remaining=b-a,enhanced=enhanced)
    if f.find("任务失败"):
        stage=f.one(r"EW-\d{2}-\d{1,2}.*").text.split("模拟")[0]
        return dict(stage=stage,status="failed",retry=False)
    if not f.find("任务完成"):
        stage=f.one(r"EW-\d{2}-\d{1,2}",(914,96,1156,148)).text
        f.one("作战目标",(48,121,298,180))
        f.one("首次通关奖励",(911,410,1200,493))
        f.one("开始作战",(976,555,1269,681))
        f.one("在本次作战中取得胜利")
        return dict(status="prepare",stage=stage,cleared=False,
                    max_units=int(f.one("部署上限:[1-5]人",(907,173,1201,222)).text[-2]))
    f.one("任务完成",(834,56,1162,143))
    f.one("作战奖励",(862,427,1187,524))
    f.one("确认",(859,574,1180,694))
    stage=f.one(r"EW-\d{2}-\d{1,2}模拟关卡.*",(810,134,1245,196)).text.split("模拟")[0]
    goals={}
    for y in (246,283,320,357):
        name=f.one(".+",(790,y-17,1169,y+17)).text
        need(name not in goals,"Duplicate drill objective")
        goals[name]=drill_mark(f.image,y)
    need(goals.get("在本次作战中取得胜利"),"Victory objective conflicts with result")
    return dict(stage=stage,status="cleared",objectives=goals,achieved=sum(goals.values()),
                all_objectives=all(goals.values()),periodic_total_verified=False)


def boss_roster(f):
    """Read the active boss squad, without changing existing members."""
    import numpy as np
    f.reject_prompt()
    f.one("敌方单位",(1031,3,1269,92))
    f.one("作战效能",(47,627,273,716))
    f.one("确定",(979,614,1259,708))
    need(not f.find("提示|确认|取消|开始作战|拟练场景组"),"Not the boss roster")
    r,g,b=np.asarray(f.image).transpose(2,0,1)
    orange=(r>193)&(g>69)&(g<178)&(b<101)
    squads=[]
    active=[]
    for i,y in enumerate((187,339,491),1):
        group=f.find("小队",(569,y-84,663,y-26),.82)
        if not group:
            continue
        need(i==len(squads)+1 and len(group)==1,"Ambiguous team order")
        f.one(f"{i:02}",(562,y-50,665,y+8))
        if orange[y-54:y+54,559:581].sum()>1450:
            active.append(i)
        squad=[]
        for x in (702,791,880,969):
            patch=np.asarray(f.image.crop((x-25,y-43,x+25,y+42)))
            if patch.std()<9 and 158<patch.mean()<210:
                squad.append(None)
            else:
                need(patch.std()>20,"Unrecognized slot")
                squad.append(int(f.one(r"[1-9]\d{2,4}",(x-38,y+16,x+38,y+60),.80).text))
        squads.append(squad)
    need(len(squads) in (1,3) and len(active)==1,"Unknown number of boss teams")
    cards=[]
    for y in (235,374,514):
        for x in (123,239,355,471):
            score=int(f.one(r"[1-9]\d{2,4}",(x-48,y-21,x+48,y+24),.84).text)
            u,v=x+36,y-101
            mark=orange[v-14:v+14,u-14:u+14].sum()
            need(mark<115 or 228<=mark<=423,"Ambiguous selection")
            cards.append(dict(power=score,selected=bool(mark>=228),center=[x,y-59]))
    return dict(mode="standard" if len(squads)==1 else "branch",squads=squads,active=active[0],cards=cards)


def boss_deployment(f):
    import numpy as np
    f.reject_prompt()
    f.one("可部署人形",(897,9,1134,82))
    f.one("攻击首领获取挑战点数",(29,81,424,152))
    if f.find(r"4/4[|丨]?作战效能",(532,6,751,76)):
        f.one(r"4/4[|丨]?作战效能",(532,6,751,76))
    else:
        f.one("4/4",(554,9,645,73))
        f.one("作战效能",(640,6,745,76))
    f.one("作战开始",(495,590,791,687))
    powers=[]
    for x,y in ((1006,148),(1121,148),(1237,148),(1006,288)):
        r,g,b=np.asarray(f.image.crop((x-14,y-15,x+14,y+14))).transpose(2,0,1)
        need(228<=((r>192)&(g>70)&(g<178)&(b<110)).sum()<=423,"Check all four selections")
        powers.append(int(f.one("[1-9][0-9]{2,4}",(x-85,y+81,x+5,y+122)).text))
    f.one(str(sum(powers)),(737,5,863,75))
    return dict(powers=powers,total=sum(powers))


def boss_score(f):
    f.reject_prompt()
    f.one("任务完成",(824,59,1242,159))
    stage=f.one("OT-[1-9]-[1-9]层级.+",(788,135,1260,195),.83).text
    if not f.find("[-一—]?挑战点数[-一—]?",(842,354,1170,433),.81):
        f.read((963,377,1054,416),"挑战点数")
    else:
        f.one("[-一—]?挑战点数[-一—]?",(842,354,1170,433),.81)
    current=int(f.one("[1-9][0-9]*",(867,426,1152,483)).text)
    if f.find("最高挑战点数:",(842,493,1195,570)):
        best=f.read((917,498,1108,548),"最高挑战点数:0")
    else:
        best=f.one(r"最高挑战点数:\d+",(842,493,1195,570)).text
    previous=int(best.split(":")[1])
    f.one("重新挑战",(785,575,999,690))
    f.one("确认结算",(1005,578,1237,692))
    record=bool(f.find("新纪录!?",(875,454,1186,507)))
    need(record==(current>previous),"Check whether the challenge improved the record")
    return dict(stage=stage,score=current,previous=previous,new_record=record,settled=False)


def boss_goals(f):
    f.reject_prompt()
    f.one("挑战目标",(515,43,769,132))
    row=(133,146,571,215)
    standard="完成所有挑战目标后可提升挑战层级"
    branch={}
    if f.find(standard,(401,582,913,684)):
        f.one(standard,(401,582,913,684))
        first=f.one(r"挑战评级达到(?:一般|较好|良好|优秀|极佳)\(采集点数(?:达到|小于)\d+\)",row).text
    else:
        f.one("[歧岐]路挑战",(1080,0,1280,84),threshold=.80)
        pattern=r"完成([\u4e00-\u9fff]{2,10})挑战1次|阶段一击杀([\u4e00-\u9fff]{2,10})1次"
        first=f.one(pattern,row).text
        name,kill=re.fullmatch(pattern,first).groups()
        next_stage="一" if name else "二"
        f.one(f"阶段{next_stage}击杀{name or kill}1次",(133,269,571,340))
        branch=dict(branch_boss=name or kill,participation=bool(name))
    progress=f.one("[01]/1",(651,148,762,212)).text
    amount=int(f.one(r"[1-9]\d{1,2}",(749,181,865,257)).text)
    available=f.find("领取",(954,147,1149,241))
    checked=f.green_tick(1048,198,18)
    locked=f.find("未完成|未达成",(954,147,1149,241))
    need(len(available)+int(checked)+len(locked)==1 and (progress=="0/1")==bool(locked),
         "Ambiguous first challenge reward")
    return dict(goal=first,amount=amount,available=bool(available),claimed=checked,**branch)


def boss(f):
    f.one("常规挑战",(879,0,1080,84))
    f.one("歧路挑战",(1080,0,1280,84))
    if f.find("选择首领",(0,100,329,188)):
        name=f.one(r".*歧路挑战·.+",(944,193,1278,267)).text.partition("·")[2].rstrip("。")
        f.one(re.escape(name),(695,382,917,467))
        return dict(mode="branch",boss=name,status="separate_review",kill_verified=False)
    tier=f.one(r"当前层级\d+/\d+",(10,105,351,199)).text
    if f.find("自律准备"):
        f.one(r"将以难度.+获得过的最高点数计算奖励:",(267,165,961,256))
        f.one("确认",(671,505,964,617))
        n=int(f.one("自律作战次数:[1-3]",(476,300,800,377)).text[-1])
        tickets=int(f.one(r"消耗[1-3]/1",(923,576,1255,630)).text[-3])
        need(n<=tickets and f.one(r"消耗[1-3]",(492,411,794,484)).text[-1]==str(n),
             "Count or cost disagrees")
        return dict(status="prepare",mode="standard",tier=read_pair(tier[4:]),tickets=tickets,runs=n)
    target=f.one(r"挑战目标\d+/\d+",(920,291,1279,363)).text
    amount=f.one(r"消耗[0-3]/1",(920,565,1259,632)).text
    tickets=int(amount[-3])
    auto=bool(f.find("自律",(742,603,985,710)))
    progress=read_pair(target[4:])
    if f.find("可领取",(968,366,1232,508)):
        status="review_earned"
    elif f.find("进阶至下一层级",(946,344,1244,482)):
        need(progress[0]==progress[1],"Incomplete tier")
        status="review_advance"
    elif not tickets:
        status="no_ticket"
    elif not progress[0]:
        status="review_first_attempt"
    else:
        status="review_sweep" if auto else "no_sweep"
    return dict(mode="standard",tier=read_pair(tier[4:]),objectives=progress,tickets=tickets,
                status=status,all_objectives=progress[0]==progress[1])


def peak(f):
    if f.find("开始作战"):
        group=f.one("第.+阶群",(995,0,1279,85)).text
        f.one("作战目标",(334,299,620,384))
        f.one("周期报酬",(553,423,902,525))
        objective=f.one(".+",(345,382,883,442)).text
        selected=[]
        for h in f.find(r"0[1-5]子群[一二三四五]",(31,166,298,588)):
            y=h.center[1]
            r,g,b=f.image.getpixel((42,y))
            if r>200 and 70<g<150 and b<95 and max(f.image.getpixel((220,y)))<120:
                selected.append(h.text[2:])
        need(len(selected)==1,"Current peak stage not identified")
        return dict(stage=group+"·"+selected[0],objective=objective,cleared=False,
                    retry=False,requires_tactics="撤离" in objective or "拾取" in objective)
    if f.find("任务失败") or f.find("任务完成"):
        stage=f.one(r".*第[一二三四五六七八九十]+阶群·子群[一二三四五六七八九十]+").text
        failed=bool(f.find("任务失败"))
        need(failed!=bool(f.find("任务完成")),"Conflicting battle outcomes")
        return dict(stage=stage,cleared=not failed,rewards="unknown",retry=False)
    f.one("周期报酬",(501,55,750,135))
    f.one("当前进度",(87,127,310,203))
    progress=f.one("第.+阶群·子群.+",(775,115,1213,204)).text
    available=[]
    for button in f.find("领取",(918,258,1146,569)):
        y=button.center[1]
        available.append(f.one("完成第.+阶群·子群.+",(100,y-28,793,y+29)).text)
    return dict(stage=progress,claimable=available,
                claim_all=bool(f.find("一键领取",(850,574,1156,641))),
                rewards="claimable" if available else "no_visible_claim")


def exercise(f):
    f.one("排名奖励",(461,70,805,161))
    f.one("参与奖励",(636,151,1067,234))
    progress={}
    for h in f.find(r"参与实兵演习\d+/\d+次",(220,240,691,560)):
        n,limit=read_pair(h.text[6:-1])
        y=h.center[1]
        ready=bool(f.find("领取",(834,y-26,1050,y+26)))
        tick=f.green_tick(936,y,12)
        need(not (ready and tick) and not ((tick or ready) and n!=limit) and limit not in progress,
             "Inconsistent participation status")
        progress[limit]=dict(current=n,claimed=tick,claimable=ready)
    need(progress,"Participation tiers not found")
    return dict(tiers=progress,tickets=read_pair(f.one(r"[0-3]/3",(1130,0,1280,72)).text,3)[0])


ZONES=("十字区","红石区","旧镇区","白滩区","南区","普斯特地区")


def frontier_roster(f):
    """Conquest has five slots and a separate support bonus. Never infer a ticket balance here."""
    import numpy as np
    f.reject_prompt()
    f.one("使用整备室配置",(38,96,469,179))
    f.one("武装小组",(1070,429,1260,484))
    f.one("出战",(1087,622,1238,694))
    f.read((952,652,981,675),"[xX×]1",threshold=.85)
    zone=f.one("战区·(?:"+"|".join(ZONES)+")",(622,126,1012,171)).text[3:]
    score=f.one(r"\d+(?:/\d+)?",(613,80,821,127)).text
    total=int(f.one(r"小队作战效能\d+",(523,430,774,491)).text[6:])
    r,g,b=np.asarray(f.image).transpose(2,0,1)
    orange=(r>193)&(g>69)&(g<178)&(b<101)
    selected=[]
    cards=[]
    for y in (293,431,569):
        for x in (109,223,337,451):
            value=int(f.one(r"[1-9]\d{2,4}",(x-48,y-19,x+48,y+21),.84).text)
            tick=orange[y-115:y-87,x+22:x+50].sum()
            need(tick<115 or 228<=tick<=423,"Ambiguous conquest selection")
            if tick>=228:
                selected.append(value)
            cards.append(dict(power=value,selected=bool(tick>=228),center=[x,y-59]))
    lineup=[]
    for x in (600,713,826,939,1052):
        patch=np.asarray(f.image.crop((x-39,504,x+39,588)))
        if 80<=patch.mean()<=102 and 27<=patch.std()<=39:
            continue
        lineup.append(int(f.one(r"[1-9]\d{2,4}",(x-47,581,x+47,627),.82).text))
    need(sorted(lineup)==sorted(selected) and len(set(lineup))==len(lineup)
         and total==15000+sum(lineup),"Check the members and support bonus")
    return dict(status="raid_roster",zone=zone,score=score,lineup=lineup,total=total,cards=cards)


def frontier_bounty(f):
    """A bounty claim affects the selected district only."""
    f.reject_prompt()
    zone=f.one("战区·(?:"+"|".join(ZONES)+")",(403,130,851,185)).text[3:]
    active=[]
    for i,name in enumerate(ZONES):
        y=126+i*76
        f.one("战区·"+name,(32,y-28,310,y+26),.84)
        if min(f.image.getpixel((81,y-15)))>210:
            active.append(name)
    need(active==[zone],"Unconfirmed bounty district")
    score=f.one(r"\d+(?:/\d+)?",(441,92,699,136)).text
    limits=(6000,12000,18000,25000,31000)
    if "/" in score:
        points,target=read_pair(score)
        need(target==next((n for n in limits if n>points),None),"Unexpected next bounty tier")
    else:
        points,target=int(score),None
        need(points>=limits[-1],"Missing next bounty tier")
    available,claimed=[],[]
    for i,(title,limit) in enumerate(zip(("常规","优越","破格","超群"),limits)):
        y=282+102*i
        f.one(title+"报酬",(344,y-27,520,y+26))
        progress=read_pair(f.one(r"\d+/\d+",(627,y-22,841,y+28)).text,limit)
        need(progress[0]==min(points,limit),"Conflicting bounty bar")
        area=(1069,y-17,1246,y+48)
        ready=f.find("领取",area)
        locked=f.find("未达成",area)
        tick=f.green_tick(1154,y+18,14)
        need(len(ready)+len(locked)+int(tick)==1 and bool(locked)==(points<limit),
             "Inconsistent bounty status")
        if ready:
            available.append(limit)
        if tick:
            claimed.append(limit)
    button=f.find("一{1,2}键领取",(986,621,1265,709))
    need(len(button)<=1 and (not available or button),"Missing district claim")
    # The fifth row is below the fold. Require the combined payout too.
    if target is None:
        (available if button else claimed).append(limits[-1])
    return dict(zone=zone,points=points,target=target,available=available,claimed=claimed,
                claim_all=bool(button))


def frontier_goals(f, *, history=False):
    f.reject_prompt()
    f.one("开拓目标",(848,1,1073,83))
    f.one("拓界事件",(35,88,319,133))
    phase=f.one("拓荒期[12]" if history else "征讨期",(44,127,231,185)).text
    # After collecting, the action bar disappears and the list moves down.
    top=f.one("奖励总览",(460,129,715,251)).center[1]+59
    f.one("势力排名奖励",(118,632,370,703))
    available,claimed=[],[]
    for i,level in enumerate((20,40,60,80,100)):
        y=top+i*92
        f.one(f"本势力影响力指数达到{level}%",(455,y-24,826,y+24))
        claim=f.find("领取",(1061,y-22,1205,y+22))
        done=f.green_tick(1132,y,14)
        need(len(claim)+int(done)==1,"Check all five influence goals")
        (available if claim else claimed).append(level)
    need(bool(available)==bool(f.find("一{1,2}键领取",(942,633,1253,702))),"Verify influence action bar")
    if history:
        import numpy as np
        f.one("已结束",(340,128,468,183))
        r,g,b=np.asarray(f.image.crop((334,637,357,657)),dtype=int).transpose(2,0,1)
        pixels=((r>205)&(g<170)&(g>77)&(b<90)).sum()
        need(pixels<12 or 135<=pixels<=235,"Unclear rank notification")
        return dict(phase=phase,available=available,claimed=claimed,
                    rank_marker=bool(pixels>=135),rank_rewards="unknown")
    return dict(available=available,claimed=claimed)


def frontier_orders(f):
    f.reject_prompt()
    f.one("事务清单",(487,60,817,142))
    f.one("每日事务",(254,131,568,192))
    f.one("地区开拓",(698,131,1018,192))
    result={}
    tasks=RAID_TASKS if f.find(RAID_TASKS["raid"],(188,202,630,505)) else TASKS
    for key,text in tasks.items():
        y=f.one(text,(188,202,630,505)).center[1]-15
        locked=f.find("未达成",(893,y-32,1080,y+32))
        button=f.find("领取",(893,y-32,1080,y+32))
        tick=f.green_tick(993,y)
        need(len(locked)+len(button)+int(tick)==1,"Unclear or contradictory frontier row")
        result[key]="claimed" if tick else "claimable" if button else "incomplete"
    return dict(tasks=result,complete=all(v=="claimed" for v in result.values()))


def frontier(f):
    if f.find("任务完成") and f.find("开拓经验"):
        f.reject_prompt()
        f.one("任务完成",(817,57,1176,154))
        zone=f.one("战区·(?:"+"|".join(ZONES)+")",(776,143,1236,206)).text[3:]
        f.one("开拓经验",(853,265,1160,316))
        score=int(f.one(r"\d+",(906,311,1116,367)).text)
        f.one("作战奖励",(837,421,1189,492))
        f.one("重新挑战",(800,589,989,692))
        f.one("确认",(1011,598,1212,688))
        return dict(status="raid_preview",zone=zone,experience=score,threshold_met=score>=1200,
                    rewards="unknown",retry=False)
    if f.find("武装小组") and f.find("出战"):
        return frontier_roster(f)
    if f.find("拓界事件") and f.find("已结束"):
        return frontier_goals(f,history=True)
    if f.find("拓界事件") and f.find("征讨期") and f.find("奖励总览",(460,129,715,251)):
        return frontier_goals(f)
    if f.find("事务清单"):
        return frontier_orders(f)
    if f.find("拓荒结束",(403,78,878,178)):
        f.one("确认",(740,529,1080,645))
        f.one("放弃",(506,529,733,645))
        grade=f.one("[SABC]{1,3}",(40,236,350,520),.80).text
        # Isolated stylised S can score poorly. Cross-check shape independently.
        need(f.read((90,282,261,445),r"S{1,3}|[ABC]",(1,2),.78)==grade,"Rating uncertain")
        f.one(".?开拓经验",(359,181,662,265))
        score=f.one(r"[0-9]{1,5}(?:·获得收藏品)?",(692,188,868,249)).text.split("·")[0]
        return dict(status="settlement_preview",grade=grade,rank_s=grade.startswith("S"),score=int(score),
                    excavation_count=None,rewards="unknown")
    if f.find("开拓目标") and f.find("地区议事"):
        if f.find("影响力投放"):
            title=f.one(".+区影响力民调",(805,102,1270,168)).text
            return dict(status="region_review",region=title.removesuffix("影响力民调"),
                        available=bool(f.find("投放影响力",(825,416,1278,489))),
                        invested=bool(f.find("今日已投放",(825,375,1278,489))),
                        influence=int(f.one(r"\d+",(1054,255,1252,335)).text))
        f.one("奖励总览",(437,292,841,389))
        return dict(status="milestones",phase=f.one(r"拓荒期[12]|征讨期",(21,111,270,182)).text,
                    progress=f.one(r"\d+%",(407,162,618,227)).text,
                    claim_all=bool(f.find("一键领取",(913,602,1262,714))))
    if f.find(r"(?:挖掘|勘探)点.*",(846,0,1279,80)):
        title=f.one(r"(?:挖掘|勘探)点.*",(846,0,1279,80)).text
        f.one("采集结束后该小队本回合无法继续行动")
        received=bool(f.find(r"获得了\d+种资源")) and bool(f.find("完成",(927,600,1279,720)))
        return dict(status="loot" if received else "resource",excavation=title.startswith("挖掘点"),
                    collected=received,locks_team_for_turn=True)
    if f.find("快速战斗") and f.find(".*是否放弃战斗.*"):
        return dict(status="withdrawal_prompt",can_quick=False,victory_verified=False,retry=False)
    if f.find("快速战斗"):
        ours=int(f.one(r"\d{3,7}",(85,339,389,434)).text)
        enemy=int(f.one(r"\d{3,7}",(977,339,1279,428)).text)
        supplies=read_pair(f.one(r"剩余补给:\d+/\d+",(453,510,842,602)).text.split(":")[1])[0]
        retreat=bool(f.find(".*(?:撤离|将失败).*")) or bool(f.find("战斗失败"))
        win=bool(f.find("战斗胜利",(388,55,919,138)))
        return dict(status="preview",can_quick=win and not retreat and supplies>0 and ours*2>=enemy,
                    advice=encounter_preview(ours,enemy,supplies,bool(f.find("精英")),True,retreat or not win),
                    victory_verified=False)
    if f.find("出战确认"):
        f.one(r"本次使用系统预设小队.*")
        free=bool(f.find("免费",(534,410,1019,561)))
        return dict(status="loan_preview",free=free,hold=not free)
    if f.find("任务失败"):
        return dict(status="failed",retry=False)
    f.one("行动点数")
    turn=f.one(r".?回合\d+/\d+",(246,0,483,91)).text.split("回合")[-1]
    action=f.one(r"\d+/\d+",(1105,534,1277,639)).text
    blocked=bool(f.find(".*(?:将.*撤离|威胁度偏高|回撤).*"))
    return dict(status="map",turn=read_pair(turn),actions=read_pair(action),retreat_warning=blocked,
                movement_available=not blocked and read_pair(action)[0]>0 and bool(f.find("移动",(1113,615,1278,710))),
                collect_finished=bool(f.find("采集结束")),victory_verified=False)


def check_free_rewards(phase, before, after):
    """Only a matched return can validate a claim. Require an independent reward overlay too."""
    if phase=="exercise":
        wanted={k for k,v in before["tiers"].items() if v["claimable"]}
        need(wanted and all(after["tiers"].get(k,{}).get("claimed") is True for k in wanted)
             and before["tickets"]==after["tickets"], "Exercise receipt mismatch")
        return dict(tiers=sorted(wanted))
    if phase=="frontier":
        wanted=[k for k,v in before["tasks"].items() if v=="claimable"]
        need(wanted and all(after["tasks"].get(k)=="claimed" for k in wanted),"Frontier task not credited")
        return dict(tasks=wanted)
    if phase=="peak":
        need(before["claim_all"] and before["claimable"] and after["stage"]==before["stage"]
             and not after["claimable"] and not after["claim_all"],"Check the actual peak reward list")
        return dict(rewards=before["claimable"])
    raise ValueError("Unsupported periodic claim")


def destiny_goals(f):
    """Read only full LT mission rows. Story and supply tabs share this layout."""
    import numpy as np
    f.reject_prompt()
    for i,title in enumerate(("剧情模式·上篇","物资模式·上篇","挑战模式·上篇")):
        f.one(title,(29,92+86*i,291,175+86*i))
    rows=f.find(r"通关挑战模式关卡LT-1-[1-5]",(305,124,661,563),.85)
    need(rows,"Open the upper challenge tab")
    earned=[]
    visible=[]
    for label in rows:
        stage=label.text.split("关卡")[1]
        need(stage not in visible,"Duplicate LT objective")
        visible.append(stage)
        y=label.center[1]-27
        button=f.find("领取",(1056,y,1247,y+53))
        if not button:
            continue
        need(len(button)==1,"Conflicting LT claim buttons")
        if not f.find("1/1",(676,y-25,751,y+22)):
            f.read((700,y-14,750,y+14),"1/1",threshold=.83)
        r,g,b=np.asarray(f.image.crop((337,y+48,726,y+66))).transpose(2,0,1)
        need(((r>180)&(g<173)&(b<113)).sum()>2400,"LT bar not full")
        for x,amount in ((800,"1000"),(886,"6000"),(971,"6000")):
            f.one(amount,(x-36,y+22,x+36,y+72))
        earned.append(stage)
    batch=f.find("一{1,2}键领取",(971,605,1259,713))
    need(len(batch)==int(bool(earned)) and len(earned)==len(f.find("领取",(1052,110,1258,591))),
         "Check remaining LT rows")
    return dict(earned=earned,visible=visible)


def relic_warehouse(f):
    """Warehouse slots and expedition weight are independent limits."""
    f.reject_prompt()
    f.one("仓库",(52,4,268,76))
    f.one("转移全部",(148,598,406,707))
    f.one("整理背包",(384,601,611,705))
    slots=f.one(r"仓库\(\d+/\d+\)",(687,59,962,165)).text
    used,cap=read_pair(slots[3:-1])
    kg=f.one(r"(?:KG?|kg)?\d+\.\d/\d+\.\d",(436,54,645,139)).text
    weight,maximum=map(float,re.findall(r"\d+\.\d",kg))
    need(maximum>0,"Invalid backpack weight")
    return dict(used=used,capacity=cap,free_slots=cap-used,weight=weight,maximum=maximum,
                overweight=weight>maximum,claim_status="unknown")


def cake_pickup(f):
    """Read the cake interaction itself, excluding nearby doll dialogue rows."""
    import numpy as np
    f.reject_prompt()
    # The gold icon and divider can join the OCR label. Read the text alone at two scales.
    y=f.one("[!I|]?半夏衔雾",(820,218,990,486),.85).center[1]
    need(len(f.find(".*半夏衔雾",threshold=.8))==1 and
         not f.find(r".*(?:领取|助力|购买|确定|确认|兑换|详情|重置).*"),"Review the free floor pickup")
    level=f.read((666,25,730,59),r"Lv\.\d{1,3}",threshold=.83)
    r,g,b=np.asarray(f.image.crop((774,y-15,811,y+15)),dtype=int).transpose(2,0,1)
    gold=(r>155)&(g>121)&(r-b>25)&(r-b<102)
    need(254<=gold.sum()<=353 and gold[17:28].sum()>101,"Require the same-row gold cake icon")
    item=f.read((836,y-16,932,y+17),"半夏衔雾")
    return dict(level=level,item=item,interaction=[884,y],reward_verified=False)


def cake(f):
    f.one("获取蛋糕",(490,75,884,155))
    f.one("其他途径",(901,75,1250,155))
    balance=int(f.one(r"\d+",(1177,7,1266,73)).text)
    if f.find("寻宝时间"):
        y=f.one("寻宝时间").center[1]
        got,cap=read_pair(f.one(r"蛋糕领取情况:\d+/30",(999,y-21,1254,y+21)).text.split(":")[1],30)
        f.one("前往活动层寻找获取",(489,y+19,940,y+105))
        return dict(balance=balance,treasure=got,remaining=cap-got)
    earned=0
    result={}
    # Earned tasks move to the top. Read counters relative to their own titles.
    for key,name,goal in (("hunter","资深猎人",5),("tea","茶歇时光",1)):
        y=f.one(name,(501,166,850,506)).center[1]
        completed=read_pair(f.one(r"已完成\d+/\d+",(530,y+54,822,y+115)).text[3:],goal)[0]
        received=read_pair(f.one(r"蛋糕领取情况:\d+/\d+",(918,y-25,1254,y+26)).text.split(":")[1],goal*5)[0]
        delta=completed*5-received
        need(delta>=0 and received%5==0 and bool(f.find("领取",(1060,y+24,1250,y+99)))==(delta>0),
             "Cake counter and button disagree")
        result[key]=[completed,goal]
        earned+=delta
    need(bool(f.find("一键领取",(950,611,1251,712)))==(earned>0),"Other outstanding rewards")
    return dict(balance=balance,earned=earned,**result)


def lower_duty_order(f):
    f.reject_prompt()
    f.one("每日订单",(470,5,730,82))
    f.one("每日指标:每日要务",(476,536,831,582))
    f.one("在每日要务中获胜一次",(467,578,877,608))
    f.one("1/1",(378,544,472,603))
    f.one("领取",(1064,553,1219,599))
    f.one("一键领取",(940,612,1220,686))
    return [1710,864]


def duty_stage(f):
    f.reject_prompt()
    f.one("每日要务",(16,12,315,91))
    stage = f.one("每日要务(?:I|III|V)",(832,89,1152,166),.85).text
    f.one("敌方单位",(847,302,1131,396))
    f.one("作战目标",(824,210,1130,261))
    f.one("全部歼灭",(824,256,1165,315))
    f.one("每日要务奖励",(824,423,1211,504))
    control = f.one("开始作战",(896,565,1211,669))
    need(not f.find(".*(?:消耗|购买|补充|付费).*",(769,511,1279,706)),"Unreviewed duty cost")
    return dict(stage=stage,objective="全部歼灭",control=control.center)


def squad_daily_button(f):
    f.reject_prompt()
    f.one("班组领取记录",(34,55,397,145))
    f.one("分配中",(549,50,844,143))
    f.one("领取全部",(821,600,1236,704))
    title=f.one(r"[1|I]?每日补给·五",(506,124,844,516))
    y=title.center[1]
    f.one("来源:每日刷新",(1040,y-22,1246,y+22))
    button=f.one("领取",(1030,y+72,1222,y+122))
    target=min(((1682,380),(1688,588),(1688,622),(1688,864)),
               key=lambda xy: abs(xy[1]/1.5-button.center[1]))
    need(all(abs(a/1.5-b)<7 for a,b in zip(target,button.center)),
         "Daily supply outside the reviewed individual rows")
    return list(target)


def squad_second_day(f, *, after=False, duty=False, original=False):
    """Bind the remaining offer to two different, simultaneously visible supply cards."""
    import numpy as np
    f.reject_prompt()
    f.one("班组领取记录",(34,55,397,145))
    f.one("分配中",(549,50,844,143))
    if not after:
        f.one("领取全部",(821,600,1236,704))
    f.one(r"\d{1,2}/\d{1,2}",(30,131,174,188))
    need(not original or (duty and not after),"Unexpected supply history")
    positions=(155,316) if duty else (293,454)
    for y in positions:
        if duty:
            f.read((541,y-16,664,y+15),"要务补给·一")
        else:
            f.one(r"[1|I]?每日补给·五",(507,y-20,810,y+22))
        f.one("来源:委托触发" if duty else "来源:每日刷新",(1040,y-21,1245,y+20))
        r,g,b=np.asarray(f.image.crop((1061,y+86,1192,y+112)),dtype=int).transpose(2,0,1)
        green=((g>120)&(g-r>36)&(g-b>19)).mean()>.6
        red=((r>112)&(r-g>41)&(r-b>38)).mean()>.6
        buttons=f.find("领取",(1031,y+74,1221,y+126))
        if after or (y==positions[1] and not original):
            need(green and not red and not buttons,"Original daily supply is not checked")
        else:
            need(red and not green and len(buttons)==1,"Missing second daily offer")
            if not duty:
                f.one(r"(?:2[4-9]|3[0-9]|4[0-7]):[0-5]\d:[0-5]\d",(1030,y+44,1221,y+83))
    return dict(checked=0 if original else 2 if after else 1)


def supply_log_change(before, after):
    def entry(frame,y):
        name=frame.one(".+",(116,y-22,310,y+23)).text
        amounts=[frame.one(r"[1-9]\d*",(left,y-24,right,y+20),.82).text
                 for left,right in ((312,400),(403,502))]
        return name,amounts
    first = entry(before,204)
    fresh, displaced = entry(after,204),entry(after,263)
    need(fresh[0]==first[0] and displaced==first,"Need both personal log entries after the claim")
    return list(map(int,fresh[1]))


def attack_list(f):
    """The five attack targets are separate from our formation and defense editor."""
    f.reject_prompt()
    need(not f.find(".*(?:布设防御|部署人形|我的人形|编辑防御|防守编队|防御编队|作战开始|确认|购买).*",threshold=.75),
         "Not the attack list")
    tickets = read_pair(f.one("[0-3]/3",(1150,6,1277,78)).text,3)[0]
    f.one("刷新",(1078,622,1268,715))
    f.one("免费[0-5]/5",(922,620,1075,710))
    targets,finished = [], []
    for i in range(5):
        x = 88 + i*248
        f.one("作战效能",(x-54,365,x+55,407))
        f.one("当前积分",(x-54,434,x+55,473))
        power = f.one("[1-9][0-9]{1,5}",(x-55,400,x+55,433))
        area=(x-51,316,x+127,368)
        if f.find("挑战成功|挑战失败",area):
            f.one("挑战成功|挑战失败",area)
            need(not f.find(r"胜利\+.*",area),"Contradictory attack card")
            finished.append(i+1)
            continue
        gain = f.one(r"胜利\+[1-9][0-9]?",(x-51,316,x+57,368))
        targets.append(dict(power=int(power.text),points=int(gain.text.split("+")[1]),center=power.center))
    return dict(tickets=tickets, targets=targets,finished=finished)


def opponent_detail(f, power):
    from supervised_evidence import sha
    f.reject_prompt()
    f.one("对手信息",(11,243,258,335))
    f.one("当前积分",(174,445,363,504))
    f.one("作战效能",(175,380,366,436))
    f.one(str(power),(197,429,367,469))
    f.one("进攻消耗:?",(934,459,1081,546))
    f.one("点击空白处关闭",(472,621,793,713))
    # Both the ticket icon and the quantity 1 must match. No currency fallback.
    need(sha(f.image.crop((1068,480,1149,521)).tobytes())==
         "aa5aff41482d5db5140078d6faec9c2a5ecb10476090b780c7aaacf6c7a8eff6",
         "One existing exercise ticket required")
    return f.one("进攻",(968,529,1201,601)).center


def exercise_squad(f):
    import numpy as np
    f.reject_prompt()
    f.one("可部署人形",(900,0,1175,82))
    f.one("部署时间",(451,56,624,104))
    f.one("全部歼灭",(43,78,211,149))
    f.one("(?:部署人形)?4/4",(423,9,647,76))
    timer = f.one(r"0[01]:[0-5]\d",(699,58,851,113)).text
    minutes, seconds=map(int,timer.split(":"))
    need(minutes*60+seconds>12,"Deployment about to expire")
    team=[]
    for x,y in ((1006,148),(1119,148),(1242,148),(1006,287)):
        r,g,b=np.asarray(f.image.crop((x-18,y-12,x+17,y+23)),dtype=int).transpose(2,0,1)
        need(225<=((r>201)&(g>65)&(g<182)&(b<91)).sum()<=391,
             "Existing squad not fully selected")
        team.append(int(f.one(r"[1-9]\d{1,5}",(x-95,y+78,x+7,y+122)).text))
    total=f.one(r"(?:作战效能)?[1-9]\d{2,5}",(650,7,861,70)).text
    red,green,blue=f.image.getpixel((430,641))
    need(int(total.removeprefix("作战效能"))==sum(team) and red>185 and green>119 and blue<90,
         "Deployment not settled or inconsistent")
    return team,f.one("作战开始",(507,581,812,689)).center


def plant_rewards(f):
    f.reject_prompt()
    f.one("种植奖励",(493,30,804,121))
    f.one("花朵盛放值",(151,160,463,265))
    rows = {}
    for label in f.find(r"累[积计]浇灌(?:7|30|60)天\(\d+/\d+\)",(421,121,829,505)):
        days, done, total = map(int,re.findall(r"\d+",label.text))
        need(days==total and days not in rows, "Conflicting plant reward counter")
        y = label.center[1]+41
        area = (937,y-28,1129,y+28)
        ready = f.find("领取",area)
        locked = f.find("未达成",area)
        tick = f.green_tick(1028,y,15)
        need(len(ready)+len(locked)+int(tick)==1 and bool(locked)==(done<days),
             "Plant counter and reward control disagree")
        rows[days] = dict(value=done,claimed=tick,control=ready[0].center if ready else None)
    need(set(rows)=={7,30,60},"Need the three repeatable plant counters")
    return rows


def exercise_progress(f):
    import numpy as np
    f.one("演习记录")
    f.one("布设防御")
    f.one("进攻")
    points=int(f.one(r"演习进度:\d+").text.split(":")[1])
    tiers={}
    for n,x in ((2,159),(4,289),(6,425)):
        f.read((x-9,667,x+9,687),str(n))
        icon=np.asarray(f.image.crop((x-13,624,x+14,649)),dtype=int)
        r,g,b=icon.transpose(2,0,1)
        green=(g-r>45)&(g-b>15)&(g>125)
        tick=48<=int(green.sum())<=140 and green[12:,4:15].any() and green[:12,16:].any()
        need(not tick or points>=n,"Premature exercise tick")
        tiers[n]="claimed" if tick else "review" if points>=n else "locked"
    return dict(points=points,tiers=tiers,tickets=read_pair(f.one(r"[0-3]/3",(1123,7,1280,68)).text,3)[0])


def frontline_full(f):
    import numpy as np
    f.reject_prompt()
    f.one(r"[1I■]?前线召集令",(23,74,321,149),.85)
    f.one("POINTS",(0,554,147,599))
    points=int(f.one(r"\d{1,5}",(20,600,161,672)).text)
    need(points>=1000,"Final chest not reached")
    f.one("已领取",(1019,575,1225,656))
    for n,x in enumerate((223,373,522,671,820),1):
        f.one(str(200*n),(x-58,663,x+55,715))
        r,g,b=np.asarray(f.image.crop((x-17,598,x+17,630)),dtype=int).transpose(2,0,1)
        tick=(g>128)&(g-r>25)&(g-b>12)
        need(87<=tick.sum()<=187 and tick[21:28,8:17].any() and tick[8:16,19:31].any(),
             "Confirm all five Frontline chests")
    return dict(points=points,claimed=[200,400,600,800,1000])


def frontline(f):
    from gf2_calendar import FREE_EVENTS
    f.one(r"[1I■]?前线召集令",(23,74,321,149),.85)
    f.one("POINTS",(0,554,147,599))
    points=int(f.one(r"\d{1,5}",(20,600,161,672)).text)
    f.one(r".+后结束",(599,72,1057,146))
    if not f.find("领取",(692,145,842,238)):
        return dict(status="no_visible_first_claim",points=points)
    label=f.one("每日签到|签到统计|补给作战|模拟作战|情报拼图",(112,141,411,181)).text
    n,goal=read_pair(f.one(r"\d+/\d+",(35,164,144,223),.87).text)
    types={("每日签到",1):"login",("签到统计",7):"checkins",("模拟作战",2):"simulation",
           ("补给作战",2):"supply",("情报拼图",120):"stamina",("情报拼图",900):"puzzle"}
    need(n==goal and (label,goal) in types,"Unmet or unknown event row")
    item="frontline-"+types[label,goal]
    name,objective,gain=FREE_EVENTS[item]
    f.one(str(gain),(562,194,677,246))
    if item=="frontline-checkins":
        f.one("累计签到7次",(139,180,527,214))
    return dict(status="claimable",points=points,item=item,event=name,objective=objective,gain=gain)


def echo(f):
    if f.find("回响计划心智自选礼箱"):
        f.one("请在以上奖励中选择1项")
        f.one("开启",(726,510,1041,640))
        return dict(status="choice_required",choices=[t.text for t in f.labels
                     if 223<t.center[1]<468 and 161<t.center[0]<1120 and t.score>=.93],
                    claimed=False,auto_select=False)
    f.one("回响计划",(344,436,716,608))
    f.one("回响计划",(57,142,313,633))
    slots={}
    for row in f.find("0[1-9]|1[0-2]",(729,99,861,602)):
        y=row.center[1]
        labels=f.find("领取|已领取|未达成|明日可领",(1056,y-15,1250,y+49))
        if len(labels)==1:
            slots[int(row.text)]=labels[0].text
    need(slots,"Unclear Echo rows")
    missing=sorted(set(range(min(slots),max(slots)+1))-slots.keys())
    return dict(slots=slots,unread_slots=missing,unclaimed=[k for k,v in slots.items() if v=="领取"],
                hold_choice=slots.get(8)=="领取",auto_select=False)
