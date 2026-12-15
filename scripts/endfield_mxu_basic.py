"""Supervised PC maintenance for reviewed MaaEnd releases; never a full-daily claim."""
from __future__ import annotations
import argparse, ctypes, datetime as dt, functools, hashlib, json, os, struct, time, uuid
from pathlib import Path
from urllib.error import URLError
from endfield_mxu_port import discover, localhost_json, netstat_snapshot, owner_ports
from policy_integrity import read_policy

VERSION = "v3.3.0"
FRAMEWORK = "v6.0.0-beta.3"
HASHES = {
    "interface.json": "4b495e38f94440782c1ffeff7fbe7cf87722183ad039982ac7b0aee0d8867b28",
    "resource/pipeline/nodes.json": "53379603f705e525284b7619d9794bc26b1a54e743613bbf1c1f86d194cbe15d",
    "tasks/DijiangRewards.json": "bd58dd4b3a355fd44c4d4c49961d10dab1a099c94697ba10a75e78e28c88d43c",
    "tasks/DailyRewards.json": "4f1564036d2468fd92330b56637f21c42adfe9a02febabb2b39d9f9a2f4acc36",
    "maafw/MaaFramework.dll": "363ce4acc7cf7f72581b0ab14b4f8dc8ffcb4937f363743ab689680931518e66",
    "agent/go-service.exe": "a09b8ee5446dcb0ef35090dd41be1a3822fb29ab7fb8aea64288f8368183cba2",
    "agent/cpp-algo.exe": "d6642976e4dac0f07ef7cd6d666efa8ae1e27fa654c1604e7bf5d9b3905368fe",
}
PHASE = "safe-maintenance"
INVENTORY = "inventory"
REWARDS_RECOVERY = "recover-activity-rewards"
INVENTORY_POLICY_HASH = "c507ffd6dc475a55ad9822f484169d230b2d57dc06a07cb5cc194d60465fcd31"
INVENTORY_DEFINITION_HASH = "097ba3c5569923d3f8bea3d9b24341246202da0079bd68a92cf684fe2d927ce9"
PNG = b"\x89PNG\r\n\x1a\n"

# Source: reviewed v3.3.0 installed manifest for the regional remote-only task.
EXTRA_TASK_FILES = {
    "gifts": ("AutoStockStaple.json", None),
    "credit": ("CreditShopping.json", None),
    "recycle": ("ResourceRecycleStation.json",
                "609cd3838951b184b6c1aa1c16a875c513f155d239442b796b95931189f11f9c"),
}

def extra_task_definition(phase):
    family = "credit" if phase.startswith("credit-") else phase
    if family not in EXTRA_TASK_FILES:
        raise ValueError("Unreviewed MXU extra phase")
    file, fixed_hash = EXTRA_TASK_FILES[family]
    return file, fixed_hash if fixed_hash is not None else daily_policy()["extra_definitions"][family]

def daily_policy():
    return read_policy("endfield-mxu-daily.json")

def native_tasks(phase, app=None):
    spec = daily_policy()["native"][phase]
    if app is not None and digest(app / "tasks" / (spec["task"] + ".json")) != spec["definition_sha256"]:
        raise RuntimeError("Unreviewed installed task: " + spec["task"])
    return [{"entry": spec["entry"], "task_name": spec["task"],
             "selected_task_id": "daily-" + phase,
             "pipeline_override": json.dumps(spec["pipeline_override"], ensure_ascii=False)}]

def navigation_task(action):
    spec = daily_policy()["navigation"][action]
    return [{"entry":spec["entry"], "task_name":action, "selected_task_id":"daily-nav-"+action,
             "pipeline_override":json.dumps(spec["pipeline_override"],ensure_ascii=False)}]

def native_paths(root, today, phase):
    state = root / "state"
    dedicated = state / f"endfield-v330-{today}-{phase}.attempt.json"
    paths = [dedicated]
    if phase in ("elastic-buy", "elastic-sell"):
        paths.append(state / f"endfield-stock-{today}-{phase.split('-')[1]}.attempt.json")
    if phase == "environment-monitoring":
        paths.append(state / f"endfield-regional-{today}-environment-monitoring.attempt.json")
    return paths

def native_ledger(root, today, phase):
    paths = native_paths(root, today, phase)
    if phase == "environment-monitoring" and (
            root / "evidence" / f"endfield-{today.replace('-', '')}-wuling-environment-visual.json").exists():
        raise RuntimeError("Existing terminal observations; review them before any repeat")
    if any(list(p.parent.glob(p.name + "*")) for p in paths):
        raise RuntimeError("This daily scope already has an attempt; no automatic replay")
    return paths[-1]

def interactive_window(hwnd):
    """ScreenDC may otherwise capture the Start menu or a locked/minimized RDP session."""
    from ctypes import wintypes as w
    u = ctypes.windll.user32
    point = w.POINT()
    if u.GetForegroundWindow() != hwnd or not u.GetCursorPos(ctypes.byref(point)):
        raise RuntimeError("The original interactive game window is not in the foreground")

def check_elastic_purchase(item):
    purchases = item.get("purchases", [])
    if not isinstance(purchases, list):
        raise ValueError("Supply an itemized purchase list")
    units = spent = 0
    for row in purchases:
        if not isinstance(row, dict) or not row.get("item") or any(
                type(row.get(k)) is not int or row[k] <= 0 for k in ("unit_price", "quantity")):
            raise ValueError("Review each elastic purchase price and quantity")
        units += row["quantity"]
        spent += row["quantity"] * row["unit_price"]
    if units != item["quantity"] or item["balance_before"] - item["balance_after"] != spent:
        raise ValueError("Elastic quantity or regional ticket debit does not reconcile")


def check_native_review(root, phase, proof, today, *, fresh=True):
    from endfield_extra_audit import png
    if (proof.get("phase"),proof.get("game_day"),proof.get("visually_reviewed")) != (phase,today,True):
        raise ValueError("Wrong visual review scope or day")
    shots = proof["screens"]
    roles = (["outskirts","marker_stone"] if phase == "environment-monitoring" else
             ["valleyiv","wuling"] if phase.startswith("elastic-") else ["primary"])
    if not all(k in shots for k in roles): raise ValueError("Missing per-scope visual evidence")
    if len({shots[k]["sha256"] for k in roles}) != len(roles):
        raise ValueError("Distinct region screens required")
    for shot in shots.values():
        png(shot,root)
        age = time.time()-Path(shot["path"]).stat().st_mtime
        if fresh and not 0 <= age <= 300: raise ValueError("Fresh visual evidence required")
    facts = proof["facts"]
    if phase == "environment-monitoring":
        for role in roles:
            cards=facts.get(role)
            if not isinstance(cards,list) or len(cards) != 3 or len({card.get("name") for card in cards
                    if isinstance(card,dict) and isinstance(card.get("name"),str)}) != 3 or not all(
                    isinstance(c,dict) and c.get("name") and c.get("outcome") in ("newly_recorded","already_recorded")
                    for c in cards):
                raise ValueError("Review every displayed monitoring card at both terminals")
    elif phase == "visit-friends":
        if facts.get("remaining") != [0,0]: raise ValueError("Friend visit allowances remain")
    elif phase.startswith("elastic-"):
        for role in roles:
            item=facts.get(role,{})
            if (item.get("outcome") not in ("traded","at_threshold","quota_used","no_eligible_goods") or
                    any(type(item.get(k)) is not int or item[k]<0 for k in ("balance_before","balance_after","quantity")) or
                    ((item["quantity"]>0) != (item["outcome"]=="traded"))):
                raise ValueError("Review both regional balances, quantities and outcomes")
            if phase == "elastic-buy" and proof.get("controller") == "CloudWeb":
                check_elastic_purchase(item)
    elif not all(facts.get(k) for k in ("morale","reception","manufacturing","growth")):
        raise ValueError("Review each base facility, including any capacity-limited outcome")


def verify_native(root, phase, proof):
    from runner import exclusive_lock
    from endfield_extra_audit import png
    today = day()
    with exclusive_lock(root/"state"/"pipeline.lock"):
        ledger = native_paths(root,today,phase)[-1]
        link = config(ledger)
        folder = Path(link["run_dir"]).resolve()
        folder.relative_to((root/"runs").resolve())
        out = folder/"summary.json"
        r = config(out)
        if (r.get("game_day") != today or r.get("phase") != phase or
                link.get("summary_sha256") != digest(out) or r.get("status") != "awaiting_visual_verification" or
                r.get("automation_succeeded") is not True or r.get("cleanup_error") or
                not validate_response(r["state"],r["response"],native_tasks(phase))):
            raise ValueError("Need a terminal, hash-bound receipt for this scope")
        check_native_review(root, phase, proof, today)
        shots, facts = proof["screens"], proof["facts"]
        r.update(status="verified",verified=True,visual_review=proof,verification_evidence=shots[roles[0]])
        summary(out,r)
        summary(ledger,dict(link,status="verified",summary_sha256=digest(out)))
        return r

def match_review(actual, reference):
    from PIL import Image, ImageChops, ImageStat
    if not 0 <= time.time() - reference.stat().st_mtime <= 300:
        raise RuntimeError("The reviewed game screen has expired")
    with Image.open(actual) as a, Image.open(reference) as b:
        if a.size != (1280,720) or a.size != b.size:
            raise RuntimeError("Review must match the actual 1280x720 game window")
        difference = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
        if max(ImageStat.Stat(difference).mean) > 12:
            raise RuntimeError("The reviewed game screen changed before submission")

def config(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def validate_app(app):
    manifest = config(app / "interface.json")
    if manifest.get("version") != VERSION:
        raise RuntimeError("Unknown MaaEnd build: review before executing")
    for file, expected in HASHES.items():
        if digest(app / file) != expected:
            raise RuntimeError("Unreviewed installed file: " + file)
    if [a.get("child_exec") for a in manifest["agent"]] != ["agent/go-service", "agent/cpp-algo"]:
        raise RuntimeError("Unexpected official agent commands")
    return manifest

def tasks():
    def task(name, entry, disabled, enabled):
        overrides = {k: {"enabled": False} for k in disabled.split()}
        overrides.update({k: {"enabled": True} for k in enabled.split()})
        return {"entry": entry, "pipeline_override": json.dumps(overrides),
                "selected_task_id": "dot-v330-" + name, "task_name": name}
    return [
        task("DijiangRewards", "DijiangRewards",
             "RecoveryEmotionMain ReceptionRoomMain MFGCabinMain GrowthChamberMain "
             "ReceptionRoomStartExchange ReceptionRoomSetCluesQuickAdd",
             "DijiangRewardsFastCollectProduction DijiangRewardsFastCollectClues"),
        task("DailyRewards", "DailyRewardStart",
             "DailyTaskUpgradeWeapon DailyTaskCreation DailyTaskAssemble DailyTaskLevelUpOperator",
             "DailyEmailRewardSub DailyTaskRewardSub DailyClaimDeliveryJobsRewardSub "
             "DailyProtocolPassRewardSub DailyEventRewardSub DailyTaskActivityFullCheck"),
    ]

def inventory_tasks(root, app):
    source = root / "references" / "endfield-target-inventory-request.json"
    if (digest(source) != INVENTORY_POLICY_HASH
        or digest(app / "tasks" / "ProtocolSpace.json") != INVENTORY_DEFINITION_HASH):
        raise RuntimeError("Unreviewed combat configuration or version")
    old = config(source)
    options = old["options"]
    if (old["entry"] != "ProtocolSpaceSchedule" or options["ProtocolSpaceMode"] != "TargetInventory"
        or options["ProtocolSpaceObtainModeClaim"] != "ObtainScaling1"
        or options["ProtocolSpaceUseSpMedication"] != "EndTask"):
        raise RuntimeError("Expected reviewed natural-only single-reward inventory mode")
    obsolete = {"EnterCameraModeKeyUp","EnterCameraModeLongPress","ProtocolSpaceTouchExitTouchRetry"}
    segments = [{key:value for key,value in s.items() if key not in obsolete}
                for s in json.loads(old["pipeline_override"])]
    segments.append({name: {"enabled": False} for name in (
        "ProtocolSpacePopupSanityLowUseSpMedicationPrepare", "ProtocolSpacePopupSanityLowUseSpMedication",
        "ProtocolSpaceRewardClaimSuccessSanityLowUseSpMedicationPrepare",
        "ProtocolSpaceRewardClaimSuccessSanityLowUseSpMedication", "ProtocolSpaceRewardClaimRestoreSanityUseMedication",
        "AutoUseSpMedicationInPrepareWithAnchor", "ProtocolSpaceRewardUsePermit", "ProtocolSpaceRewardFallbackSingle",
    )})
    fight = {"entry": "ProtocolSpaceSchedule", "task_name":"ProtocolSpace",
             "selected_task_id":"dot-v330-inventory", "pipeline_override":json.dumps(segments)}
    return [fight, activity_rewards_task()]


def activity_rewards_task():
    reward = tasks()[1]
    reward["selected_task_id"] = "dot-v330-activity-rewards-only"
    opts = json.loads(reward["pipeline_override"])
    for name in ("DailyEmailRewardSub","DailyClaimDeliveryJobsRewardSub","DailyProtocolPassRewardSub","DailyEventRewardSub"):
        opts[name] = {"enabled":False}
    reward["pipeline_override"] = json.dumps(opts)
    return reward

def day():
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=4)).date().isoformat()

def settled_noncombat_attempt(root, today, attempt):
    """Recognize only completed, digest-bound fixed noncombat native phases."""
    for phase in ("environment-monitoring", "visit-friends", "dijiang-cabins", "elastic-sell", "elastic-buy"):
        if attempt not in native_paths(root, today, phase):
            continue
        try:
            link = config(attempt)
            path = Path(link["run_dir"]).resolve(strict=True) / "summary.json"
            path.relative_to((root / "runs").resolve(strict=True))
            report = config(path)
            status = link["status"]
            return (
                status in {"awaiting_visual_verification", "verified"}
                and link.get("summary_sha256") == digest(path)
                and (link.get("phase"), link.get("game_day")) == (phase, today)
                and (report.get("phase"), report.get("game_day"), report.get("game")) == (phase, today, "endfield")
                and (report.get("maa_version"), report.get("framework_version")) == (VERSION, FRAMEWORK)
                and report.get("status") == status
                and report.get("automation_succeeded") is True
                and report.get("safety_errors") == []
                and not report.get("cleanup_error")
                and validate_response(report["state"], report["response"], native_tasks(phase))
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return False
    return False


def guard(root, today, phase=PHASE):
    if (root / "STOP").exists():
        raise RuntimeError("STOP requested")
    files = root / "state"
    if (files / f"endfield-{today}.success.json").exists():
        raise RuntimeError("A verified Endfield daily already exists")
    attempts = {p for stamp in (today, today.replace('-', ''))
                for p in files.glob(f"endfield*{stamp}*.attempt.json*")}
    if phase == INVENTORY:
        allowed = files / f"endfield-{today}-{PHASE}.attempt.json"
        if allowed not in attempts or any(not settled_noncombat_attempt(root, today, p) for p in attempts - {allowed}):
            raise RuntimeError("Need exactly one complete own maintenance phase before combat")
        receipt = Path(config(allowed)["run_dir"]).resolve() / "summary.json"
        receipt.relative_to((root / "runs").resolve())
        r = config(receipt)
        if (r.get("game") != "endfield" or r.get("phase") != PHASE or r.get("game_day") != today
            or r.get("maa_version") != VERSION or r.get("framework_version") != FRAMEWORK
            or r.get("automation_succeeded") is not True or r.get("safety_errors")):
            raise RuntimeError("Prior maintenance failed verification; no automatic combat")
    elif attempts:
        raise RuntimeError("A current-day Endfield phase already exists; no automatic replay")
    return files / f"endfield-{today}-{phase}.attempt.json"


def rewards_recovery(root, today, game_process=None):
    """Only reconcile a settled fight with a failed award callback; never reenter a stage."""
    runs = (root / "runs").resolve(strict=True)
    source = root / "state" / f"endfield-{today}-inventory.attempt.json"
    link = config(source)
    path = Path(link["run_dir"]).resolve(strict=True) / "summary.json"
    path.resolve(strict=True).relative_to(runs)
    r = config(path)
    state = r.get("state", {})
    tasks_state = state.get("task_run_state", {})
    fight, award = "dot-v330-inventory", "dot-v330-activity-rewards-only"
    ids = r.get("response", {}).get("taskIds", [])
    if (link.get("summary_sha256") != digest(path)
            or (link.get("phase"), link.get("status")) != (INVENTORY, "failed")
            or (r.get("game"), r.get("game_day"), r.get("phase"), r.get("status")) != ("endfield", today, INVENTORY, "failed")
            or (r.get("maa_version"), r.get("framework_version")) != (VERSION, FRAMEWORK)
            or r.get("submission_attempted") is not True or r.get("cleanup_error") or r.get("stop_error")
            or state.get("is_running") is not False
            or not isinstance(ids, list) or len(ids) != 2 or any(type(i) is not int or i <= 0 for i in ids) or ids[0] == ids[1]
            or tasks_state.get("pending_task_ids") != ids
            or tasks_state.get("mappings") != {str(ids[0]): fight, str(ids[1]): award}
            or tasks_state.get("statuses") != {fight: "succeeded", award: "failed"}):
        raise RuntimeError("Recovery requires the unchanged, settled inventory receipt with exact fight success and reward failure")
    if game_process is not None and r.get("game_process") != game_process:
        raise RuntimeError("This recovery must use the original game process")
    target = root / "state" / f"endfield-{today}-{REWARDS_RECOVERY}.attempt.json"
    if any(target.parent.glob(target.name + "*")):
        raise RuntimeError("Rewards recovery already attempted; reconcile visually")
    return target


def window_check(hwnd, expected_pid):
    user = ctypes.windll.user32
    user.SetProcessDPIAware()
    h = ctypes.c_void_p(hwnd)
    title, cls = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
    pid = ctypes.c_ulong()
    user.GetWindowThreadProcessId(h, ctypes.byref(pid))
    user.GetWindowTextW(h, title, 256)
    user.GetClassNameW(h, cls, 256)
    from ctypes.wintypes import RECT
    r = RECT()
    if (pid.value != expected_pid or cls.value != "UnityWndClass" or title.value != "Endfield"
        or not user.IsWindowVisible(h) or user.IsIconic(h) or not user.GetClientRect(h, ctypes.byref(r))
        or (r.right, r.bottom) != (1280, 720)):
        raise RuntimeError("Expected visible 1280x720 Endfield window owned by the verified game PID")

def screenshot(api, route, destination):
    sub = "dot-" + uuid.uuid4().hex
    api(route + "/screenshot/subscribe", {"subscriber_id": sub, "interval_ms": 300})
    try:
        time.sleep(1.2)
        img = api(route + "/screenshot", binary=True)
    finally:
        api(route + "/screenshot/unsubscribe", {"subscriber_id": sub})
    if not img.startswith(PNG) or struct.unpack("!II", img[16:24]) != (1280, 720):
        raise RuntimeError("A valid native 1280x720 frame is required")
    destination.write_bytes(img)

def match_world(before, reference):
    from PIL import Image, ImageChops
    if not 0 <= time.time() - reference.stat().st_mtime <= 300:
        raise RuntimeError("Reviewed world frame older than five minutes")
    with Image.open(before) as actual, Image.open(reference) as reviewed:
        if actual.size != (1280, 720) or actual.size != reviewed.size:
            raise RuntimeError("Mismatched world frame size")
        # Compare the solid foreground icons, not the animated translucent key badges.
        for roi in ((181,22,205,49),(224,26,252,50),(273,27,298,50),(927,31,956,53),
                    (976,32,1005,53),(1028,31,1048,53),(1118,30,1147,48),(1218,20,1259,54)):
            def icon(img):
                return img.convert("L").crop(roi).point(lambda y: 255 if y >= 214 else 0)
            a, b = icon(actual), icon(reviewed)
            # The I shortcut is absent in some regions; the other seven anchors still gate input.
            if roi == (273,27,298,50) and a.histogram()[255] == b.histogram()[255] == 0:
                continue
            if b.histogram()[255] < 80 or ImageChops.difference(a,b).histogram()[255] > 18:
                raise RuntimeError("World HUD no longer matches the reviewed open-world frame")

def summary(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)

def validate_response(state, response, submitted):
    run = state.get("task_run_state", {})
    ids = response.get("taskIds", [])
    return (not state.get("is_running") and len(ids) == len(submitted)
            and all(type(i) is int and i > 0 for i in ids) and len(set(ids)) == len(ids)
            and set(run.get("pending_task_ids", [])) == set(ids)
            and run.get("overall_status") == "Succeeded"
            and all(run.get("statuses", {}).get(t["selected_task_id"]) == "succeeded"
                    and run.get("mappings", {}).get(str(i)) == t["selected_task_id"]
                    for i, t in zip(ids, submitted)))

class ControllerNotReady(TimeoutError):
    """Bounded readiness polling ended before task submission."""


def retryable_failure(error, step):
    if isinstance(error, ControllerNotReady):
        return step == "wait_controller"
    return step == "snapshot" and (
        isinstance(error, TimeoutError)
        or isinstance(error, URLError) and isinstance(error.reason, TimeoutError))


def run(args, *, extra=None, review=None):
    # Use the maintained code and the operator's existing runtime/lock.
    from runner import exclusive_lock
    from endfield_mxu_close import snapshot_process
    import endfield_extras as extras
    today = day()
    phase = args.phase
    native = phase in daily_policy()["native"]
    navigation = getattr(args,"navigate",None)
    if extra is not None:
        selected = extra["tasks"]
        if extra["game_day"] != today or not selected:
            raise ValueError("Expected a current executable scope")
        file, expected_hash = extra_task_definition(phase)
        if digest(args.app / "tasks" / file) != expected_hash:
            raise RuntimeError("Unreviewed installed task: " + file)
    elif navigation:
        selected = navigation_task(navigation)
    elif native:
        selected = native_tasks(phase, args.app)
    else:
        selected = ([activity_rewards_task()] if phase == REWARDS_RECOVERY else
                    inventory_tasks(args.runtime, args.app) if phase == INVENTORY else tasks())
    with exclusive_lock(args.runtime / "state" / "pipeline.lock"):
        if (args.runtime / "STOP").exists():
            raise RuntimeError("STOP requested")
        if extra is not None:
            ledger = extras.attempted(extra, args.runtime)
            cost = extras.preflight_budget(extra, review, args.runtime)
        elif navigation:
            ledger = args.runtime/"state"/f"navigation-endfield-{today}-{navigation}-{digest(args.home_evidence)}.json"
            if ledger.exists(): raise ValueError("This reviewed navigation frame was already submitted")
        elif native:
            ledger = native_ledger(args.runtime, today, phase)
        elif phase == REWARDS_RECOVERY:
            ledger = rewards_recovery(args.runtime, today)
        else:
            ledger = guard(args.runtime, today, phase)
        manifest = validate_app(args.app)
        window_check(args.hwnd, args.game_pid)
        game_process = snapshot_process(args.game_pid)
        if phase == REWARDS_RECOVERY:
            rewards_recovery(args.runtime, today, game_process)
        settings = config(args.app / "config" / "mxu-MaaEnd.json")["settings"]
        if settings.get("webServerEnabled") is not True:
            raise RuntimeError("MaaEnd's loopback server is disabled")
        peer = discover(netstat_snapshot(), args.maa_pid, int(settings.get("webServerPort", 12701)))
        if peer["framework"] != FRAMEWORK:
            raise RuntimeError("MaaFramework version mismatch")
        api = functools.partial(localhost_json, peer["port"])
        if api("/system/is-elevated").get("elevated") is not True:
            raise RuntimeError("No already-authorized elevated MaaEnd")
        def states():
            return api("/maa/state")["instances"]
        if any(v.get("is_running") is not False for v in states().values()):
            raise RuntimeError("Another MaaEnd task is running")
        run_dir = args.runtime / "runs" / ("endfield-v330-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])
        run_dir.mkdir(parents=True)
        instance = extra["instance"] if extra is not None else "dot-safe-v330-" + uuid.uuid4().hex[:12]
        route = "/maa/instances/" + instance
        status = {"game": "endfield", "game_day": today, "phase": phase, "instance": instance,
                  "maa_version": VERSION, "framework_version": FRAMEWORK, "port": peer["port"],
                  "game_process": game_process, "started": False, "submission_attempted": False, "daily_reward_verified": False,
                  "automation_succeeded": False, "status": "preflight", "run_dir": str(run_dir),
                  "game_action_performed": False, "retryable_pre_submission": False}
        out = run_dir / "summary.json"
        if extra is not None:
            status.update(extras.new_record(extra, review, run_dir, cost))
            status.update(schema="endfield-extras-mxu-v1", maa_version=VERSION, framework_version=FRAMEWORK,
                          instance=instance, status="preflight")
            summary(run_dir / "request.json", extra)
            summary(run_dir / "review.json", review)
            status.update(request_sha256=digest(run_dir / "request.json"), review_sha256=digest(run_dir / "review.json"))
        summary(out, status)
        log = args.app / "debug" / "go-service.log"
        size = log.stat().st_size if log.is_file() else 0
        def stop_if_requested():
            if (args.runtime / "STOP").exists() or day() != today:
                raise RuntimeError("STOP requested or game day changed")
        created = False
        retry_candidate = False
        step = "create"
        try:
            if instance in states():
                raise RuntimeError("Unexpected existing isolated instance")
            api(route, {}, method="PUT")
            created = True
            api(route + "/connect", {"type": "Win32", "handle": args.hwnd, "screencap_method": 32,
                                      "mouse_method": 1, "keyboard_method": 1})
            api(route + "/resource/load", {"paths": [str(args.app / "resource")]})
            step = "wait_controller"
            for _ in range(30):
                stop_if_requested()
                s = states()[instance]
                if s.get("connected") and s.get("resource_loaded"):
                    break
                time.sleep(1)
            else:
                raise ControllerNotReady("Controller or resource not ready")
            step = "snapshot"
            screenshot(api, route, run_dir / "before.png")
            step = "validate_review"
            if extra is not None or native or navigation:
                match_review(run_dir / "before.png", args.home_evidence)
            else:
                match_world(run_dir / "before.png", args.home_evidence)
            interactive_window(args.hwnd)
            if extra is not None:
                status["before"] = extras.evidence(run_dir / "before.png", root=args.runtime)
            stop_if_requested()
            window_check(args.hwnd, args.game_pid)
            if snapshot_process(args.game_pid) != game_process:
                raise RuntimeError("Endfield process changed during preflight")
            if any(v.get("is_running") is not False for v in states().values()):
                raise RuntimeError("Another MaaEnd task became active")
            body = {"tasks": selected, "agent_configs": manifest["agent"], "cwd": str(args.app),
                    "tcp_compat_mode": False, "controller_info": {"name": "Win32-Front", "type": "Win32"},
                    "pi_envs": {"PI_VERSION": VERSION, "PI_CLIENT_MAAFW_VERSION": FRAMEWORK,
                                 "PI_CONTROLLER": json.dumps(manifest["controller"][0]),
                                 "PI_RESOURCE": json.dumps(manifest["resource"][0]), "PI_CLIENT_LANGUAGE": "zh_cn"}}
            summary(run_dir / ("native-request.json" if extra is not None else "request.json"), body)
            with ledger.open("x", encoding="utf-8") as f:
                json.dump({"phase": phase, "run_dir": str(run_dir), "status": "submitting"}, f)
            # At this boundary an ambiguous reply can conceal in-game input.
            status.update(submission_attempted=True, game_action_performed=None, status="submitting"); summary(out, status)
            response = api(route + "/tasks/start", body)
            status.update(started=True, response=response, status="running"); summary(out, status)
            deadline = time.monotonic() + (2400 if phase == INVENTORY else 900)
            while True:
                stop_if_requested()
                if time.monotonic() > deadline:
                    raise RuntimeError("Task deadline exceeded, no replay")
                s = states()[instance]
                status["state"] = s; summary(out, status)
                if not s.get("is_running"):
                    break
                interactive_window(args.hwnd)
                time.sleep(2)
            screenshot(api, route, run_dir / "after.png")
            if extra is not None:
                status["after"] = extras.evidence(run_dir / "after.png", root=args.runtime)
            new_log = b""
            if log.is_file():
                with log.open("rb") as f:
                    if log.stat().st_size >= size:
                        f.seek(size)
                    new_log = f.read()
            (run_dir / "go-service.log").write_bytes(new_log)
            errors = []
            for line in new_log.splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and (row.get("stop_task") is True or row.get("level") in {"error","fatal","panic"}):
                    errors.append(row)
            status.update(safety_errors=errors)
            status["automation_succeeded"] = validate_response(s,response,selected) and not errors
            status["status"] = "awaiting_visual_verification" if status["automation_succeeded"] else "failed"
        except Exception as e:
            status.update(status="failed", error=str(e))
            retry_candidate = created and not status["submission_attempted"] and retryable_failure(e, step)
            if status["submission_attempted"]:
                try:
                    api(route + "/tasks/stop", {})
                except Exception as e:
                    status["stop_error"] = str(e)
        finally:
            try:
                if created:
                    info = states().get(instance)
                    if info is not None and info.get("is_running") is False:
                        api(route, method="DELETE")
                    if (retry_candidate and not ledger.exists()
                            and peer["port"] in owner_ports(netstat_snapshot(), args.maa_pid,
                                                           int(settings.get("webServerPort", 12701)))
                            and instance not in states()):
                        stop_if_requested()
                        status["retryable_pre_submission"] = True
            except Exception as e:
                status["cleanup_error"] = str(e)
                if status["submission_attempted"]:
                    status.update(status="failed", automation_succeeded=False)
            summary(out, status)
            if status["submission_attempted"]:
                summary(ledger, {"phase": phase, "game_day": today, "run_dir": str(run_dir),
                                 "status": status["status"], "summary_sha256": digest(out)})
        return status

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--app", type=Path)
    p.add_argument("--runtime", type=Path)
    for arg in ("hwnd","game-pid","maa-pid"):
        p.add_argument("--"+arg,type=int)
    p.add_argument("--home-evidence", type=Path, help="Fresh locally reviewed open-world screenshot")
    p.add_argument("--phase", choices=[PHASE, INVENTORY, REWARDS_RECOVERY, *daily_policy()["native"], "close"], default=PHASE)
    p.add_argument("--navigate",choices=daily_policy()["navigation"],help="One reviewed non-spending navigation")
    p.add_argument("--reference-dir", type=Path, help="Optional reviewed in-game exit templates for close")
    p.add_argument("--completion-proof", type=Path, help="Hash-bound visually reviewed completion JSON for close")
    p.add_argument("--verify-native", type=Path, help="Record this native phase's visual review JSON")
    p.add_argument("--execute", action="store_true")
    args=p.parse_args()
    if args.navigate and (args.phase != PHASE or args.verify_native or args.completion_proof):
        p.error("Navigation is a separate operation")
    if args.navigate:
        args.phase = args.navigate
    if args.verify_native:
        if args.execute or not args.runtime or args.phase not in daily_policy()["native"]:
            p.error("Verification requires one native phase and its runtime; never pass --execute")
        try:
            print(json.dumps(verify_native(args.runtime,args.phase,config(args.verify_native)),ensure_ascii=False))
            return 0
        except (OSError,RuntimeError,ValueError,KeyError,TypeError) as exc:
            print(json.dumps({"status":"blocked","error":str(exc)}));return 2
    if args.phase == "close":
        if not args.execute:
            print(json.dumps({"mode":"plan_only","phase":"close","requires":"full same-day coverage and all 100 activity tiers confirmed","scope":"Endfield.exe graceful exit only"}))
            return 0
        if not all((args.app,args.runtime,args.hwnd,args.game_pid,args.maa_pid,args.completion_proof)):
            p.error("Closing requires app, runtime, exact live PIDs/HWND and completion proof")
        try:
            from endfield_mxu_close import finalize
            print(json.dumps(finalize(args)))
            return 0
        except (OSError, RuntimeError, KeyError, ValueError, TypeError) as e:
            print(json.dumps({"status":"blocked","game_closed":False,"error":str(e)}))
            return 2
    if not args.execute:
        if args.navigate:
            selected = navigation_task(args.navigate)
        elif args.phase in daily_policy()["native"]:
            selected = native_tasks(args.phase, args.app)
        elif args.phase == PHASE:
            selected = tasks()
        elif args.phase == REWARDS_RECOVERY:
            selected = [activity_rewards_task()]
        else:
            selected = inventory_tasks(args.runtime, args.app) if args.app and args.runtime else ["ProtocolSpace", "activity rewards only"]
        print(json.dumps({"mode":"plan_only","maaend":VERSION,"framework":FRAMEWORK,"phase":args.phase,"tasks":selected}))
        return 0
    if not all((args.app,args.runtime,args.hwnd,args.game_pid,args.maa_pid,args.home_evidence)):
        p.error("Execution requires all live app and reviewed evidence arguments")
    try:
        done=run(args)
        print(json.dumps(done))
        return 0 if done["automation_succeeded"] else 2
    except (OSError, RuntimeError, KeyError, ValueError) as e:
        print(json.dumps({"status":"blocked","error":str(e)}))
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
