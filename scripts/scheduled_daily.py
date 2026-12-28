"""Coordinate the supervised daily batch, including the two dedicated cloud clients."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import launch_memory
from ark_rerun import rerun_plan
from scheduled_review import AZUR_SUPPLIES, inspect_game, overview
from game_report import HEADER, report, review_rows
import ark_events
from project_paths import PROJECT, config_path, runtime_root
from runner import TZ, atomic_json, exclusive_lock, game_day

ORDER = launch_memory.GAMES
ROUTES = (("mumu", 0), ("mumu", 1), ("cloudweb", None), ("cloudshell", None))
PLAN = {
    "arknights": "python scripts/mumu_daily.py plan --game arknights",
    "gf2": "python scripts/workflow.py plan --game gf2 --gf2-profile autonomous",
    "endfield": "python scripts/workflow.py plan --game endfield",
    "azur": "python scripts/azur_workflow.py plan",
}
MANUAL_CHECKLIST = {
    "arknights": (
        "公招聘用先核四槽。只从已复核的公招页用 --stage recruit --page-probe 交接。已失败时按 docs/MUMU-DAILY.md 复核导航日志，禁止盲重跑。",
        "公招补槽单列四槽计时和许可变化。只用免费刷新，不加急、不动计时和六星槽。",
        "基建核对换班、收取、订单和无人机。已提交的只复核，新增待办另列。残留提醒须核对具体来源，不凭数字重跑基建。",
        "首批代理前查本机当日活动说明和 weekly_review，逐批核对下一次 05:00 前过期的理智药。未看清倒计时不使用。无代理时在收尾核查。各活动逐页记录已领、已售罄、余额不足、未开放或待授权，单列未核实项。",
        "会客室单查 1–7 号，缺号列明，齐全才开交流并验收倒计时，不送不丢。",
        "信用直达不会访问好友。先按 friend-visit 单独预约，mumu_guest.py ark-friend-step --friend-stage 依次用 friends 打开名片、list 打开好友列表、visit 仅拜访已有好友一次。前两步只导航。每步复核新图，提交不明不重放，禁用合并 Mall 补访。",
        "信用领取和信用购物分别核对已领取状态、余额变化和新增售罄商品。已提交不重复购物。",
        "领奖放在好友、信用购物和作战之后。首次 final-awards 从已复核的日常任务页用 --page-probe 进入。已有提交不重跑。分别验收免费邮件、日常和周常，未解锁档单列。若仍缺进度，先核对免费目标，不补体、不强化、不花源石。"),
    "gf2": ("先核免费饮品和餐品。优先定向精研 2 次，每次 30 点。按每日订单只补缺次，见 2/2 再开自主循环。核对标准同调次数，禁自动补体。",
            "定向精研先核自主训练保存的关卡和配件效果。默认跳转未解锁自律不等于原配置不可用。余额自然恢复且确认未提交时按 docs/GF2-AUTONOMOUS.md 的 refresh-study 复核。已提交后出现升级 +30，核实奖励、体力和订单 2/2 后用 reconcile-study 补验，不重刷。同一模拟器重登后按 --session-review 复核三张新图。",
            "红枣茶用原预约和同一确认框核实免费次数。仅点击前被拒、已取消且原证据完整时按 docs/MUMU-EVIDENCE.md 的 review-cancelled-tea 复核，不能标为已喝。未决输入不重放。",
            "查看 ledger_review.garden。启用后在烹调后从浇水订单前往培养页，核对账号和全帧，执行 garden-daily，成熟先收后换免费品种，再浇水并领单项。原记录待核时不重放，严禁铲除或购买。完成全部授权项后按 close_when_idle 关闭闲置游戏及专用实例并核实退出。",
            "浇水订单用 commission-rest-rewards 和 source-free-claim 核对同一行任务、1/1 和领取按钮。rest-room-order 仅用于休息室。用 echo-plan-signin 核实回响计划当日签到，另查周周乐和派遣各周档，已有领取记录仅复核，不能用战前补给或循环结算替代。",
            "战前补给按 docs/MUMU-EVIDENCE.md 绑定 slot 和 confirm_xy，点击前拒绝按 recover-prewar 复核，提交不明不重试。邮件到账但未清空按 reconcile-mail 复核。",
            "确认循环结束并核对奖励后复读体力。够一场时用已授权的最高可自律突破关消耗余量，不补体，不重放已提交的批次。",
            "收尾记录每日目标完成数和总数。体力非零时记录下一场最低消耗和报价证据。活跃领满不能代替逐项核对。",
            "班组每日要务 III 或 V 原队 5/5 仅免费开战一次，依次保存通关、掉落和已完成页，返回每日订单领对应单项，再核对班组补给。",
            "已授权一键领邮件时，从首页智能导航光屏点信封，核实邮件页后执行 native-mail。无可领或库存满保留提示，禁止再次点领取。周周乐仅核对当周免费及限购，核对售罄、奖励和余额。",
            "调度室产出下箭头会直接收取。检查免费箱、浇水单项、宿舍逸趣。按计划 supervised_review 逐页核对签到、当期任务、首通、专用券、活动兑换及日周月限购。旧活动 KF-1-5 已归档。",
            "开循环前预留活动及订单缺额。先核对短效缓存密钥期限、体力空间和可用关卡。仅经授权使用临期密钥，不动永久密钥、晶条或付费资源。",),
    "endfield": ("登录后用 workflow.py step --game endfield --step regional-tickets --mode execute --home-evidence <当前帧> 核对四号谷地与武陵余额、上限和溢出。",
                 "先按地区留存尾款凭证。五仓在空箱页用 inspect-cargo 复核长按详情与释放后的空箱状态，再逐单走原监督账本，按预约、报价和白色快速转交分别验收，不重装已有报价。",
                 "分别核对两区弹性卖出 AutoSell 和弹性买入 AutoStockpile 的价格、数量、余额差。两区分别记录恢复量和剩余额度，预计溢出要列明。谷地人文物产按本机授权范围逐项核库存、余额与到账，记录未购数量。默认独立入口仅精确 -80%。",
                 "两区回收和两处环境监测单独验收。监测每处核三张卡。单项终止后继续检查独立项目，最后执行 regional-audit。"),
    "azur": ("开场调用 azur_workflow.py daily --stage weapon-dungeon。蓝原无窗口且预检通过时加 --start，锁屏或断开时仍须核验原会话和实时画面。严格 >200，只打当天武备获取目标，确认选中第五级后自动战斗，手动三倍仅领一次。单列奇波因子突变。",
             "每天执行 home-shop，从栗栗花小铺首行扫到末页，按现有家园币买尽所有可购种子；逐项报告包数、到账粒数、总价及未购原因。",
             "补种先看 daily --stage home-refill-seeds 预览的 refill_review。按游戏日核对采购与补种，历史未决原样保留，不能把历史记录当作今天已提交。当天未决或已验收不重按，未记录时按当天授权和实时仓库证据办理。",
             "独立核对三处家园收获和两条产线。家园补给按 daily --stage home-shop --stage home-refill-seeds --stage home-feed-bobo 执行，仅添加背包里已有的波波饼，不制作。分别验收全货架、种子仓库和奇波餐桌。作坊另用 daily --stage home-workshop --finish-activity；报告灵角摆饰当日排产数量、缺口及日周活跃五档。",
             "核对种植顺序、免费礼包和旅记。磨坊和工作室已排产的单据不能重复下单，单列入库。日活 80 且只差末档时按 docs/AZUR.md 复查免费奇波定位训练和参与任务，结束后用 --activity-only-recovery 核日周五档。禁止耗券、改队或重赛。",
             "大地图找奇波蛋：手动巡查，独立记录已查区域、未覆盖区域和确认拾取数。",
             "按该批次的授权收尾。只关窗用 close-idle --game azur --window-only；含落点与难度的日常用 return-morphole 并验收后关窗。"),
}
CLOSE = {
    "arknights": "Review the configured Arknights guest, pending submissions and workers; use its verified close path (finish-game.ps1 for a complete receipt) and stop only reviewed idle MuMu #0.",
    "gf2": "Review a fresh guest frame; use gf2_locked.py close-guest with valid probe proof and, if incomplete, an authorized partial reason.",
    "endfield": "Use the existing reviewed CloudWeb close step (workflow.py plan --game endfield); never interrupt MaaEnd or a pending submission.",
    "azur": "For a window-only handoff use close-idle --game azur --window-only with a reviewed idle frame. When the daily return is authorized, verify return-morphole before closing."
}
HOST = {
    "endfield": "endfield", "maaend-cloud": "endfield", "go-service": "endfield",
    "cpp-algo": "endfield", "azp-cloud": "azur", "maaend": "endfield",
    "maa": "arknights", "managed-worker": "worker",
}
CLOUD_PROCESS = {"endfield": "maaend-cloud", "azur": "azp-cloud"}
OBSERVATION_ERRORS = (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError,
                      ImportError, subprocess.SubprocessError)


def options():
    data = json.loads(config_path("scheduled-daily.json").read_text(encoding="utf-8-sig"))
    games = data["games"]
    if (data["schema"] != 1 or data["schedule"] != "05:00 Asia/Shanghai" or tuple(g["game"] for g in games) != ORDER
            or tuple((g["transport"], g.get("instance")) for g in games) != ROUTES
            or any(not isinstance(g.get("label"), str) or not g["label"].strip()
                   for g in games)
            or type(data["max_attempts"]) is not int or not 1 <= data["max_attempts"] <= 3):
        raise ValueError("Scheduled policy does not match the four dedicated transports or retry limit")
    return data


def inventories():
    """Observe host processes without requiring a window station or desktop shell."""
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    guard = str(PROJECT / "scripts/game-worker-guard.ps1").replace("'", "''")
    root = str(runtime_root()).replace("'", "''")
    query = fr"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new()
. '{guard}'
$names=@('endfield','maaend-cloud','go-service','cpp-algo','azp-cloud','maaend','maa')
$hits=@(foreach($p in Get-Process) {{
  $name=$p.ProcessName.ToLowerInvariant()
  if($name -in $names) {{ @{{name=$name;pid=$p.Id;session=$p.SessionId}} }}
}})
$projectScripts=Split-Path -Parent '{guard}'
foreach($p in Get-CimInstance Win32_Process) {{
  if($p.Name -notmatch '^python(w)?\.exe$') {{ continue }}
  $cmd=$p.CommandLine
  $extended=$cmd -match '(?i)(?:[\\/]|\s)(?:azp|azur_[\w]+|endfield_cloud[\w]*|gf2_[\w]+|mumu_guest|workflow|mumu_daily)\.py(?:"|\s)' -and $cmd -match '(?:^|\s)--execute(?:\s|$)'
  $standard=(Test-DailyGameWorker -ProcessName $p.Name -CommandLine $cmd -ProjectRoot $projectScripts) -or (Test-DailyGameWorker -ProcessName $p.Name -CommandLine $cmd -ProjectRoot '{root}')
  if($extended -or $standard) {{ $hits+=@{{name='managed-worker';pid=$p.ProcessId;session=$p.SessionId}} }}
}}
ConvertTo-Json -InputObject $hits -Compress
"""
    # Transmit UTF-8 JSON from the Windows inventory.
    raw = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", query],
                         capture_output=True, text=True, encoding="utf-8", check=True, timeout=25)
    data = json.loads(raw.stdout)
    if not isinstance(data, list) or any(
            r.get("name") not in HOST or type(r.get("pid")) is not int
            or type(r.get("session")) is not int for r in data):
        raise ValueError("Unexpected desktop inventory")
    return [{**row, "game": HOST[row["name"]]} for row in data]


def guest_inventory(game, *, check_adb=False):
    from gf2_locked import vm_info
    from mumu_guest import Guest, config
    index = ROUTES[ORDER.index(game)][1]
    cfg = config(game)
    if cfg["vm_index"] != index:
        raise ValueError("Configured MuMu guest no longer matches scheduled instance")
    guest = Guest(runtime_root(), game, cfg)
    vm = vm_info(guest)
    if vm["is_android_started"] and (not vm["is_process_started"] or
            f'{vm.get("adb_host_ip")}:{vm.get("adb_port")}' != cfg["serial"]):
        raise ValueError("MuMu Android and process state or serial disagree")
    if not vm["is_process_started"]:
        if check_adb:
            from gf2_locked import guest_host_session
            guest_host_session()
        return []
    if type(vm.get("pid")) is not int or vm["pid"] <= 0:
        raise ValueError("Missing dedicated MuMu process identity")
    running = False
    if check_adb:
        from gf2_locked import adb_processes, package_running
        if not vm["is_android_started"] or guest.adb("get-state").strip() != b"device":
            raise RuntimeError("The dedicated Android ADB connection is not ready")
        running = package_running(adb_processes(guest), guest.package)
    return [{"name": f"mumu-vm-{index}", "game": game, "vm_index": index, "pid": vm["pid"],
             "package_running": running if check_adb else None,
             "created_timestamp": vm["created_timestamp"], "serial": cfg["serial"]}]


def endfield_conflicts(rows, idle=None):
    from workflow import maaend_idle
    idle = idle or maaend_idle
    conflicts = []
    for row in rows:
        if row["game"] != "endfield" or row["name"] == "maaend-cloud":
            continue
        if row["name"] == "maaend":
            try:
                if idle(row["pid"]) is True:
                    continue
            except OBSERVATION_ERRORS:
                pass
        conflicts.append(row["name"])
    return sorted(set(conflicts))


def target_inventory(game, host, guests=guest_inventory):
    if game in ORDER[:2]:
        return guests(game)
    return [row for row in host if row["name"] == CLOUD_PROCESS[game]]


def check_cloud_launch():
    from workflow import active_wts_desktops, cloud_windows_sessions, windows_game_processes
    target, caller, shell = cloud_windows_sessions()
    if not shell or target in (0, 0xffffffff) or target != caller or not any(
            sid == caller for sid, _ in active_wts_desktops()):
        raise RuntimeError("An active user desktop is required to open a new cloud window")
    if windows_game_processes(target, shell, cloud=True)["ShellVisible"] is not True:
        raise RuntimeError("The active desktop shell is outside this process's window view")


def check_endfield_cloud_launch():
    check_background_cloud_launch()


def check_background_cloud_launch():
    """Check the caller's own desktop before a background CloudShell launch."""
    from gf2_locked import guest_host_session, process_session
    from project_paths import settings
    from workflow import active_wts_desktops, windows_game_processes, windows_sessions

    if settings().get("cloud_desktop") != "verified-rdp":
        check_cloud_launch()
        return

    def retained():
        console, caller, shell = windows_sessions()
        if caller in (0, 0xffffffff) or not shell:
            return None
        state = guest_host_session()
        if state == {"id": caller, "connection_state": 4, "state": "disconnected"}:
            if active_wts_desktops():
                return None
        elif state == {"id": caller, "connection_state": 0, "state": "locked"}:
            # WTS keeps a locked console or RDP session active, unlike a disconnected one.
            expected = [(caller, 0 if caller == console else 2)]
            if active_wts_desktops() != expected:
                raise RuntimeError("Cannot verify a single locked cloud desktop")
        else:
            return None
        if process_session(shell) != caller:
            return None
        return caller, shell, state["state"]

    desktop = retained()
    if desktop is None:
        check_cloud_launch()
        return
    caller, shell, _ = desktop
    # The inventory also verifies the desktop shell belongs to the current user.
    view = windows_game_processes(caller, shell, cloud=True)
    if (view["SessionId"] != caller or view["ShellVisible"] is not True
            or retained() != desktop):
        raise RuntimeError("The retained cloud desktop is not stable or its shell cannot be verified")


def route_ready(game, host, *, guests=None, launch=None, window=None):
    if game == "azur":
        from azur_cloud import check_input_pause
        from azur.state import stops
        check_input_pause(*stops(runtime_root()), allow_daily_under_exploration_pause=True)
    if game == "arknights" and any(row["name"] == "maa" for row in host):
        raise RuntimeError("Check the existing Arknights MAA assistant before running a second controller")
    if guests is None:
        from functools import partial
        guests = partial(guest_inventory, check_adb=True)
    if window is None:
        from scheduled_window_probe import check_window as window
    hits = target_inventory(game, host, guests)
    if game in CLOUD_PROCESS:
        if game == "endfield" and (conflicts := endfield_conflicts(host)):
            raise RuntimeError("Endfield already has a conflicting client or worker: " + ", ".join(conflicts))
        if not hits:
            (launch or check_background_cloud_launch)()
        elif len(hits) != 1 or not window(game, hits[0]["pid"]):
            raise RuntimeError("The dedicated cloud window has no verifiable current frame")
    return hits


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def local_file(root, value):
    path = (root / value).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Review/evidence must stay inside MAA_RUNTIME_ROOT")
    return path


def text_value(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 300 or "\n" in value or "\r" in value:
        raise ValueError("Report text must be a nonempty single line (maximum 300 characters)")
    return value.strip()


def facts(root, record, game, day, timestamp, max_attempts):
    if record["game"] != game or record["game_day"] != day or record["schema"] != 1:
        raise ValueError("Report identity/game day mismatch")
    reviewed = dt.datetime.fromisoformat(record["reviewed_at"])
    if reviewed.tzinfo is None or game_day(reviewed) != day or not 0 <= (timestamp - reviewed).total_seconds() <= 1800:
        raise ValueError("Review must be from the current game day and not older than 30 minutes")
    status, activity, stamina, attempts = (record[k] for k in ("status", "activity_rewards", "stamina", "attempts"))
    if status not in ("complete", "partial", "blocked") or type(attempts) is not int or not 1 <= attempts <= max_attempts:
        raise ValueError("Unknown outcome or attempt count")
    if status == "blocked" and attempts != max_attempts:
        raise ValueError("Blocked skip requires the configured attempt limit")
    actions = record["actions"]
    if not isinstance(actions, list) or len(actions) > 30:
        raise ValueError("Actions must be a list")
    actions = [text_value(line) for line in actions]
    progress = text_value(record["progress"])
    if activity["status"] not in ("claimed_all", "not_claimed_all", "unknown"):
        raise ValueError("Missing daily activity reward disposition")

    def proof(value):
        path = local_file(root, value)
        if path.suffix.lower() not in (".json", ".png") or not 0 < path.stat().st_size <= 20 * 1024 * 1024:
            raise ValueError("Evidence must be an existing local JSON or PNG artifact")
        changed = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc)
        if game_day(changed) != day or (changed - timestamp).total_seconds() > 5:
            raise ValueError("Evidence file is not from the current game day")
        raw = path.read_bytes()
        if path.suffix.lower() == ".json":
            if not isinstance(json.loads(raw.decode("utf-8-sig")), dict):
                raise ValueError("Evidence JSON must be an object")
        elif not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Evidence is not a PNG artifact")
        return {"path": path.relative_to(root).as_posix(), "sha256": hashlib.sha256(raw).hexdigest()}

    stable_activity = {"status": activity["status"], "detail": text_value(activity["detail"])}
    if activity["status"] != "unknown":
        stable_activity["evidence"] = proof(activity["evidence"])
    elif activity.get("evidence"):
        raise ValueError("Unknown reward status cannot be represented as verified")
    stamina_value = stamina["remaining"]
    if stamina_value is not None and (type(stamina_value) is not int or stamina_value < 0):
        raise ValueError("Stamina must be a nonnegative observed integer or null")
    capacity = stamina.get("max")
    if capacity is not None and (type(capacity) is not int or capacity < 1):
        raise ValueError("Stamina max must be a positive observed integer or null")
    if capacity is not None and stamina_value is None:
        raise ValueError("Report an observed capacity only with a matching stamina reading")
    stable_stamina = {"remaining": stamina_value, "max": capacity, "unit": text_value(stamina["unit"])}
    if stamina_value is not None:
        stable_stamina["evidence"] = proof(stamina["evidence"])
    elif stamina.get("evidence"):
        raise ValueError("Unknown stamina cannot be represented as verified")
    if status == "complete" and (activity["status"] != "claimed_all" or stamina_value is None or not actions):
        raise ValueError("Complete requires actions, observed stamina and claimed daily activity rewards")
    items = review_rows(record["checklist"]) if "checklist" in record else []
    completed = any(row[2] for row in items)
    progress_proof = proof(record["progress_evidence"]) if actions or completed or status != "blocked" else None
    stable = {"status": status, "attempts": attempts, "actions": actions, "progress": progress,
              "progress_evidence": progress_proof, "activity_rewards": stable_activity,
              "stamina": stable_stamina, "reviewed_at": reviewed.isoformat()}
    if items:
        stable["checklist"] = record["checklist"]
        if status == "complete" and any(row[3] for row in items):
            stable["status"] = "partial"
    if game in ("arknights", "gf2"):
        review = inspect_game(root, game, timestamp)
        gaps = []
        if review.get("input_blocked") or review.get("check_before_input"):
            gaps.append("存在未决或无法核验的原始回执")
        if game == "arknights":
            notice = ark_events.sanity_note(stamina_value, capacity)
            if notice:
                stable_stamina["notice"] = notice
        if game == "arknights" and not review.get("input_blocked"):
            from mumu_daily import load_record
            required = {"friend-visit": "好友访问"}
            plan = review["rerun"]
            events = review.get("event_review", [])
            if events:
                checked, missing = ark_events.review_pages(
                    events, record.get("event_pages"),
                    lambda value: ark_events.archived_page(root, value, timestamp))
                stable["event_pages"] = checked
                if missing:
                    gaps.append("活动页缺独立证据 " + "、".join(missing))
            if plan["status"] == "review_required":
                required["sanity-event-stage"] = plan["stage"]
            elif review.get("natural_sanity_fallback",{}).get("enabled"):
                chip=stable["chip_receipt"]=review["chip_receipt"]
                if chip["status"]!="drops_verified" and (chip["status"]!="unattempted"
                        or stamina_value is None or stamina_value>=36):
                    gaps.append("芯片组未见完整三星掉落记录，先核原账本")
            for key, label in required.items():
                if key in review["check_before_input"]:
                    continue
                row = load_record(root, game, key, timestamp) or {}
                if key == "sanity-event-stage":
                    before = row.get("before", {}).get("facts", {})
                    if (row.get("status") != "verified" or before.get("stage") != plan["stage"]
                            or before.get("scheduled_rerun") is not True):
                        gaps.append(label + " 本轮代理未核实")
                    elif plan.get("repeat_until_low"):
                        from ark_rerun import batch_summary
                        if not row.get("continuous") or not batch_summary(row)["exhausted"]:
                            gaps.append(label + " 仍需核实逐批结算和不足 21 的余额")
                elif row.get("status") not in {"verified", "observed_already_done"}:
                    gaps.append(label + "未核实")
        if gaps and (game == "arknights" or stable["status"] == "complete"):
            if stable["status"] == "complete":
                stable["status"] = "partial"
            stable["progress"] = "、".join(gaps) + "。" + progress
    if game == "gf2":
        orders = record.get("daily_orders")
        gaps = []
        if orders is None:
            gaps.append("每日目标数未核实")
        else:
            done, total = orders["completed"], orders["total"]
            if type(done) is not int or type(total) is not int or not 0 <= done <= total or total < 1:
                raise ValueError("Invalid GF2 daily order counts")
            stable["daily_orders"] = {"completed": done, "total": total, "evidence": proof(orders["evidence"])}
            if done < total:
                gaps.append(f"每日目标 {done}/{total}")
        if stamina_value:
            cost = stamina.get("next_cost")
            if cost is None:
                gaps.append("剩余体力能否再开一场未核实")
            elif type(cost) is not int or cost <= 0:
                raise ValueError("Invalid GF2 next stage cost")
            else:
                stable_stamina.update(next_cost=cost, cost_evidence=proof(stamina["cost_evidence"]))
                if stamina_value >= cost:
                    gaps.append(f"体力仍够自律，剩余 {stamina_value}，单次 {cost}")
        if gaps and stable["status"] == "complete":
            stable["status"] = "partial"
            stable["progress"] = "、".join(gaps) + "。" + progress
    if game == "azur":
        from azur.weapons import STAGE, LEGACY, checklist, legacy_spent
        ledger = root / "state" / "azur" / f"daily-{day}.json"
        azul = read(ledger) if ledger.is_file() else {}
        row = azul.get(STAGE, {})
        if not row and legacy_spent(azul.get(LEGACY, {})):
            row = {"reason": "legacy_claim", "mutation": "not_applicable"}
        if (row.get("status") == "verified" or row.get("mutation") in ("occurred", "not_occurred")
                or (row.get("reason") == "stamina_not_over_200" and row.get("evidence"))):
            receipt = Path(row["evidence"]) / "receipt.json"
            sealed = proof(receipt)
            if read(local_file(root, sealed["path"])) != {"task": STAGE, **row}:
                raise ValueError("Azur weapon result does not match its original receipt")
            stable["weapon_evidence"] = sealed
        weapon = stable["weapon_checklist"] = checklist(row, day)
        from azur.home_production import home_checklist, home_verified
        from azur.activity_status import activity_checks
        tracks = activity_checks(azul)
        stable["activity_checks"] = tracks
        day_track = tracks["daily-activity"]
        if day_track["status"] == "needs_recheck":
            stable["activity_rewards"] = {"status":"unknown","detail":"家园操作后尚未复核日活"}
        elif day_track["status"] in {"partial","unresolved"} and stable_activity["status"] == "claimed_all":
            stable["activity_rewards"] = {"status":"unknown","detail":"日活领取结果尚未逐档核清"}
        elif day_track["status"] == "checked" and "locked" in day_track["tiers"].values():
            stable["activity_rewards"] = {**stable_activity,"status":"not_claimed_all","detail":"当前可领已领，仍有锁定档位"}
        if stable["status"] == "complete" and (any(t["status"]!="checked" for t in tracks.values())
                                               or stable["activity_rewards"]["status"]!="claimed_all"):
            stable["status"] = "partial"
        stable["home_checklist"] = home_checklist(azul)
        stable["home_verified"] = home_verified(azul)
        for key, title in AZUR_SUPPLIES.items():
            outcome = azul.get(key, {}).get("status", "missing")
            stable["home_verified"][key] = outcome == "verified" or (
                key != "home-shop" and outcome == "nothing_available")
            label = {"verified": "已核实", "nothing_available": "无可用项", "missing": "缺少回执",
                     "pending": "提交待核实", "partial": "部分完成"}.get(outcome, "未核实")
            stable["home_checklist"][key] = f"{title}：{label}"
        if stable["status"] == "complete" and any(
                entry.get("status") in {"pending", "unknown"} for entry in azul.values()):
            stable["status"] = "partial"
            stable["progress"] = "尚有未决日常操作，保留原回执。" + progress
        if stable["status"] == "complete" and (weapon["mutation_open"] or not (weapon["verified"] or weapon["skipped"])
                                               or not all(stable["home_verified"].values())):
            stable["status"] = "partial"
    if game == "endfield":
        from endfield_cloud_audit import audit
        audited = audit(root, day)
        regional = audited["regional"]
        stable["daily_checks"] = audited["checks"]
        stable["regional_checks"] = regional["checks"]
        stable["ticket_balances"] = {
            key: row["display"] for key,row in regional["tickets"].items()
            if row["status"] == "verified"}
        if stable["status"] == "complete" and not audited["verified_complete"]:
            stable["status"] = "partial"
            stable["progress"] = "云端日常或地区回执未通过完整验收。" + progress
    return stable


def route_plan(game, hits, policy, day=None, now=None):
    from daily_coverage import plan as daily_checks
    result = {**policy["games"][ORDER.index(game)], "attempt_limit": policy["max_attempts"],
              "plan": PLAN[game], "close_route": CLOSE[game], "existing_client": hits}
    if game!="azur":
        result["supplemental_checks"]=daily_checks(game)
    if game == "azur":
        from azur.weapons import preview
        result.pop("character_experience", None)
        result["weapon_dungeon"] = preview(day)
        result["opening_command"] = ("python scripts/azur_workflow.py daily --stage weapon-dungeon"
                                     + ("" if hits else " --start"))
        result["opening_review"] = "核验武备回执或体力跳过回执，不能仅用收尾体力推断未开战"
        result["seed_command"]="azur_workflow.py daily --stage home-shop --stage home-refill-seeds --stage home-seed-priority"
        result["seed_inspection"]="azur_workflow.py daily --stage home-shop-review"
        result["window_cleanup"]="末阶段用 --close-window-only，或经核实后 close-idle --game azur --window-only。仅种子挂单时保留原单并从安全场景关窗。"
        result["seed_review"]="读取 ledger_review.seed_route。同日及跨日未决只冻结对应品种，pause_purchases 时跳过采购。只在双帧安全页面继续独立日常，未决不重放，未退出货架禁止入仓。"
    if game in MANUAL_CHECKLIST:
        result["manual_checklist"] = list(MANUAL_CHECKLIST[game])
    if game == "arknights":
        result["weekly_review"] = ark_events.weekly_checks(now)
        from ark_fallback import plan as fallback_plan
        fallback=result["natural_sanity_fallback"]=fallback_plan(now)
        events = result["event_review"] = ark_events.agenda(now)
        plan = result["rerun"] = rerun_plan(now)
        battle = "没有开放的已配置复刻关，跳过战斗，不换关。"
        if fallback["enabled"]:
            battle=f"活动空档按本周计划刷芯片组 {fallback['stage']}。用新鲜首页探针，按 36 理智一场，不吃药、不碎石。"
        if plan["status"] == "review_required":
            mode = ("逐批单独预约至不足 21 理智，下一批 prior_batch 使用上批已验收的 last_batch"
                    if plan.get("repeat_until_low") else "按实测上限原生代理一批")
            battle = ("未许之地复刻仅普通 UR-6 交叉航线，聚酸酯组。先看作战截止和代理资格，核对 21 理智/次及当前上限。"
                      f"按 docs/MUMU-EVIDENCE.md 预约 sanity-event-stage，scheduled_rerun=true，{mode}。"
                      "核实扣费和余额，遇异常或到期停刷，不换关、不补体。")
        lines = result["manual_checklist"]
        if events:
            lines[-1:-1] = [*ark_events.checklist(events), battle, "结算后复查新解锁活动奖励，任务和商店分别留图，再收日周奖励。"]
        else:
            lines.insert(0, battle)
    if game == "endfield":
        from endfield_daily_scope import enabled
        from endfield_daily import schedule
        result["native_pipeline"] = schedule(day or game_day(now))
        result["manual_checklist"].insert(0, "核准登录和窗口后，先运行 native_pipeline.command，从 regional-tickets 开始逐项验收。仅将剩余缺项交给 LLM，最后执行 native_pipeline.verify。")
        result["manual_checklist"].extend([
            "监测失败先读 acceptance 和原始六卡，已接且传送超时的室内作物、彩虹按 --resume-tracked 复核，不重接。只在原回执允许时继续独立信用任务。",
            "领取尾款后重读谷地券；只对超额部分按当场雅各布的遗产卡名、库存、单价和精确余额执行原授权。禁止使用昨天的格号。",
            "用 inspect --page weekly 查看每周事务。邮箱只核今天森空岛签到，按开关和授权用 signin-mail。五仓先逐仓核准，inspect-cargo --search-material 只验空箱材料，再读 quick-quote，白色转交独立核价。"])
        for option, instruction in (
                ("all_cultural", "谷地人文物产先折扣后原价。逐单核对报价、奖励、余额，原价和折扣分账。"),
                ("quick_transfer", "按 docs/ENDFIELD-DAILY-SIX.md 核对五仓 quick_quote。库存、材料或报价不明则跳过该仓，已发布只等尾款。"),
                ("outpost_trading", "先保留五仓材料。五仓全部发布后核两区余额和六据点额度，再用 outpost-trading 按高单价优先交易。")):
            if enabled(option):
                result["manual_checklist"].append(instruction)
        result["entry_review"] = ("只复用核实的 CloudWeb 窗口，查看 launch-status.json。排队仍有证据就等，"
                                  "进服另计时。认证失效或会话结束保留现场。用两区券页确认菜单响应。")
        result["manual_checklist"].extend([
            "使用 endfield_cloud.py acceptance 读取逐项证据和恢复候选。好友、监测、禁区待验时先用 verify-saved --step <原步骤> 预览。失败或未知不重放。",
            "按七日周表选择协议空间五级，单倍自然理智。结算画面变动时先看原回执，仅用 currency-check --weekly-plan 补验，不重复出击。",
            "信用先领后购。按原货位防重，同架同类分卡验收。重排须有唯一证据，不能只凭新格子购买。",
            "重建禁区用 exclusion-zone-rewards 检查维护奖励。区分实际到账、暂无奖励和未解锁，禁止提交建设物资。",
            "货仓逐仓审阅。数字和材料详情一致才预约，使用单材料数量调节，不点自动混装。只转交白色按钮，分开记录定金和尾款。",
            "帝江号各舱和快收分别核验。进舱前先确认已退出其它菜单。满仓、生产中与未开启分列，禁止擅自赠送或销毁。",
            "核对行动手册 100 活跃与五档领取。最后运行 daily-audit 和 regional-audit，未通过的单独报告。",
        ])
    if game == "gf2":
        from mumu_daily import route
        daily = route("gf2", now)
        result["supervised_review"] = daily["supervised_review"]
        result["manual_checklist"].append(
            "回响第8格留给本人，不预约；已有预约停在自选框时按 ledger_review.echo_recovery 核对取消及原行。"
            "自主循环结算后留存要务订单绿勾和班组已完成页，用 verify-duty 核对。邮箱无可领或容量提示须单列，禁止重试。")
        result["manual_checklist"].append(
            "查委托 → 周期订单及 ledger_review.event_review.periodic_review。先查可领档和临近重置项，"
            "分别核对峰值推定、首领常规和歧路、扩编与激化、逸趣导算。缺记录或已过期时先看游戏，不自动重打。")
        if daily["supervised_review"].get("mode_review"):
            result["manual_checklist"].append(
                "按 mode_review 复查拓界阶段和个人事务、燃力各项目和转播、英雄地图及独立挑战。"
                "只在授权范围内操作，未开放和失败分开列，详见 docs/GF2-ANNIVERSARY-MODES.md。")
        if daily["supervised_review"]["reward_checks"]:
            result["manual_checklist"].append(
                "按 ledger_review.event_review 的 before_cycle_review 查签到赠礼，循环后按 after_cycle_review "
                "先核任务积分再查宝箱。只读项只核实已领标记。缺项不代表未领，换日间隔暂停领奖。")
        batch = daily["opt_in_activity_scope"].get("reviewed_material_batch")
        if batch:
            result["reviewed_material_batch"] = batch
            if batch["scope"]["stage"].startswith("LF-1-5 "):
                result["manual_checklist"].append(
                    "天命终轨仅在授权后核对 LF-1-5 三星、自律次数和枷锁券消耗。只用已有券，"
                    "核对奖励、余券和体力。仅经授权和原生未点击复核后使用 recover-lf。")
    return result


def step(args, root, policy, *, observe=inventories, ready=route_ready, targets=target_inventory,
         clock=None, expected_day=None, cleanup=None):
    if not os.environ.get("MAA_RUNTIME_ROOT"):
        raise ValueError("Set an explicit MAA_RUNTIME_ROOT before coordinating the batch")
    now = clock or dt.datetime.now(dt.timezone.utc)
    day = game_day(now)
    if expected_day is not None and day != expected_day:
        return {"status": "game_day_changed", "game_day": expected_day}, 2
    state = root / "state" / "scheduled-daily" / (day + ".json")
    if args.action == "audit":
        data = read(state) if state.exists() else {"game_day": day, "results": {}}
        return overview(root, data, ORDER, now), 0
    if args.action == "status":
        return (read(state) if state.exists() else {"game_day": day, "results": {}}), 0
    if (root / "STOP").exists():
        raise ValueError("STOP prevents scheduled transitions")
    with exclusive_lock(state.with_suffix(".lock")):
        # Never let the legacy dispatcher/acknowledger mutate a managed day.
        if state.is_file() and "dot" in read(state) and args.action != "close-idle":
            return {"status": "dot_managed", "game_day": day,
                    "instructions": "只读检查 dot_daily.py tick，不重复派发或改写原报告。"}, 2
        if args.action == "close-idle":
            if not (args.game and args.receipt and args.execute and args.reviewed_idle):
                raise ValueError("close-idle requires --game, --receipt, --reviewed-idle and --execute")
            review = local_file(root, args.receipt)
            if not 0 < review.stat().st_size <= 20 * 1024 * 1024:
                raise ValueError("Invalid size for idle review")
            host = observe()
            hits = targets(args.game, host)
            if any(row["game"] == "worker" for row in host) or (root / "STOP").exists():
                raise ValueError("An active automation worker or STOP blocks reviewed cleanup")
            if not hits:
                return {"status": "already_closed", "game": args.game}, 0
            if cleanup is None:
                from scheduled_cleanup import close_reviewed as cleanup
            options = {"window_only": True} if getattr(args, "window_only", False) else {}
            detail = cleanup(root, args.game, review, hits, **options)
            try:
                closed = not targets(args.game, observe())
            except OBSERVATION_ERRORS:
                closed = False
            return {"status": "closed" if closed else "close_unverified", "detail": detail,
                    "game": args.game}, 0 if closed else 2
        data = read(state) if state.exists() else {"game_day": day, "results": {}}
        results = data["results"]
        selected = data.get("selected")
        pair = data.get("cloud_pair") == "in_progress"
        clouds_left = [game for game in CLOUD_PROCESS if game not in results]
        # Keep the original selection of a batch already in flight, including old cloud pairs.
        active = data.get("active", [])
        if (not isinstance(active, list) or any(g not in ORDER or g in results for g in active)
                or len(set(active)) != len(active) or (active and (selected or pair))
                or data["game_day"] != day or not set(results).issubset(ORDER) or
                (pair and (selected or not clouds_left or not all(g in results for g in ORDER[:2]))) or
                (selected is not None and (selected not in ORDER or selected in results))):
            raise ValueError("Invalid batch journal")
        pending = next((g for g, r in results.items() if not r["reported"]), None)
        if args.action == "reported":
            if not args.execute or args.game not in results or results[args.game]["reported"]:
                raise ValueError("Only acknowledge the pending report after confirmed delivery")
            results[args.game]["reported"] = True
            atomic_json(state, data)
            return {"status": "report_acknowledged", "game": args.game}, 0
        if args.action in ("preflight", "next", "wait"):
            if pending:
                entry = results[pending]
                rendered = entry["report"]
                if not rendered.startswith(HEADER) and "evidence" in entry:
                    rendered = report(policy["games"][ORDER.index(pending)]["label"], entry["evidence"])
                return {"status": "report_pending", "game": pending, "report": rendered}, 0
            excluded = set(getattr(args, "exclude_game", None) or ())
            if not excluded.issubset(ORDER) or excluded == set(ORDER):
                raise ValueError("Select at least one known game")
            # A narrower request cannot relinquish an earlier grant or claim its delivery.
            if selected in excluded:
                return {"status": "dispatch_in_progress", "game": selected}, 0
            if excluded.intersection(active or (clouds_left if pair else [])):
                return {"status": "parallel_in_progress", "remaining": active or clouds_left}, 0
            remaining = [game for game in ORDER if game not in results and game not in excluded]
            if not remaining and excluded.difference(results):
                return {"status": "scope_complete", "unselected": sorted(excluded.difference(results)),
                        "incomplete_games": {g:r["evidence"]["status"] for g,r in results.items()
                                             if g not in excluded and r.get("evidence",{}).get("status") in ("partial","blocked")}}, 0
            if not remaining:
                # Delivery is terminal for scheduling even when gameplay is partial.
                gaps = {game: item["evidence"]["status"] for game, item in results.items()
                        if item.get("evidence", {}).get("status") in ("partial", "blocked")}
                return {"status": "batch_complete", **({"incomplete_games": gaps} if gaps else {})}, 0
            if pair or active:
                return {"status": "parallel_in_progress", "remaining": active or clouds_left}, 0
            single_dispatch = policy.get("single_dispatch", False)
            if type(single_dispatch) is not bool:
                raise ValueError("Invalid single_dispatch policy")
            if (single_dispatch and policy.get("schedule") == "05:00 Asia/Shanghai"
                    and args.action != "preflight" and now.astimezone(TZ).hour == 4):
                return {"status": "waiting", "reason": "北京时间 05:00 前仅允许预检"}, 2
            if selected and (single_dispatch or selected in data.get("dispatch_claims", {})):
                return {"status": "dispatch_in_progress", "game": selected,
                        "instructions": "已有派发。只核原进程、账本和画面，不要重新启动或提交。"}, 0
            host = observe()
            if any(row["game"] == "worker" for row in host):
                return {"status": "waiting", "reason": "A managed automation worker is still running"}, 2
            waiting = {}
            candidates = {}
            for game in ([selected] if selected else remaining):
                try:
                    hits = ready(game, host)
                except OBSERVATION_ERRORS as exc:
                    waiting[game] = str(exc)
                    continue
                review = inspect_game(root, game, now)
                if review.get("input_blocked"):
                    waiting[game] = review["review_error"]
                    continue
                candidates[game] = (hits, review)
            config = launch_memory.policy()
            sample = launch_memory.snapshot(root)
            available = sample["budget_mib"]
            occupied = sample["warming"]
            if available is None:
                try:
                    owners = {row["game"] for row in host}
                    owners.update(g for g in ORDER[:2] if targets(g, host))
                    occupied = occupied or bool(owners)
                    if len(owners) == 1 and not host and not sample["warming"]:
                        # An empty VM may open its own game, never a second client.
                        for game in set(candidates) - owners:
                            waiting[game] = "无法读取可用内存，等待已有客户端退出"
                            del candidates[game]
                        occupied = False
                except OBSERVATION_ERRORS:
                    occupied = True
            chosen, deferred = launch_memory.choose(
                [(game, bool(hits) and hits[0].get("package_running", True))
                 for game, (hits, _) in candidates.items()],
                config, available, occupied=occupied, reserve=sample.get("warming_reserve_mib", 0))
            waiting.update(deferred)
            memory = {**sample, **config}
            plans = []
            for game in chosen:
                hits, review = candidates[game]
                plan = route_plan(game, hits, policy, day, now)
                plan["ledger_review"] = review
                if game == "gf2":
                    plan["session_check"] = "python scripts/gf2_locked.py session-guest"
                if game == "gf2" and "material_review_only" not in review:
                    plan.pop("reviewed_material_batch", None)
                if game == "azur" and review.get("weapon_recheckable"):
                    plan.pop("opening_command", None)
                    plan["manual_checklist"][0] = (
                        "原凭据证明仅因原初之流未超过 200 而未开打。先复读当日体力；"
                        "只有再次核实严格大于 200 且无历史提交，才处理当日武备 V。")
                elif game == "azur" and review["weapon_record_exists"]:
                    plan.pop("opening_command", None)
                    plan["manual_checklist"][0] = (
                        "已有当日体力本记录，先审原始回执，不重发挑战或领奖。单列奇波因子突变。")
                if review.get("check_before_input"):
                    plan.pop("opening_command", None)
                    plan["manual_checklist"].insert(0, "先核对原预约和实时画面，未决项不得重放。")
                if game == "azur" and review.get("seed_route",{}).get("strategy")=="pause_purchases":
                    plan.pop("seed_command", None)
                    plan.pop("seed_inspection", None)
                    plan["manual_checklist"].insert(0, "未决品种不明，暂停采购，只在已核实安全页面执行独立日常。")
                if game == "azur" and review["exploration_paused"]:
                    if "opening_command" in plan and review["daily_only_pause"]:
                        plan["opening_command"] += " --while-exploration-paused"
                    if "seed_command" in plan and review["daily_only_pause"]:
                        plan["seed_command"] += " --while-exploration-paused"
                        plan["seed_inspection"] += " --while-exploration-paused"
                    plan["manual_checklist"] = [s for s in plan["manual_checklist"] if not s.startswith("大地图")]
                    plan["manual_checklist"].insert(0, "保留探索暂停。只按日常专用选项执行，禁止巡查。")
                plans.append(plan)
            if (root / "STOP").exists() or game_day(clock or dt.datetime.now(dt.timezone.utc)) != day:
                raise ValueError("STOP or game-day change during inventory; do not proceed")
            if not plans:
                return {"status": "waiting", "waiting": waiting, "memory": memory}, 2
            # Bind the grant to the same locked write as selection. A preview never owns it.
            grant = {}
            if single_dispatch and args.action != "preflight":
                games = [p["game"] for p in plans]
                claimed = data.setdefault("dispatch_claims", {})
                if not isinstance(claimed, dict) or not set(claimed) <= set(results):
                    raise ValueError("Existing dispatch claim without a matching result")
                for key in games:
                    claimed[key] = {"claimed_at": now.isoformat(timespec="seconds")}
                grant = {"dispatch_claimed": games, "game_day": day}
            details = {"waiting": waiting, "memory": memory, **grant}
            if len(plans) > 1:
                if args.action != "preflight":
                    data["active"] = chosen
                    atomic_json(state, data)
                return {"status": "parallel_ready", "games": plans, **details}, 0
            game = plans[0]["game"]
            if args.action != "preflight" and selected != game:
                data["selected"] = game
                atomic_json(state, data)
            return {"status": "ready", **plans[0], **details}, 0
        recordable = clouds_left if pair else active or [selected]
        if (not args.execute or not args.receipt or not args.game or args.game not in recordable
                or (pending and not (pair or active))):
            raise ValueError("Record only the selected game using --receipt and --execute after any pending report")
        game = args.game
        host = observe()
        if (hits := targets(game, host)) or any(row["game"] == "worker" for row in host):
            return {"status": "handoff_blocked", "game": game, "occupancy": hits}, 2
        if (root / "STOP").exists() or game_day(clock or dt.datetime.now(dt.timezone.utc)) != day:
            raise ValueError("STOP or game-day change during inventory; do not proceed")
        review = local_file(root, args.receipt)
        if review.suffix.lower() != ".json" or not 0 < review.stat().st_size <= 64 * 1024:
            raise ValueError("Report review must be a local JSON file up to 64 KiB")
        evidence = facts(root, read(review), game, day, now, policy["max_attempts"])
        if game == "gf2" and evidence["status"] == "complete":
            from mumu_daily import gf2_daily_completion
            try:
                coverage = gf2_daily_completion(root, now)
                missing = coverage["blocked_items"]
            except OBSERVATION_ERRORS:
                missing = ["无法核对专用实例和任务凭证"]
            if missing:
                evidence["status"] = "partial"
                evidence["progress"] = "仍需核查 " + "、".join(missing) + "。" + evidence["progress"]
        evidence["exit_verified"] = True
        results[game] = {"reported": False, "evidence": evidence,
                         "report": report(policy["games"][ORDER.index(game)]["label"], evidence)}
        data.pop("selected", None)
        if active:
            active.remove(game)
            if not active:
                data.pop("active")
        if pair and len(clouds_left) == 1:
            data.pop("cloud_pair")
        atomic_json(state, data)
        return {"status": "report_pending", "game": game, "report": results[game]["report"]}, 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preflight", "audit", "status", "next", "wait", "record", "reported", "close-idle"))
    parser.add_argument("--game", choices=ORDER)
    parser.add_argument("--exclude-game", action="append", choices=ORDER,
                        help="Omit a game from this selection only, without recording a result")
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--reviewed-idle", action="store_true")
    parser.add_argument("--window-only", action="store_true", help="Close the reviewed idle Azur window without performing the daily return")
    args = parser.parse_args(argv)
    try:
        if args.exclude_game and args.action not in ("preflight","next","wait"):
            raise ValueError("--exclude-game is only for preflight, next and wait")
        if args.action not in ("record", "reported", "close-idle") and (args.game or args.receipt or args.execute):
            raise ValueError("Unexpected options for a read-only action")
        if args.action != "close-idle" and args.reviewed_idle:
            raise ValueError("--reviewed-idle is for close-idle only")
        if args.window_only and (args.action != "close-idle" or args.game != "azur"):
            raise ValueError("--window-only requires close-idle --game azur")
        if args.action == "reported" and args.receipt:
            raise ValueError("reported only acknowledges delivery")
        root, policy = runtime_root(), options()
        expected_day = game_day() if args.action == "wait" else None
        while True:
            result, code = step(args, root, policy, expected_day=expected_day)
            if args.action != "wait" or result["status"] != "waiting":
                break
            time.sleep(30)
    except OBSERVATION_ERRORS as exc:
        result, code = {"status": "blocked", "reason": str(exc)}, 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
