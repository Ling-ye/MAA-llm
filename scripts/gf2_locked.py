"""Supervised GF2 lifecycle on its dedicated MuMu guest, with the host locked."""
import argparse
import csv
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import time
import uuid

from mumu_guest import Guest, config, guard_replay, proof, record_frame, require_execution, stop, utcnow
from project_paths import runtime_root
from runner import game_lock, exclusive_lock
from supervised_evidence import Blocked, contained, need, save, sha

ROOT = runtime_root()


def process_session(pid):
    need(hasattr(c, "WinDLL"), "Windows WTS session state is unavailable")
    k = c.WinDLL("kernel32")
    sid = w.DWORD()
    need(type(pid) is int and pid > 0 and k.ProcessIdToSessionId(pid, c.byref(sid))
         and sid.value != 0, "cannot identify the interactive Windows session")
    return sid.value


def host_session(*, allow_disconnected=False):
    """Read WTS SessionFlags in the same normal Windows session as this process."""
    need(hasattr(c, "WinDLL"), "Windows WTS session state is unavailable")
    k, t = c.WinDLL("kernel32"), c.WinDLL("wtsapi32")
    session_id = process_session(k.GetCurrentProcessId())
    buf, size = c.c_void_p(), w.DWORD()
    t.WTSQuerySessionInformationW.argtypes = [
        w.HANDLE, w.DWORD, c.c_int, c.POINTER(c.c_void_p), c.POINTER(w.DWORD)]
    t.WTSFreeMemory.argtypes = [c.c_void_p]
    need(t.WTSQuerySessionInformationW(None, session_id, 25, c.byref(buf), c.byref(size)),
         "could not query Windows WTSInfoEx")
    try:
        # WTSINFOEXW: DWORD Level, then an 8-aligned union; the level-1
        # prefix is ULONG SessionId, enum SessionState, LONG SessionFlags.
        need(size.value >= 20 and bool(buf.value), "incomplete WTSInfoEx")
        import struct
        level, sid, connection, flags = struct.unpack("<I4xIIi", c.string_at(buf, 20))
        if allow_disconnected and level == 1 and sid == session_id and connection == 4:
            return {"id": sid, "connection_state": connection, "state": "disconnected"}
        need(level == 1 and sid == session_id and flags in (0,1) and connection == 0,
             "Interactive Windows session is unavailable")
        return {"id": sid, "connection_state": connection, "state": "locked" if flags == 0 else "unlocked"}
    finally:
        t.WTSFreeMemory(buf)

def guest_host_session():
    return host_session(allow_disconnected=True)


def locked_session():
    current = host_session()
    need(current["state"] == "locked", "Windows session is unlocked")
    return current


def same_session(check, expected):
    state = check()
    # The selected check enforces the lifecycle's allowed connection states.
    # Loopback ADB remains bound to the same guest across a desktop reconnect.
    need(state["id"] == expected["id"], "original Windows session changed")
    return {**state, "observed_at": utcnow().isoformat()}


def vm_info(guest):
    stop(guest.root)
    d = json.loads(guest.command([guest.cfg["mumu_cli"], "info", "-v", str(guest.cfg["vm_index"])]))
    need(d["error_code"] == 0 and str(d["index"]) == str(guest.cfg["vm_index"])
         and d["is_main"] is False and type(d["created_timestamp"]) is int
         and d["created_timestamp"] > 0 and type(d["is_android_started"]) is bool
         and type(d["is_process_started"]) is bool, "MuMu guest is not the dedicated configured instance")
    return d


def ctrl(guest, *args):
    stop(guest.root)
    return guest.command([guest.cfg["mumu_cli"], "control", "-v", str(guest.cfg["vm_index"]), *args])


def endpoint_gone(guest):
    """The MuMu forwarding port can linger; check the exact ADB device state."""
    lines = guest.command([guest.cfg["adb_path"], "devices"]).decode("ascii").splitlines()
    need(lines and lines[0].strip() == "List of devices attached", "ADB device list could not be verified")
    rows = [line.split() for line in lines[1:] if line.strip()]
    matches = [row for row in rows if row[0] == guest.cfg["serial"]]
    return not matches or (len(matches) == 1 and matches[0] == [guest.cfg["serial"], "offline"])


def no_pending(root, *, prestart_candidate=None):
    from mumu_daily import ITEMS, current_items, load_record, material_reviewed
    from gf2_prewar import rejected_without_input

    guard_replay(root, prestart_candidate=prestart_candidate)
    now = utcnow()
    for game in ITEMS:
        for item in current_items(root, game, now):
            rec = load_record(root, game, item, now)
            if not rec or rec.get("status") not in {"reserved", "unknown"}:
                continue
            if game == "gf2":
                if (material_reviewed(root, item, now, rec) or
                        (item == "prewar-signin" and rejected_without_input(root, rec))):
                    continue
            elif rec["status"] == "reserved":
                from mumu_daily import binding
                target = binding("gf2")
                owner = rec["before"]["binding"]
                if all(owner[k] != target[k] for k in ("vm_index", "serial")):
                    continue
            raise Blocked("unresolved daily item; reconcile the current run first")


def start_locked(guest, *, resume=False, check=locked_session, pid_session=process_session, wait=time.sleep):
    from launch_memory import before_launch
    root = guest.root
    session = check()
    with game_lock(root, "gf2"):
        no_pending(root)
        previous = vm_info(guest)
        if resume:
            need(previous["is_process_started"], "no existing dedicated MuMu boot to resume")
        else:
            need(not previous["is_process_started"] and not previous["is_android_started"],
                 "dedicated MuMu already running; do not start or restart")
        began = same_session(check, session)
        if not resume:
            before_launch(root, "gf2")
            ctrl(guest, "launch")
        app_requested = False
        for _ in range(36):
            same_session(check, session)
            current = vm_info(guest)
            need(current["created_timestamp"] == previous["created_timestamp"], "MuMu instance changed")
            if current["is_android_started"]:
                need(pid_session(current.get("pid")) == session["id"], "MuMu runs in a different Windows session")
                need(f'{current.get("adb_host_ip")}:{current.get("adb_port")}' == guest.cfg["serial"],
                     "MuMu reported a different ADB endpoint")
                if not app_requested:
                    try:
                        status = guest.command([guest.cfg["adb_path"], "connect", guest.cfg["serial"]])
                        need(status.startswith((b"connected to ", b"already connected to ")), "ADB connect failed")
                        need(guest.adb("get-state").strip() == b"device" and
                             guest.adb("shell", "getprop", "sys.boot_completed").strip() == b"1",
                             "Android is not yet ready")
                        paths = guest.adb("shell", "pm", "path", guest.package)
                    except Blocked:
                        wait(2)
                        continue  # Loopback may be offline for a while, even after MuMu reports started.
                    need(any(line.startswith(b"package:/") for line in paths.splitlines()),
                         "official GF2 package is not installed")
                    if resume:
                        names = adb_processes(guest)
                        need(not package_running(names, guest.package), "GF2 is already active; do not relaunch")
                        before_launch(root, "gf2")
                    same_session(check, session)
                    launch = json.loads(ctrl(guest, "app", "launch", "-pkg", guest.package))
                    need(launch.get("errcode") == 0, "MuMu did not accept GF2 launch")
                    app_requested = True
                try:
                    frame = guest.capture()
                except (Blocked, ValueError):
                    pass  # Boot may still be settling. Never resend launch or any input.
                else:
                    return {**record_frame(root, frame), "status": session["state"]+"_focused_guest_ready",
                            "host_before": began, "host_after": same_session(check, session)}
            wait(2)
        raise Blocked("locked launch did not yield a focused GF2 frame; inspect without relaunching")


def adb_processes(guest):
    names = guest.adb("shell", "ps", "-A", "-o", "NAME").decode("ascii").splitlines()
    need(names and names[0].strip() == "NAME" and len(names) > 1, "guest process list is unverified")
    return names[1:]


def package_running(names, package):
    return any(name.strip().split(":")[0] == package for name in names)


def close_locked(guest, ref, *, check=locked_session, pid_session=process_session,
                 gone=endpoint_gone, wait=time.sleep, completion_check=None, partial_reason=None):
    root = guest.root
    session = check()
    # The scheduled handoff also closes Arknights through this function.
    need(guest.game in ("gf2", "arknights"), "Unexpected MuMu game")
    with game_lock(root, guest.game):
        no_pending(root)
        if guest.game == "gf2":
            from gf2_garden_daily import open_garden
            from runner import game_day
            need(not open_garden(root, game_day()), "Inspect unfinished garden visit before closing")
        coverage = completion_check(root, utcnow()) if completion_check is not None else None
        if coverage is not None:
            need(coverage["verified_complete"] or
                 (isinstance(partial_reason, str) and bool(partial_reason.strip())),
                 "GF2 daily incomplete; review " + ", ".join(coverage["blocked_items"]) +
                 ". Use --partial-close-reason only for separately authorized incomplete cleanup.")
        pre = proof(root, ref, guest.game, guest.cfg, utcnow())
        need("navigation_anchor" not in pre and guest.identity() == pre["identity"],
             "close requires the current reviewed focused GF2 guest")
        instance = vm_info(guest)
        need(pid_session(instance.get("pid")) == session["id"], "MuMu runs in a different Windows session")
        before = same_session(check, session)
        p = contained(root, "evidence/guest/" + uuid.uuid4().hex + "-close.json")
        source = contained(root, ref)
        row = {"schema": 1, "status": "close_started_no_retry", "host_before": before,
               "guest_identity": pre["identity"], "created_timestamp": instance["created_timestamp"],
               "start_probe": {"path": source.relative_to(root).as_posix(), "sha256": sha(source.read_bytes())}}
        if coverage is not None:
            row["daily_coverage"] = {key: coverage[key] for key in
                                     ("day", "status", "verified_complete", "blocked_items")}
            if not coverage["verified_complete"]:
                row["daily_coverage"]["partial_close_reason"] = partial_reason.strip()
        save(p, row, exclusive=True)
        guest.adb("shell", "am", "force-stop", guest.package)
        need(guest.adb("shell", "cat", "/proc/sys/kernel/random/boot_id").decode("ascii").strip()
             == pre["identity"]["boot"], "guest rebooted during close")
        need(not package_running(adb_processes(guest), guest.package), "GF2 app exit unverified")
        app_after = same_session(check, session)
        ctrl(guest, "shutdown")
        for _ in range(20):
            current = vm_info(guest)
            need(current["created_timestamp"] == instance["created_timestamp"], "MuMu instance changed")
            if not current["is_process_started"] and not current["is_android_started"] and gone(guest):
                after = same_session(check, session)
                result = {**row, "status": session["state"]+"_guest_stopped", "app_stopped": True,
                          "vm_stopped": True, "adb_no_live_device": True,
                          "app_after": app_after, "host_after": after}
                save(p, result)
                return {**result, "close_proof": p.relative_to(root).as_posix()}
            wait(1)
        raise Blocked("MuMu close not fully verified; inspect without repeating")


def enter_fixed_navigation(guest, profile):
    """One bounded non-spending navigation tap, using the existing receipt and lease."""
    from mumu_guest import FIXED_TEXT, TITLE_TEXT, checked_png, reviewed_start_text, gesture
    rect, point = FIXED_TEXT[profile]
    frame = guest.capture()
    _, glyph = checked_png(frame[1], rect, profile)
    if profile == TITLE_TEXT:
        need(reviewed_start_text(glyph), "Expected the verified GF2 start label; inspect the guest frame")
    receipt = record_frame(guest.root, frame, rect, profile)
    return gesture(guest.root, guest, "tap", receipt["probe"], point,
                   reviewed=True, navigation=True, item=None)


def enter_title(guest):
    from mumu_guest import TITLE_TEXT
    return enter_fixed_navigation(guest, TITLE_TEXT)


def exit_anniversary(guest):
    from mumu_guest import ANNIVERSARY_BACK
    return enter_fixed_navigation(guest, ANNIVERSARY_BACK)


def enter_shop(guest):
    from mumu_guest import HOME_SHOP
    return enter_fixed_navigation(guest, HOME_SHOP)


def enter_commission(guest):
    from mumu_guest import COMMISSION_TEXT
    return enter_fixed_navigation(guest, COMMISSION_TEXT)


def close_idle_manager(guest):
    """Manager cleanup is optional. Never mask a verified guest shutdown."""
    try:
        return _close_idle_manager(guest)
    except (Blocked, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        return {"closed":False, "reason":"manager_close_unconfirmed", "detail":str(exc)}


def _close_idle_manager(guest):
    cli = guest.cfg["mumu_cli"]
    with exclusive_lock(guest.root/"state/pipeline.lock"):
        stop(guest.root)
        rows = json.loads(guest.command([cli,"info","-v","all"]))
        if not isinstance(rows,dict) or not rows or not all(
                row.get("error_code")==0 and row.get("is_android_started") is False
                and row.get("is_process_started") is False for row in rows.values()):
            return {"closed":False,"reason":"other_or_unverified_instance"}
        result = json.loads(guest.command([cli,"main","close"]))
        need(result.get("errcode")==0, "MuMu manager close request failed")
        query = [str(Path(os.environ["SystemRoot"])/"System32"/"tasklist.exe"),
                 "/FI","IMAGENAME eq MuMuNxMain.exe","/FI",f"SESSION eq {process_session(os.getpid())}",
                 "/FO","CSV","/NH"]
        for _ in range(10):
            processes = csv.reader(guest.command(query).decode("ascii",errors="replace").splitlines())
            if not any(row and row[0].lower()=="mumunxmain.exe" for row in processes):
                return {"closed":True}
            time.sleep(1)
        return {"closed":False,"reason":"manager_still_running"}

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("session","session-guest","start","resume-boot","close",
                                      "start-guest","resume-guest","enter-title","exit-anniversary","enter-shop","enter-commission","close-guest"))
    p.add_argument("--close-idle-manager", action="store_true", help="On handoff, also close the manager if every VM is stopped")
    p.add_argument("--probe-proof")
    p.add_argument("--reviewed-frame", action="store_true")
    p.add_argument("--partial-close-reason", help="Separately authorized incomplete cleanup, not daily success")
    a = p.parse_args(argv)
    try:
        closing = a.action in ("close","close-guest")
        need(closing or (a.partial_close_reason is None and not a.close_idle_manager), "close options require a close action")
        need(closing or (a.probe_proof is None and not a.reviewed_frame),
             "external proof options are only accepted by a close action")
        if a.action in ("session", "session-guest"):
            result = guest_host_session() if a.action == "session-guest" else locked_session()
        else:
            require_execution("gf2")
            guest = Guest(ROOT, "gf2", config("gf2"))
            check = guest_host_session if a.action.endswith("-guest") else locked_session
            if a.action == "enter-title":
                result = enter_title(guest)
            elif a.action == "exit-anniversary":
                result = exit_anniversary(guest)
            elif a.action == "enter-shop":
                result = enter_shop(guest)
            elif a.action == "enter-commission":
                result = enter_commission(guest)
            elif not closing:
                result = start_locked(guest, resume=a.action in ("resume-boot","resume-guest"), check=check)
            else:
                need(a.probe_proof and a.reviewed_frame, "fresh reviewed GF2 probe is required")
                from mumu_daily import gf2_daily_completion
                from gf2_garden_daily import policy
                if not a.partial_close_reason and policy()["close_when_idle"]:
                    a.partial_close_reason = "本次授权项目已结束，核实空闲后关闭专用实例，保留未完成项"
                result = close_locked(guest, a.probe_proof, check=check, completion_check=gf2_daily_completion,
                                      partial_reason=a.partial_close_reason)
                if a.close_idle_manager: result["manager"] = close_idle_manager(guest)
        print(json.dumps(result, ensure_ascii=False))
        return 3 if result.get("status") == "unknown_after_submission" else 0
    except (Blocked, OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
