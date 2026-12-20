"""MaaFramework window capture and AZP cloud session and map screens."""

from __future__ import annotations

from dataclasses import replace
from functools import cache
import json
import os
import re
import time

from azur_map import NAV, SOURCES
from azur.providers import region_progress as read_region_progress
from project_paths import runtime_root


def output(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


class CloudDisconnected(RuntimeError):
    """The official cloud page displays its recoverable 1020 exit notice."""


class ScreenTimeout(RuntimeError):
    """Frames were captured but did not reach the expected visible state."""


class InputPaused(RuntimeError):
    """The operator or a STOP marker owns the session; never retry game input."""
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def check_input_pause(shared_stop, game_stop, guard=None, *, allow_daily_under_exploration_pause=False):
    if shared_stop.exists():
        raise InputPaused("shared_STOP")
    if game_stop.exists():
        # Old explicitly exploration-only markers may coexist with scheduled daily work.
        # Unknown markers and rare-sighting holds must still stop all input.
        scope = None
        if allow_daily_under_exploration_pause:
            try:
                with game_stop.open(encoding="utf-8-sig") as stream:
                    scope = stream.read(128)
            except (OSError, UnicodeError):
                pass
        if not scope or not re.fullmatch(r"user-paused-azur-exploration-\d{4}-\d{2}-\d{2}\s*", scope):
            raise InputPaused("azur_STOP")
    if guard is not None and guard.is_interrupted():
        raise InputPaused("operator_takeover")


class CloudWindowTakeover:
    """Yield on foreground game interaction while background PostMessage input is in use."""

    def __init__(self, physical_monitor, game_in_foreground=None):
        self.physical_monitor = physical_monitor
        self.game_in_foreground = game_in_foreground
        self.was_foreground = bool(game_in_foreground and game_in_foreground())
        self.last_physical_ts = physical_monitor.last_physical_ts
        self.interrupted = False

    @classmethod
    def for_window(cls, physical_monitor, hwnd):
        guard = cls(physical_monitor)
        guard.bind(hwnd)
        return guard

    def bind(self, hwnd):
        import win32con
        import win32gui

        def game_in_foreground():
            foreground = win32gui.GetForegroundWindow()
            return bool(foreground and (
                foreground == hwnd
                or win32gui.GetAncestor(foreground, win32con.GA_ROOTOWNER) == hwnd
            ))

        self.game_in_foreground = game_in_foreground
        self.was_foreground = game_in_foreground()
        self.last_physical_ts = self.physical_monitor.last_physical_ts
        if (
            self.was_foreground
            and self.physical_monitor.is_interrupted()
            and self.physical_monitor.physical_idle_seconds() < 2
        ):
            self.interrupted = True

    def is_interrupted(self):
        if self.game_in_foreground is None:
            return False  # Cloud checks STOP before launching or finding its window.
        foreground = self.game_in_foreground()
        # Windows can drop and restore focus across a lock/RDP transition.
        # Neither focus alone nor the monitor's sticky event proves takeover.
        # Count new physical input while focused, including a recent user action
        # that brought the game to the foreground just before this poll.
        physical_ts = self.physical_monitor.last_physical_ts
        if (
            foreground
            and physical_ts != self.last_physical_ts
            and (self.was_foreground or self.physical_monitor.physical_idle_seconds() < 2)
        ):
            self.interrupted = True
        self.last_physical_ts = physical_ts
        self.was_foreground = foreground
        return self.interrupted


def background_config(config, environ):
    # Older CloudShell builds reject the optional cosmetic switch at startup.
    # Use the common command line by default; explicit settings remain opt-in.
    return config if environ.get("AZP_CLOUD_HIDE_FLOATING_BALL") else replace(config, hide_floating_ball=False)


class Cloud:
    def __init__(self, guard, start=False, *, allow_daily_under_exploration_pause=False):
        from azp import cloud
        from maa.controller import Win32Controller
        from maa.define import (
            MaaWin32InputMethodEnum as Input,
            MaaWin32ScreencapMethodEnum as Capture,
        )
        from maa.toolkit import Toolkit

        self.guard = guard
        self.sightings = None
        if guard is not None:
            from azur.rare_alerts import EncounterAlerts
            self.sightings = EncounterAlerts(runtime_root(), "cloud")
        self.allow_daily_under_exploration_pause = allow_daily_under_exploration_pause
        self.stop = runtime_root() / "STOP"
        self.game_stop = runtime_root() / "state/azur-kibo/STOP"
        self.backend = cloud.CloudBackend(
            background_config(cloud.CloudConfig.from_env(url="manjuu", auto_launch=False), os.environ)
        )
        self.check()
        if start:
            from launch_memory import before_launch
            before_launch(runtime_root(), "azur")
            self.window = self.backend.launch()
        else:
            self.window = self.backend.find_window(auto_launch=False)
        if isinstance(guard, CloudWindowTakeover) and guard.game_in_foreground is None:
            guard.bind(self.window.hwnd)
        if start and min(self.window.width, self.window.height) <= 0:
            import win32con
            import win32gui

            if win32gui.IsIconic(self.window.hwnd):
                win32gui.ShowWindow(self.window.hwnd, win32con.SW_SHOWNOACTIVATE)
        self.check()
        cloud.set_active_cloud_backend(self.backend)
        logs = runtime_root() / "logs" / "azur-kibo"
        logs.mkdir(parents=True, exist_ok=True)
        Toolkit.init_option(logs)
        self.maa = Win32Controller(
            self.window.hwnd, Capture.PrintWindow, Input.PostMessage, Input.PostMessage
        )
        if (
            not self.maa.post_connection().wait().succeeded
            or not self.maa.set_screenshot_use_raw_size(True)
        ):
            raise RuntimeError("MaaFramework could not connect to the cloud window")

    def check(self):
        if self.guard is not None:
            check_input_pause(self.stop, self.game_stop, self.guard,
                              allow_daily_under_exploration_pause=self.allow_daily_under_exploration_pause)
        if hasattr(self, "window"):
            current = self.backend.find_window(auto_launch=False)
            if (current.hwnd, current.pid) != (self.window.hwnd, self.window.pid):
                raise RuntimeError("Cloud window changed")
            if min(current.width, current.height) <= 0:
                raise RuntimeError("Cloud window has no usable client area")
            self.window = current

    def frame(self):
        from PIL import Image

        self.check()
        if not self.maa.post_screencap().wait().succeeded:
            raise RuntimeError("MaaFramework capture failed")
        image = Image.fromarray(self.maa.cached_image[:, :, ::-1])
        if getattr(self, "sightings", None) is not None:
            self.sightings.observe(image)
        return image

    def key(self, key):
        self.check()
        if not self.backend.key_press(key, gw=self.window):
            raise RuntimeError(f"Cloud key was not delivered: {key}")

    def click(self, point):
        self.check()
        if not self.backend.click(*point, gw=self.window):
            raise RuntimeError("Cloud click was not delivered")

    def wait(self, predicate, timeout=7, description=None):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            frame = self.frame()
            if predicate(frame):
                return frame
            time.sleep(0.25)
        # The interactive login extension is optional for an already bound window.
        from importlib.util import find_spec
        if find_spec("azp.cloud_session") is None:
            raise ScreenTimeout(f"Timed out waiting for {description or predicate.__name__}")
        from azp.cloud_session import _resume_screen

        screen, _ = _resume_screen(frame)
        if screen == "exit_1020":
            raise CloudDisconnected("Official cloud session exited with 1020")
        raise ScreenTimeout(
            f"Timed out waiting for {description or predicate.__name__}; last cloud screen: {screen}"
        )


def words(image, area):
    from azp.ocr_engine import ocr_roi

    return ocr_roi(image, roi=area, min_score=0.40)["items"]


def map_title(image):
    import cv2
    import numpy as np
    from PIL import Image

    path = NAV / "adventure-title.png"
    gray = image.convert("L").resize((1920, 1080), Image.Resampling.BILINEAR)
    with Image.open(path) as template:
        score = cv2.matchTemplate(
            np.asarray(gray.crop((15, 1, 286, 106))),
            np.asarray(template.convert("L")),
            cv2.TM_CCOEFF_NORMED,
        ).max()
    if score >= 0.78:
        return True
    return any("冒险地图" in v["text"] for v in words(image, (0, 0, 440, 170)))


def observed_hud(image):
    from azp.vision import check_hud_state

    hud = check_hud_state(image)
    if (
        not hud["in_world_hud"]
        and not hud["loading"]
        and not hud["confirm_dialog"]
        and hud["hp_bright_ratio"] > 0.20
    ):
        # On dark roofs the cloud video loses the flying skill-slot anchor. These
        # three separate on-screen controls positively identify the mounted field.
        controls = "".join(
            v["text"] for v in words(image, (1535, 540, 1897, 871))
        ).replace(" ", "")
        if all(text in controls for text in ("提升高度", "降低高度", "退出骑乘")):
            hud = {**hud, "in_world_hud": True, "is_flying": True}
    return hud


def world(image):
    hud = observed_hud(image)
    return hud["in_world_hud"] and not hud["loading"] and not hud["confirm_dialog"]


def stable_field(client, frame, *, observe=None, stop_when=None):
    def clear(image):
        if observe is not None:
            observe(image)
        if stop_when and stop_when(image):
            return True
        hud = observed_hud(image)
        return (
            hud["in_world_hud"]
            and not hud["loading"]
            and not hud["confirm_dialog"]
            and not hud["hazard_vignette"]
            and not hud["in_combat"]
        )

    return (
        frame
        if clear(frame)
        else client.wait(clear, timeout=8, description="safe world HUD")
    )


def open_map_from_combat(client):
    frame = client.frame()
    hud = observed_hud(frame)
    if not hud["in_combat"]:
        # The mounted combat overlay can replace the normal health bar. Require
        # both the mount controls and an active combat readout before opening M.
        controls = "".join(v["text"] for v in words(frame, (1450, 405, 1900, 883)))
        if "降低高度" not in controls or "退出骑乘" not in controls:
            return False
        overlay = "".join(v["text"] for v in words(frame, (0, 160, 1460, 950))).upper()
        if "COMBO" not in overlay and "DAMAGE" not in overlay:
            return False
    client.key("m")
    client.wait(map_title, description="adventure map after combat")
    return True


@cache
def receipt_template():
    import numpy as np
    from PIL import Image

    root = SOURCES / "ok-ap/ok_templates"
    annotations = json.loads((root / "coco_annotations.json").read_text("utf-8-sig"))
    category = next(
        row["id"] for row in annotations["categories"] if row["name"] == "claim_popup"
    )
    sample = next(
        row for row in annotations["annotations"] if row["category_id"] == category
    )
    source = next(
        row for row in annotations["images"] if row["id"] == sample["image_id"]
    )
    x, y, w, h = map(int, sample["bbox"])
    with Image.open(root / source["file_name"]) as image:
        return np.asarray(image.convert("L").crop((x, y, x + w, y + h)))


def close_receipt_point(image):
    """ok-ap's claim_popup label plus the cloud client's explicit dismissal prompt."""
    import cv2
    import numpy as np
    from PIL import Image

    gray = image.convert("L").resize((1920, 1080), Image.Resampling.BILINEAR)
    area = np.asarray(gray.crop((746, 238, 1164, 501)))
    score = cv2.matchTemplate(area, receipt_template(), cv2.TM_CCOEFF_NORMED).max()
    if score < 0.85:
        return None
    labels = words(image, (540, 685, 1390, 945))
    close = [v["center"] for v in labels if "空白" in v["text"] and "关闭" in v["text"]]
    return close[0] if len(close) == 1 else None


def check_duplicate_login(frame):
    if any("重复登录" in v["text"] and v.get("score", 0) >= .85
           for v in words(frame, (665, 454, 1250, 620))):
        raise InputPaused("duplicate_login")


def entrance(client, *, allow_home=False):
    from azp.cloud_session import _resume_screen

    sent = []
    last = None
    stable = 0
    stable_scene = None
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        im = client.frame()
        scene = "world" if world(im) else None
        if scene is None and allow_home:
            from azur.daily_tasks import activity_recovery_surface
            if activity_recovery_surface(im) == "field":
                scene = "home"
        if scene is not None:
            stable = stable + 1 if scene == stable_scene else 1
            stable_scene = scene
            if stable >= 3:
                return {"screen": scene, "actions": sent}
            time.sleep(0.4)
            continue
        stable = 0
        if map_title(im) or read_region_progress(im)["ok"]:
            return {"screen": "map", "actions": sent}
        state, point = _resume_screen(im)
        if state in ("manual_sign_in_required", "unrecognized_game_exit"):
            raise RuntimeError(state)
        if state == "waiting":
            gift = words(im, (75, 75, 610, 268))
            check_duplicate_login(im)
            if getattr(client,"explore_frames",None) is not None and not {"leave_dorm","leave_home"}.intersection(sent):
                from azur.explore_recovery import dorm_controls, home_controls, leave_residence
                place = "dorm" if dorm_controls(im) else "home" if home_controls(im) else None
                if place:
                    leave_residence(client,place)
                    sent.append("leave_"+place)
                    deadline = max(deadline,time.monotonic()+12)
                    continue
            if any("礼赠" in v["text"] for v in gift):
                state = "gift_back"
            else:
                point = close_receipt_point(im)
                if point is not None:
                    state = "dismiss_receipt"
        if state != "waiting" and state != last:
            if state in sent and not (
                state == "gift_back" and last == "dismiss_receipt"
            ):
                raise RuntimeError(f"Startup returned to {state}")
            if state == "gift_back":
                client.key("esc")
            elif point is not None:
                client.click(point)
            else:
                raise RuntimeError(f"Button unavailable on {state}")
            last = state
            sent.append(state)
            output({"startup_action": state})
        time.sleep(0.8)
    raise RuntimeError(f"Cloud startup timed out after {sent}")


def open_map(client):
    frame = client.wait(
        lambda im: world(im) or map_title(im) or read_region_progress(im)["ok"],
        description="world or adventure map",
    )
    if world(frame):
        client.key("m")
        try:
            return client.wait(map_title)
        except ScreenTimeout:
            # A map key immediately after closing an overlay can be ignored.
            # Retry only if the world is still visible on two fresh frames.
            if not world(client.frame()):
                raise
            time.sleep(0.3)
            if not world(client.frame()):
                raise
            client.key("m")
            return client.wait(map_title)
    if read_region_progress(frame)["ok"]:
        client.key("esc")
        return client.wait(
            lambda im: map_title(im) and bool(exploration_button(im)),
            description="closed region drawer",
        )
    if map_title(frame):
        return frame
    raise RuntimeError("Open-world HUD or adventure map required")


def exploration_button(frame):
    return [
        v["center"]
        for v in words(frame, (1750, 750, 1919, 878))
        if "探索度" in v["text"]
    ]


def field(client):
    frame = client.frame()
    if world(frame):
        return frame
    current = open_map(client)
    if getattr(client, "farm_map_controls", False) is True:
        from azur.farm_tracking import drawer
        if drawer(current):
            client.key("esc")
            current=client.wait(lambda f:world(f) or (map_title(f) and drawer(f) is None),description="base adventure map")
            if world(current):
                return current
        if any("世界地图" in r["text"] for r in words(current,(1650,940,1918,1067))):
            client.click((1868,45))
            return client.wait(world,description="world after verified map close button")
    client.key("m")
    return client.wait(world)


def panel(client):
    im = client.frame()
    result = read_region_progress(im)
    if not result["ok"]:
        im = open_map(client)
        button = exploration_button(im)
        if len(button) != 1:
            im = client.wait(
                lambda f: len(exploration_button(f)) == 1,
                description="exploration progress button",
            )
            button = exploration_button(im)
        client.click(button[0])
        im = client.wait(
            lambda f: read_region_progress(f)["ok"],
            description="readable regional counters",
        )
        result = read_region_progress(im)
    return im, result


def audit_regions(client, map_id=None):
    from azp.vision import mask_uid_image

    regions = {}
    im, current = panel(client)
    first = current["region"]
    while current["region"] not in regions:
        name = current["region"]
        regions[name] = current["kibo_puzzles"]
        if map_id is not None:
            count = regions[name]
            region = "".join(c for c in name if c.isalnum())[:30]
            folder = runtime_root() / "evidence/azur-kibo/regions" / map_id
            path = folder / f"{region}-{count['completed']}-of-{count['total']}.png"
            if not path.exists():
                mask_uid_image(im, str(path))
        # The right arrow rotates through the in-game list in the open region panel.
        client.click((1862, 110))

        def advanced(frame):
            p = read_region_progress(frame)
            return p["ok"] and p["region"] != name

        im = client.wait(advanced)
        current = read_region_progress(im)
    if current["region"] != first:
        raise RuntimeError("Region selector did not return to its starting panel")
    return regions
