"""Pinned MaaGF2 CN recognition/action adapter; no coarse composite or LLM input."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import struct
import zlib
import sys
import time

from maa_source import PINS, definition, verify
import gf2_bonus

BASE = Path("assets/resource/base/pipeline/public")
ROOT_NODES = {
    "mail": ("PrepareDailyTasks/getNewEmails.json", ("claimAllEmails", "closeClaimAllEmailsPopup")),
    "dispatch": ("PublicAreaDailyTasks/dispatchCenter.json", ("DispatchCenter-dispatchFinishReward", "DispatchCenter-dispatchAgain")),
    "dispatch-production": ("PublicAreaDailyTasks/schedulingGains.json", ("DispatchCenter-collectResourceProduction",)),
    "daily-rewards": ("ClaimRewardTasks/commission.json", ("claimDailyActiveCommissionReward", "closeCommissionRewardResultPage")),
    "watering": ("活动层/planting.json", ("Planting-ClickWater",)),
}
READ_ONLY = ("dispatch-weekly", "dispatch-stored-puzzle", "tea", "cooking", "shop", "squad", "event-material", "breakthrough")
ALL_PHASES = (*ROOT_NODES, *READ_ONLY, *gf2_bonus.PHASES, "conquest-turn")
MANUAL_LEDGER = {
    "dispatch": ("dispatch-collect", "dispatch-redispatch"),
    "dispatch-production": ("dispatch-production",),
    "daily-rewards": ("daily-rewards",),
    "watering": ("watering",),
    "mail": (),
}

MAIL = ([840,15,270,72], "^邮件$")
MAIL_BUTTON = ([189,625,185,95], "^领取全部$")
ORDERS = ([501,15,222,71], "^每日订单$")
ORDERS_TITLE = ([19,95,245,94], "^日活跃度报酬$")
ALL_CLAIMED = ([30,276,333,56], "^已全部领取$")
DAILY_CLAIM = ([30,276,333,56], "^领取全部$")
POINTS = ([172,151,185,60], r"^[0-9]{1,3}\s*/\s*80$")
AT_DAILY_GOAL = (POINTS[0], r"^(?:[89][0-9]|[1-9][0-9]{2})\s*/\s*80$")
DISPATCH = ([408,639,289,81], "^调度考核$")
# The pinned action graph inherits 键领取 -> 一键领取; native OCR
# may duplicate the leading 一 even when the raw button is correct.
DISPATCH_ALL = ([1030,530,168,54], r"^一{1,2}键领取$")
DISPATCH_CELL = [197,135,891,457]
DISPATCH_TIMER = r"^(?:[0-9]{1,2}\s*小时\s*)?[0-9]{1,2}\s*分(?:钟)?$"
DISPATCH_AGAIN = ([689,594,327,85], "^再次派遣$")
DISPATCH_RESULT = ([468,30,334,100], "^派遣完成$")
PRODUCTION_TAB = ([61,166,180,80], "^资源生产$")
PRODUCTION_HEADER = ([660,61,300,80], "^当前生产.+$")
PRODUCTION_CLAIM = ([813,589,340,76], "^收取$")
PRODUCTION_STOCK = ([1004,521,170,55], r"^[0-9]{1,3}\s*/\s*[0-9]{1,3}$")
WATER_STAGE = ([890,270,145,45], "^生长阶段$")
WATER_DAY = ([890,232,145,46], "^栽培天数$")
WATER_CLICK = ([930,454,84,46], "^浇灌$")
WATER_AVAILABLE = ([935,522,70,47], r"^0\s*/\s*1$")
WATER_DONE = ([935,522,70,47], r"^1\s*/\s*1$")
WATER_MATURE = ([1163,266,100,51], "^盛放$")
OVERLAY = ([447,55,386,98], "^获得(?:道具|奖励)$")
CLOSE = ([498,552,295,142], "^点击空白(?:处)?关闭$")
NO_MAIL = ([255,252,738,206], "^无可领取物品$")

MAIL_UNAVAILABLE = ([372,309,532,73], r"^无可领取物品或有道具库存达到上限[。！]?$")

def ocr(anchor):
    roi, expression = anchor
    return {"recognition":"OCR","roi":roi,"expected":[expression]}


def and_node(anchors, **kwargs):
    return {"recognition":"And","all_of":[ocr(anchor) for anchor in anchors],**kwargs}


def pipeline(source, phase):
    """Derived only from individually audited upstream Click nodes."""
    name, names = ROOT_NODES[phase]
    rows = definition(source / BASE / name)
    original = {node:rows[node] for node in names}
    if any(data.get("action") not in ("Click", {"type":"Click"}) for data in original.values()):
        raise ValueError("Pinned GF2 click node changed")
    limits = {
        "mail":[(MAIL,MAIL_BUTTON)],
        "dispatch":[(DISPATCH,DISPATCH_ALL),(DISPATCH_RESULT,DISPATCH_AGAIN)],
        "dispatch-production":[(PRODUCTION_TAB,PRODUCTION_HEADER,PRODUCTION_CLAIM)],
        "daily-rewards":[(ORDERS,ORDERS_TITLE,AT_DAILY_GOAL,DAILY_CLAIM)],
        "watering":[(WATER_STAGE,WATER_DAY,WATER_AVAILABLE,WATER_CLICK)],
    }
    graph = {}
    for i, anchors in enumerate(limits[phase]):
        native = names[i]
        graph[native] = and_node(anchors, box_index=len(anchors)-1, enabled=True, action="Click",
            max_hit=1,on_error=[],next=[], timeout=3000)
        if phase == "watering":
            graph[native]["target"] = True
            graph[native]["target_offset"] = original[native]["target_offset"]
        graph["DotGF2Scope"+str(i)] = {"timeout":2500,"next":[native],"on_error":[]}
    if phase in ("daily-rewards","mail"):
        close = names[1]
        graph[close] = and_node((OVERLAY,CLOSE),box_index=1, enabled=True,
                                 action="Click",max_hit=1,on_error=[],next=[])
        graph["DotGF2CloseReward"] = {"timeout":2500,"next":[close],"on_error":[]}
    if phase in ("dispatch-production","watering"):
        graph["DotGF2CloseReward"] = and_node((OVERLAY,CLOSE),box_index=1,enabled=True,
                                             action="Click",max_hit=1,on_error=[],next=[])
    return graph


def classify(phase, scan):
    """Facts based on independent native OCR regions; missing states remain unknown."""
    def hits(anchor):
        return scan(*anchor)
    def yes(*anchors):
        return all(bool(hits(a)) for a in anchors)
    def ratio(anchor):
        values = hits(anchor)
        if len(values) == 1:
            parts = re.fullmatch(r"(\d+)\s*/\s*(\d+)", values[0])
            if parts:
                return tuple(map(int, parts.groups()))
        return None

    if phase=="dispatch":
        if yes(DISPATCH):
            timers = len(hits((DISPATCH_CELL,DISPATCH_TIMER)))
            ready = len(hits((DISPATCH_CELL,"^派遣完成$")))
            if timers == 5 and ready == 0 and not yes(DISPATCH_ALL):
                return {"state":"running","running":5}
            if ready == 5 and yes(DISPATCH_ALL) and timers == 0:
                return {"state":"ready","completed":5}
        if yes(DISPATCH_RESULT,DISPATCH_AGAIN):
            return {"state":"result","same_roster_redispatch_available":True}
    if phase=="mail":
        if yes(OVERLAY,CLOSE):
            return {"state":"reward"}
        if yes(MAIL,MAIL_BUTTON,MAIL_UNAVAILABLE):
            return {"state":"unavailable_or_capacity"}
        if yes(MAIL,NO_MAIL):
            return {"state":"empty"}
        if yes(MAIL,MAIL_BUTTON):
            return {"state":"ready"}
    if phase=="daily-rewards":
        if yes(OVERLAY,CLOSE):
            return {"state":"reward"}
        if yes(ORDERS,ORDERS_TITLE):
            points = ratio(POINTS)
            if points and points[1]==80 and points[0]>=80:
                if yes(ALL_CLAIMED):
                    return {"state":"claimed","activity":points[0],"goal":80,"claimed_tiers":[20,40,60,80]}
                if yes(DAILY_CLAIM):
                    return {"state":"ready","activity":points[0],"goal":80}
    if phase=="dispatch-production":
        if yes(OVERLAY,CLOSE):
            return {"state":"reward"}
        if yes(PRODUCTION_TAB,PRODUCTION_HEADER):
            stock=ratio(PRODUCTION_STOCK)
            if stock and stock[0]==0:
                return {"state":"empty","stock":0}
            if stock and 0<stock[0]<=stock[1] and yes(PRODUCTION_CLAIM):
                return {"state":"ready","stock":stock[0],"capacity":stock[1]}
    if phase=="watering" and yes(OVERLAY,CLOSE):
        return {"state":"reward"}
    if phase=="watering" and yes(WATER_STAGE,WATER_DAY):
        if yes(WATER_MATURE):
            return {"state":"mature"}
        if yes(WATER_DONE):
            return {"state":"watered"}
        if yes(WATER_AVAILABLE,WATER_CLICK):
            return {"state":"ready"}
    if phase in READ_ONLY:
        hints={
            "dispatch-weekly":[([16,467,396,146],r"^本周派遣次数.*$")],
            "dispatch-stored-puzzle":[([40,89,280,282],r"^情报储备$")],
            "tea":[([342,230,621,190],r"^是否确认制作.*红枣茶.*$"),([380,228,460,202],r"^今日剩余次数\s*1$")],
            "cooking":[([28,57,1230,629],r"^芝士烤土豆$"),([28,57,1230,629],r"^每日首次免费$")],
            "shop":[([7,8,1250,686],r"^(?:周周乐补给箱|每日补给箱)$"),([7,8,1250,686],r"^免费$")],
            "squad":[([7,8,1250,686],r"^(?:每日补给|要务补给).*$")],
            "event-material":[([7,8,1250,686],r"^KF[-－]1[-－]5.*$")],
            "breakthrough":[([7,8,1250,686],r"^人形突破.*$")],
        }
        return {"state":"inspection_only","hits":[hits(x) for x in hints[phase]],"authorized_to_click":False}
    return {"state":"unknown"}


def validate_binding(src):
    install = src/"install"
    if Path(sys.executable).resolve() != (install/"python/python.exe").resolve():
        raise RuntimeError("Use the Python included in the pinned GF2 source build")
    if definition(install/"interface.json")["version"] != PINS["gf2"][1]:
        raise RuntimeError("GF2 embedded runtime version mismatch")
    os.environ["MAAFW_BINARY_PATH"]=str(install/"maafw")
    from maa.library import Library
    if Path(Library.framework_libpath).resolve().parent != (install/"maafw").resolve():
        raise RuntimeError("GF2 loaded an unrecognized Maa framework library")
    return install


def poll(job, root, seconds):
    deadline=time.monotonic()+seconds
    while not job.done:
        if (root/"STOP").exists() or time.monotonic()>deadline:
            raise RuntimeError("STOP or native timeout")
        time.sleep(.06)
    if not job.succeeded:
        raise RuntimeError("MaaFramework task failed")


def native_session(root, src, guest=None, frame=None, *, controller=None, classifier=classify):
    install = validate_binding(src)
    from maa.controller import AdbController, CustomController
    from maa.define import MaaAdbInputMethodEnum as Input, MaaAdbScreencapMethodEnum as Capture
    from maa.pipeline import JOCR
    from maa.custom_action import CustomAction
    from maa.resource import Resource
    from maa.tasker import Tasker
    from maa.toolkit import Toolkit
    if not Toolkit.init_option(root/"cache/gf2-native"):
        raise RuntimeError("Could not initialize pinned Maa runtime")
    resource=Resource()
    poll(resource.post_bundle(src/"assets/resource/base"),root,60)
    def file_controller(path):
        # The release does not ship MaaDbgControlUnit. Decode with the pinned
        # library instead; this controller cannot connect to a guest or send input.
        from ctypes import POINTER, c_ubyte
        from maa.buffer import ImageBuffer
        from maa.define import MaaBool, MaaImageBufferHandle, MaaSize
        from maa.library import Library
        raw=path.read_bytes()
        if not 40 < len(raw) <= 10_000_000:
            raise ValueError("Offline image exceeds the supported size")
        decode=Library.framework().MaaImageBufferSetEncoded
        decode.restype=MaaBool
        decode.argtypes=[MaaImageBufferHandle,POINTER(c_ubyte),MaaSize]
        buffer=ImageBuffer()
        if not decode(buffer._handle,(c_ubyte*len(raw)).from_buffer_copy(raw),len(raw)):
            raise ValueError("Maa could not decode the fixture")
        pixels=buffer.get()
        if pixels is None or pixels.shape[1]*9!=pixels.shape[0]*16 or pixels.shape[1]>3840:
            raise ValueError("Fixture is not a supported 16:9 game frame")
        class FileOnly(CustomController):
            def connect(self): return True
            def request_uuid(self): return "DotGF2OfflineImage"
            def screencap(self): return pixels
            def click(self,*args): return False
            swipe = touch_down = touch_move = touch_up = click_key = key_down = key_up = click
            input_text = start_app = stop_app = click
        return FileOnly()
    ctl=controller if controller is not None else file_controller(frame) if frame else AdbController(
        guest.cfg["adb_path"], guest.cfg["serial"], Capture.Encode, Input.AdbShell,
        agent_path=install/"maafw/MaaAgentBinary")
    if not ctl.set_screenshot_target_short_side(720):
        raise RuntimeError('Maa could not select canonical screenshot scale')
    poll(ctl.post_connection(),root,30)
    tasker=Tasker()
    if not tasker.bind(resource,ctl) or not tasker.inited:
        raise RuntimeError("Maa resources and controller did not bind")
    current = []

    class Probe(CustomAction):
        def run(self, context, argv):
            phase=json.loads(argv.custom_action_param)["phase"]
            try:
                image=ctl.cached_image
                if image is None or image.shape[:2]!=(720,1280):
                    raise RuntimeError("Maa did not return a canonical 1280×720 frame")
                def scan(roi, expression):
                    hit=context.run_recognition_direct("OCR",JOCR(roi=tuple(roi),expected=[expression]),image)
                    if not hit:
                        return []
                    seen={}
                    for result in hit.filtered_results:
                        value=getattr(result,"text",None)
                        if value and re.fullmatch(expression,value):
                            seen[tuple(result.box)]=value
                    return list(seen.values())
                current.append(classifier(phase,scan))
            except Exception as exc:
                current.append(exc)
            return True

    if not resource.register_custom_action("DotGF2ReadOnly",Probe()):
        raise RuntimeError("Could not register the native OCR observation")
    def observe(phase, saved=None):
        current.clear()
        poll(ctl.post_screencap(),root,12)
        name="DotGF2ReadOnly"
        job=tasker.post_task(name,{name:{"action":"Custom","custom_action":name,"custom_action_param":{"phase":phase}}})
        try:
            poll(job,root,30)
        finally:
            if not job.done:
                tasker.post_stop().wait()
        if len(current)!=1:
            raise RuntimeError("No native OCR observation returned")
        if isinstance(current[0],Exception):
            raise current[0]
        if saved is not None:
            pixels=ctl.cached_image
            if pixels is None or pixels.shape[:2]!=(720,1280):
                raise RuntimeError("Canonical Maa evidence image not available")
            def chunk(kind,data):
                return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data))
            raw=b"".join(b"\x00"+row.tobytes() for row in pixels[:,:,:3][:,:,::-1])
            png=b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1280,720,8,2,0,0,0))
            png+=chunk(b"IDAT",zlib.compress(raw,3))+chunk(b"IEND",b"")
            saved.write_bytes(png)
        return current[0]

    return ctl, resource, tasker, observe


def journal_root(root):
    return root/"state"/"gf2-native"


def cycle_game_day(now=None):
    china = timezone(timedelta(hours=8))
    return ((now or datetime.now(timezone.utc)).astimezone(china)
            - timedelta(hours=5)).date().isoformat()


def phase_path(root, phase, now):
    """Preserve the 04:00 archive while binding activity chests to the 05:00 cycle."""
    from runner import game_day
    day = game_day(now)
    regular = journal_root(root)/day/(phase+".json")
    cycle = cycle_game_day(now)
    if phase!="daily-rewards" or day==cycle or regular.exists():
        return regular
    prior = journal_root(root)/cycle/regular.name
    if prior.exists():
        return prior
    return regular.with_name(f"daily-rewards-{cycle}.json")


def verified_prestart_cancellation(root, path, original):
    from supervised_evidence import seal, stamp, verify_record_evidence
    marker = path.with_name("cycle-prestart-cancel.json")
    if (path.name != "cycle-guarded.json" or not marker.is_file()
            or original.get("phase") != "cycle" or original.get("status") != "effect_unverified"
            or original.get("after", {}).get("state") != "modal"
            or original.get("game_day") != path.parent.name or seal(original) != original):
        return False
    row = json.loads(marker.read_text("utf8"))
    if (seal(row) != row or row.get("status") != "prestart_cancelled"
            or row.get("phase") != "cycle-prestart-cancel" or row.get("game_day") != path.parent.name
            or row.get("original_integrity") != original["integrity_sha256"]
            or row.get("guest") != original.get("guest") or row.get("after") != {"state":"ready"}
            or type(row.get("task_id")) is not int or row["task_id"] <= 0):
        return False
    before, after = row.get("before_image", {}), row.get("after_image", {})
    evidence_dir = path.parent/"cycle-prestart-cancel-evidence"
    if (not all((root/image.get("path", "")).parent == evidence_dir and
                re.fullmatch("[0-9a-f]{64}", image.get("sha256", "")) for image in (before, after))
            or before["sha256"] == after["sha256"]
            or not stamp(original["after_image"]["captured_at"]) < stamp(before["captured_at"]) < stamp(after["captured_at"])
            or cycle_game_day(stamp(after["captured_at"])) != path.parent.name):
        return False
    verify_record_evidence(root,original)
    verify_record_evidence(root,row)
    return True



def mail_reward_return(root, path, original, read_frame):
    """A completed reward and return releases other scopes; never certify an empty mailbox."""
    from supervised_evidence import need, save, seal, verify_record_evidence
    sidecar = path.with_name("mail-reward-return.json")
    if not sidecar.exists() and read_frame is None:
        return False
    day = path.parent.name
    need(path == journal_root(root) / day / "mail.json" and original == seal(original)
         and original["game_day"] == day and original["phase"] == "mail"
         and original["status"] == "effect_unverified" and original["do_not_retry"] is True
         and original["source_commit"] == PINS["gf2"][2] and original["game_action_performed"] is None
         and original["before"] == {"state":"ready"}, "Wrong mail reward scope")
    actions = [(task, name) for task, name in original["events"] if name != "DotGF2ReadOnly"]
    need(len(actions) == 4 and [name for _, name in actions] ==
         ["DotGF2Scope0", "claimAllEmails", "DotGF2CloseReward", "closeClaimAllEmailsPopup"]
         and actions[0][0] == actions[1][0] < actions[2][0] == actions[3][0],
         "Need one claim and one reward dismissal")
    verify_record_evidence(root, original)
    base = path.parent / "mail-evidence"
    before, reward, first, last = [base / name for name in ("before.png", "result1.png", "after2.png", "after3.png")]
    need(not base.is_symlink() and all(not f.is_symlink() and f.is_file() for f in (before, reward, first, last))
         and original["before_image"]["path"] == before.relative_to(root).as_posix()
         and original["result_image"]["path"] == reward.relative_to(root).as_posix()
         and first.read_bytes() == last.read_bytes()
         and len({original["before_image"]["sha256"], original["result_image"]["sha256"],
                  hashlib.sha256(last.read_bytes()).hexdigest()}) == 3, "Missing distinct reward and stable mailbox")
    def ref(f):
        return {"path":f.relative_to(root).as_posix(), "sha256":hashlib.sha256(f.read_bytes()).hexdigest()}
    row = {"status":"mail_reward_received_returned","game_day":day,"phase":"mail","no_repeat":True,
           "mailbox_empty_verified":False,"original":ref(path),"reward":ref(reward),"return_frames":[ref(first),ref(last)]}
    if sidecar.exists():
        need(json.loads(sidecar.read_text("utf8")) == seal(row), "Mailbox return evidence changed")
    else:
        need(read_frame(reward) == {"state":"reward"} and read_frame(last) == {"state":"ready"},
             "Need an actual reward followed by the mailbox")
        save(sidecar, row, exclusive=True)
    return row["status"]


def minute_rollover(before, toast, returned):
    """The CN expiry label alone advanced from 58 to 57 minutes during the click."""
    from PIL import Image, ImageChops
    import io
    from supervised_evidence import need
    labels = ("37d4e0d4df4ce30056cdd563514948b43be750d20cbc5e9e6f0f215c2765e857",
              "9d1539bb4661899f0a1e9d032b41eb6b97b57b58c6882f61dfb059c979a03aba")
    frames = []
    for data, label in zip((before,toast,returned), (labels[0],labels[1],labels[1])):
        with Image.open(io.BytesIO(data)) as frame:
            need(frame.size == (1280,720) and frame.mode == "RGB", "Unsupported mailbox frame")
            need(hashlib.sha256(frame.crop((1088,210,1192,240)).tobytes()).hexdigest()==label,
                 "Unexpected mail expiry label")
            frames.append(frame.copy())
    need(ImageChops.difference(frames[0],frames[2]).getbbox()==(1138,217,1150,234),
         "Mailbox changed outside expiry digit")
    box=ImageChops.difference(frames[1],frames[2]).getbbox()
    need(box and 330<=box[0]<box[2]<=950 and 260<=box[1]<box[3]<=430,
         "Unexpected change outside mail response")


def mail_resolution(root, path, original, *, read_toast=None):
    """Acknowledge an exact native no-claim response; no mailbox input or reward assumed."""
    from supervised_evidence import need, save, seal, verify_record_evidence
    if original.get("reason") == "Native post-state does not prove empty":
        return mail_reward_return(root, path, original, read_toast)
    sidecar = path.with_name("mail-unavailable-recovery.json")
    expected = journal_root(root)/path.parent.name/"mail.json"
    if path != expected or (not sidecar.is_file() and read_toast is None):
        return False
    need(seal(original)==original and
         (original.get("status"), original.get("phase"), original.get("game_day"),
          original.get("source_commit"), original.get("do_not_retry")) ==
         ("effect_unverified", "mail", path.parent.name, PINS["gf2"][2], True) and
         original.get("reason")=="Native post-state does not prove empty/reward" and
         original.get("game_action_performed") is None and
         original.get("before")=={"state":"ready"}, "Not an eligible mailbox response")
    events=original["events"]
    clicks=[event for event in events if event[1]=="claimAllEmails"]
    need(len(clicks)==1 and events[:2]==[[clicks[0][0],"DotGF2Scope0"],clicks[0]] and
         all(event[1]=="DotGF2ReadOnly" for event in events[2:]),
         "Exact one-click native mailbox trace required")
    base=path.parent/"mail-evidence"
    before, first, second, third = (base/n for n in ("before.png","result1.png","result2.png","result3.png"))
    need(not any(f.is_symlink() for f in (before,first,second,third)) and
         original["before_image"]["path"]==before.relative_to(root).as_posix(),
         "Original mailbox frame must be preserved")
    verify_record_evidence(root,original)
    before_data=before.read_bytes()
    returned, response = second.read_bytes(), first.read_bytes()
    need(returned==third.read_bytes() and response not in (before_data,returned),
         "Mailbox did not return to a stable frame")
    toast={"path":first.relative_to(root).as_posix(),"sha256":hashlib.sha256(response).hexdigest()}
    row={"status":"mail_unavailable_response_not_claimed","phase":"mail","game_day":path.parent.name,
         "original":{"path":path.relative_to(root).as_posix(),"sha256":hashlib.sha256(path.read_bytes()).hexdigest()},
         "toast":toast,"no_repeat":True,"reward_verified":False}
    if returned != before_data:
        row["expiry_58_to_57"] = hashlib.sha256(returned).hexdigest()
        if not sidecar.is_file():
            minute_rollover(before_data, response, returned)
    if sidecar.is_file():
        need(json.loads(sidecar.read_text("utf8"))==seal(row), "Mailbox recovery evidence changed")
    else:
        need(read_toast(first)=={"state":"unavailable_or_capacity"},
             "Exact in-game no-claim/stock-capacity toast not recognized")
        save(sidecar,row,exclusive=True)
    return row["status"]


def dispatch_no_input_trace(text, task_id):
    """Accept an entire native chain that failed before any real action."""
    notifications = []
    for line in text.splitlines():
        match = re.search(r"\[msg=([^]]+)\] \[details=(\{.*\})\]", line)
        if match:
            data = json.loads(match[2])
            if data.get("task_id") == task_id:
                notifications.append((match[1], data))
    terminal = [name for name, _ in notifications if name.startswith("Tasker.Task.")]
    if terminal != ["Tasker.Task.Starting", "Tasker.Task.Failed"]:
        return False
    starts = [row.get("name") for name,row in notifications if name == "Node.Action.Starting"]
    actions = [(row.get("name"), row.get("action_details", {}).get("action"))
               for name,row in notifications if name == "Node.Action.Succeeded"]
    return (starts == ["DotGF2Scope0"] and actions == [("DotGF2Scope0", "DoNothing")]
            and not any(name == "Node.Action.Failed" for name,_ in notifications)
            and any(name == "Node.Recognition.Failed" and row.get("name") ==
                    ROOT_NODES["dispatch"][1][0] for name,row in notifications))


def dispatch_no_input_resolution(root, path, original):
    """Keep the original failure while unblocking unrelated work."""
    from supervised_evidence import contained, need, seal, sha, verify_record_evidence
    sidecar = path.with_name("dispatch-no-submit.json")
    if not sidecar.is_file():
        return False
    row = json.loads(sidecar.read_text("utf8"))
    need(seal(row) == row and seal(original) == original and row.get("status") == "verified_no_submission"
         and row.get("original_sha256") == sha(path.read_bytes())
         and original.get("status") == "effect_unverified" and original.get("phase") == "dispatch"
         and original.get("source_commit") == PINS["gf2"][2] and original.get("do_not_retry") is True
         and original.get("reason") == "MaaFramework task failed",
         "Invalid dispatch recognition-only recovery")
    task_id = row["task_id"]
    need(type(task_id) is int and original.get("events") == [[task_id,"DotGF2Scope0"]],
         "Original dispatch receipt does not match the recognition-only trace")
    verify_record_evidence(root, original)
    trace = contained(root,row["trace"]["path"]).read_bytes()
    need(sha(trace) == row["trace"]["sha256"] and dispatch_no_input_trace(trace.decode("utf8"), task_id),
         "Dispatch native trace does not prove zero input")
    return True


def guard_pending(root, now=None, *, prestart_candidate=None):
    """Keep old cycle evidence without blocking a different daily cycle."""
    today = cycle_game_day(now)
    for path in journal_root(root).glob("*/*.json"):
        data=json.loads(path.read_text("utf8"))
        if data.get("status") in ("reserved_no_replay","effect_unverified","cycle_monitor_deferred"):
            if (path == prestart_candidate and path.name == "cycle-guarded.json"
                    and path.parent.name == today and data.get("status") == "effect_unverified"):
                # Only the exact cancellation command can request this exception; it verifies the original modal.
                continue
            if path.name == "dorm-guarded.json":
                from gf2_dorm_recovery import verified_dorm_no_submission
                if verified_dorm_no_submission(root, path, data):
                    continue
            if path.name == "mail.json" and mail_resolution(root,path,data):
                continue
            if data.get("phase")=="daily-rewards" and path.stem.startswith("daily-rewards"):
                from gf2_activity_level import resolution
                if resolution(root,path,data):
                    continue
            if path.name == "dispatch.json" and dispatch_no_input_resolution(root,path,data):
                continue
            if data.get("phase")=="drill-battle" and path.stem.startswith("drill-battle-"):
                from gf2_drill_review import resolution
                if resolution(root,path,data):
                    continue
            if verified_prestart_cancellation(root, path, data):
                continue
            if (path.name in {"cycle-guarded.json", "cycle-guarded-retry.json"}
                    and data.get("phase") == "cycle"
                    and data.get("status") == "effect_unverified"
                    and data.get("game_day") == path.parent.name
                    and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", path.parent.name)
                    and path.parent.name < today):
                # A new date has a separate reservation. This does not reconcile
                # the old submission or waive the live ready-state check.
                continue
            from supervised_evidence import Blocked
            raise Blocked("Unsettled GF2 native operation: "+path.parent.name+"/"+path.name)


def dispatch_history(before, result, after):
    """Recheck the five visible leaders, timed routes and their separate result panel."""
    from PIL import ImageStat
    from supervised_evidence import need
    for f in (before,result,after):
        f.reject_prompt()
    result.one("派遣完成",(462,30,840,140))
    result.one("再次派遣",(713,592,1034,692))
    for f in (before,after):
        f.one("调度考核",(406,601,682,699))
        f.one("同时可派遣5/5",(1013,459,1275,589))
    before.one("一{1,2}键领取",(1023,507,1215,598))
    need(not after.find("一{1,2}键领取|派遣完成"),"Dispatch actions still available")
    routes=(("前线支援",354,384),("紧急谈判",488,223),("遗迹探索",763,194),
            ("物资运输",692,429),("绝境评测",976,348))
    for name,x,y in routes:
        box=(x-24,y-21,x+24,y+21)
        portrait=before.image.crop(box)
        need(min(ImageStat.Stat(portrait).stddev)>12 and portrait.tobytes()==after.image.crop(box).tobytes(),
             "Check five unchanged dispatch leaders")
        for f in (before,after):
            f.one("!?"+name,(x-106,y-90,x+74,y-28),.85)
        status=(x-71,y+45,x+77,y+107)
        before.one("派遣完成",status)
        after.one(r"19小时5[89]分钟?",status)
    return dict(completed=5,running=5,unchanged_leaders=True)


def verified_scope(root, phase, now, binding):
    """Read a terminal native receipt as a separate observed scope, never a full day."""
    from mumu_guest import checked_png
    from project_paths import is_loopback_adb_serial
    from runner import game_day
    from supervised_evidence import contained, need, stamp

    root=Path(root).resolve()
    path=phase_path(root,phase,now)
    if phase not in ROOT_NODES or not path.is_file():
        return None
    data=json.loads(path.read_text("utf8"))
    if phase == "dispatch" and dispatch_no_input_resolution(root, path, data):
        path = path.with_name("dispatch-confirmed-no-input-retry.json")
        if not path.is_file():
            return None
        data=json.loads(path.read_text("utf8"))
    guest=data.get("guest",{})
    need(all(guest.get(k)==binding[k] for k in ("serial","vm_index"))
         and is_loopback_adb_serial(guest.get("serial",""))
         and guest.get("game")=="gf2" and guest.get("package")=="com.Sunborn.SnqxExilium"
         and type(guest.get("pid")) is int and guest["pid"]>0
         and re.fullmatch("[0-9a-f-]{36}",guest.get("boot",""))
         and all(guest.get(k,"").startswith(guest["package"]+"/") for k in ("focus","activity")),
         "Native proof belongs to a different guest")
    if phase == "mail" and data.get("status") == "effect_unverified":
        resolution = mail_resolution(root, path, data)
        if resolution:
            return {"phase":phase, "day":game_day(now), "status":resolution,
                    "receipt":path.relative_to(root).as_posix(), "no_repeat":True,
                    "facts":{"reward_verified":resolution == "mail_reward_received_returned",
                             "mailbox_empty_verified":False}}
    if phase=="daily-rewards" and data.get("status")=="effect_unverified":
        from gf2_activity_level import resolution
        checked=resolution(root,path,data)
        if checked:
            need(data["game_day"]==game_day(now) and data["activity_cycle"]==cycle_game_day(now),
                 "Previous activity cycle")
            return {"phase":phase,"day":game_day(now),"status":checked["status"],
                    "receipt":path.relative_to(root).as_posix(),"no_repeat":True,
                    "facts":{"state":"claimed","activity":checked["activity"],"goal":80,
                             "claimed_tiers":checked["claimed_tiers"]}}
    need((data.get("status"),data.get("phase"),data.get("game_day"),data.get("source_commit"),
          data.get("game_action_performed"))==("native_effect_verified",phase,game_day(now),PINS["gf2"][2],True),
         "No valid terminal GF2 native receipt")
    frames=[]
    dispatch_frames=[]
    for kind in ("before_image","result_image","after_image"):
        if kind=="result_image" and kind not in data:
            continue
        image=data[kind]
        f=contained(root,image["path"])
        need(f.is_relative_to(path.parent/(path.stem+"-evidence")) and f.suffix==".png",
             "Native evidence outside the exact phase journal")
        at=stamp(image["captured_at"])
        payload=f.read_bytes()
        need(game_day(at)==game_day(now) and at<=now and checked_png(payload)==[1280,720]
             and hashlib.sha256(payload).hexdigest()==image["sha256"],"Invalid or changed Maa evidence")
        frames.append((at,image["sha256"]))
        if phase=="dispatch":
            from daily_vision import Frame
            dispatch_frames.append(Frame(payload,"gf2",native_gf2=True))
    need(all(a[0]<b[0] and a[1]!=b[1] for a,b in zip(frames,frames[1:])), "Native evidence not distinct or chronologically ordered")
    nodes=ROOT_NODES[phase][1]
    events=data.get("events",[])
    names=[x[1] for x in events if isinstance(x,list) and len(x)==2 and type(x[0]) is int and x[0]>0 and x[1] in nodes]
    needed=[nodes[0]]+([nodes[1]] if len(nodes)>1 and (phase=="dispatch" or "result_image" in data) else [])
    after=data.get("after",{})
    if phase=="dispatch-production":
        need("result_image" in data and any(x[1]=="DotGF2CloseReward" for x in events),
             "Production reward close and resulting empty stock not proven")
    wanted={"dispatch":"running","daily-rewards":"claimed","mail":"empty",
            "dispatch-production":"empty","watering":"watered"}[phase]
    need(data.get("before",{}).get("state")=="ready" and after.get("state")==wanted and names==needed,
         "Maa callback or terminal visual evidence is incomplete")
    if phase=="watering" and "result_image" in data:
        need(any(x[1]=="DotGF2CloseReward" for x in events),
             "Watering reward close not proven")
    if phase=="daily-rewards":
        need(all(cycle_game_day(t)==cycle_game_day(now) for t,_ in frames),
             "Daily rewards belong to another 05:00 cycle")
        need(type(after.get("activity")) is int and after["activity"]>=80 and after.get("goal")==80
             and after.get("claimed_tiers")==[20,40,60,80],"Daily reward evidence incomplete")
    if phase=="dispatch":
        need(len(dispatch_frames)==3 and after.get("running")==data["before"].get("completed")==5
             and all(cycle_game_day(t)==cycle_game_day(now) for t,_ in frames),
             "Dispatch lacks a current result or five timers")
        after=dispatch_history(*dispatch_frames)
    return {"phase":phase,"facts":after,"status":"native_effect_verified",
            "day":game_day(now),"receipt":path.relative_to(root).as_posix()}


def run_native(root, phase, guest, src):
    from gf2_locked import no_pending
    from mumu_guest import stop, utcnow
    from mumu_daily import load_record
    from runner import game_lock, game_day
    from supervised_evidence import save
    from maa.context import ContextEventSink
    from maa.event_sink import NotificationType

    with game_lock(root, "gf2"):
        stop(root)
        opened = utcnow()
        path=phase_path(root,phase,opened)
        if phase == "dispatch" and path.is_file():
            if dispatch_no_input_resolution(root, path, json.loads(path.read_text("utf8"))):
                path = path.with_name("dispatch-confirmed-no-input-retry.json")
        if path.exists():
            prior=json.loads(path.read_text("utf8"))
            if prior.get("status")=="native_effect_verified":
                return {"status":"already_recorded","phase":phase,"game_action_performed":False}
            raise RuntimeError("Exact native phase already reserved; inspect original evidence without replay")
        no_pending(root)
        guard_pending(root)
        for item in MANUAL_LEDGER[phase]:
            old=load_record(root,"gf2",item,utcnow())
            if phase=="daily-rewards" and game_day(opened)!=cycle_game_day(opened):
                earlier = load_record(root,"gf2",item,opened-timedelta(hours=1))
                if earlier and earlier.get("status")!="observed_ineligible":
                    raise RuntimeError("Current activity cycle already has a manual receipt")
            if old and old.get("status") == "reviewed_no_submission" and phase == item == "dispatch-production":
                from gf2_no_input import check_no_input
                check_no_input(root, old["history"][0], utcnow())
            elif old and old.get("status") != "observed_ineligible":
                raise RuntimeError("Existing same-scope manually reviewed journal: "+item)
        ident=guest.identity()
        _, resource, tasker, observe=native_session(root,src,guest)
        graph=pipeline(src,phase)
        before=observe(phase)
        if guest.identity()!=ident:
            raise RuntimeError("GF2 guest changed during the native preflight")
        if before["state"]!="ready":
            return {"status":"observed_only","phase":phase,"game_action_performed":False,"facts":before,
                    "daily_gate_updated":False}
        path.parent.mkdir(parents=True,exist_ok=True)
        run=path.parent/(path.stem+"-evidence")
        run.mkdir(exist_ok=False)
        def recognized_frame(label):
            if guest.identity()!=ident:
                raise RuntimeError("GF2 guest changed in the native transaction")
            filename=run/(label+".png")
            facts=observe(phase,filename)
            at=utcnow()
            if guest.identity()!=ident:
                raise RuntimeError("GF2 guest changed while capturing Maa proof")
            return facts, {"path":filename.relative_to(root).as_posix(),
                           "sha256":hashlib.sha256(filename.read_bytes()).hexdigest(),"captured_at":at.isoformat()}
        before, before_shot=recognized_frame("before")
        if before["state"]!="ready":
            (run/"before.png").unlink()
            run.rmdir()
            return {"status":"observed_only","phase":phase,"game_action_performed":False,"facts":before,
                    "daily_gate_updated":False}
        record={"status":"reserved_no_replay","phase":phase,"game_day":game_day(),"source_commit":PINS["gf2"][2],
                "guest":ident,"before":before,"before_image":before_shot,"events":[],"daily_gate_updated":False}
        if phase=="daily-rewards":
            record["activity_cycle"]=cycle_game_day(opened)
            if phase_path(root,phase,utcnow())!=path:
                raise RuntimeError("Check order reset before submitting")
        save(path,record,exclusive=True)
        events=[]
        class Sink(ContextEventSink):
            def on_node_action(self, context, kind, detail):
                if kind==NotificationType.Succeeded:
                    events.append((detail.task_id,detail.name))
        sid=tasker.add_context_sink(Sink())
        def act(wrapper, expected):
            if (guest.identity()!=ident or game_day()!=record["game_day"]
                    or (phase=="daily-rewards" and cycle_game_day()!=record["activity_cycle"])):
                raise RuntimeError("GF2 guest or game date changed before a confirmation")
            job=tasker.post_task(wrapper,graph)
            try:
                poll(job,root,16)
            finally:
                if not job.done:
                    tasker.post_stop().wait()
            if events.count((job.job_id,expected))!=1:
                raise RuntimeError("Maa task did not report the exact guarded click")
        try:
            if sid is None:
                raise RuntimeError("Missing Maa callback recorder")
            node=ROOT_NODES[phase][1]
            def wait_state(states, label, attempts=3):
                for i in range(attempts):
                    facts, image=recognized_frame(label+str(i+1))
                    if facts["state"] in states:
                        return facts,image
                    time.sleep(.65)
                raise RuntimeError("Native post-state does not prove "+"/".join(sorted(states)))
            act("DotGF2Scope0",node[0])
            if phase=="dispatch":
                _, record["result_image"]=wait_state({"result"},"dispatch-result")
                act("DotGF2Scope1",node[1])
                after, after_image=wait_state({"running"},"after")
            elif phase in ("daily-rewards","mail"):
                accepted={"daily-rewards":{"claimed"},"mail":{"empty"}}[phase]
                after,after_image=wait_state(accepted|{"reward"},"result")
                if after["state"]=="reward":
                    record["result_image"]=after_image
                    act("DotGF2CloseReward",node[1])
                    after,after_image=wait_state(accepted,"after")
            elif phase=="dispatch-production":
                _, record["result_image"]=wait_state({"reward"},"production-reward")
                act("DotGF2CloseReward","DotGF2CloseReward")
                after,after_image=wait_state({"empty"},"after")
            else:
                after,after_image=wait_state({"watered","reward"},"watering-result")
                if after["state"]=="reward":
                    record["result_image"]=after_image
                    act("DotGF2CloseReward","DotGF2CloseReward")
                    after,after_image=wait_state({"watered"},"after")
            record.update(status="native_effect_verified",after=after,after_image=after_image,
                          game_action_performed=True)
        except BaseException as exc:
            record.update(status="effect_unverified",reason=str(exc),do_not_retry=True,game_action_performed=None)
        finally:
            if sid is not None:
                tasker.remove_context_sink(sid)
            record["events"]=events
            save(path,record)
        return record


def reviewed_mail_result(root, path, report, inspect_mail):
    from supervised_evidence import Blocked
    try:
        original = json.loads(path.read_text("utf8"))
        state = mail_resolution(root, path, original, read_toast=inspect_mail)
    except (Blocked, ValueError, KeyError, OSError, RuntimeError, TypeError) as error:
        return {**report, "reconciliation_error": str(error)}
    if state not in ("mail_reward_received_returned", "mail_unavailable_response_not_claimed"):
        return report
    return dict(status=state, phase="mail", original_status=original["status"], do_not_retry=True,
                game_action_performed=True, reward_verified=state=="mail_reward_received_returned",
                mailbox_empty_verified=False, daily_gate_updated=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("plan","inspect","run","reconcile-mail"))
    parser.add_argument("--phase",required=True,choices=ALL_PHASES)
    parser.add_argument("--probe-proof",help="Reviewed full guest frame for a single optional claim or boss sweep")
    parser.add_argument("--frame",type=Path)
    parser.add_argument("--execute",action="store_true")
    parser.add_argument("--workflow-output",action="store_true")
    args=parser.parse_args()
    from project_paths import runtime_root, require_execution
    from supervised_evidence import Blocked
    root=runtime_root()
    code=0
    try:
        src=verify("gf2")
        if args.phase in gf2_bonus.PHASES or args.phase=="conquest-turn":
            if args.action=="plan" and not args.execute:
                gf2_bonus.native_nodes(src)
                report=dict(status="plan",phase=args.phase,requires_private_opt_in=True,
                            probe_required=True,pinned_commit=PINS["gf2"][2],game_action_performed=False)
            elif args.action=="run" and args.execute and args.frame is None and args.probe_proof:
                from mumu_guest import Guest, config
                require_execution("gf2")
                validate_binding(src)
                guest=Guest(root,"gf2",config("gf2"))
                if args.phase=="conquest-turn":
                    report=gf2_bonus.conquest_turn(root,src,guest,args.probe_proof)
                else:
                    report=gf2_bonus.run(root,src,guest,args.phase,args.probe_proof)
                if report["status"] in ("effect_unverified","battle_failed"):
                    code=3
            else:
                raise ValueError("Use plan or run with --probe-proof and --execute. Offline replay uses daily_coverage.py")
        elif args.probe_proof:
            raise ValueError("Probe belongs to an optional phase only")
        elif args.action=="plan":
            report={"status":"plan","phase":args.phase,"pinned_commit":PINS["gf2"][2],
                    "executable":args.phase in ROOT_NODES,"manual_daily_completion_gate_preserved":True,
                    "pipeline":pipeline(src,args.phase) if args.phase in ROOT_NODES else None,
                    "game_action_performed":False}
        elif args.action=="inspect":
            if args.frame is None or args.execute:
                raise ValueError("Offline native inspection requires --frame and never --execute")
            bound=args.frame.resolve(strict=True)
            bound.relative_to(root.resolve(strict=True))
            if not bound.is_file() or bound.suffix.lower() not in {".png",".jpg",".jpeg"}:
                raise ValueError("Offline fixture must be an existing PNG/JPEG in the automation runtime")
            _, _, _, observe=native_session(root,src,frame=bound)
            report={"status":"native_observation","phase":args.phase,"facts":observe(args.phase),
                    "game_action_performed":False}
        elif args.action=="reconcile-mail":
            if args.phase!="mail" or args.frame or not args.execute:
                raise ValueError("Reconcile the original mail journal only; explicit --execute writes local evidence")
            from runner import game_lock, game_day
            from mumu_guest import stop
            require_execution("gf2")
            with game_lock(root, "gf2"):
                stop(root)
                path=journal_root(root)/game_day()/"mail.json"
                def observed(frame):
                    _, _, _, observe=native_session(root,src,frame=frame)
                    return observe("mail")
                resolution = mail_resolution(root,path,json.loads(path.read_text("utf8")),read_toast=observed)
                if not resolution:
                    raise ValueError("No eligible mail resolution")
            report={"status":resolution,"game_action_performed":False}
        else:
            if not args.execute or args.frame or args.phase not in ROOT_NODES:
                raise ValueError("Live native action requires explicit --execute and a supported phase; no replay image")
            from mumu_guest import Guest, config
            require_execution("gf2")
            # Delay framework import until the exact pinned library identity has been checked.
            validate_binding(src)
            report=run_native(root,args.phase,Guest(root,"gf2",config("gf2")),src)
            if args.phase == "mail" and report.get("status") == "effect_unverified":
                # Re-read original images only. Never issue a second claim to test for emptiness.
                from runner import game_lock
                from mumu_guest import stop
                with game_lock(root, "gf2"):
                    stop(root)
                    path = journal_root(root) / report["game_day"] / "mail.json"
                    def inspect_mail(frame):
                        return native_session(root, src, frame=frame)[-1]("mail")
                    report = reviewed_mail_result(root, path, report, inspect_mail)
            if report.get("status")=="effect_unverified":
                code=3
    except (Blocked,OSError,ValueError,TypeError,KeyError,RuntimeError,AttributeError,ImportError,subprocess.SubprocessError) as exc:
        report={"status":"blocked","reason":str(exc),"game_action_performed":False}
        code=2
    print(("MAA_WORKFLOW_RESULT=" if args.workflow_output else "") + json.dumps(report,ensure_ascii=False))
    return code


if __name__=="__main__":
    raise SystemExit(main())
