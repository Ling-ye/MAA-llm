"""CloudWeb daily evidence. A message is not a current inventory or a spending grant."""
from datetime import datetime, timezone, timedelta
import re

from daily_vision import read_pair
from endfield_cloud_regions import parse_ticket_display
from endfield_valley_transfer import NODES, WULING
from supervised_evidence import need

CN=timezone(timedelta(hours=8))


def signin_row(f):
    f.reject_prompt()
    f.one("收件箱",(0,40,197,86))
    y=f.one("NEW",(353,75,411,581)).center[1]
    return f.one("「每日签到」?奖励发放",(79,y+5,342,y+39),.88).center[1]


def gift_shelf(f):
    from endfield_extras import policy
    f.reject_prompt()
    f.one(".*地区建设/四号谷地物资调度",(19,6,344,54))
    f.one("稳定需求物资",(32,45,265,115))
    names={labels[0]:key for key,labels in policy()["gifts"].items()}
    columns={}
    for title in f.find("|".join(map(re.escape,names)),(56,343,1156,380)):
        col=round((title.center[0]-138)/154)
        need(0<=col<7 and col not in columns and abs(title.center[0]-138-154*col)<18,
             "Uncertain gift column")
        columns[col]=names[title.text]
    need(len(set(columns.values()))==7,"Incomplete Valley gift row")
    info=dict(columns={i+1:k for i,k in sorted(columns.items())},purchase_authorized=False)
    if f.find("已售[罄馨]",(40,388,222,427)):
        from endfield_cloud_vision import sold_out_cultural
        import numpy as np
        offers=sold_out_cultural(np.asarray(f.image)[:,:,::-1].copy(),discount_y=430)
        need(len(offers)==7 and all(offers["gift-"+unit]["unit"]==unit for unit in columns.values()),
             "Incomplete discount row")
        return dict(info,status="discount_sold_out",offers=offers)
    if f.find("已售[罄馨]",(39,131,241,183)):
        from endfield_cloud_vision import sold_out_cultural
        import numpy as np
        offers=sold_out_cultural(np.asarray(f.image)[:,:,::-1].copy())
        need(len(offers)==14,"Incomplete sold-out check")
        return dict(info,status="sold_out",offers=offers)
    return dict(info,status="require_individual_quotes")


def panel_action(page,first):
    def ocr(box,name):
        return dict(recognition="OCR",roi=box,expected=[name])
    if page=="pass-tasks":
        first.reject_prompt()
        first.one("通行证奖励",(35,4,215,55))
        first.one("通行证任务",(237,4,406,55))
        return dict(recognition="OCR",roi=[274,12,101,35],only_rec=True,expected=["^通行证任务$"],
                    action="Click",next=[],on_error=[],max_hit=1,timeout=3000,post_delay=1200)
    if page=="signin":
        if first.find("暂存区",(20,42,117,79)):
            first.reject_prompt()
            first.one("收件箱",(152,41,247,81))
            titles = first.find("「每日签到」?奖励发放",(223,82,456,579),.88)
            # NEW may mark yesterday's letter. Open only the unique 29-day row.
            # The detail page must still prove sender, contents and current game day.
            candidates = [h.center[1] for h in titles if first.find(
                r"29天(?:\d{1,2}小时)?后过期",(229,h.center[1]+9,464,h.center[1]+31))]
            need(len(candidates)==1,"Ambiguous current sign-in mail")
            y=candidates[0]
            return dict(recognition="And",all_of=[
                ocr([18,39,110,45],"^暂存区$"),ocr([151,39,109,45],"^收件箱$"),
                ocr([233,y-15,214,31],"^「每日签到」?奖励发放$"),
                ocr([234,y+7,218,26],r"^29天(?:\d{1,2}小时)?后过期$")],
                box_index=2,action="Click",next=[],on_error=[],max_hit=1,timeout=3000,post_delay=1200)
        y=signin_row(first)
        action=dict(recognition="And",all_of=[
            ocr([1,38,194,46],"^收件箱$"),ocr([346,y-41,69,43],"^NEW$"),
            ocr([80,y-18,257,37],"^「每日签到」?奖励发放$")],box_index=2,action="Click")
    elif page=="valley-cultural":
        action=dict(recognition="And",all_of=[
            ocr([12,7,337,44],"四号谷地物资调度"),ocr([22,49,242,66],"^稳定需求物资$"),
            ocr([50,132,212,52],"^日用消耗$")],action="Click",target=[29,317,7,7])
    else:
        region={"recycle-valley":"四号谷地","recycle-wuling":"武陵"}[page]
        first.one(".*"+region+".*",(1,4,341,46))
        first.one("采集提示",(168,39,295,82))
        labels=first.find("有.+达到储存上限",(26,79,311,278))
        if len(labels)!=6 or not all(h.text=="有稀有采集物达到储存上限" for h in labels):
            return None
        action=dict(recognition="And",all_of=[ocr([18,5,327,42],region),
            ocr([165,45,130,39],"^采集提示$"),
            ocr([29,82,264,191],"^有稀有采集物达到储存上限$")],
            action="Swipe",begin=[165,222],end=[165,124])
    return dict(action,next=[],on_error=[],max_hit=1,timeout=2000,post_delay=1200)


def signin_mail(f):
    f.reject_prompt()
    f.one("收件箱",(0,40,197,86))
    f.one("「每日签到」?奖励发放",(421,81,891,120))
    f.one("终末地工业",(430,116,709,142))
    f.one("森空岛「每日签到」奖励已发放,请在附件中查收。",(425,175,1085,224))
    f.one("邮件附件",(425,577,676,630))
    issued=f.one(r"\d{4}/\d{2}/\d{2}\d{2}:\d{2}",(428,136,711,164)).text
    sent=datetime.strptime(issued,"%Y/%m/%d%H:%M").replace(tzinfo=CN)
    button=f.one("收取附件|删除邮件",(1101,634,1250,686)).text
    return dict(issued=sent.isoformat(),claimable=button=="收取附件")


def weekly(f):
    f.reject_prompt()
    f.one("每周事务",(1076,77,1260,147))
    f.one("下次刷新.*",(1054,131,1278,174))
    f.one("已拥有",(480,579,641,642))
    if f.find(".*本周奖励已达上限.*",(1105,199,1255,585)):
        # At the cap the task rows are dimmed and the numeric counter becomes Max.
        import cv2
        import numpy as np
        from endfield_cloud_vision import engine
        image = np.asarray(f.image)[:,:,::-1]
        boxes = [(524,642,590,689)] + [(1120,y-12,1243,y+12) for y in (234,310,387,463,540)]
        crops = [cv2.resize(image[b:d,a:c],None,fx=i,fy=i) for a,b,c,d in boxes for i in (2,3)]
        readings,_ = engine().text_rec(crops)
        need(len(readings)==12 and all(re.fullmatch(r"Max\.?",s) and p>.70 for s,p in readings[:2])
             and max(p for _,p in readings[:2])>.75
             and all(re.fullmatch(r"[【\[]本周奖励已达上限[】\]]",s) and p>.85 for s,p in readings[2:])
             and not f.find("领取",(1121,197,1252,591)), "Unconfirmed weekly cap")
        milestone=f.one("一键领取|已领取",(1121,592,1272,682)).text
        return dict(points=10, capped=True, visible=[], claimable=0,
                    milestone=milestone=="一键领取",milestone_status=milestone)
    read=f.find(r"\d{1,2}",(502,636,599,697))
    points=int(read[0].text) if len(read)==1 else None
    # A single narrow digit can be missed by full-frame detection. Both crops
    # must independently read the same number before using it as evidence.
    if not read and hasattr(f, "read"):
        try:
            first = f.read((519,638,578,692), r"\d{1,2}", scales=(2,3), threshold=.95)
            second = f.read((523,631,575,693), r"\d{1,2}", scales=(2,3), threshold=.95)
            if first == second:
                points = int(first)
        except RuntimeError:
            pass
    rows=[]
    for entry in f.find(r"\d+/\d+",(932,204,1136,594)):
        y=entry.center[1]
        n,cap=read_pair(entry.text)
        status=f.one("领取|进行中|已领取",(1121,y-51,1252,y+8)).text
        need(status=="进行中" or n==cap,"Unmet weekly requirement")
        row=dict(progress=[n,cap],status=status)
        if status=="领取" and hasattr(f, "read"):
            button=f.one("领取",(1121,y-51,1252,y+8)).center[1]
            try:
                row["award"]=int(f.read((825,button-18,850,button+17),r"[125]",scales=(2,3,4),threshold=.93))
            except RuntimeError:
                pass
        rows.append(row)
    need(len(rows)==5 and len(f.find("领取|进行中|已领取",(1121,197,1252,591)))==5,
         "Missing weekly counters")
    milestone=f.one("一键领取|进行中|已领取",(1121,592,1272,682)).text
    return dict(points=points,visible=rows,claimable=sum(r["status"]=="领取" for r in rows),
                milestone=milestone=="一键领取",milestone_status=milestone)


def weekly_change(before, after, step):
    need(after["points"] is not None and after["claimable"]==0,"Weekly claims remain")
    if step=="points":
        awards=[r.get("award") for r in before.get("visible",[]) if r["status"]=="领取"]
        n=sum(awards) if awards and len(awards)==before["claimable"] and all(awards) else before["claimable"]
        if after.get("capped"):
            need(before["points"] is not None and 0<=before["points"]<10 and after["points"]==10
                 and len(awards)==before["claimable"] and all(a in (1,2,5) for a in awards)
                 and before["points"]+n>=10, "Weekly cap not explained by the original awards")
            return dict(points_gained=10-before["points"])
        need(n>0 and (after["points"]==n if before["points"] is None
                       else after["points"]-before["points"]==n),"Weekly point gain not proven")
        return dict(points_gained=n)
    need(step=="milestone" and not before["claimable"] and before["milestone"]
         and not after["milestone"] and before["points"]==after["points"]
         and before["visible"]==after["visible"],"Weekly page or milestone changed")
    return dict(milestone_collected=True)


def weekly_reward(f):
    f.reject_prompt()
    f.one("获得奖励",(470,55,803,158))
    need(not f.find(".*(?:自选|选择|已满).*") and f.find("[1-9][0-9]*",(170,356,1142,410))
         and f.find(r"[\u4e00-\u9fff]{2,15}",(170,407,1142,451)),"Unconfirmed weekly reward")


def medicine_notice(f, now):
    f.one("收件箱",(0,20,230,98))
    f.one("限时理智药剂使用提醒",(426,66,1010,134))
    f.one("终末地工业",(420,112,739,155))
    date=f.one(r".*限时理智药剂将于\d{4}/\d{2}/\d{2}\d{2}:\d{2}\(UTC\+8\)到期.*",
               (426,165,1276,215)).text
    end=datetime.strptime(re.search(r"将于(.+?)\(",date)[1],"%Y/%m/%d%H:%M").replace(tzinfo=CN)
    sent=f.one(r"\d{4}/\d{2}/\d{2}\d{2}:\d{2}",(409,123,777,170)).text
    issued=datetime.strptime(sent,"%Y/%m/%d%H:%M").replace(tzinfo=CN)
    need(issued<=now and issued<end<=issued+timedelta(days=14),"Invalid reminder dates")
    count=f.one(r"应急理智加强剂[×xX][1-9]\d{0,2}",(421,198,886,260)).text
    hours=(end-now).total_seconds()/3600
    return dict(status="expired" if hours<=0 else "urgent" if hours<=48 else "upcoming",
                expires_at=end.isoformat(),hours_left=max(0,round(hours,2)),
                notice_count=int(re.search(r"\d+$",count)[0]),current_inventory_verified=False,
                use_authorized=False)


def clue_storage(f):
    f.one("收集线索",(810,21,1226,109))
    f.one("会客室",(822,245,1199,347))
    value=f.one(r"当前自有线索库容量:\d+/\d+",(950,477,1280,581))
    owned,cap=read_pair(value.text.partition(":")[2])
    full=f.find(r"已达自有线索库容量上限",(811,174,1277,455))
    need(bool(full)==(owned==cap),"Conflicting clue capacity")
    return dict(status="storage_full" if full else "check_available",owned=owned,cap=cap,
                free_slots=cap-owned,claimed=False,allow_gift=False)


def same_integer_bid(f, original):
    """Only reuse the unit glyph from a matching, independently recognized bid."""
    import numpy as np
    from daily_vision import engine
    shown=selected_bid(original)
    need(re.fullmatch(r"[1-9]\d万",shown),"Expected an originally verified integer bid")
    box=(1206,169,1249,184)
    a,b=(np.asarray(p.image.crop(box),float) for p in (f,original))
    need(abs(a-b).mean()<.5 and a.std()>10 and np.corrcoef(a.ravel(),b.ravel())[0,1]>.999,
         "Original bid text or unit changed")
    digits=f.image.crop((1214,168,1230,185))
    rows,_=engine().text_rec([np.asarray(digits.resize((digits.width*k,digits.height*k)))[:,:,::-1].copy()
                              for k in (3,4,5)])
    need(len(rows)==3 and all(s==shown[:-1] and score>=.96 for s,score in rows),
         "Integer bid changed or unclear")
    return shown


def selected_bid(f, original=None):
    pattern = r"\d+(?:\.\d)?万"
    hits = f.find(pattern,(1181,146,1279,201),.75)
    if hits:
        return f.one(pattern,(1181,146,1279,201),.75).text
    # The ticket art overlaps the detector's text box. Read the numeric strip
    # in colour and still require the independent exact deposit below.
    import numpy as np
    from daily_vision import engine
    strip = f.image.crop((1206,169,1249,184))
    crops = [np.asarray(strip.resize((strip.width*k,strip.height*k)))[:,:,::-1].copy() for k in (2,3,4)]
    rows,_ = engine().text_rec(crops)
    if original is not None and len(rows)==3 and all(re.fullmatch(r"[1-9]\d[万方]",s) for s,_ in rows):
        return same_integer_bid(f,original)
    need(len(rows)==3 and len({s for s,_ in rows})==1 and
         all(conf>=.85 and re.fullmatch(pattern,s) for s,conf in rows),"Ambiguous top bid")
    return rows[0][0]


def quick_quote(f, *, original=None):
    """The deposit is exact. The bid text is truncated and the final tail is still unknown."""
    f.reject_prompt()
    f.one(".+地区建设/仓储节点/调度申请",(15,7,361,62))
    f.one("大型精密制品货箱",(23,65,282,112))
    f.one("报价列表",(655,55,813,102))
    f.one("运送或转交都会立刻获得30%定金",(647,584,1030,648))
    f.one("快速转交",(884,636,1044,696))
    f.one("开始运送",(1067,636,1265,696))
    for point in ((900,658),(1031,669)):
        color=f.image.getpixel(point)
        need(min(color)>208 and max(color)-min(color)<16,"White transfer button missing")
    r,g,b=f.image.getpixel((1112,658))
    need(min(r,g)>200 and b<70,"Self-delivery control changed")
    value=f.one(r"[1-9]\d{3,6}",(1090,594,1256,646),.90)
    # The ticket icon intrudes into the recognition strip for longer deposits.
    if len(value.text) in (5, 6):
        left = 1150 if len(value.text) == 5 else 1141
        exact=f.read((left,604,1247,638),r"[1-9]\d{4,5}",scales=(3,4,5),threshold=.96)
    else:
        exact=f.read((1100,605,1247,638),r"[1-9]\d{3,6}",threshold=.96)
    need(exact==value.text,"Deposit OCR mismatch")
    deposit=int(value.text)
    bid,remainder=divmod(deposit*10,3)
    shown=selected_bid(f,original)
    need(not remainder and shown==f"{bid//1000/10:g}万","Bid and exact deposit disagree")
    wallet=f.one(r"[\d,]+万?/[\d,]+万?",(1050,0,1260,56)).text
    cap=parse_ticket_display("region",wallet)["cap"]
    need(cap in (30000000,56000000),"Unknown regional wallet")
    return dict(region="valleyiv" if cap==30000000 else "wuling",bid_display=shown,
                nominal_bid=bid,deposit=deposit,tail=None,tail_shown_after_publication=True,
                screen_sha256=f.digest)


def transfers(f):
    f.one("我转交的委托",(421,40,668,133))
    f.one("尾款",(1030,109,1260,178))
    result={}
    from re import escape
    names={**NODES,**WULING}
    for node,name in names.items():
        match=f.find(r"\("+escape(name)+r"\)",(550,171,780,638))
        if not match:
            continue
        need(len(match)==1,"Duplicate depot")
        y=match[0].center[1]
        state=f.one("已发布|运送中|已送达|已完成|待领取|已过期",(781,y-23,1010,y+24)).text
        if state=="已发布":
            f.one(r"等待接单中[.。…]*",(76,y-11,320,y+44),.8)
        amount=f.find(r"\d+([.]\d+)?万",(1059,y-12,1240,y+53))
        result[node]=dict(state=state,claimed=False,amount=amount[0].text if len(amount)==1 else None)
    if not result:
        f.one(".*转交委托后将会?出现在此处.*")
    else:
        need(len(result)==len(f.find(r"已发布|运送中|已送达|已完成|待领取|已过期",(781,167,1010,650))),
             "Unmatched transferred order")
    return dict(orders=result,published=[k for k,v in result.items() if v["state"]=="已发布"],
                payment_verified=False)


def wallet(f):
    f.one("地区建设管理",(648,81,1135,159))
    region=f.one("谷地调度券|武陵调度券",(892,29,1255,108)).text
    area="valleyiv" if region=="谷地调度券" else "wuling"
    f.one("四号谷地" if area=="valleyiv" else "武陵",(19,118,472,267))
    label=f.one(r"[\d,]+万?/[\d,]+万?",(1030,0,1253,60)).text
    total=parse_ticket_display(area,label)
    amount=f.one(r"拥有[\d,]+",(902,457,1258,563)).text
    balance=int(amount[2:].replace(",",""))
    need(0<=balance-total["displayed_balance"]<total["balance_quantum"],"Wallet conflicts with header")
    return dict(region=area,balance=balance,cap=total["cap"],space=max(0,total["cap"]-balance),
                actual_overflow=max(0,balance-total["cap"]))


def site(f):
    from endfield_outposts import ALL
    sites=dict(zip(("难民暂居处","基建前站","重建指挥部","天王坪援建点","心脏修缮站","盈天台建设站"),ALL))
    name=f.one("|".join(sites)+"|心脏修站",(162,153,641,211)).text
    if name=="心脏修站":
        # The CN recognition model omits 缮 in both title sizes. Bind both
        # readings to the Wuling station's location and the second tab.
        f.one("心脏修站",(418,53,639,104),.97)
        f.one("首墩",(181,207,292,244),.97)
        name="心脏修缮站"
    f.one("据点当前调度券储量",(823,138,1096,201))
    stock=int(f.one(r"[0-9]+",(823,191,1009,238)).text)
    f.one("更换货品",(1115,398,1260,467))
    region="valleyiv" if sites[name] in ALL[:3] else "wuling"
    f.one("四号谷地仓库货物储量" if region=="valleyiv" else "武陵仓库货物储量",(985,266,1245,337))
    return dict(site=sites[name],region=region,quota=stock)


def allocation(wallets, sites, reserve=0):
    """Use exact balances. Keep normal coupons, incoming tails and bonuses separate."""
    from endfield_outposts import ALL,SITES
    need(type(reserve) is int and reserve>=0 and len(wallets)==2 and len(sites)==6,
         "Need two regional wallets and six distinct sites")
    by_region={w["region"]:w for w in wallets}
    need(set(by_region)==set(SITES) and {s["site"] for s in sites}==set(ALL),"Incomplete regional readings")
    report={}
    for region,ids in SITES.items():
        w=by_region[region]
        quota={s["site"]:s["quota"] for s in sites if s["region"]==region}
        need(set(quota)==set(ids) and all(type(n) is int and n>=0 for n in quota.values())
             and type(w["balance"]) is int and type(w["cap"]) is int and 0<=w["balance"]<=w["cap"],
             "Review area and exact regional balances")
        remaining=w["cap"]-w["balance"]
        buffer=reserve if region=="valleyiv" else 0
        required=(sum(quota.values())*6+4)//5
        report[region]=dict(balance=w["balance"],cap=w["cap"],quota=quota,
                            base_total=sum(quota.values()),space=remaining,reserved=buffer,
                            safe_base_budget=max(0,remaining-buffer)*5//6,
                            additional_space_required=max(0,required+buffer-remaining))
    valley,wu=report["valleyiv"],report["wuling"]
    mode="hold"
    if not wu["additional_space_required"] and wu["base_total"]:
        if not valley["additional_space_required"]:
            mode="both"
        elif valley["space"] < valley["base_total"]:
            mode="wuling_only"
    return dict(mode=mode,regions=report,auto_purchase=False)
