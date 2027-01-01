"""Read-only CloudWeb case review. Evidence here never authorizes a submission."""
import argparse
import datetime as dt
import json
from pathlib import Path

import endfield_cloud_navigation as nav
import endfield_cloud_vision as vision
from endfield_cloud import active_attempt_file, attempt_file
from endfield_cloud_audit import audit
from endfield_extra_audit import read, sha, within
from game_report import FIELDS, review_rows, table
from maa_source import PINS
from project_paths import runtime_root
from runner import game_day

GOOD = {"verified", "verified_supervised", "verified_on_previous_route"}
ERRORS = (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, RuntimeError, ImportError)
REGIONS = {"valleyiv":"谷地", "wuling":"武陵"}
TERMINALS = {"outskirts":"城郊监测", "marker_stone":"首墩监测"}
TIERS = (20,40,60,80,100)


def reason(status):
    return {"missing":"无分项回执", "failed":"原任务失败", "unknown":"提交结果未知，禁止重发",
            "recorded_limited":"资源或预算受限", "partial_activity":"日活或档位未齐",
            "awaiting_visual_verification":"需补结果图", "not_unlocked":"尚未解锁",
            "navigation_reconciled_retry_pending":"已复核导航，业务尚未完成"}.get(status, "需复核原回执")


def load_run(root, day, step):
    path = active_attempt_file(root, day, step)
    report = read(path)
    if (report["step"],report["controller"],report["game_day"],report["commit"]) != (
            step,"CloudWeb",day,PINS["endfield"][2]):
        raise ValueError("任务身份不符")
    run = within(report["run"],root/"runs")
    for key, name in (("before","before.png"),("after","after.png"),("request","request.json")):
        if (run/name).resolve().parent != run or sha(run/name) != report[key+"_sha256"]:
            raise ValueError("任务证据已变化")
    request = read(run/"request.json")
    if any(request[k] != report[k] for k in ("step","controller","game_day","commit","entry")):
        raise ValueError("原始请求不匹配")
    return report,run


def navigation_case(root, day, step):
    original = attempt_file(root,day,step)
    if nav.retry_file(original).exists() or nav.maps_file(original).exists():
        raise ValueError("已有补办，禁止重放")
    run = nav.artifacts(root,original,day,PINS["endfield"][2],step)
    before,after = [(run/name).stat().st_mtime for name in ("before.png","after.png")]
    trace = nav.tracked_log(root/"cache/endfield-cloud/debug",before,after)
    routes = nav.validate_trace(trace,before,after,step,tracked=step==nav.MONITORING)
    if step == nav.MONITORING and routes not in ((nav.PILLAR,),nav.INDOOR_RAINBOW):
        raise ValueError("另按原监测恢复入口核对")
    return {"step":step,"review_frame":str(run/"after.png"),"original_sha256":sha(original),
            "routes":list(routes or []), "events":len(trace),
            "next":"reconcile-navigation" + (" --resume-tracked" if routes else ""),
            "description":("仅续办已追踪的室内作物和彩虹" if routes==nav.INDOOR_RAINBOW else
                           "仅续办已接的倒塌的天师桩" if routes else "仅导航失败，未进入舱室操作")}


def inspection(root,day,page):
    from endfield_cloud import INSPECTION_ENTRIES
    images = []
    for file in (root/"evidence").glob(f"endfield-inspect-{day}-{page}-endfield-cloud-view-*.json"):
        images.append((file.stat().st_mtime,file))
    if not images:
        raise ValueError("需检查 "+page+" 页面")
    _,file = max(images)
    info = read(within(file,root/"evidence"))
    image = within(info["path"],root/"runs")
    if (info["page"] != page or info["game_day"] != day or image.name != "after.png"
            or game_day(dt.datetime.fromtimestamp(image.stat().st_mtime,dt.timezone.utc)) != day
            or file.name != f"endfield-inspect-{day}-{page}-{image.parent.name}.json"
            or info["entry"] != INSPECTION_ENTRIES[page] or info["commit"] != PINS["endfield"][2]
            or info["controller"] != "CloudWeb" or sha(image) != info["sha256"]):
        raise ValueError("检查页证据不匹配")
    return image


def free_result(root,day,page):
    from supervised_evidence import seal
    keys = ["mail"] if page == "mail" else ["weekly","rewards"]
    results = []
    for key in keys:
        path = root/"state"/f"endfield-cloud-free-{day}-{key}.json"
        if not path.exists() and not results:
            continue
        receipt = read(path)
        run = within(receipt["run"],root/"runs")
        review = read(path.with_suffix(".review"))
        if (review != seal(review) or review["attempt"]!=sha(path) or not review["observation"]
                or receipt["game_day"]!=day or receipt["key"]!=key or receipt["status"]!="awaiting_visual_verification"
                or not run.name.startswith("endfield-supervised-")
                or any(sha(within(run/(k+".png"),run))!=receipt[k] for k in ("before","after"))
                or receipt["before"]==receipt["after"] or review["outcome"]!="claimed"):
            raise ValueError("免费奖励证据与原始提交不一致")
        results.append(review["observation"])
    if results:
        if len(results)!=len(keys):
            raise ValueError("缺少独立任务或奖励凭证")
        return "，".join(results)
    image=vision.frame(inspection(root,day,page))
    try:
        return vision.reward_page(page,image)
    except ValueError:
        if page!="pass":
            raise
        return vision.max_pass_daily(image,vision.frame(inspection(root,day,"pass-tasks")))


def exit_verified(root,day):
    data = read(root/"state/scheduled-daily"/(day+".json"))
    evidence = data["results"]["endfield"]["evidence"]
    proof = evidence["progress_evidence"]
    if sha(within(root/proof["path"],root)) != proof["sha256"]:
        return False
    return data["game_day"] == day and evidence.get("exit_verified") is True


def field_interruption(root,day):
    from endfield_collect import TRACE, starts
    record,run = load_run(root,day,"auto-collect")
    if record["status"]!="failed" or not record.get("node_traces",{}).get(TRACE):
        raise ValueError("缺少采集中断回执")
    selected = starts(read(run/"request.json")["pipeline_override"])
    routes = {s[:-5]+"End":s for s in selected}
    errors = {"__"+s[:-5]+"Failed":s for s in selected}
    frames = vision.node_frames(run,record,TRACE,set(routes)|set(errors)|{"AutoCollectFinish"})
    names = {n["node"] for n,_ in frames}
    done = {routes[s] for s in names & routes.keys()}
    missing = {errors[s] for s in names & errors.keys()}
    if "AutoCollectFinish" not in names or done & missing or done | missing != selected:
        raise ValueError("未核实全部路线终态")
    missing.update(record.get("recovery",{}).get("incomplete",[]))
    return {"reached":len(done),"total":len(selected),"incomplete":sorted(missing)}


def review(root,day,*,audited=None):
    result = audit(root,day) if audited is None else audited
    checks = result["checks"]
    facts, errors, recoveries, rows = {}, {}, {}, []

    def probe(key, fn):
        try:
            facts[key] = fn()
            return facts[key]
        except ERRORS as exc:
            errors[key] = ("本地 OCR 依赖不可用" if isinstance(exc,ImportError) else
                           str(exc)[:100] if isinstance(exc,ValueError) else "原始证据缺失或格式不符")
            return None

    def row(label,detail,done="",missing="",why=""):
        rows.append(dict(zip(FIELDS,(label,detail,done,missing,why))))

    def group(label, detail, names):
        done,missing,reasons = [],[],[]
        for step,name in names.items():
            status = checks.get(step,"missing")
            if status in GOOD:
                done.append(name)
            else:
                missing.append(name)
                reasons.append(reason(status))
        row(label,detail,"、".join(done),"、".join(missing),"、".join(dict.fromkeys(reasons)))

    for key,label in REGIONS.items():
        tickets = result["regional"]["tickets"][key]
        if tickets["status"] == "verified":
            row("两区调度券",label+"开局余额与上限",tickets["display"])
        else:
            row("两区调度券",label+"余额与上限","","余额与上限",reason(tickets["status"]))
        tail = "tail-"+key
        if checks[tail] in GOOD:
            report = probe(tail,lambda:read(active_attempt_file(root,day,tail))["extra"])
            if report:
                result_review = report.get("result_review",{})
                orders = result_review.get("received_orders",[])
                if report["outcome"] == "claimed" and orders:
                    desc = f"该入口领取 {len(orders)} 单"
                    amounts = probe(tail+"-amounts",lambda:vision.tail(*load_run(root,day,tail)))
                    if amounts:
                        desc += "，"+"、".join(k+v for k,v in amounts.items())
                    row("仓储尾款",label+"入口",desc,"" if amounts else "分区金额",
                        "" if amounts else errors[tail+"-amounts"])
                elif report["outcome"] == "nothing_claimable":
                    row("仓储尾款",label+"入口","已核对无可领项")
                else:
                    row("仓储尾款",label+"入口","","尾款到账","待接单、待送达或缺少订单明细")
                facts[tail] = {"outcome":report["outcome"],"orders":len(orders)}
            else:
                row("仓储尾款",label+"入口","","订单结果",errors[tail])
        else:
            group("仓储尾款",label+"入口",{tail:"尾款状态"})
        step = "recycle-"+key
        if checks[step] != "verified":
            group("两区回收",label,{step:"回收状态"})
            continue
        report = read(active_attempt_file(root,day,step))
        if report["status"] == "observed":
            row("两区回收",label,"无可回收项")
            continue
        def quantities():
            record,run = load_run(root,day,step)
            if record["extra"]["outcome"] != "collected":
                raise ValueError("缺少同区收取结果")
            return vision.recycle(run,record)
        items = probe(step,quantities)
        if items:
            row("两区回收",label,"、".join(f"{k} ×{n}" for k,n in items.items()))
        else:
            row("两区回收",label,"已核对回收状态","奖励数量",errors[step])

    step = "currency-highest"
    if checks[step] == "verified":
        record = read(active_attempt_file(root,day,step))
        batch = record.get("currency_batch",{})
        remaining = record["result_review"]["sanity_remaining"]
        detail = f'{batch["count"]} 场，{batch["sanity_start"]}→{remaining}' if batch else f'剩余 {remaining}'
        from endfield_cloud_audit import checked_step
        repeats = sorted((root/"state").glob(f"endfield-cloud-{day}-currency-highest-repeat-*.attempt.json"),
                         key=lambda p:p.stat().st_mtime)
        unresolved = []
        seen = {record["run"]}
        for path in repeats:
            try:
                if checked_step(root,day,step,receipt=path) != "verified":
                    raise ValueError("未完成验收")
                extra = read(path)
                if extra["run"] in seen:
                    raise ValueError("重复批次")
                seen.add(extra["run"])
                batch = extra["currency_batch"]
                detail += f'，补跑{batch["count"]}场，{batch["sanity_start"]}→{extra["result_review"]["sanity_remaining"]}'
            except ERRORS:
                unresolved.append(path.name)
        from endfield_weekly import LABELS
        reward = record["result_review"]["reward"]
        row("理智",("五级金币之祝" if reward=="T-Creds" else LABELS[reward]+"五级")+"，单倍",detail,"补跑结果" if unresolved else "",
            "补跑回执不完整或未核实，禁止重放" if unresolved else "")
    else:
        from endfield_weekly import target,LABELS
        group("理智",LABELS[target(day)]+"五级",{step:"单倍结算"})

    for step in (nav.MONITORING,nav.CABINS):
        if step == nav.MONITORING and attempt_file(root,day,step).with_suffix(".tracked").exists():
            continue
        if checks.get(step) == "failed":
            candidate = probe(step+"-navigation",lambda:navigation_case(root,day,step))
            if candidate and not (root/"STOP").exists():
                recoveries[step] = candidate

    def cards():
        report,run = load_run(root,day,nav.MONITORING)
        if report["status"] not in {"failed","visually_verified","awaiting_visual_verification"}:
            raise ValueError("监测提交未决")
        if checks[nav.MONITORING] in GOOD and "result_review" in report:
            proof = report["result_review"]
            return {k:{"cards":proof["facts"][k],"screen":proof["screens"][k]} for k in TERMINALS}
        observed = vision.monitor(run,report)
        for role,page in (("outskirts","outskirts"),("marker_stone","marker-stone")):
            try:
                image = inspection(root,day,page)
            except (OSError,ValueError):
                continue
            if image.stat().st_mtime > (run/"after.png").stat().st_mtime:
                target, entries = vision.terminal(vision.frame(image))
                if target == role:
                    observed[role] = {"cards":entries,"screen":{"path":str(image),"sha256":sha(image)}}
        return observed
    terminals = probe("terminals",cards) or {}
    for role,label in TERMINALS.items():
        seen = terminals.get(role,{}).get("cards",[])
        done = [c["name"] for c in seen if c["outcome"] in ("already_recorded","newly_recorded")]
        missing = [c["name"] for c in seen if c["name"] not in done]
        if not seen:
            row(label,"三卡核对","","终端三卡",errors.get("terminals","缺少对应终端结束帧"))
        else:
            why = "尚未收录或卡片状态不明" if missing else ""
            if missing == ["倒塌的天师桩"] and nav.MONITORING in recoveries:
                why = "已接取，传送选择超时"
            row(label,"三卡核对","、".join(done),"、".join(missing),why)
    if recoveries.get(nav.MONITORING,{}).get("routes")==list(nav.INDOOR_RAINBOW):
        try:
            nav.check_pending_pair(terminals)
        except ERRORS:
            recoveries.pop(nav.MONITORING)
    elif nav.MONITORING in recoveries and not any(c=={"name":"倒塌的天师桩","outcome":"pending"}
            for c in terminals.get("outskirts",{}).get("cards",[])):
        recoveries.pop(nav.MONITORING)

    step = "visit-friends"
    if checks[step] in GOOD:
        row("好友","原生拜访","两项剩余均为 0/5")
    elif checks[step] == "awaiting_visual_verification" and probe(step,lambda:vision.friend(
            vision.frame(load_run(root,day,step)[1]/"after.png"))):
        row("好友","原生拜访","画面两项剩余均为 0/5","原回执验收","需保存核验结果")
    else:
        group("好友","原生拜访",{step:"拜访余量"})
    group("帝江号快收及舱室","分别核对快收和各舱",{"safe-maintenance":"快收",nav.CABINS:"舱室"})
    if nav.CABINS in recoveries:
        rows[-1]["reason"] = "舱室仅导航失败，快收独立核对"
    if checks.get(nav.CABINS) == "recorded_limited":
        rows[-1]["completed"] += "，舱室已核查"
        rows[-1].update(unfinished="会客室线索",reason="自有线索库 20/20 已满")
    if checks.get(nav.CABINS)=="awaiting_visual_verification":
        def full_library():
            report,run=load_run(root,day,nav.CABINS)
            frames=vision.node_frames(run,report,"quick-collect-nodes.jsonl",
                {"ReceptionRoomSendCluesClueCollectionFull"})
            labels=vision.words(vision.frame(frames[-1][1]))
            return (any(x>800 and "自有线索库容量上限" in t for x,y,t in labels)
                    and any(x>1150 and 485<y<560 and t=="20/20" for x,y,t in labels))
        if probe("clue_full",full_library):
            rows[-1].update(unfinished="会客室线索、舱室完整验收",reason="自有线索库 20/20 已满，原任务结束图不足")
    if checks.get("auto-collect")=="failed" and (field:=probe("auto-collect",lambda:field_interruption(root,day))):
        labels = {"AutoCollectWulingProtocolith1Start":"协议纹石路线 1",
                  "AutoCollectWulingThornyYazhen1Start":"荆刺芽针路线 1"}
        row("野外自动采集","末批路线终点及此前中断",
            f'末批 {field["reached"]}/{field["total"]} 到达终点',
            "、".join(labels.get(s,s) for s in field["incomplete"]),
            "原生任务中断，已拾取的材料按背包核对，不重复采集")
    elif checks.get("auto-collect")=="partial_collection":
        saved = read(active_attempt_file(root,day,"auto-collect"))
        batch = saved.get("recovery",{})
        missing = batch.get("incomplete",[])
        pending = bool(saved.get("pending_routes")) or batch.get("batch",0)<batch.get("total",0)
        unfinished = (["后续批次"] if pending else []) + [
            "协议纹石路线 1" if name=="AutoCollectWulingProtocolith1Start" else name for name in missing]
        row("野外自动采集","按本地选项核对各路线和掉落","已验收批次的收取",
            "、".join(unfinished),"中断路线不重放" if missing else "核准空位后继续下一批")
    elif "auto-collect" in checks:
        group("野外自动采集","按本地选项核对各路线和掉落",{"auto-collect":"野外路线及收取"})
    group("新装箱及转交","逐仓发布，尾款另计",{"transfer-"+k:v for k,v in zip(
        ("OriginiumSciencePark","OriginLodespring","PowerPlateau","WulingCity","TestArea"),
        ("源石研究园","矿脉源区","供能高地","武陵城","试验园区"))})
    for operation, label in (("elastic-sell","卖出"),("elastic-buy","买入")):
        if checks.get(operation)!="verified":
            group("弹性交易","按两区成交或停手凭证",{operation:label})
            continue
        trade=read(active_attempt_file(root,day,operation))["result_review"]["facts"]
        facts[operation]=trade
        for region,region_name in REGIONS.items():
            part=trade[region]
            if part["outcome"]=="traded":
                done=f'{part["quantity"]} 件，余额 {part["balance_before"]}→{part["balance_after"]}'
            else:
                done={"at_threshold":"达到停手阈值","no_eligible_goods":"无达标商品",
                      "quota_used":"额度用完"}[part["outcome"]]
            row("弹性交易",region_name+label,done)
    from endfield_extras import policy
    for prefix,label in (("gift-","折扣"),("gift-regular-","原价")):
        gifts = {prefix+k:v[0] for k,v in policy()["gifts"].items() if prefix+k in checks}
        if gifts:
            for step in gifts:
                if checks[step]=="verified":
                    outcome=read(active_attempt_file(root,day,step))["extra"]["outcome"]
                    if outcome=="sold_out":
                        gifts[step]+="（售罄）"
            group("谷地礼物",label+"人文物产",gifts)
    if "outpost-trading" in checks:
        group("据点交易","须先核实五仓发布",{"outpost-trading":"两区六据点"})
        if checks["outpost-trading"]=="missing" and any(k.startswith("transfer-") and v not in GOOD
                                                        for k,v in checks.items()):
            rows[-1]["reason"]="五仓尚未全部发布"
    credit = {k:v for k,v in checks.items() if k.startswith("credit-")}
    facts["credit"] = credit
    for prefix,label in (("credit-claim","领取"),("credit-refresh","刷新"),("credit-review","末架复核"),("goods","白名单逐架复核")):
        subset = [v for k,v in credit.items() if (k.startswith(prefix) if prefix!="goods"
                  else not k.startswith(("credit-refresh","credit-claim","credit-review")))]
        if subset:
            n = sum(v in GOOD for v in subset)
            row("信用购物",label,f"已核对 {n}/{len(subset)}" if n else "",f"{len(subset)-n} 项" if n<len(subset) else "",
                "、".join(dict.fromkeys(reason(v) for v in subset if v not in GOOD)))
    for page,label in (("mail","邮件"),("pass","通行证")):
        if page=="mail" and attempt_file(root,day,"signin-mail").exists():
            from endfield_extras import audit_extra
            from maa_source import checkout
            result_mail=probe("signin-mail",lambda:audit_extra(root,checkout("endfield"),day,"signin-mail"))
            if result_mail and result_mail.get("status")=="visually_verified":
                row(label,"仅当日签到附件","已领取，数量未核实")
            else:
                row(label,"当日签到附件","","到账未核实","复核原始提交，勿重领")
            continue
        state = probe(page,lambda:free_result(root,day,page))
        if state and not state.startswith("出现领取入口"):
            row(label,"免费奖励",state)
        else:
            row(label,"免费奖励","","领取状态",state or errors[page])
    if attempt_file(root,day,"weekly-rewards").exists():
        from endfield_extras import audit_extra
        from maa_source import checkout
        weekly=probe("weekly-rewards",lambda:audit_extra(root,checkout("endfield"),day,"weekly-rewards"))
        if weekly and weekly["status"]=="visually_verified":
            effect=weekly["result"]
            row("每周事务","当前可领项目",f"积分增加 {effect.get('points_gained',0)}"
                + ("，已领取档位" if effect.get("milestone_collected") else ""))
        else:
            row("每周事务","当前可领项目","","领取未确认","复核原始画面，不重放")
    if checks.get("exclusion-zone-rewards")=="verified":
        status = read(active_attempt_file(root,day,"exclusion-zone-rewards"))["result_review"]["outcome"]
        row("重建禁区","维护奖励",{"nothing_claimable":"暂无可领","claimed":"已领取"}[status])
    else:
        group("重建禁区","维护奖励",{"exclusion-zone-rewards":"维护状态"})
    step = "claim-daily-rewards"
    if checks[step] in GOOD:
        row("日活","积分与五档","现场已满 100，五档已领，未重复领取"
            if checks[step]=="verified_supervised" else "100，五档已领")
    else:
        def activity():
            if checks[step] == "partial_activity":
                record = read(active_attempt_file(root,day,step+"-post-fight") if attempt_file(
                    root,day,step+"-post-fight").exists() else active_attempt_file(root,day,step))
                return record["result_review"]
            name = step if checks[step] != "missing" else "recover-activity-rewards"
            path = load_run(root,day,name)[1]/"after.png" if checks.get(name) in {
                "verified","awaiting_visual_verification"} else None
            try:
                inspected = inspection(root,day,"daily-orders")
                if not path or inspected.stat().st_mtime > path.stat().st_mtime:
                    path = inspected
            except ValueError:
                if not path:
                    raise
            return vision.activity(vision.frame(path))
        state = probe("activity",activity)
        if state:
            value = state["activity"]
            claimed = state.get("claimed_tiers",[])
            missing = [str(t)+("未解锁" if t>value else "待领" if t in state.get("pending",[]) else "未确认")
                       for t in TIERS if t not in claimed]
            row("日活","积分与五档",str(value)+" 分"+"".join(f"，{t}已领" for t in claimed),
                "、".join(missing),"积分与领奖分开核对" if missing else "")
        else:
            row("日活","积分与五档","","积分与档位",errors["activity"])
    if probe("exit",lambda:exit_verified(root,day)):
        row("退出","调度器进程复核","定时批次已退出，另行补办需独立核对")
    else:
        row("退出","调度器进程复核","","进程退出","缺少本轮独立退出证明")
    review_rows(rows)
    return {"game_day":day,"checks":checks,"facts":facts,"errors":errors,"checklist":rows,
            "daily_audit_complete":result["verified_complete"],"recovery_candidates":recoveries,
            "game_action_performed":False, "stop":(root/"STOP").exists(),
            "verified_complete":result["verified_complete"] and not any(r["unfinished"] for r in rows)}


def verify_saved(root, day, step, *, record=False):
    """Only consume already captured successful task evidence. Never starts a task."""
    from endfield_cloud import verify_visual
    from endfield_cloud_audit import checked_step
    from endfield_mxu_basic import check_native_review
    import endfield_rebuilding as rebuilding
    if step not in (nav.MONITORING,"visit-friends",rebuilding.STEP):
        raise ValueError("不支持自动补验该步骤")
    if (root/"STOP").exists() or day != game_day() or checked_step(root,day,step) != "awaiting_visual_verification":
        raise ValueError("仅允许本日已运行结束且待验收的原任务")
    report, run = load_run(root,day,step)
    after = run/"after.png"
    if step == rebuilding.STEP:
        if report["entry"] != rebuilding.ENTRY or not report.get("node_traces"):
            raise ValueError("缺少原始禁区任务或节点哈希")
        proof = rebuilding.outcome(run)
        vision.node_frames(run,report,"regional-nodes.jsonl",{
            "ExclusionZoneRebuildingClaim","ExclusionZoneRebuildingEmpty",
            "ExclusionZoneRebuildingConstructionStage","SceneNoticeRewardsConfirmClick"})
    else:
        if step == nav.MONITORING:
            if not report.get("node_traces"):
                raise ValueError("旧任务缺少节点哈希，仅可只读回放")
            terminals = vision.monitor(run,report)
            screens = {k:v["screen"] for k,v in terminals.items()}
            facts = {k:v["cards"] for k,v in terminals.items()}
        else:
            screens = {"primary":{"path":str(after),"sha256":report["after_sha256"]}}
            facts = vision.friend(vision.frame(after))
        proof = {"game_day":day, "phase":step, "visually_reviewed":True, "method":"RapidOCR",
                 "screens":screens,"facts":facts}
        check_native_review(root,step,proof,day)
    if record:
        if (root/"STOP").exists() or day != game_day() or load_run(root,day,step)[0] != report:
            raise ValueError("验收前账本或游戏日变化")
        return verify_visual(root,step,after,"原任务节点及结果画面核对",proof,locked=True)
    return {"step":step,"status":"preview","review":proof,"game_action_performed":False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day",type=dt.date.fromisoformat)
    parser.add_argument("--markdown",action="store_true")
    args = parser.parse_args(argv)
    result = review(runtime_root(),args.day.isoformat() if args.day else game_day())
    print(table(review_rows(result["checklist"])) if args.markdown else json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["verified_complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
