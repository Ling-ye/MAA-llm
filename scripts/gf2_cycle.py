"""Explicit GF2 daily profiles and scoped MaaFramework controls for CN MuMu."""
import argparse
import hashlib
import json
from pathlib import Path
import time

from gf2_native import and_node, cycle_game_day, journal_root, native_session, poll, validate_binding
from maa_source import PINS, definition, verify

LEGACY = "non-autonomous"
AUTONOMOUS = "autonomous"
UPSTREAM = Path("assets/resource/base/pipeline/tasks/循环助手.json")
TITLE = ([591, 593, 99, 40], r"^点击开始$")
COMMISSION = ([365, 580, 905, 139], r"^委托$")
ORDERS = ([475, 0, 310, 90], r"^每日订单$")
CYCLE_ENTRY = ([49, 645, 99, 29], r"^自主循环$")
CYCLE_SETTING = ([990, 642, 157, 45], r"^加入循环(?:队列|列队)$")
START = ([141, 630, 111, 39], r"^开始循环$")
PRESTART_TITLE = ([576, 126, 129, 61], r"^提示$")
PRESTART_MSG = ([421, 315, 444, 54], r"^尚未使用饮品及餐品[，,]是否开始循环[？?]$")
PRESTART_CONFIRM = ([772, 510, 132, 61], r"^确认$")
PRESTART_CANCEL = ([428, 510, 132, 61], r"^取消$")
PRESTART = (PRESTART_TITLE, PRESTART_MSG, PRESTART_CONFIRM, PRESTART_CANCEL)
CYCLE_PREPARATION = ("tea", "cooking")
RUNNING = ([508, 650, 180, 36], r"^循环进行中[\s—–…－一-]*$")
CYCLE_HARD_LIMIT = 20 * 60
CYCLE_STALL_LIMIT = 120
END = ([550, 38, 180, 42], r"^循环结束$")
END_CONFIRM = ([618, 623, 82, 41], r"^确认$")
RESULT_ROWS = r"^(?:调度室|决策构象|军备解析|深度搜索|心智勘测|标准同调|定向精研|情报储备|实兵演习|尘烟前线|每日要务)$"
HOME_FLOOR = ([1121, 310, 99, 46], r"^活动层$")
HOME_CAMPAIGN = ([995, 59, 220, 66], r"^战役推进$")
RECREATION = Path("assets/resource/base/pipeline/public/活动层/逸趣导算.json")
EVENT_TAB = ([115, 54, 84, 37], r"^逸趣事件$")
CULTIVATION = ([50, 40, 520, 90], r"^栽培$")
EVENT_HEADER = ([497, 103, 165, 37], r"^逸趣值提升事件$")
EVENT_PROGRESS = ([120, 123, 137, 36], r"^逸趣导算进度$")
EVENT_TOTAL = ([361, 123, 94, 36], r"^\d{1,3}\s*/\s*400$")
EVENT_TODAY = ([1093, 137, 96, 35], r"^\d{1,3}\s*/\s*100$")
# The pinned Maa OCR replaces 键领取 with 一键领取, so a correct raw
# 一键领取 can reach the guarded action as 一一键领取.
DORM_CLAIM = ([75, 100, 390, 581], r"^一{1,2}键领取$")
DORM_REWARD = ([445, 60, 390, 140], r"^获得(?:道具|奖励)$")
DORM_DISMISS = ([495, 557, 290, 145], r"^点击空白(?:处)?关闭$")
DENY = ([285, 160, 710, 440], r".*(?:购买|补充体力|补充情报|消耗坍塌晶条|未使用饮品|未使用菜品|确认排序).*")
NAV = {
    "return-destiny-home": (([570,35,160,52],r"^剧情模式$"),([26,660,220,48],r"^章节奖励已全部领取$")),
    "enter-destiny-material": (([570,25,160,65],r"^天命终轨[·・.]上篇$"),([570,35,160,52],r"^剧情模式$"),([1110,640,165,58],r"^物资$")),
    "enter-destiny-upper": (([100,612,220,38],r"^天命终轨[·・.]?上篇$"),([100,644,220,32],r"^剧情100%.*物资100%$")),
    "enter-destiny": (HOME_CAMPAIGN,([60,262,160,57],r"^天命终轨$")),
    "return-mature-plant": (([870,66,160,45],r"^番茄$"), ([890,273,356,41],r"^可收获$"), ([965,609,200,45],r"^收获$")),
    "return-rest-room": (([930,570,287,70],r"^夏安的休息室$"), ([980,648,100,60],r"^档案$")),
    "enter-title": (TITLE,),
    "enter-commission": (COMMISSION,),
    "cooking-next": (([770,135,155,52],r"^芝士烤土豆$"),([125,650,485,44],r"^.*常规菜品每日首次免费.*$"),([930,648,245,61],r"^下一步$")),
    "enter-cooking": (([795,325,250,62],r"^美味烹调$"),),
    "enter-tea": (([795,325,250,62],r"^茶歇一刻\s*0\s*/\s*1$"),),
    "enter-squad": (HOME_CAMPAIGN, COMMISSION, ([896,640,69,47],r"^班组$")),
    "enter-dispatch-production": (([53,68,224,105], "^情报储备$"), ([53,256,228,115], "^资源转化$"), ([61,166,180,80], "^资源生产$")),
    "enter-dispatch-gains": (([408,639,289,81], "^调度考核$"), ([981,615,238,80], "^调度商店$"), ([718,609,226,90], "^调度收益$")),
    "enter-dispatch-exam": (([718,609,226,90], "^调度收益$"), ([981,615,238,80], "^调度商店$"), ([408,609,217,81], "^调度考核$")),
    "enter-campaign": (COMMISSION, HOME_CAMPAIGN),
    "enter-periodic": (ORDERS, ([14,84,309,84], "^日活跃度报酬$"), ([705,12,197,73], "^周期订单$")),
    "enter-daily": (([705,12,197,73], "^周期订单$"), ([25,85,293,70], "^扩编实练$"),
                    ([35,176,230,76], "^首领挑战$"), ORDERS),
    "open-smart-screen": (HOME_CAMPAIGN, COMMISSION, HOME_FLOOR, ([896,640,69,47],r"^班组$")),
    "open-smart-mail": (([527,39,245,78], "^智能导航光屏$"), ([581,562,111,97], "^班组$"),
                        ([798,565,137,88], "^好友$"), ([1007,564,183,106], "^战役$")),
    "enter-cycle": (ORDERS, CYCLE_ENTRY),
    "dismiss-cycle-result": (END, END_CONFIRM),
    "return-cycle-home": (CYCLE_SETTING, START),
    "enter-activity-floor": (HOME_CAMPAIGN, HOME_FLOOR),
    "enter-recreation-events": (CULTIVATION, EVENT_TAB),
    "close-recreation": (EVENT_TAB, EVENT_HEADER, EVENT_PROGRESS),
    "dismiss-dorm-reward": (DORM_REWARD,DORM_DISMISS),
}
TARGETS = {"enter-destiny-material":[1186,668,4,4],"return-destiny-home":[119,42,2,2],"enter-destiny-upper":[183,633,2,2],"return-mature-plant":[46,42,2,2],"return-rest-room":[46,42,2,2],"return-cycle-home":[116,28,20,30],"close-recreation":[1175,51,18,25]}
TEMPLATE_NAV = {"open-recreation":(RECREATION, "RecreationPoint-OpenPanel"), "enter-mail":(Path("assets/resource/base/pipeline/public/PrepareDailyTasks/getNewEmails.json"),"clickEmailsButton")}
WRITE_ANCHORS = {"cycle":(CYCLE_SETTING,START),
                 "dorm":(EVENT_TAB,EVENT_HEADER,EVENT_PROGRESS,DORM_CLAIM)}


def profile(name):
    supplements = ["免费补给", "班组每日要务与单项订单", "班组补给领取", "邮件", "调度收益领取", "五队调度和周档", "喝茶、烹调、浇水",
                   "宿舍逸趣事件", "活动物资", "限时签到与任务", "临期体力检查", "日周月限购检查", "独立验收活跃和奖励"]
    if name == LEGACY:
        return {"profile": name, "name": "非自主循环自动化", "core": "现有逐项日常", "supplements": supplements}
    if name == AUTONOMOUS:
        return {"profile": name, "name": "自主循环自动化", "core": "自主循环：完成已核准的游戏内任务",
                "supplements": [*supplements, "结算后核对每日目标和自然体力，已确认有余量才用游戏内自律，不补体"],
                "before_start": [*CYCLE_PREPARATION, "targeted-study"], "on_unknown": "不重发、不再走旧体力流程"}
    raise ValueError("Unknown GF2 profile")


def selected_profile(override=None):
    from project_paths import config_path
    if override is not None:
        return profile(override)
    data = json.loads(config_path("gf2-daily-profile.json").read_text("utf-8-sig"))
    if not isinstance(data, dict) or set(data) != {"profile"}:
        raise ValueError("Invalid GF2 daily profile")
    return profile(data["profile"])


def classify(phase, scan):
    def yes(anchor):
        return len(scan(*anchor)) == 1

    if phase == "cancel-prestart":
        return {"state":"prestart_prompt" if all(map(yes, PRESTART)) else "unknown"}
    if phase == "enter-mail":
        return {"state":"ready" if yes(HOME_CAMPAIGN) and yes(COMMISSION) and not scan(*DENY) else "unknown"}
    if phase in NAV:
        return {"state":"ready" if all(map(yes, NAV[phase])) and not scan(*DENY) else "unknown"}
    if phase == "dorm":
        if yes(DORM_REWARD):
            return {"state":"reward"}
        if all(map(yes, WRITE_ANCHORS["dorm"])) and not scan(*DENY):
            return {"state":"ready","total":scan(*EVENT_TOTAL),"today":scan(*EVENT_TODAY)}
        if all(map(yes, (EVENT_TAB,EVENT_HEADER,EVENT_PROGRESS))) and not scan(*DORM_CLAIM):
            return {"state":"claim_not_visible","total":scan(*EVENT_TOTAL),"today":scan(*EVENT_TODAY)}
        return {"state":"unknown"}
    if yes(END) and yes(END_CONFIRM):
        rows = []
        for top in (126,226,326,426,526):
            names = scan([273,top,208,59],RESULT_ROWS)
            outcomes = scan([565,top,240,59],r"^(?:今日已循环|未完成|情报不足)$")
            if len(names) == 1:
                rows.append({"name":names[0],"status":outcomes[0] if len(outcomes)==1 else "unknown"})
        return {"state":"ended","rows":rows,"all_items_verified":False}
    if yes(RUNNING):
        return {"state":"running"}
    if scan(*DENY):
        return {"state":"modal"}
    if yes(CYCLE_SETTING) and yes(START):
        return {"state":"ready"}
    return {"state":"unknown"}


def upstream(source):
    nodes = definition(source / UPSTREAM)
    for name, kind in (("进入循环助手页面", "OCR"), ("开始执行循环任务", "OCR"),
                       ("循环进行中", "TemplateMatch"), ("循环结束", "OCR")):
        if nodes[name].get("recognition") != kind:
            raise ValueError("Pinned GF2 loop contract changed: " + name)
    if definition(source/RECREATION)["领取逸趣导算奖励"].get("action") != "Click":
        raise ValueError("Pinned GF2 recreation contract changed")
    return nodes


def click_once(tasker, root, name, anchors, check, *, target=None, recognition=None):
    from maa.context import ContextEventSink
    from maa.event_sink import NotificationType
    events = []

    class Sink(ContextEventSink):
        def on_node_action(self, context, kind, detail):
            if kind == NotificationType.Succeeded:
                events.append((detail.task_id, detail.name))

    anchor_node = (and_node(anchors, box_index=len(anchors)-1) if recognition is None else recognition)
    anchor_node.update(action="Click",max_hit=1,next=[],on_error=[],timeout=1000)
    if target is not None:
        anchor_node["target"] = target
    sink = tasker.add_context_sink(Sink())
    if sink is None:
        raise RuntimeError("Maa callback recorder unavailable")
    try:
        check()
        job = tasker.post_task("DotGF2Guarded", {
            "DotGF2Guarded":{"timeout":2000,"next":[name],"on_error":[]},
            name:anchor_node})
        try:
            poll(job, root, 12)
        finally:
            if not job.done:
                tasker.post_stop().wait()
        if events.count((job.job_id, name)) != 1:
            raise RuntimeError("No exact successful Maa click callback")
        check()
        return job.job_id
    finally:
        tasker.remove_context_sink(sink)


def cycle_signature(path):
    """Native evidence encodes RGB PNG with unfiltered scanlines; no Pillow needed."""
    import struct
    import zlib
    raw=path.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Expected a native PNG")
    w,h,bits,colour,_,_,interlaced=struct.unpack_from(">IIBBBBB",raw,16)
    if (w,h,bits,colour,interlaced) != (1280,720,8,2,0):
        raise ValueError("Expected the native 1280×720 RGB frame")
    pos=8
    data=[]
    while pos+12<=len(raw):
        length=struct.unpack_from(">I",raw,pos)[0]
        end=pos+12+length
        if end>len(raw):
            raise ValueError("Truncated native cycle evidence")
        if raw[pos+4:pos+8]==b"IDAT":
            data.append(raw[pos+8:end-4])
        pos=end
    pixels=zlib.decompress(b"".join(data))
    stride=3*w+1
    if len(pixels)!=stride*h or any(pixels[::stride]):
        raise ValueError("Unexpected native cycle scanline")
    # Sparse grid of the interior only; avoid edge clocks and the running banner.
    return bytes((77*pixels[i]+150*pixels[i+1]+29*pixels[i+2]) >> 8
                 for y in range(18) for x in range(32)
                 for i in [(h//6+int((y+.5)*h*2/54))*stride+
                           (w//8+int((x+.5)*w*3/128))*3+1])


def cycle_moved(previous, current):
    return previous is not None and sum(abs(a-b) for a,b in zip(previous,current))/len(current)>=5


def monitor_cycle(capture, folder, row, today, day, *, clock=time.monotonic, wait=time.sleep):
    start=last_progress=clock()
    previous=None
    endings=[]
    index=0
    while True:
        facts, image=capture(f"result-watch-{index%3}")
        moment=clock()
        if day()!=today:
            raise RuntimeError("GF2 game day changed during action")
        row.update(after=facts,after_image=image)
        if facts["state"]=="modal":
            raise RuntimeError("Cycle encountered a modal; review the original session")
        if facts["state"]=="ended":
            endings.append(image)
            if len(endings)==2:
                row.update(status="native_effect_verified",game_action_performed=True,
                           settlement_images=endings,monitor_state="settled")
                return
        else:
            endings=[]
        current=cycle_signature(folder/Path(image["path"]).name)
        moving = cycle_moved(previous,current)
        if facts["state"]=="running" or moving:
            last_progress=moment
            row["last_progress_at"]=image["captured_at"]
        previous=current
        row["monitor_state"] = ("running" if facts["state"]=="running" else
                                "moving_in_cycle" if moving else "waiting_for_settlement")
        if moment-start>=CYCLE_HARD_LIMIT and (moving or facts["state"]=="running"):
            row.update(status="cycle_monitor_deferred", monitor_state="running",
                       reason="Observation window ended while the cycle was active; resume read-only observation",
                       game_action_performed=True, do_not_retry=True)
            return
        if moment-start>=CYCLE_HARD_LIMIT or moment-last_progress>=CYCLE_STALL_LIMIT:
            raise RuntimeError("Cycle settlement not observed; preserve last frames and do not replay")
        index+=1
        wait(6)


def require_cycle_preparation(root, now, ident, *, read=None, full=True):
    from mumu_daily import load_record
    from supervised_evidence import need, stamp
    read = load_record if read is None else read
    approved = []
    for item in CYCLE_PREPARATION if full else CYCLE_PREPARATION[:1]:
        row = read(root, "gf2", item, now) or {}
        status = row.get("status")
        proof = row.get("after" if status == "verified" else "observation") or {}
        facts = proof.get("facts", {})
        same=proof.get("guest_identity")==ident
        rechecked=None
        if not same and item=="tea" and root and ident and status=="verified":
            from gf2_tea_review import active_review
            rechecked=active_review(root,row,now,ident)
            same=rechecked is not None
        need(bool(ident) and status in {"verified", "observed_already_done"} and same
             and (facts.get("effect_verified") is True if item == "tea" else
                  facts.get("active_meal_effect_reviewed") is True),
             "GF2 autonomous order: verify the active " + item + " on this guest first")
        at = rechecked or stamp(proof.get("at"))
        need(at <= now and cycle_game_day(at) == cycle_game_day(now) and
             (not approved or approved[-1] < at),
             "GF2 autonomous order: verify the drink before the meal on the same game day")
        approved.append(at)


def require_targeted_study(root, now, ident):
    from mumu_daily import load_record
    from supervised_evidence import need, stamp
    row = load_record(root, "gf2", "targeted-study", now) or {}
    view = row.get("after" if row.get("status") == "verified" else "observation", {})
    facts = view.get("facts", {})
    need(row.get("status") in ("verified", "observed_already_done") and ident
         and view.get("guest_identity") == ident and facts.get("order_progress") == "2/2"
         and facts.get("targeted_order_complete") is True
         and stamp(view["at"]) <= now and cycle_game_day(stamp(view["at"])) == cycle_game_day(now),
         "Verify today's targeted study 2/2 on this guest before starting the cycle")


def cancel_prestart(root, ident, check, tasker, observe, old_observe, utcnow, day, save):
    """Cancel exactly the untouched drink/meal warning; keep the original receipt and evidence."""
    from mumu_guest import checked_png
    from supervised_evidence import contained, need, seal
    current = day()
    base = journal_root(root)/current
    path = base/"cycle-guarded.json"
    marker = base/"cycle-prestart-cancel.json"
    need(not marker.exists(), "GF2 pre-start cancellation already attempted; do not replay")
    old = json.loads(path.read_text("utf8"))
    need(seal(old) == old and old.get("status") == "effect_unverified"
         and old.get("phase") == "cycle" and old.get("game_day") == current
         and old.get("source_commit") == PINS["gf2"][2] and old.get("guest") == ident
         and old.get("after", {}).get("state") == "modal" and old.get("do_not_retry") is True,
         "No exact unresolved GF2 cycle prompt on this guest")
    original = old["after_image"]
    frame = contained(root, original["path"])
    data = frame.read_bytes()
    need(frame.parent == base/"cycle-guarded-evidence" and checked_png(data) == [1280,720]
         and hashlib.sha256(data).hexdigest() == original["sha256"]
         and old_observe(frame)["state"] == "prestart_prompt",
         "Original GF2 screenshot does not prove this exact drink/meal warning")
    folder = base/"cycle-prestart-cancel-evidence"
    folder.mkdir(exist_ok=True)

    def current_check():
        check()
        need(day() == current, "GF2 game day changed during pre-start cancellation")

    def capture(phase, name):
        current_check()
        target = folder/(name + ".png")
        facts = observe(phase, target)
        current_check()
        return facts, {"path":target.relative_to(root).as_posix(), "captured_at":utcnow().isoformat(),
                       "sha256":hashlib.sha256(target.read_bytes()).hexdigest()}

    facts, before = capture("cancel-prestart", "before")
    need(facts["state"] == "prestart_prompt", "Live GF2 drink/meal warning not found")
    body = {"phase":"cycle-prestart-cancel", "status":"reserved_no_replay", "game_day":current,
            "guest":ident, "original_integrity":old["integrity_sha256"], "before_image":before,
            "game_action_performed":None}
    save(marker,body,exclusive=True)
    try:
        body["task_id"] = click_once(tasker,root,"DotGF2CancelPrestart",PRESTART,current_check)
        for index in range(3):
            after, snap = capture("cycle", f"after-{index}")
            if after["state"] == "ready" and snap["sha256"] != before["sha256"]:
                body.update(status="prestart_cancelled",after=after,after_image=snap,game_action_performed=True)
                break
            need(after["state"] not in {"running","ended"}, "Cycle was not an unconfirmed pre-start")
            time.sleep(.6)
        else:
            raise RuntimeError("Did not return to idle cycle page; do not replay")
    except BaseException as exc:
        body.update(status="effect_unverified",reason=str(exc),do_not_retry=True)
    finally:
        save(marker,body)
    return body


def recheck_cycle_session(root, now, ident, review):
    """Bind a new process to independently reviewed active buffs and today's completed order."""
    from mumu_guest import proof, load
    from mumu_daily import binding, load_record
    from supervised_evidence import contained, need, sha, stamp

    need(review.get("same_account_reviewed") is True and review.get("order_progress") == "2/2"
         and review.get("drink") == "红枣茶" and review.get("meal") == "芝士烤土豆"
         and review.get("current_effects_reviewed") is True and review.get("study_disabled") is True,
         "Review both live effects, current 2/2 and excluded study on the same account")
    bound = binding("gf2")
    prior = load_record(root, "gf2", "targeted-study", now) or {}
    view = prior.get("after" if prior.get("status") == "verified" else "observation", {})
    old = view.get("guest_identity")
    need(old and ident and old.get("boot") and ident.get("boot") and old.get("pid") and ident.get("pid")
         and old != ident and {**old, "pid":ident["pid"], "boot":ident["boot"]} == ident,
         "Require a restarted process on the same configured guest")
    if old["boot"] != ident["boot"]:
        from gf2_reboot_review import verify_restart
        verify_restart(root, now, old, ident, prior, review)
    else:
        need("restart" not in review, "Unexpected cross-boot review")
    require_cycle_preparation(root, now, old)
    require_targeted_study(root, now, old)
    proofs = {}
    last = stamp(view["at"])
    for role in ("orders", "effects", "queue"):
        path = contained(root, review["probes"][role])
        need(path.is_relative_to(contained(root, "evidence/guest")) and path.suffix == ".json"
             and path.stat().st_size <= 65536, "Use original guest receipts")
        captured = stamp(load(path)["captured_at"])
        need(last < captured <= now and (now-captured).total_seconds() <= 300
             and cycle_game_day(captured) == cycle_game_day(now), "Recheck current cycle evidence")
        doc = proof(root, path, "gf2", bound, captured)
        if "restart" in review:
            need(doc["integrity_sha256"] == review["restart"]["digests"][role],
                 "Changed cycle view after restart review")
        need(stamp(doc["captured_at"]) == captured and doc["identity"] == ident
             and "navigation_anchor" not in doc, "Fresh full probes must identify the current game process")
        proofs[role] = {"path": path.relative_to(root).as_posix(), "sha256":sha(path.read_bytes()),
                        "frame": doc["frame"], "captured_at": captured.isoformat()}
        last = captured
    need(len({r["frame"]["sha256"] for r in proofs.values()}) == 3, "Duplicate session evidence")
    return {"reviewed_at": now.isoformat(), "original_study": prior["integrity_sha256"],
            "review": review, "evidence": proofs}


def run_scope(root, phase, ident, check, tasker, observe, utcnow, day, save, *, session_review=None):
    """Reserve an exact per-day write before posting it. Never replay a reserved phase."""
    path = journal_root(root)/day()/(phase+"-guarded.json")
    if phase == "cycle" and path.exists():
        from gf2_native import verified_prestart_cancellation
        if verified_prestart_cancellation(root, path, json.loads(path.read_text("utf8"))):
            path = path.with_name("cycle-guarded-retry.json")
    original_no_submit = None
    if phase == "dorm" and path.exists():
        from gf2_dorm_recovery import same_dorm_guest, verified_dorm_no_submission
        original = json.loads(path.read_text("utf8"))
        if verified_dorm_no_submission(root, path, original):
            from supervised_evidence import need, sha
            need(same_dorm_guest(original["guest"], ident),
                 "Dorm retry must use the original configured official guest")
            sidecar = path.with_name("dorm-no-submit.json")
            original_no_submit = {"path": sidecar.relative_to(root).as_posix(),
                                  "sha256": sha(sidecar.read_bytes())}
            path = path.with_name("dorm-confirmed-no-input-retry.json")
    if path.exists():
        prior = json.loads(path.read_text("utf-8"))
        return {"status":"already_reserved_no_replay","prior_status":prior["status"],
                "game_action_performed":False}
    rechecked = None
    if phase == "cycle":
        if session_review is None:
            require_cycle_preparation(root, utcnow(), ident)
            require_targeted_study(root, utcnow(), ident)
        else:
            rechecked = recheck_cycle_session(root, utcnow(), ident, session_review)
    before = observe(phase)
    if before["state"] != "ready":
        return {"status":"observed_only","facts":before,"game_action_performed":False}
    folder = path.parent / (path.stem+"-evidence")
    folder.mkdir(parents=True, exist_ok=True)

    def capture(label):
        check()
        file = folder/(label+".png")
        state = observe(phase,file)
        check()
        return state, {"path":file.relative_to(root).as_posix(),
                       "sha256":hashlib.sha256(file.read_bytes()).hexdigest(),
                       "captured_at":utcnow().isoformat()}

    before, frame = capture("before")
    if before["state"] != "ready":
        return {"status":"observed_only","facts":before,"game_action_performed":False}
    current_day = day()
    if path.parent.name != current_day:
        raise RuntimeError("GF2 game day changed")
    row = {"status":"reserved_no_replay","phase":phase,"game_day":current_day,
           "guest":ident,"source_commit":PINS["gf2"][2],"before":before,
           "before_image":frame,"daily_gate_updated":False,"game_action_performed":None}
    if rechecked is not None:
        row["rechecked_session"] = rechecked
    if original_no_submit is not None:
        row["original_no_submission"] = original_no_submit
    save(path,row,exclusive=True)
    try:
        def check_current():
            check()
            if day() != current_day:
                raise RuntimeError("GF2 game day changed during action")
        row["task_id"] = click_once(tasker,root,"DotGF2"+phase,WRITE_ANCHORS[phase],check_current)
        if phase == "cycle":
            monitor_cycle(capture,folder,row,current_day,day)
            return row
        target = "reward"
        # Do not click a generic confirm, skip an unrecognized modal, or reissue Start.
        interval = .55
        deadline = time.monotonic() + 18
        for index in range(60):
            facts, image = capture("result" if index == 0 else f"result-{index}")
            row.update(after=facts, after_image=image)
            if day() != current_day:
                raise RuntimeError("GF2 game day changed during action")
            if facts["state"] == target and image["sha256"] != frame["sha256"]:
                row.update(status="native_effect_verified",game_action_performed=True)
                break
            if facts["state"] == "modal" or time.monotonic() >= deadline:
                raise RuntimeError("Modal or timeout after submit; review the original session")
            time.sleep(interval)
        else:
            raise RuntimeError("No terminal evidence; do not replay")
    except BaseException as exc:
        status = ("cycle_monitor_deferred" if phase == "cycle" and
                  row.get("monitor_state") in {"running", "moving_in_cycle"} else "effect_unverified")
        row.update(status=status, reason=str(exc), do_not_retry=True)
    finally:
        save(path,row)
    return row



def resume_monitor(root, ident, check, observe, utcnow, day, save):
    """Observe an existing cycle after a monitor crash. Never posts Start."""
    from supervised_evidence import contained, need, seal, sha, stamp
    today=day()
    path=journal_root(root)/today/"cycle-guarded.json"
    if not path.is_file():
        raise RuntimeError("No original cycle to monitor")
    raw=path.read_bytes()
    original=json.loads(raw)
    need(seal(original)==original and original.get("phase")=="cycle" and
         original.get("game_day")==today and original.get("guest")==ident and
         original.get("status") in {"effect_unverified","cycle_monitor_deferred"} and
         type(original.get("task_id")) is int and original["task_id"]>0 and
         original.get("after",{}).get("state")=="running",
         "The original same-session cycle must be positively seen running")
    proof=original["after_image"]
    need(sha(contained(root,proof["path"]).read_bytes())==proof["sha256"] and
         stamp(proof["captured_at"])<=utcnow(),"Original running evidence changed")
    import uuid
    folder=path.parent/("cycle-resume-"+uuid.uuid4().hex)
    folder.mkdir()
    (folder/"original-receipt.json").write_bytes(raw)
    row=dict(original)
    def capture(label):
        check()
        file=folder/(label+".png")
        facts=observe("cycle",file)
        check()
        return facts,{"path":file.relative_to(root).as_posix(),"sha256":sha(file.read_bytes()),
                      "captured_at":utcnow().isoformat()}
    monitor_cycle(capture,folder,row,today,day)
    if row["status"]=="native_effect_verified":
        row.pop("reason",None)
        row.update(resume_original_sha256=sha(raw),do_not_retry=True)
    save(path,row)
    return row

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("plan","inspect","navigate","run","cancel-prestart","resume-monitor","recover-dorm-no-input"))
    p.add_argument("--profile", choices=(LEGACY,AUTONOMOUS))
    p.add_argument("--phase", choices=(*WRITE_ANCHORS,*NAV,*TEMPLATE_NAV,"cancel-prestart"), default="cycle")
    p.add_argument("--execute", action="store_true")
    p.add_argument("--frame", type=Path, help="Offline inspection of a captured runtime frame")
    p.add_argument("--session-review", type=Path, help="Same-boot review or verified guest restart review")
    p.add_argument("--workflow-output", action="store_true")
    p.add_argument("--reviewed-settings", action="store_true",
                   help="Authorize Start only after reviewing the current queue, stages and resource sources")
    args = p.parse_args(argv)
    if args.session_review and not (args.action == "run" and args.phase == "cycle"
                                    and args.execute and args.reviewed_settings and not args.frame):
        p.error("--session-review requires a reviewed cycle run")
    from gf2_locked import no_pending
    from mumu_guest import Guest, config, require_execution, stop, utcnow
    from project_paths import runtime_root
    from runner import game_lock
    from supervised_evidence import Blocked, need, save
    def day():
        return cycle_game_day(utcnow())
    try:
        root = runtime_root()
        if args.action == "recover-dorm-no-input":
            from gf2_dorm_recovery import recover_dorm_no_submission
            need(args.phase == "dorm" and args.frame is None and not args.reviewed_settings,
                 "Recover only the original dorm attempt without game input")
            path = journal_root(root)/day()/"dorm-guarded.json"
            if args.execute:
                with game_lock(root, "gf2"):
                    report = recover_dorm_no_submission(root, path, execute=True)
            else:
                report = recover_dorm_no_submission(root, path)
            print(json.dumps(report, ensure_ascii=False))
            return 0
        src = verify("gf2")
        upstream(src)
        if args.frame is not None:
            need(args.action == "inspect" and not args.execute and not args.reviewed_settings,
                 "--frame is only for read-only offline inspection")
            frame = args.frame.resolve(strict=True)
            need(frame.is_relative_to(root.resolve()) and frame.is_file()
                 and frame.suffix.lower() == ".png", "Expected a runtime PNG")
            _,_,_,observe = native_session(root,src,frame=frame,classifier=classify)
            report = {"phase":args.phase,"facts":observe(args.phase),"game_action_performed":False}
        elif args.action == "plan":
            need(not args.execute, "plan is read only")
            report = {**selected_profile(args.profile), "pinned_commit":PINS["gf2"][2],
                      "generic_confirm_disabled":True,"game_action_performed":False}
        else:
            mutating = args.action in {"navigate","run","cancel-prestart"}
            need(mutating == args.execute, "live action requires --execute")
            if args.action == "run":
                need(args.phase in WRITE_ANCHORS, "Unknown GF2 write scope")
                if args.phase == "cycle":
                    need(selected_profile(args.profile)["profile"] == AUTONOMOUS and args.reviewed_settings,
                         "Set the autonomous profile and review the current queue and spending before Start")
            validate_binding(src)
            guest = Guest(root,"gf2",config("gf2"))
            with game_lock(root, "gf2"):
                stop(root)
                if args.execute:
                    from workflow import observe_handoff
                    require_execution("gf2")
                    exception = (journal_root(root)/day()/"cycle-guarded.json"
                                 if args.action == "cancel-prestart" else None)
                    no_pending(root, prestart_candidate=exception)
                    handoff = observe_handoff("gf2")
                    need(handoff["status"] == "clear", "GF2 single-game handoff is not clear: " +
                         ", ".join(handoff.get("conflicts", ())))
                ident = guest.identity()
                def check():
                    stop(root)
                    need(guest.identity() == ident, "GF2 guest changed")
                controller,_,tasker,observe = native_session(root,src,guest,classifier=classify)
                if args.action == "run":
                    kwargs = {}
                    if args.session_review is not None:
                        need(0 < args.session_review.stat().st_size <= 16384, "Invalid session review")
                        kwargs["session_review"] = json.loads(args.session_review.read_text("utf-8-sig"))
                        need(isinstance(kwargs["session_review"], dict), "Expected a session review object")
                    report = run_scope(root,args.phase,ident,check,tasker,observe,utcnow,day,save,**kwargs)
                elif args.action == "resume-monitor":
                    need(args.phase == "cycle" and not args.reviewed_settings, "Resume only cycle observation")
                    require_execution("gf2")
                    report = resume_monitor(root,ident,check,observe,utcnow,day,save)
                elif args.action == "cancel-prestart":
                    need(args.phase == "cycle" and not args.reviewed_settings, "Cancel only the exact cycle warning")
                    def old_observe(frame):
                        _,_,_,offline = native_session(root,src,frame=frame,classifier=classify)
                        return offline("cancel-prestart")
                    report = cancel_prestart(root,ident,check,tasker,observe,old_observe,utcnow,day,save)
                else:
                    facts = observe(args.phase)
                    check()
                    report = {"phase":args.phase,"facts":facts,"game_action_performed":False}
                if args.action == "navigate":
                    recognition = None
                    target = TARGETS.get(args.phase)
                    if args.phase in TEMPLATE_NAV:
                        file, name = TEMPLATE_NAV[args.phase]
                        source = definition(src/file)[name]
                        if args.phase == "enter-mail":
                            need(facts["state"] == "ready" and source["recognition"] == "TemplateMatch" and source["template"] == ["公用按钮组件/邮件_主页.png","公用按钮组件/邮件_主页_2.png"], "Unexpected home mail template or page")
                            recognition = {k:source[k] for k in ("recognition","template","roi")}
                        else:
                            need(source["recognition"] == "TemplateMatch" and source["template"] == "活动层/逸趣导算.png", "Unexpected upstream navigation template")
                            recognition = {k:source[k] for k in ("recognition","template","green_mask","order_by")}
                    else:
                        need(args.phase in NAV and facts["state"]=="ready", "Exact navigation anchor was not verified")
                        if args.phase in ("open-smart-screen","open-smart-mail"):
                            from gf2_coverage import smart_icon
                            def icon():
                                return smart_icon(controller.cached_image[:,:,:3][:,:,::-1],
                                                  mail=args.phase=="open-smart-mail")
                            x,y=icon()
                            need(observe(args.phase)["state"]=="ready" and icon()==(x,y),"Smart screen changed")
                            target=[x-1,y-1,2,2]
                        elif args.phase.startswith("enter-dispatch-") or args.phase in ("enter-campaign","enter-periodic","enter-daily"):
                            need(observe(args.phase)["state"]=="ready", "Page changed before navigation")
                    report = {"phase":args.phase,"action_id":click_once(tasker,root,"DotGF2Navigation",NAV.get(args.phase,()),check,target=target,recognition=recognition),
                              "navigation_sent":True,"game_action_performed":False}
        print(("MAA_WORKFLOW_RESULT=" if args.workflow_output else "")+json.dumps(report,ensure_ascii=False))
        return 3 if report.get("status") in {"effect_unverified", "cycle_monitor_deferred"} else 0
    except (Blocked,OSError,ValueError,KeyError,RuntimeError,TypeError,AttributeError) as exc:
        print(("MAA_WORKFLOW_RESULT=" if args.workflow_output else "")+
              json.dumps({"status":"blocked","reason":str(exc),"game_action_performed":False},ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
