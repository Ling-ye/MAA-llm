"""CloudWeb daily evidence. A message is not a current inventory or a spending grant."""
from datetime import datetime, timezone, timedelta
import re

from daily_vision import read_pair
from endfield_cloud_regions import parse_ticket_display
from endfield_valley_transfer import NODES, WULING
from supervised_evidence import need

CN=timezone(timedelta(hours=8))


def weekly(f):
    f.reject_prompt()
    f.one("每周事务",(1076,77,1260,147))
    f.one("下次刷新.*",(1054,131,1278,174))
    f.one("已拥有",(480,579,641,642))
    read=f.find(r"\d{1,2}",(502,636,599,697))
    points=int(read[0].text) if len(read)==1 else None
    rows=[]
    for entry in f.find(r"\d+/\d+",(932,204,1136,594)):
        y=entry.center[1]
        n,cap=read_pair(entry.text)
        status=f.one("领取|进行中|已领取",(1121,y-51,1252,y+8)).text
        need(status=="进行中" or n==cap,"Unmet weekly requirement")
        rows.append(dict(progress=[n,cap],status=status))
    need(len(rows)==5 and len(f.find("领取|进行中|已领取",(1121,197,1252,591)))==5,
         "Missing weekly counters")
    milestone=f.one("一键领取|进行中|已领取",(1121,592,1272,682)).text
    return dict(points=points,visible=rows,claimable=sum(r["status"]=="领取" for r in rows),
                milestone=milestone=="一键领取",milestone_status=milestone)


def weekly_change(before, after, step):
    need(after["points"] is not None and after["claimable"]==0,"Weekly claims remain")
    if step=="points":
        n=before["claimable"]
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
        f.one(".*转交委托后将会出现在此处.*")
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
