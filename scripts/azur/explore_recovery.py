"""Recovery limited to the same cloud session and intact point receipts."""
from hashlib import sha256
from pathlib import Path
import time

from azur_cloud import InputPaused, field, map_title, read_region_progress, words
from .state import frame_file, read, timestamp


def challenge_hold(root, points, site):
    """Validate the old non-spending challenge without changing either ledger."""
    from PIL import Image
    key = "challenge/" + site
    row = read(root/"state/azur/world.json", {}).get(key, {})
    point = next((p for p in points.get(site.split("/")[0], ())
                  if p["task"] == "challenge" and p["id"] == site), None)
    intent = row.get("intent")
    if (not point or row.get("status") not in ("pending", "unknown")
            or not row.get("time") or not row.get("evidence")
            or intent != {"task":"challenge", "site":site, "kind":point["kind"]}):
        raise ValueError("No matching unresolved challenge with a known intent")
    folder = Path(row["evidence"]).resolve()
    receipt, image = folder/"receipt.json", folder/"before.png"
    if (folder.parent != (root/"evidence/azur").resolve()
            or receipt.resolve().parent != folder or image.resolve().parent != folder
            or "task" in row or read(receipt, None) != {"task":key, **row} or not image.is_file()
            or not image.stat().st_size):
        raise ValueError("Challenge evidence is missing or does not match its original receipt")
    try:
        with Image.open(image) as original:
            if original.format != "PNG":
                raise ValueError("Expected the original pre-action PNG")
            original.verify()
    except OSError as exc:
        raise ValueError("Unreadable original challenge image") from exc
    return {"key":key, "kind":point["kind"], "status":row["status"], "submitted":row["time"],
            "receipt_sha256":sha256(receipt.read_bytes()).hexdigest(),
            "before_sha256":sha256(image.read_bytes()).hexdigest()}


def clear_field(frame, kind=None):
    from .explore_games import safe, DANGER
    from .takeoff import mount_wheel
    if not safe(frame) or mount_wheel(frame):
        return False
    rows = words(frame,(20,50,1890,1000))
    # The loot card leaves the movement HUD visible and its confetti can
    # satisfy the motion check while a reward is still being displayed.
    for row in rows:
        x, y = row["center"]
        if (780 <= x <= 1140 and 275 <= y <= 615
                and row["text"].replace(" ","") in {"获得", "获得奖励", "获得物品", "挑战奖励"}):
            return False
    text = "".join(r["text"].replace(" ","") for r in rows)
    return bool(text and not (DANGER.search(text) or (kind and kind in text)
                              or any(t in text for t in ("挑战目标","挑战剩余","挑战失败","挑战成功",
                                                         "重新挑战","选择容器","选择正确","退出挑战"))))


def confirm_field(client, folder, kind=None):
    """Check a changing world view, never dismiss an unrecognised overlay."""
    client.release()
    first = client.frame()
    if map_title(first) or read_region_progress(first).get("ok"):
        first = field(client)
    if not clear_field(first,kind):
        raise InputPaused("challenge_or_overlay_still_visible")
    time.sleep(.45)
    second = client.frame()
    if not clear_field(second,kind) or sample(first) == sample(second):
        raise InputPaused("safe_live_field_not_confirmed")
    for name, frame in (("first",first),("second",second)):
        frame_file(frame,folder/(name+".png"))
    return timestamp()


def sample(frame):
    return frame.convert("L").resize((320,180)).tobytes()


def require_rendering(client, *, seconds=15, clock=time.monotonic, sleep=time.sleep):
    """A disconnected desktop can return the last valid image indefinitely."""
    from gf2_locked import guest_host_session
    if guest_host_session().get("state") != "disconnected":
        return
    initial = sample(client.frame())
    end = clock()+seconds
    while clock()<end:
        sleep(.5)
        if sample(client.frame()) != initial:
            return
    raise InputPaused("disconnected_cloud_frame_not_refreshing")


def dorm_controls(frame):
    rows = words(frame,(1650,720,1910,865))
    text = "".join(r["text"].replace(" ","") for r in rows if r.get("score",0)>=.7)
    return "离开宿舍" in text and "H" in text


def home_controls(frame):
    rows = words(frame,(1580,675,1900,865))
    labels = {r["text"].replace(" ","") for r in rows if r.get("score",0)>=.7}
    return {"家园中枢","离开家园","H"} <= labels


def leave_residence(client, place):
    controls, question = {"home": (home_controls, "是否要离开家园"),
                          "dorm": (dorm_controls, "是否离开宿舍")}[place]
    prompts = {question + end for end in ("？","?","")}

    def button(frame):
        rows = words(frame,(400,230,1550,1000))
        names = [r["text"].replace(" ","") for r in rows if r.get("score",0)>=.75]
        if (len(names)!=len(rows) or sum(s in prompts for s in names)!=1
                or names.count("取消")!=1 or names.count("确认")!=1
                or set(names) - prompts - {"确认","取消","提示","X","×"}):
            return None
        matches = [r["center"] for r in rows if r["text"]=="确认" and r.get("score",0)>=.8]
        return matches[0] if len(matches)==1 else None
    if not controls(client.frame()):
        raise InputPaused(place+"_controls_changed")
    client.key("h")
    modal = client.wait(button,description=f"leave {place} only")
    xy = button(modal)
    if not xy or xy != button(client.frame()):
        raise InputPaused(place+"_dialog_changed")
    client.click(xy)
    client.wait(clear_field,timeout=105,description=f"safe field after leaving {place}")


def wait_for_motion(client, folder, interrupt, *, timeout=300, clock=time.monotonic, sleep=time.sleep):
    """Suspend input until frames advance, then reacquire the field before navigating."""
    import os
    from gf2_locked import guest_host_session, process_session
    client.release()
    identity = client.bound.hwnd, client.bound.pid
    session_id = process_session(os.getpid())
    end = clock()+timeout
    previous = None
    while clock() < end:
        client.check()
        if interrupt():
            raise InputPaused("daily_due_during_frame_wait")
        session = guest_host_session()
        if (session.get("id") != session_id or process_session(identity[1]) != session_id
                or (client.window.hwnd,client.window.pid) != identity):
            raise InputPaused("cloud_session_changed")
        if session.get("state") not in ("locked","unlocked","disconnected"):
            raise InputPaused("unverified_windows_session")
        try:
            frame = client.frame()
        except InputPaused as exc:
            if exc.reason not in ("cloud_frame_unchanged_after_input","unreadable_cloud_frame"):
                raise
            previous = None
        else:
            current = sample(frame)
            if previous is not None and current != previous:
                from .takeoff import mount_wheel
                if mount_wheel(frame):
                    # A mount click may already have reached the game. Never send it again.
                    check = client.frame()
                    if not mount_wheel(check):
                        raise InputPaused("mount_wheel_changed")
                    client.check()
                    client.key("esc")
                    sleep(.7)
                return confirm_field(client,folder)
            previous = current
        sleep(2)
    raise InputPaused("cloud_frame_recovery_timeout")
