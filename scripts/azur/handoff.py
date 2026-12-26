"""Finish an encounter after the caller has actually displayed its screenshot."""
import re

from runner import atomic_json, exclusive_lock
from .state import read, stops, timestamp


def _birth(process):
    import win32process
    return win32process.GetProcessTimes(process)["CreationTime"].isoformat()


def window_identity(hwnd, pid):
    import win32api
    import win32gui
    import win32process
    if (not win32gui.IsWindow(hwnd) or win32process.GetWindowThreadProcessId(hwnd)[1] != pid
            or win32gui.GetClassName(hwnd) != "Azp.CloudShell"):
        raise RuntimeError("The original Azur window is no longer available")
    process = win32api.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    try:
        return {"hwnd": hwnd, "pid": pid, "created": _birth(process)}
    finally:
        process.Close()


def _close(window, receipt, request):
    import win32api
    import win32con
    import win32event
    import win32gui
    hwnd, pid = window["hwnd"], window["pid"]
    # Keep a handle to the identified process until its exit is observed.
    process = win32api.OpenProcess(0x1000 | win32con.SYNCHRONIZE, False, pid)
    try:
        if _birth(process) != window["created"] or window_identity(hwnd, pid) != window:
            raise RuntimeError("Azur window or process changed after the sighting")
        atomic_json(receipt, {**request, "status": "close_requested"})
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        exited = win32event.WaitForSingleObject(process, 5000) == win32event.WAIT_OBJECT_0
        return {**request, "status": "closed" if exited else "close_unconfirmed"}
    finally:
        process.Close()


def close_finished_patrol(root, client):
    """Called under the patrol lock on a normal return, including a requested waypoint limit."""
    return close_bound_window(root / "state/azur/last-patrol-close.json", client)


def daily_idle(client, journal):
    """A historical seed hold survives closing an idle session. Never clear the order."""
    from .daily_tasks import activity_recovery_surface
    from .seeds import shop_open
    from .state import unresolved_keys
    from runner import game_day
    pending = unresolved_keys(journal.rows)
    if any(key!="home-shop" and not key.startswith("seed/") for key in pending):
        raise ValueError("Reconcile the unresolved Blue daily submission before closing")
    if any(row.get("mutation_open") for row in journal.rows.values()):
        raise ValueError("Mutation choice still open")
    for _ in range(2):
        frame = client.frame()
        if shop_open(frame) or activity_recovery_surface(frame)!="field":
            raise ValueError("Close requires an idle field outside the shop, basket and reward pages")
    client.check()
    if journal.path.stem != "daily-"+game_day() or read(journal.path,{}) != journal.rows:
        raise ValueError("Day or ledger changed before close")
    return sorted(pending)


def close_daily_idle(client, journal):
    pending = daily_idle(client, journal)
    receipt = journal.root / "state/azur/last-daily-idle-close.json"
    return close_bound_window(receipt, client, retained_orders=pending)


def close_bound_window(receipt, client, *, retained_orders=None):
    client.check()
    stop_monitor = getattr(client, "stop_monitor", None)
    if stop_monitor is not None:
        stop_monitor()
        client.check()
    client.release()
    window = window_identity(client.bound.hwnd, client.bound.pid)
    request = {"time": timestamp(), "window": window}
    if retained_orders is not None:
        request.update(window_only=True, retained_seed_orders=retained_orders)
    result = _close(window, receipt, request)
    atomic_json(receipt, result)
    return result


def close_after_share(root, event_id, execute=False):
    if not re.fullmatch("[0-9a-f]{32}", event_id):
        raise ValueError("Expected the sighting's event ID")
    folder = root / "evidence/azur/sightings" / event_id
    receipt = folder / "close.json"

    def handoff():
        event = read(root / "state/azur/latest-sighting.json", {})
        image = folder / "hit.png"
        if event.get("id") != event_id or event.get("screenshot") != str(image) or not image.is_file():
            raise RuntimeError("No screenshot for this sighting")
        if not execute:
            return {"status": "preview", "screenshot": str(image), "id": event_id}
        previous = read(receipt, None)
        if previous:
            return previous
        marker = stops(root)[1]
        content = marker.read_text("utf-8-sig").strip() if marker.is_file() else ""
        expected = "Rare Kibo candidate at " + event["time"]
        shared = re.fullmatch(r"user-paused-azur-exploration-\d{4}-\d{2}-\d{2}\s*\n" + re.escape(expected), content)
        if not event.get("window") or (content != expected and not shared):
            raise RuntimeError("The sighting's window or pause is no longer bound")
        result = _close(event["window"], receipt, {"id": event_id, "shared_at": timestamp()})
        atomic_json(receipt, result)
        return result

    if execute:
        with exclusive_lock(root / "state/azur-kibo.lock"):
            return handoff()
    return handoff()
