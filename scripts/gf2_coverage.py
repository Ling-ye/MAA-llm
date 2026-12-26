"""GF2 CN non-LLM readings. A visible claim, a green tick and a battle clear are distinct."""
import re

from daily_vision import read_pair
from supervised_evidence import need
from gf2_modes import encounter_preview

TASKS = {"explore":"在任意区域进行1次拓荒行动","dig":"在拓荒时采集2个挖掘资源点",
         "rank_s":"以S级或以上评价完成1次拓荒行动"}


def orders(f):
    f.one("每日订单",(482,7,721,76))
    f.one("日活跃度报酬",(20,75,320,161))
    goals = f.one(r".?每日指标\d+/\d+",(350,85,690,155)).text
    count = read_pair(goals.split("指标")[-1])
    activity = int(f.one(r"\d+/80",(145,139,339,208)).text.split("/")[0])
    claimed = bool(f.find("已全部领取",(31,255,341,332)))
    need(not claimed or activity>=80,"Rewards disagree with activity")
    goals={}
    for label in f.find("每日指标:.+",(455,180,895,708)):
        y=label.center[1]
        goals[label.text.split(":",1)[1]]=read_pair(f.one(r"\d+/\d+",(370,y-29,489,y+45)).text)
    unknown=count[1]-count[0]-sum(a<b for a,b in goals.values())
    need(unknown>=0,"Daily count and visible rows disagree")
    return dict(completed=count[0],total=count[1],activity=activity,claimed_all=claimed,
                visible_goals=goals,unaccounted=unknown)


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
    if f.find("周期报酬",(300,265,690,310)):
        rows["peak"]=read_pair(f.one(r"\d+/35",(300,305,610,358)).text,35)
    elif f.find(r"周期报酬:\d+/35",(20,302,289,365)):
        rows["peak"]=read_pair(f.one(r"周期报酬:\d+/35",(20,302,289,365)).text.partition(":")[2],35)
    return {k:dict(progress=v,remaining=v[1]-v[0],rewards="unknown") for k,v in rows.items()}


def drill(f):
    import numpy as np
    if f.find("扩编实练"):
        f.one("当期实练奖励")
        a,b=read_pair(f.one(r"\d+/40").text,40)
        return dict(status="overview",current=a,remaining=b-a,enhanced=None)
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
        r,g,b=np.asarray(f.image.crop((1172,y-14,1200,y+14)),dtype=int).transpose(2,0,1)
        gold=int(((r-b>60)&(r>160)&(g>115)).sum())
        gray=int(((r<200)&(r>70)&(abs(r-b)<30)).sum())
        passed=121<=gold<=200 and gray<45
        need(name not in goals and (passed or (gold<10 and 125<=gray<=210)),
             "Indeterminate challenge mark")
        goals[name]=passed
    need(goals.get("在本次作战中取得胜利"),"Victory objective conflicts with result")
    return dict(stage=stage,status="cleared",objectives=goals,achieved=sum(goals.values()),
                all_objectives=all(goals.values()),periodic_total_verified=False)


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
    return dict(mode="standard",tier=read_pair(tier[4:]),objectives=read_pair(target[4:]),tickets=tickets,
                status="no_ticket" if not tickets else "review_sweep" if auto else "no_sweep",
                all_objectives=read_pair(target[4:])[0]==read_pair(target[4:])[1])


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


def frontier_orders(f):
    f.one("事务清单",(487,60,817,142))
    f.one("每日事务",(254,131,568,192))
    f.one("地区开拓",(698,131,1018,192))
    result={}
    for key,text in TASKS.items():
        y=f.one(text,(188,202,630,505)).center[1]-15
        locked=f.find("未达成",(893,y-32,1080,y+32))
        button=f.find("领取",(893,y-32,1080,y+32))
        tick=f.green_tick(993,y)
        need(len(locked)+len(button)+int(tick)==1,"Unclear or contradictory frontier row")
        result[key]="claimed" if tick else "claimable" if button else "incomplete"
    return dict(tasks=result,complete=all(v=="claimed" for v in result.values()))


def frontier(f):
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
        return dict(status="milestones",phase=f.one(r"拓荒期[12]",(21,111,270,182)).text,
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


def cake(f):
    f.one("获取蛋糕",(490,75,884,155))
    f.one("其他途径",(901,75,1250,155))
    balance=int(f.one(r"\d+",(1177,7,1266,73)).text)
    if f.find("寻宝时间"):
        y=f.one("寻宝时间").center[1]
        got,cap=read_pair(f.one(r"蛋糕领取情况:\d+/30",(999,y-21,1254,y+21)).text.split(":")[1],30)
        f.one("前往活动层寻找获取",(489,y+19,940,y+105))
        return dict(balance=balance,treasure=got,remaining=cap-got)
    f.one("资深猎人",(501,196,846,269))
    f.one("茶歇时光",(501,359,848,422))
    earned=0
    result={}
    for key,y,goal in (("hunter",234,5),("tea",396,1)):
        completed=read_pair(f.one(r"已完成\d+/\d+",(530,y+54,822,y+115)).text[3:],goal)[0]
        received=read_pair(f.one(r"蛋糕领取情况:\d+/\d+",(918,y-25,1254,y+26)).text.split(":")[1],goal*5)[0]
        delta=completed*5-received
        need(delta>=0 and received%5==0 and bool(f.find("领取",(1060,y+24,1250,y+99)))==(delta>0),
             "Cake counter and button disagree")
        result[key]=[completed,goal]
        earned+=delta
    need(bool(f.find("一键领取",(950,611,1251,712)))==(earned>0),"Other outstanding rewards")
    return dict(balance=balance,earned=earned,**result)


def exercise_progress(f):
    import numpy as np
    f.one("演习记录")
    f.one("布设防御")
    f.one("进攻")
    points=int(f.one(r"演习进度:\d+").text.split(":")[1])
    tiers={}
    for n,x in ((2,159),(4,289),(6,425)):
        f.read((x-15,662,x+15,698) if n!=6 else (x-14,665,x+14,692),str(n))
        icon=np.asarray(f.image.crop((x-13,624,x+14,649)),dtype=int)
        r,g,b=icon.transpose(2,0,1)
        green=(g-r>45)&(g-b>15)&(g>125)
        tick=48<=int(green.sum())<=140 and green[12:,4:15].any() and green[:12,16:].any()
        need(not tick or points>=n,"Premature exercise tick")
        tiers[n]="claimed" if tick else "review" if points>=n else "locked"
    return dict(points=points,tiers=tiers,tickets=read_pair(f.one(r"[0-3]/3",(1123,7,1280,68)).text,3)[0])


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
