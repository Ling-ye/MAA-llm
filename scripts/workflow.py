"""Configuration-driven single-step execution for the supervised daily workflows."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from project_paths import PROJECT, config_path, runtime_root

GF_HOST = frozenset(("start-guest", "enter-title", "enter-commission", "close-guest", "resume-guest"))
GF_NATIVE_PHASES = ("mail", "dispatch", "dispatch-production", "daily-rewards", "watering")
GF_NATIVE = {f"native-{phase}":{"id":f"native-{phase}","adapter":"gf2-native","phase":phase}
             for phase in GF_NATIVE_PHASES}
GF_PROFILE_STEPS = {step["id"]:step for step in (
    {"id":"earned-orders","adapter":"gf2-earned"},
    {"id":"achievements","adapter":"gf2-earned"},
    {"id":"boss-goals","adapter":"gf2-earned"},
    {"id":"destiny-goals","adapter":"gf2-earned"},
    {"id":"frontier-bounty","adapter":"gf2-earned"},
    {"id":"frontier-goals","adapter":"gf2-earned"},
    {"id":"sports-rewards","adapter":"gf2-earned"},
    {"id":"drill-rewards","adapter":"gf2-earned"},
    {"id":"tea-level-rewards","adapter":"gf2-earned"},
    {"id":"array-goals","adapter":"gf2-earned"},
    {"id":"morph-goals","adapter":"gf2-earned"},
    {"id":"training-rewards","adapter":"gf2-earned"},
    {"id":"voyage-mileage","adapter":"gf2-earned"},
    {"id":"voyage-resource","adapter":"gf2-earned"},
    {"id":"travel-xp","adapter":"gf2-earned"},
    {"id":"travel-free","adapter":"gf2-earned"},
    {"id":"frontier-raid-orders","adapter":"gf2-earned"},
    {"id":"plant-rewards","adapter":"gf2-earned"},
    {"id":"exercise-chests","adapter":"gf2-earned"},
    {"id":"squad-second-daily","adapter":"gf2-earned"},
    {"id":"squad-second-duty","adapter":"gf2-earned"},
    {"id":"exercise-attack","adapter":"gf2-exercise"},
    {"id":"dispatch-milestones","adapter":"gf2-dispatch"},
    {"id":"dispatch-assessment","adapter":"gf2-dispatch"},
    {"id":"garden-daily","adapter":"gf2-garden"},
    {"id":"targeted-study","adapter":"gf2-ledger"},
    {"id":"rest-room-order","adapter":"gf2-ledger"},
    {"id":"squad-duty-order","adapter":"gf2-ledger"},
    {"id":"echo-plan-signin","adapter":"gf2-ledger"},
    {"id":"relic-daily-supply","adapter":"gf2-ledger"},
    {"id":"autonomous-cycle","adapter":"gf2-cycle","phase":"cycle"},
    {"id":"dorm-recreation-rewards","adapter":"gf2-cycle","phase":"dorm"},
)}
VALLEY = frozenset(("OriginiumSciencePark", "OriginLodespring", "PowerPlateau"))
KEY = re.compile(r"[A-Za-z0-9_-]{1,100}")


def load_workflows(path, game_filter=None):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    retry = data["retry"]
    if (data["schema"] != 1 or set(data["games"]) != {"endfield","gf2"}
            or type(retry["read_only_retries"]) is not int or not 0 <= retry["read_only_retries"] <= 2
            or type(retry["delay_seconds"]) is not int or not 0 <= retry["delay_seconds"] <= 30
            or retry["write_retry"] != "only_explicit_pre_submission"):
        raise ValueError("Unsupported workflow schema or retry policy")
    for game, transport in (("endfield","cloud"),("gf2","mumu")):
        if game_filter is not None and game_filter != game:
            continue
        block = data["games"][game]
        steps = block["steps"]
        if block["transport"] != transport or not steps:
            raise ValueError(f"{game} needs transport={transport} and at least one step. Review the current example workflow.")
        if game == "endfield" and not any(step.get("id") == "regional-tickets" for step in steps):
            # Existing local profiles are not overwritten when new steps are shipped.
            for index, step in enumerate(steps):
                if step.get("id") == "launch":
                    steps.insert(index + 1, {"id": "regional-tickets", "adapter": "cloud"})
                    break
        if game == "endfield":
            from endfield_cloud_regions import groups
            regional = groups()
            required = ["exclusion-zone-rewards", *regional["gifts"]]
            if "outpost-trading" in regional["wuling"]:
                required.append("outpost-trading")
            seen = {s.get("id") for s in steps}
            insert = next((i for i, s in enumerate(steps) if s.get("id") in {"daily-audit", "close"}), len(steps))
            steps[insert:insert] = [{"id": s, "adapter": "cloud"} for s in required if s not in seen]
        ids = set()
        for step in steps:
            if (not set(step) <= {"id","adapter","phase","region","unit","cycle"}
                    or not KEY.fullmatch(step["id"]) or step["id"] in ids):
                raise ValueError("Unexpected step data or duplicate step ID")
            ids.add(step["id"])
            step_command(game, step, argparse.Namespace(), "preview")
    return data


def step_command(game, step, args, mode):
    adapter, sid = step["adapter"], step["id"]
    execute = mode == "execute"
    if mode in ("reserve-fill","submit-reserved") and (game != "endfield" or not sid.startswith("transfer-")):
        raise ValueError("Only for one reviewed CloudWeb depot")
    def get(name):
        value = getattr(args, name, None)
        if value is None:
            raise ValueError("This step needs --" + name.replace("_", "-"))
        return str(value)

    if game == "endfield":
        from endfield_cloud import cloud_extra, runnable, task_name
        from endfield_cloud_audit import NATIVE_REVIEW
        if adapter == "cloud" and sid == "regional-tickets":
            if mode == "preview":
                return ["endfield_cloud.py", "regional-plan"]
            if execute:
                return ["endfield_cloud.py", sid, "--execute", "--home-evidence", get("home_evidence")]
            raise ValueError("Regional ticket inspection supports preview or execute")
        if adapter != "cloud" or (not task_name(sid) and sid not in {"launch", "daily-audit"}):
            raise ValueError("Unknown Endfield cloud adapter or phase")
        if sid.startswith("transfer-"):
            from endfield_valley_transfer import NODES, WULING
            node = sid.removeprefix("transfer-")
            if node not in (NODES | WULING):
                raise ValueError("Unknown Endfield transfer depot")
            cmd = ["endfield_valley_transfer.py","--transport","cloud","--node",node]
            if mode == "preview":
                return cmd + ["--status"]
            if mode == "submit-reserved":
                from endfield_daily_scope import enabled
                if not enabled("quick_transfer"):
                    raise ValueError("Use the authorized CloudWeb reservation and enable quick_transfer")
                return ["endfield_cloud.py", "regional-depot-submit", "--step", sid, "--execute",
                        "--home-evidence", get("home_evidence")]
            if mode not in {"reserve-fill","reserve","record-quote","reserve-transfer","verify","observe","observe-blocked"}:
                raise ValueError("Cloud depot transfer is supervised; use the order-specific journal")
            return cmd + ["--"+mode,"--review",get("review")]
        if sid == "daily-audit" and mode in {"preview","verify"}:
            return ["endfield_cloud.py","audit" if mode == "verify" else "status"]
        if sid == "launch" and mode in {"preview","execute"}:
            return ["endfield_cloud.py","launch"] + (["--execute"] if execute else []) + (["--enter-game"] if getattr(args,"enter_game",False) else [])
        if sid == "close" and mode in {"preview","execute"}:
            cmd = ["endfield_cloud.py","close"]
            if execute:
                cmd += ["--execute","--home-evidence",get("home_evidence")]
                if getattr(args, "partial_close_reason", None):
                    cmd += ["--partial-close-reason", args.partial_close_reason]
            return cmd
        if mode == "preview":
            return ["endfield_cloud.py","describe","--step",sid]
        if mode == "observe" and cloud_extra(sid):
            return ["endfield_cloud.py","observe","--step",sid,"--review",get("review")]
        if sid.startswith("gift-") and mode in ("execute", "verify") and (
                sid.startswith("gift-regular-") or not getattr(args,"review",None)):
            from endfield_daily_scope import enabled
            if not enabled("all_cultural"):
                raise ValueError("Supply the original --review or enable the authorized all_cultural profile for live quote review")
            action = "cultural-buy" if execute else "cultural-verify"
            return ["endfield_cloud.py", action, "--step", sid, "--execute", "--home-evidence", get("home_evidence")]
        extra = ["--review", get("review")] if (mode in {"verify","execute"} and (cloud_extra(sid) or sid == "outpost-trading")) or (mode == "verify" and sid in NATIVE_REVIEW | {"elastic-sell","claim-daily-rewards"}) else []
        if mode == "verify" and runnable(sid):
            return ["endfield_cloud.py","verify","--step",sid,"--home-evidence",get("home_evidence"),
                    "--observation",get("observation")] + extra
        if mode == "execute" and sid == "currency-highest":
            return ["endfield_cloud.py","currency-auto","--weekly-plan","--execute","--home-evidence",get("home_evidence")]
        if mode == "execute" and runnable(sid):
            return ["endfield_cloud.py","run","--step",sid,"--execute","--home-evidence",get("home_evidence")] + extra
        raise ValueError("This phase requires a reviewed CloudWeb adapter or supervised review")
    if adapter == "gf2-exercise":
        if (game!="gf2" or step!=GF_PROFILE_STEPS["exercise-attack"] or mode not in ("preview","execute")
                or getattr(args,"xy",None) is not None):
            raise ValueError("Review the five attack cards first")
        return ["gf2_exercise.py"] + (["--probe-proof",get("probe_proof"),"--execute"] if execute else [])
    if adapter == "gf2-earned":
        if (game!="gf2" or step!=GF_PROFILE_STEPS.get(sid) or mode not in ("preview","execute")
                or getattr(args,"xy",None) is not None):
            raise ValueError("Orders require a reviewed list without manual coordinates")
        return ["gf2_earned.py","--phase",sid] + (["--probe-proof",get("probe_proof"),"--execute"] if execute else [])
    if adapter == "gf2-dispatch":
        scripts = {"dispatch-milestones":"gf2_dispatch_week.py", "dispatch-assessment":"gf2_earned.py"}
        if (game!="gf2" or sid not in scripts or step!=GF_PROFILE_STEPS[sid]
                or mode not in ("preview","execute") or getattr(args,"xy",None) is not None):
            raise ValueError("Dispatch requires a reviewed page without manual coordinates")
        return [scripts[sid]] + (["--probe-proof",get("probe_proof"),"--execute"] if execute else [])
    if adapter == "gf2-garden":
        if (game != "gf2" or step != GF_PROFILE_STEPS["garden-daily"] or mode not in ("preview","execute")
                or getattr(args,"xy",None) is not None):
            raise ValueError("Garden requires a reviewed cultivation page, never manual coordinates")
        return ["gf2_garden_daily.py"] + (["--reviewed-visit","--probe-proof",get("probe_proof")] if execute else [])
    if adapter == "gf2-cycle":
        if game != "gf2" or step != GF_PROFILE_STEPS.get(sid) or mode not in {"preview","execute"}:
            raise ValueError("Invalid GF2 profile step")
        cmd = ["gf2_cycle.py","run" if execute else "plan","--phase",step["phase"]]
        if sid == "autonomous-cycle":
            if execute and not getattr(args,"reviewed_settings",False):
                raise ValueError("Review the actual cycle settings first")
            cmd += ["--profile","autonomous"]
            if execute:
                cmd.append("--reviewed-settings")
        return cmd + (["--execute"] if execute else [])
    if adapter == "gf2-native":
        if game != "gf2" or step != GF_NATIVE.get(sid) or mode not in {"preview", "execute"}:
            raise ValueError("Unknown native GF2 phase or unsupported mode")
        if getattr(args, "xy", None) is not None:
            raise ValueError("Native GF2 phases do not accept manual coordinates")
        return ["gf2_native.py","run" if execute else "plan","--phase",step["phase"]] + (["--execute"] if execute else [])
    if adapter == "gf2-host" and sid in GF_HOST:
        if mode not in {"preview","execute"}:
            raise ValueError("Invalid GF2 host mode")
        cmd = ["gf2_locked.py",sid]
        if execute and sid == "close-guest":
            cmd += ["--probe-proof",get("probe_proof"),"--reviewed-frame","--close-idle-manager"]
            if getattr(args,"partial_close_reason",None):
                cmd += ["--partial-close-reason",get("partial_close_reason")]
        return cmd
    if adapter == "gf2-probe" and sid == "probe":
        if mode not in {"preview","execute"}: raise ValueError("Invalid probe mode")
        return ["mumu_guest.py","probe","--game","gf2"]
    if adapter == "gf2-audit" and sid == "verify-complete":
        if mode not in {"preview","verify"}: raise ValueError("GF2 audit is read-only")
        return ["mumu_daily.py","verify-complete","--game","gf2"]
    if adapter == "gf2-ledger":
        if sid == "daily-rewards" and mode == "preview":
            return ["gf2_source.py","plan"]
        if mode == "execute":
            xy = getattr(args,"xy",None)
            if sid == "relic-daily-supply" and xy is not None:
                raise ValueError("Suomi supply accepts native recognition only")
            if sid == "weekly-free-box" and xy is not None:
                raise ValueError("Weekly free box accepts exact native recognition only")
            if sid in {"daily-free-box", "weekly-free-box", "commission-rest-rewards", "relic-daily-supply"} and xy is None:
                return ["mumu_guest.py","source-free-claim","--game","gf2","--item",sid,
                        "--probe-proof",get("probe_proof"),"--reviewed-frame"]
            if sid == "daily-rewards" and xy is None:
                return ["mumu_guest.py","source-daily-reward","--game","gf2","--item",sid,
                        "--probe-proof",get("probe_proof"),"--reviewed-frame"]
            if not xy or len(xy) != 2 or min(xy) < 0:
                raise ValueError("Use a reserved daily item and current reviewed guest operation coordinates (--xy)")
            return ["mumu_guest.py","tap","--game","gf2","--item",sid,"--probe-proof",get("probe_proof"),
                    "--reviewed-frame","--xy",*map(str,xy)]
        action = {"preview":"status","reserve":"reserve","verify":"verify","observe":"observe"}[mode]
        cmd = ["mumu_daily.py",action,"--game","gf2","--item",sid]
        if action != "status": cmd += ["--review",get("review")]
        return cmd
    raise ValueError("Unknown GF2 adapter or phase")


def invoke(command, retry, read_only, call=subprocess.run, sleep=time.sleep):
    """Only retry transport errors on read-only calls, or an explicit adapter no-submit receipt."""
    limit = retry["read_only_retries"] if read_only else 1
    for attempt in range(limit + 1):
        try:
            proc = call(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                        **({"timeout": 30} if read_only else {}))
        except (OSError, subprocess.TimeoutExpired):
            if not read_only or attempt == limit:
                raise
        else:
            payload = proc.stdout
            diagnostics = ""
            if "--workflow-output" in command:
                prefix = "MAA_WORKFLOW_RESULT="
                lines = payload.splitlines()
                reports = [line[len(prefix):] for line in lines if line.startswith(prefix)]
                if len(reports) == 1:
                    payload = reports[0]
                    diagnostics = "\n".join(line for line in lines if not line.startswith(prefix)).strip()
            try:
                value = json.loads(payload)
            except ValueError:
                value = {"output":proc.stdout.strip()}
            if not isinstance(value,dict):
                value = {"output":value}
            if (proc.returncode == 0 or attempt == limit or
                    not (value.get("retryable_pre_submission") is True
                         and value.get("game_action_performed") is False
                         and value.get("submission_attempted") is False)):
                return proc.returncode, {"attempts":attempt + 1,"result":value,
                                         **({"stderr":proc.stderr.strip()} if proc.stderr.strip() else {}),
                                         **({"diagnostics":diagnostics} if diagnostics else {})}
        sleep(retry["delay_seconds"])
    raise AssertionError("unreachable")


def settle_gf2_activity(code, response):
    """Handle only a level interruption from the operation that just returned."""
    item=response.get("result",{})
    if (code!=3 or item.get("phase")!="daily-rewards" or item.get("status")!="effect_unverified"
            or not item.get("result_image") or item.get("do_not_retry") is not True):
        return code,response
    try:
        from gf2_activity_level import complete
        outcome=complete(runtime_root(),None,native=item)
    except (ImportError, OSError, KeyError, ValueError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
        return code,{**response,"level_review":str(exc)}
    return 0,{**response,"native_status":item["status"],"result":outcome}


def windows_sessions():
    """Return the active console session, caller session, and desktop shell PID."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    active = kernel.WTSGetActiveConsoleSessionId
    active.argtypes, active.restype = [], wintypes.DWORD
    lookup = kernel.ProcessIdToSessionId
    lookup.argtypes, lookup.restype = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL
    current = wintypes.DWORD()
    if not lookup(os.getpid(), ctypes.byref(current)):
        raise ctypes.WinError(ctypes.get_last_error())
    user = ctypes.WinDLL("user32", use_last_error=True)
    shell_window = user.GetShellWindow
    shell_window.argtypes, shell_window.restype = [], wintypes.HWND
    window_pid = user.GetWindowThreadProcessId
    window_pid.argtypes, window_pid.restype = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD
    shell_pid = wintypes.DWORD()
    hwnd = shell_window()
    if hwnd:
        window_pid(hwnd, ctypes.byref(shell_pid))
    return active(), current.value, shell_pid.value


def active_wts_desktops():
    """Identify active interactive sessions and their actual WTS client protocol."""
    import ctypes as c
    from ctypes import wintypes as w
    class Session(c.Structure):
        _fields_ = [("id", w.DWORD), ("station", w.LPWSTR), ("state", c.c_int)]
    api = c.WinDLL("wtsapi32", use_last_error=True)
    rows = c.POINTER(Session)()
    count = w.DWORD()
    api.WTSEnumerateSessionsW.argtypes = [w.HANDLE,w.DWORD,w.DWORD,c.POINTER(c.POINTER(Session)),c.POINTER(w.DWORD)]
    api.WTSQuerySessionInformationW.argtypes = [w.HANDLE,w.DWORD,c.c_int,c.POINTER(c.c_void_p),c.POINTER(w.DWORD)]
    api.WTSFreeMemory.argtypes = [c.c_void_p]
    if not api.WTSEnumerateSessionsW(None, 0, 1, c.byref(rows), c.byref(count)):
        raise c.WinError(c.get_last_error())
    try:
        active = [rows[i].id for i in range(count.value) if rows[i].state == 0 and rows[i].id != 0]
    finally:
        api.WTSFreeMemory(rows)
    desktops = []
    for sid in active:
        data, size = c.c_void_p(), w.DWORD()
        if not api.WTSQuerySessionInformationW(None, sid, 16, c.byref(data), c.byref(size)):
            raise c.WinError(c.get_last_error())
        try:
            if not data.value or size.value != c.sizeof(w.USHORT):
                raise ValueError("Incomplete WTS client protocol")
            desktops.append((sid, w.USHORT.from_address(data.value).value))
        finally:
            api.WTSFreeMemory(data)
    return desktops


def cloud_windows_sessions():
    from project_paths import settings
    from gf2_locked import host_session, process_session
    console, caller, shell_pid = windows_sessions()
    if caller == console or settings().get("cloud_desktop") != "verified-rdp":
        return console, caller, shell_pid
    active = active_wts_desktops()
    current = host_session()
    if (active != [(caller, 2)] or current != {"id":caller,"connection_state":0,"state":"unlocked"}
            or not shell_pid or process_session(shell_pid) != caller):
        raise ValueError("CloudWeb requires the caller's sole active, unlocked RDP desktop and its shell")
    return active[0][0], caller, shell_pid


def gf2_guest_windows_sessions():
    """Only for the dedicated MuMu ADB route, never for PC input."""
    from gf2_locked import guest_host_session, process_session
    console, caller, shell = windows_sessions()
    if caller == console:
        return console, caller, shell
    state = guest_host_session()
    if state == {"id": caller, "connection_state": 0, "state": "unlocked"}:
        # Reuse the opt-in single active RDP check. Inventory still verifies shell ownership.
        return cloud_windows_sessions()
    if (state == {"id": caller, "connection_state": 4, "state": "disconnected"}
            and shell and process_session(shell) == caller and not active_wts_desktops()):
        return caller, caller, shell
    return console, caller, shell


def windows_game_processes(session, shell_pid, *, cloud=False):
    ps = Path(os.environ["SystemRoot"])/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
    owner_check = (
        "$p=Get-CimInstance Win32_Process -Filter ('ProcessId='+$shellPid); "
        "$owner=Invoke-CimMethod -InputObject $p -MethodName GetOwnerSid; "
        "if($owner.ReturnValue -ne 0 -or $owner.Sid -ne [Security.Principal.WindowsIdentity]::GetCurrent().User.Value)"
        "{throw 'Cloud desktop shell belongs to a different user or its owner is unknown'}; "
    ) if cloud else ""
    inventory = "$inventory=@(Get-Process); " if cloud else "$inventory=@(Get-Process | Where-Object SessionId -eq $target); "
    query = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.UTF8Encoding]::new(); "
             f"$target={session:d}; $shellPid={shell_pid:d}; "
             + inventory + owner_check +
             "$shellVisible=@($inventory | Where-Object { $_.Id -eq $shellPid -and $_.SessionId -eq $target }).Count -eq 1; "
             "$hits=@($inventory | Where-Object { $_.Name -in "
             "'Endfield','maaend-cloud','MuMuNxDevice','azp-cloud','go-service','cpp-algo','MaaEnd','MAA','Games' "
             "-or ($_.Name -eq 'chrome' -and $_.MainWindowTitle -like '*\u84dd\u8272\u661f\u539f*')} "
             "| Select-Object Name,MainWindowTitle,Id,SessionId); "
             "ConvertTo-Json -InputObject @{SessionId=$target; ShellVisible=$shellVisible; Processes=$hits} -Compress")
    proc = subprocess.run([str(ps),"-NoProfile","-NonInteractive","-Command",query],
                          capture_output=True,text=True,encoding="utf-8",timeout=8,check=True)
    return json.loads(proc.stdout)


def maaend_idle(pid):
    from endfield_mxu_port import discover, localhost_json, netstat_snapshot
    peer = discover(netstat_snapshot(), pid, 12701)
    instances = localhost_json(peer["port"], "/maa/state")["instances"]
    if not isinstance(instances,dict) or any(
            not isinstance(item,dict) or type(item.get("is_running")) is not bool
            for item in instances.values()):
        raise ValueError("MaaEnd did not provide a readable task state")
    return not any(item["is_running"] for item in instances.values())


def observe_handoff(game, sessions=None, enumerate_processes=None,
                    probe_maaend=maaend_idle):
    """A wrong-session, changed-session, or failed observation cannot clear a launch."""
    if sessions is None:
        sessions = cloud_windows_sessions if game == "endfield" else gf2_guest_windows_sessions
    if enumerate_processes is None:
        from functools import partial
        enumerate_processes = partial(windows_game_processes, cloud=True)
    result = {"status":"unverified","scope":"verified-cloud-desktop" if game == "endfield" else "verified-mumu-desktop","enumeration_succeeded":False,
              "desktop_shell_visible":False}
    try:
        target, caller, shell_pid = sessions()
        result.update(target_session=target,caller_session=caller)
        if target in (0, 0xffffffff) or caller != target:
            raise ValueError("This shell is not in the active Windows console session")
        if not shell_pid:
            raise ValueError("Cannot identify the Windows desktop shell")
        payload = enumerate_processes(target,shell_pid)
        # An isolated runner can report the same session ID while seeing only its own processes.
        if payload["ShellVisible"] is not True:
            raise ValueError("Process inventory does not include the Windows desktop shell")
        result["desktop_shell_visible"] = True
        rows = payload["Processes"]
        if payload["SessionId"] != target or not isinstance(rows,list) or any(
                r["SessionId"] != target or not isinstance(r["Name"],str)
                or type(r["Id"]) is not int or not isinstance(r["MainWindowTitle"],str) for r in rows):
            raise ValueError("Process inventory did not match the active Windows session")
        if sessions() != (target,caller,shell_pid):
            raise ValueError("The active Windows session changed during process inventory")
    except (OSError, AttributeError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        return {**result,"reason":str(exc)}
    allowed = {"endfield":{"maaend-cloud","games"},"gf2":{"mumunxdevice"}}[game]
    evidence = []
    names = {r["Name"].lower() for r in rows}
    endfield_busy = bool(names & {"endfield","go-service","cpp-algo"})
    for r in rows:
        name = r["Name"].lower()
        conflict = (name not in allowed
                    or (game == "gf2" and name == "mumunxdevice" and r["MainWindowTitle"] != "GF2-CN"))
        note = None
        if not endfield_busy:
            if name == "games":
                conflict, note = False, "launcher_only"
            if name == "maaend":
                try:
                    idle = probe_maaend(r["Id"])
                    conflict, note = idle is not True, "idle_verified" if idle is True else "task_running"
                except (OSError, KeyError, TypeError, ValueError, RuntimeError, subprocess.SubprocessError):
                    conflict, note = True, "task_state_unverified"
        evidence.append({"name":r["Name"],"pid":r["Id"],"conflict":conflict,
                         **({"disposition":note} if note else {})})
    conflicts = sorted({r["name"] for r in evidence if r["conflict"]})
    return {**result,"enumeration_succeeded":True,"status":"occupied" if conflicts else "clear",
            "processes":evidence,"conflicts":conflicts}



def build_parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("plan","step","handoff"))
    p.add_argument("--game",choices=("endfield","gf2"),required=True)
    p.add_argument("--step")
    p.add_argument("--config",type=Path)
    p.add_argument("--gf2-profile",choices=("non-autonomous","autonomous"),
                   help="Override the configured GF2 profile for this plan")
    p.add_argument("--reviewed-settings",action="store_true", help="Current GF2 autonomous queue and spending checked")
    p.add_argument("--mode",choices=("preview","execute","reserve","verify","observe","reserve-fill","submit-reserved","record-quote","reserve-transfer","observe-blocked"),default="preview")
    for key in ("observation","app","launcher","game-exe","home-evidence","review","receipt","outcome","probe-proof","partial-close-reason"):
        p.add_argument("--"+key)
    for key in ("hwnd","game-pid","maa-pid"):
        p.add_argument("--"+key,type=int)
    p.add_argument("--enter-game", action="store_true", help="Endfield launch: enter the official cloud world when entitled")
    p.add_argument("--launcher-reviewed",action="store_true")
    p.add_argument("--xy",nargs=2,type=int)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    try:
        if a.gf2_profile and (a.game != "gf2" or a.action != "plan"):
            raise ValueError("--gf2-profile is only available for the GF2 plan")
        if a.reviewed_settings and (a.game,a.action,a.step,a.mode) != ("gf2","step","autonomous-cycle","execute"):
            raise ValueError("--reviewed-settings is only for a live GF2 cycle")
        if a.action == "handoff":
            if a.step or a.mode != "preview": raise ValueError("Handoff is read-only")
            result = observe_handoff(a.game)
            result.update(game=a.game,game_action_performed=False)
            code = 0 if result["status"] == "clear" else 2
        elif a.action == "plan":
            data = load_workflows(a.config or config_path("daily-workflows.json"), a.game)
            game = data["games"][a.game]
            if a.step or a.mode != "preview": raise ValueError("Plan is read-only")
            result = {"game":a.game,"transport":game["transport"],"retry":data["retry"],
                      "steps":[{**s,"command":step_command(a.game,s,a,"preview")} for s in game["steps"]]}
            from daily_coverage import plan as daily_checks
            if a.game == "endfield":
                from endfield_daily import schedule
                from runner import game_day
                result["native_pipeline"] = schedule(game_day())
            if a.game!="azur":
                result["supplemental_checks"]=daily_checks(a.game)
            if a.game == "gf2":
                from gf2_cycle import AUTONOMOUS, selected_profile
                choice = selected_profile(a.gf2_profile)
                result["daily_profile"] = choice
                result["dorm_reward"] = "dorm-recreation-rewards"
                from gf2_calendar import review_plan, RELIC_SUPPLY
                review = result["supervised_review"] = review_plan()
                # Existing installations keep their local workflow JSON across releases.
                excluded = {"event-material"}
                if RELIC_SUPPLY not in review["optional_claims"]:
                    excluded.add(RELIC_SUPPLY)
                if "回响计划" not in review["signins"]:
                    excluded.add("echo-plan-signin")
                steps = result["steps"] = [s for s in result["steps"] if s["id"] not in excluded]
                if any(s["id"].startswith("dispatch-weekly-") for s in steps):
                    insert = next(i for i,s in enumerate(steps) if s["id"].startswith("dispatch-weekly-"))
                    steps[:] = [s for s in steps if not s["id"].startswith("dispatch-weekly-")
                                and s["adapter"]!="gf2-dispatch"]
                    for name in ("dispatch-milestones","dispatch-assessment"):
                        entry = GF_PROFILE_STEPS[name]
                        steps.insert(insert, {**entry,"command":step_command("gf2",entry,a,"preview")})
                        insert += 1
                insert = next((i for i,s in enumerate(steps) if s["id"] in
                               {"daily-rewards","verify-complete","close-guest"}),len(steps))
                extra = ["rest-room-order","dorm-recreation-rewards"]
                extra.extend(review["optional_claims"])
                if "回响计划" in review["signins"]:
                    extra.append("echo-plan-signin")
                for name in extra:
                    if any(s["id"] == name for s in steps):
                        continue
                    entry = GF_PROFILE_STEPS[name]
                    steps.insert(insert, {**entry, "command":step_command("gf2",entry,a,"preview")})
                    insert += 1
                if choice["profile"] == AUTONOMOUS:
                    result["cycle_core"] = "autonomous-cycle"
                    remainder = [s for s in result["steps"] if s["id"] == "breakthrough-sweep"]
                    result["steps"] = [s for s in result["steps"] if s["id"] not in {"breakthrough-sweep","targeted-study"}]
                    # Build the same order even with a user's older local workflow JSON.
                    steps = result["steps"]
                    preparation = {s["id"]:s for s in steps if s["id"] in {"tea","cooking"}}
                    if len(preparation) != 2:
                        raise ValueError("GF2 autonomous profile needs both tea and cooking workflow steps")
                    tea, meal = preparation["tea"], preparation["cooking"]
                    insert = steps.index(tea)
                    steps.remove(tea)
                    steps.remove(meal)
                    priority = [GF_PROFILE_STEPS[name] for name in ("targeted-study", "autonomous-cycle")]
                    steps[insert:insert] = [tea, meal, *[
                        {**entry, "command":step_command("gf2",entry,a,"preview")} for entry in priority],
                        *remainder]
                    result["cycle_core_requires_verified_settings"] = True
                    for anchor, entry in (("squad-duty", GF_PROFILE_STEPS["squad-duty-order"]),
                                          ("daily-rewards", GF_NATIVE["native-mail"])):
                        if any(s["id"] == entry["id"] for s in steps):
                            continue
                        idx = next((i for i,s in enumerate(steps) if s["id"] == anchor), None)
                        if idx is None:
                            raise ValueError("Incomplete autonomous checklist, missing "+anchor)
                        steps.insert(idx + int(anchor == "squad-duty"),
                                     {**entry, "command":step_command("gf2",entry,a,"preview")})
                from gf2_garden_daily import plan as garden_plan
                if not any(s["id"]=="earned-orders" for s in steps):
                    idx = next((i for i,s in enumerate(steps) if s["id"]=="daily-rewards"),None)
                    if idx is not None:
                        entry = GF_PROFILE_STEPS["earned-orders"]
                        steps.insert(idx,{**entry,"command":step_command("gf2",entry,a,"preview")})
                result["garden"] = garden_plan()
                if result["garden"]["enabled"]:
                    steps = result["steps"]
                    entry = GF_PROFILE_STEPS["garden-daily"]
                    steps[:] = [s for s in steps if s["id"] not in
                                {"watering","native-watering","commission-rest-rewards","garden-daily"}]
                    pos = next(i for i,s in enumerate(steps) if s["id"]=="cooking") + 1
                    steps.insert(pos, {**entry,"command":step_command("gf2",entry,a,"preview")})
                result["native_alternatives"] = [{**s,"command":step_command("gf2",s,a,"preview")}
                                                  for s in GF_NATIVE.values()
                                                  if all(item["id"] != s["id"] for item in result["steps"])]
            code = 0
        else:
            data = load_workflows(a.config or config_path("daily-workflows.json"), a.game)
            game = data["games"][a.game]
            matches = [s for s in game["steps"] if s["id"] == a.step]
            if not matches and a.game=="gf2":
                matches = [entry for entry in (GF_NATIVE.get(a.step),GF_PROFILE_STEPS.get(a.step)) if entry]
            if not matches: raise ValueError("Unknown step; list it using plan")
            step = matches[0]
            cmd = step_command(a.game,step,a,a.mode)
            if a.mode == "preview":
                code,result = 0,{"mode":"preview","command":cmd,"game_action_performed":False}
            else:
                read_only = step["adapter"] in {"gf2-audit","endfield-audit"} or (a.game == "endfield" and a.step == "daily-audit")
                if (runtime_root()/"STOP").exists() and not read_only:
                    raise ValueError("STOP is present; no new actions")
                from contextlib import nullcontext
                from runner import exclusive_lock
                # Cultural verification uses the CloudWeb native OCR runtime even in verify mode.
                live = a.mode == "execute" or (a.game == "endfield" and "--execute" in cmd)
                if live and not os.environ.get("MAA_RUNTIME_ROOT"):
                    raise ValueError("Use the existing MAA_RUNTIME_ROOT explicitly")
                with (exclusive_lock(runtime_root()/"state"/"gf2-workflow.lock") if live and a.game != "endfield" else nullcontext()):
                    python = sys.executable
                    if a.game == "endfield" and (live or a.mode in {"reserve-fill","reserve","reserve-transfer"}):
                        from maa_source import checkout
                        python = str(checkout("endfield") / ".venv-runtime/Scripts/python.exe")
                    if (cmd[0] == "mumu_guest.py" and cmd[1] in {"source-daily-reward","source-free-claim"}) or cmd[0] in {"gf2_native.py","gf2_cycle.py"}:
                        from project_paths import install_path
                        python = str(install_path("gf2") / "python/python.exe")
                    if cmd[0] in {"endfield_cloud.py", "gf2_native.py","gf2_cycle.py"}:
                        cmd.append("--workflow-output")
                    flags = ["-B","-X","utf8"]
                    if cmd[0] in {"gf2_native.py","gf2_cycle.py"} or (cmd[0]=="mumu_guest.py" and
                            cmd[1] in {"source-daily-reward","source-free-claim"}):
                        flags.insert(0, "-E")  # The cloud clients may supply an incompatible NumPy on PYTHONPATH.
                    code,result = invoke([python,*flags,str(PROJECT/"scripts"/cmd[0]),*cmd[1:]],
                                         data["retry"],read_only)
                    if a.game=="gf2" and a.mode=="execute" and step==GF_NATIVE["native-daily-rewards"]:
                        code,result=settle_gf2_activity(code,result)
            result.update(game=a.game,step=a.step)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        code,result = 2,{"status":"blocked","reason":str(exc)}
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
