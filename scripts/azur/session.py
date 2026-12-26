"""Bind upstream capture and input to one CloudShell. All world stages share the sighting latch."""
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
import os
import sys
import time
from uuid import uuid4

from azur_cloud import Cloud, CloudWindowTakeover, InputPaused, check_input_pause, entrance, world, words
from project_paths import runtime_root
from runner import atomic_json, exclusive_lock
from .state import frame_file, stops, timestamp


class Sighting(RuntimeError):
    pass


class ChallengeScreenLost(RuntimeError):
    pass


class ExplorationFrames:
    """A static map is legitimate. Input followed by persistently identical frames is not."""
    def __init__(self):
        self.last = None
        self.sent = None

    def submitted(self):
        if self.sent is None and self.last is not None:
            self.sent = time.monotonic()

    def observe(self, frame):
        import hashlib
        sample = frame.convert("L").resize((320,180))
        lo, hi = sample.getextrema()
        if hi - lo < 8:
            raise InputPaused("unreadable_cloud_frame")
        digest = hashlib.blake2s(sample.tobytes()).digest()
        if digest != self.last:
            self.last, self.sent = digest, None
        elif self.sent is not None and time.monotonic() - self.sent > 4:
            raise InputPaused("cloud_frame_unchanged_after_input")


class Watch:
    def __init__(self, root, detector):
        self.root = root
        self.detector = detector
        self.atlas = None
        self.last_fix = None
        self.latched = False
        self.window = None
        self.verify_patrol_area = False
        self.survey = False
        self.hover = None

    def fix(self, atlas, xy):
        self.atlas = atlas
        self.last_fix = {"map": atlas.map["Id"], "atlas_xy": list(map(float, xy)), "time": timestamp()}

    def observe(self, frame, release, pause):
        if self.latched:
            raise Sighting("Rare candidate already latched")
        if self.verify_patrol_area:
            from .patrol_area import excluded
            fix = self.last_fix
            if not fix or excluded(fix["map"], fix["atlas_xy"]):
                return
        import numpy as np
        hit = self.detector.find(np.asarray(frame.convert("RGB")))
        if hit is None:
            return
        if self.survey and not world(frame):
            return
        self.latched = True
        stamp = timestamp()
        folder = self.root / "evidence/azur/sightings" / uuid4().hex
        event = {"id": folder.name, "status": "paused", "time": stamp, "hit": hit, "last_player_fix": self.last_fix,
                 "player_at_sighting": None, "evidence": str(folder), "menu_confirmed": False}
        stop = stops(self.root)[1]
        try:
            release()
        except (OSError, RuntimeError) as exc:
            event["release_error"] = str(exc)
        if self.survey and self.hover is not None and "release_error" not in event:
            try:
                event["hover"] = self.hover(frame)
            except Exception as exc:
                # The sighting and STOP must survive even if the post-stop check fails.
                event["hover"] = {"status":"unconfirmed","reason":str(exc)}
        stop.parent.mkdir(parents=True, exist_ok=True)
        with suppress(FileExistsError):
            with stop.open("x", encoding="utf-8") as marker:
                marker.write("Rare Kibo candidate at " + stamp + "\n")
        if self.survey:
            import re
            with stop.open("r+", encoding="utf-8") as marker:
                if re.fullmatch(r"user-paused-azur-exploration-\d{4}-\d{2}-\d{2}\s*", marker.read().removeprefix("\ufeff")):
                    marker.write("\nRare Kibo candidate at " + stamp + "\n")
        latest = self.root / "state/azur/latest-sighting.json"
        # Save the actual detection frame before menu transitions or client shutdown.
        # Only advertise a screenshot after the image writer has returned successfully.
        try:
            if world(frame):
                path = folder / "hit.png"
                frame_file(frame, path)
                event["screenshot"] = str(path)
                from PIL import Image
                if isinstance(frame, Image.Image):
                    from .rare_alerts import record
                    alert = record(self.root, frame, hit, stage="world")
                    if alert is not None:
                        event["rare_alert_id"] = alert["id"]
                        event["marked_image"] = alert["marked_image"]
            else:
                event["reason"] = "candidate_outside_confirmed_world"
        except (OSError, RuntimeError, ValueError) as exc:
            event["screenshot_error"] = str(exc)
        atomic_json(latest, event)
        try:
            if not self.survey and event.get("screenshot") and "release_error" not in event:
                event["menu_confirmed"] = pause(frame)
        except (RuntimeError, OSError, ValueError) as exc:
            event["menu_error"] = str(exc)
        try:
            if event.get("screenshot") and self.atlas is not None:
                from azur_navigation import minimap_position
                pos = minimap_position(self.atlas, frame, near=None)
                if pos is not None:
                    event["player_at_sighting"] = {"map": self.atlas.map["Id"],
                                                   "atlas_xy": pos[0].tolist(), "inliers": pos[1]}
                    if hit["source"] == "community_minimap_candidate":
                        x1, y1, x2, y2 = hit["bbox"]
                        icon = pos[2] @ [(x1+x2)/2, (y1+y2)/2, 1]
                        event["minimap_icon_projection"] = icon.tolist()
        except (ValueError, RuntimeError, OSError) as exc:
            event["evidence_error"] = str(exc)
        if self.window is not None and event.get("screenshot"):
            from .handoff import window_identity
            try:
                event["window"] = window_identity(self.window.hwnd, self.window.pid)
            except (OSError, RuntimeError) as exc:
                event["window_error"] = str(exc)
        atomic_json(folder / "sighting.json", event)
        atomic_json(latest, event)
        raise Sighting("Rare Kibo candidate; input stopped and sighting saved")


class Session(Cloud):
    def __init__(self, guard, watch, start=False, *, allow_daily_under_exploration_pause=False,
                 exploration_resume_id=None):
        self.exploration_resume_id = exploration_resume_id
        self.watch = watch
        super().__init__(guard, start=start,
                         allow_daily_under_exploration_pause=allow_daily_under_exploration_pause)
        self.raw = self.backend
        self.bound = self.window
        if watch:
            # World already applies its established sighting pause gate.
            self.sightings = None
            watch.window = self.bound
            if getattr(watch,"survey",False) is True:
                watch.hover = self.hover_on_sighting
        self.held = set()
        self.buttons = {}
        self.challenge_screen = None
        self.survey_guard = None

    def check(self):
        if getattr(self, "exploration_resume_id", None):
            from .state import check_exploration_pause
            check_exploration_pause(runtime_root(), self.exploration_resume_id)
        super().check()
        locked = getattr(self, "explore_locked_check", None)
        if locked:
            locked()

    def hover_on_sighting(self, frame):
        from .sweep_hover import stop_and_verify

        def brake():
            self.check()
            if not self.raw.key_press("s", hold=.08, gw=self.bound):
                raise RuntimeError("Flight brake was not delivered")

        # Reading through Session.frame would recursively dispatch the latched alert.
        return stop_and_verify(frame, lambda: Cloud.frame(self), brake)

    def release(self):
        # Release only this session's keys and only to its original window.
        if not self.held and not self.buttons:
            return
        current = self.raw.find_window(auto_launch=False)
        if (current.hwnd, current.pid) != (self.bound.hwnd, self.bound.pid):
            return
        for vk in tuple(self.held):
            if not self.raw.key_up(vk, gw=self.bound):
                raise RuntimeError("Cloud key release failed")
            self.held.discard(vk)
        for up, param in tuple(self.buttons.items()):
            if not self.raw._post(current.hwnd, up, 0, param):
                raise RuntimeError("Cloud button release failed")
            del self.buttons[up]

    def pause(self, frame):
        if not world(frame) or self.guard.is_interrupted() or stops(runtime_root())[0].exists():
            return False
        current = self.raw.find_window(auto_launch=False)
        if (current.hwnd, current.pid) != (self.bound.hwnd, self.bound.pid):
            return False
        if not self.raw.key_press("esc", gw=self.bound):
            return False
        for _ in range(3):
            time.sleep(0.3)
            screen = self.raw.capture(gw=self.bound)
            labels = "".join(r["text"] for r in words(screen, (0, 0, 1920, 1080)))
            if sum(s in labels for s in ("家园中枢", "星临图志", "星源之庭")) >= 2:
                return True
        return False

    def frame(self):
        im = super().frame()
        if getattr(self, "explore_frames", None):
            self.explore_frames.observe(im)
        if self.watch:
            self.watch.observe(im, self.release, self.pause)
        if getattr(self, "survey_guard", None) is not None:
            self.survey_guard(im)
        return im

    def post(self, hwnd, msg, value, param):
        # AZP minigames and puzzle helpers use the active backend internally.
        # Its final dispatch and reads share the guard even inside an upstream loop.
        from azp.cloud_protocol import WM_KEYDOWN, WM_KEYUP, WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONUP
        if hwnd != self.bound.hwnd:
            raise RuntimeError("Input selected another window")
        if msg not in (WM_KEYUP, 0x0202, 0x0205, 0x0208, 0x020C):
            self.check()
            if self.watch and msg in (WM_KEYDOWN, WM_LBUTTONDOWN, WM_RBUTTONDOWN, 0x0207):
                im = self.frame()
                if getattr(self, "verify_attack_frame", None):
                    self.verify_attack_frame(im)
                if (self.challenge_screen and msg == WM_KEYDOWN and value in (ord("E"), ord("R"), ord("F"))
                        and not self.challenge_screen(im)):
                    raise ChallengeScreenLost("Challenge bindings are no longer visible")
                self.check()
        sent = self.raw._post(hwnd, msg, value, param)
        if sent:
            if (getattr(self, "explore_frames", None) and
                    msg in (WM_KEYDOWN, WM_LBUTTONDOWN, WM_RBUTTONDOWN, 0x0207)):
                self.explore_frames.submitted()
            if msg == WM_KEYUP:
                self.held.discard(value)
            elif msg == WM_KEYDOWN:
                self.held.add(value)
            elif msg in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, 0x0207):
                self.buttons[msg+1] = param
            elif msg in (WM_LBUTTONUP, WM_RBUTTONUP, 0x0208):
                self.buttons.pop(msg, None)
        return sent


def other_worker(host):
    own = {os.getpid()}
    # The Windows venv redirector remains alive with the same command line.
    # Count it only when it is the actual launcher of this interpreter.
    if os.name == "nt" and sys.prefix != sys.base_prefix:
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        parent = os.getppid()
        handle = kernel.OpenProcess(0x1000, False, parent)
        if handle:
            try:
                buf = ctypes.create_unicode_buffer(32768)
                length = wintypes.DWORD(len(buf))
                if (kernel.QueryFullProcessImageNameW(wintypes.HANDLE(handle),0,buf,ctypes.byref(length))
                        and Path(buf.value) == Path(sys.executable)):
                    own.add(parent)
            finally:
                kernel.CloseHandle(wintypes.HANDLE(handle))
    return any(row["game"] == "worker" and row["pid"] not in own for row in host)


def wait_daily_frame(client, *, seconds=30, clock=time.monotonic, sleep=time.sleep):
    """Do not send login input until the original client is rendering in this session."""
    from gf2_locked import process_session
    from scheduled_window_probe import check_window
    from subprocess import TimeoutExpired

    pid, hwnd = client.window.pid, client.window.hwnd
    if not pid or not hwnd or process_session(pid) != process_session(os.getpid()):
        raise RuntimeError("CloudShell is not in the caller's Windows session")
    deadline = clock() + seconds
    while clock() < deadline:
        client.check()
        try:
            ready = check_window("azur", pid)
        except TimeoutExpired:
            ready = False
        client.check()
        if (client.window.pid, client.window.hwnd) != (pid, hwnd):
            raise RuntimeError("CloudShell changed during the startup frame check")
        if ready and clock() < deadline:
            # The actual controller can still be blank after a successful independent probe.
            frame = client.frame()
            client.check()
            if any(hi - lo >= 8 for lo, hi in frame.getextrema()) and clock() < deadline:
                return
        sleep(0.5)
    raise RuntimeError("No readable AZP CloudShell frame; no game-entry input sent")


@contextmanager
def connect(world_task, *, start=False, allow_daily_under_exploration_pause=False,
            verify_patrol_area=False, allow_quest_under_exploration_pause=False, farm=False, farm_under_exploration_pause=False, quest=False,
            survey=False, survey_under_exploration_pause=False, exploration=False, locked_check=None):
    if exploration and (not world_task or farm or survey or quest):
        raise ValueError("Exploration requires its own world session")
    scoped = allow_daily_under_exploration_pause or allow_quest_under_exploration_pause
    if world_task and scoped:
        raise ValueError("Only the daily and quest workflows can use an explicitly exploration-only pause")
    if farm_under_exploration_pause and not (farm and world_task):
        raise ValueError("Exploration-pause farm scope requires the farm workflow")
    if survey and (not world_task or farm or quest):
        raise ValueError("Flight survey requires the dedicated world session")
    if survey_under_exploration_pause and not survey:
        raise ValueError("Only the dedicated survey may use its exploration pause option")
    scoped = scoped or farm_under_exploration_pause or survey_under_exploration_pause
    root = runtime_root()
    if not os.environ.get("MAA_RUNTIME_ROOT"):
        raise ValueError("Set MAA_RUNTIME_ROOT to the shared game runtime before execution")
    with exclusive_lock(root / "state/azur-kibo.lock"), ExitStack() as stack:
        resume = os.environ.get("AZUR_EXPLORE_RESUME_ID") if exploration else None
        if resume:
            from .state import check_exploration_pause
            check_exploration_pause(root, resume)
            scoped = True
        check_input_pause(*stops(root), allow_daily_under_exploration_pause=scoped)
        daily = not (world_task or quest or farm)
        existing = []
        if (daily and start) or exploration:
            # Recheck under the game lock. Never launch a second shell over an unreadable one.
            from scheduled_daily import inventories, route_ready
            host = inventories()
            if exploration and other_worker(host):
                raise InputPaused("another_game_worker")
            existing = route_ready("azur", host)
            if exploration and not existing and not start:
                raise RuntimeError("No cloud window to attach to. Use --start to launch")
            if locked_check:
                locked_check()
        fork = Path(os.environ.get("AZP_ROOT", ""))
        if not fork.is_absolute() or not (fork / "azp/kibo_wheel.py").is_file():
            raise ValueError("Set AZP_ROOT to the installed azp-cli cloud fork with badge recognition")
        if start and not (fork / "azp/cloud_session.py").is_file():
            raise ValueError("--start needs the azp-cli cloud login extension")
        sys.path.insert(0, str(fork))
        stack.callback(sys.path.remove, str(fork))
        from azp import cloud, coop
        from azur_flight_scan import FlightIcons
        session_type, watch_type = Session, Watch
        if quest:
            from .minimap_watch import MonitoredSession, MinimapWatch
            session_type, watch_type = MonitoredSession, MinimapWatch
        if farm:
            from .farm_watch import FarmSession, FarmWatch
            session_type, watch_type = FarmSession, FarmWatch
        watch = watch_type(root, FlightIcons(minimap_only=farm or quest)) if world_task or quest else None
        if watch:
            watch.verify_patrol_area = verify_patrol_area
            watch.survey = survey
        stack.callback(cloud.set_active_cloud_backend, cloud.get_active_cloud_backend())
        monitor = stack.enter_context(coop.PhysicalInputMonitor())
        client = session_type(CloudWindowTakeover(monitor), watch, start=start and not existing,
                              allow_daily_under_exploration_pause=scoped,
                              **({"exploration_resume_id": resume} if resume else {}))
        if exploration:
            client.explore_locked_check = locked_check
            client.explore_cold_start = not existing
            client.use_current_mount = True
        if quest:
            from .rare_alerts import EncounterAlerts
            client.passive_alerts = EncounterAlerts(root, "quest")
        if client.sightings is not None:
            client.sightings.stage = "quest" if allow_quest_under_exploration_pause else "cloud"
        client.backend = cloud.CloudBackend(
            client.raw.config, _post_message_fn=client.post,
            _find_window_fn=lambda: client.raw.find_window(auto_launch=False),
            _capture_fn=lambda window: client.frame())
        cloud.set_active_cloud_backend(client.backend)
        stack.callback(client.release)
        if daily or exploration:
            if existing and client.window.pid != existing[0]["pid"]:
                raise RuntimeError("Preflight CloudShell process changed before binding")
            wait_daily_frame(client)
        if exploration:
            client.explore_frames = ExplorationFrames()
            from .explore_recovery import require_rendering
            require_rendering(client)
        if farm or quest:
            stack.enter_context(client.monitoring())
        if start:
            if quest:
                from .quests.panel import journal_open
                if not journal_open(client.frame()):
                    entrance(client, allow_home=True)
            elif survey:
                entrance(client, allow_home=True)
            elif world_task or farm:
                entrance(client)
            else:
                entrance(client, allow_home=True)
        yield client
