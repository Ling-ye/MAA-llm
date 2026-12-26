"""Observe the bound window during movement, combat and idle, including between inputs."""

from contextlib import contextmanager
import re
from threading import Event, RLock, Thread
from uuid import uuid4

from azur_cloud import InputPaused, output, world
from project_paths import runtime_root
from runner import atomic_json
from .handoff import _close, window_identity
from .rare_alerts import record
from .session import Session, Sighting, Watch
from .state import stops, timestamp


class MinimapSighting(Sighting):
    def __init__(self, event):
        super().__init__("Stopped at a suspected special Kibo")
        self.event = event


class MinimapWatch(Watch):
    stage = "quest"
    close_on_hit = False

    def observe(self, frame, release, pause):
        import numpy as np

        if self.latched:
            raise MinimapSighting(self.event)
        hit = self.detector.find(np.asarray(frame.convert("RGB")))
        if (
            hit is None
            or hit["source"] != "community_minimap_candidate"
            or not world(frame)
        ):
            return

        event_id = uuid4().hex
        event = {
            "id": event_id,
            "stage": self.stage,
            "status": "suspected",
            "time": timestamp(),
            "hit": hit,
            "last_player_fix": self.last_fix,
            "window": self.identity,
        }
        self.event = event
        self.latched = True
        latest = self.root / "state/azur/latest-sighting.json"
        folder = self.root / "evidence/azur/sightings" / event_id
        try:
            release()
        except (OSError, RuntimeError) as exc:
            event["release_error"] = str(exc)
        try:
            stop = stops(self.root)[1]
            stop.parent.mkdir(parents=True, exist_ok=True)
            with stop.open("x", encoding="utf-8") as marker:
                marker.write("Rare Kibo candidate at " + event["time"] + "\n")
        except FileExistsError:
            try:
                with stop.open("r+", encoding="utf-8-sig") as marker:
                    if re.fullmatch(
                        r"user-paused-azur-exploration-\d{4}-\d{2}-\d{2}\s*",
                        marker.read(),
                    ):
                        marker.write("\nRare Kibo candidate at " + event["time"] + "\n")
            except (OSError, UnicodeError) as exc:
                event["stop_error"] = str(exc)
        except OSError as exc:
            event["stop_error"] = str(exc)
        try:
            alert = record(self.root, frame, hit, stage=self.stage, event_id=event_id)
            event.update(
                rare_alert_id=alert["id"],
                screenshot=alert["marked_image"],
                marked_image=alert["marked_image"],
            )
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            event["screenshot_error"] = str(exc)
        if self.close_on_hit:
            try:
                event["window_close"] = _close(
                    self.identity,
                    folder / "close.json",
                    {"id": event_id, "time": event["time"]},
                )
            except (OSError, RuntimeError) as exc:
                event["window_close"] = {
                    "status": "close_unconfirmed",
                    "reason": str(exc),
                }
        try:
            if self.close_on_hit:
                atomic_json(folder / "close.json", event["window_close"])
            atomic_json(folder / "sighting.json", event)
            atomic_json(latest, event)
        except OSError as exc:
            event["receipt_error"] = str(exc)
        try:
            output({self.stage + "_sighting": event})
        finally:
            raise MinimapSighting(event)


class MonitoredSession(Session):
    farm_map_controls = False
    _monitor = None

    def __init__(self, *args, **kwargs):
        self.exploration_marker = None
        if kwargs.get("allow_daily_under_exploration_pause"):
            path = stops(runtime_root())[1]
            self.exploration_marker = path.stat() if path.exists() else None
        self.passive_alerts = None
        self.frame_lock = RLock()
        self.monitor_error = None
        self.attack_check = None
        self.verify_attack_frame = None
        super().__init__(*args, **kwargs)

    def check(self):
        if self.monitor_error is not None:
            raise self.monitor_error
        if self.watch.latched:
            raise MinimapSighting(self.watch.event)
        if (
            getattr(self, "allow_daily_under_exploration_pause", False)
            and self.game_stop.exists()
        ):
            current = self.game_stop.stat()
            old = self.exploration_marker
            if old is None or (current.st_ino, current.st_mtime_ns) != (
                old.st_ino,
                old.st_mtime_ns,
            ):
                raise InputPaused("azur_STOP")
        super().check()

    def frame(self):
        with self.frame_lock:
            frame = super().frame()
            if self.passive_alerts is not None:
                self.passive_alerts.observe(frame)
            return frame

    def post(self, hwnd, msg, value, param):
        check = (
            self.attack_check
            if msg == 0x0201 or (msg == 0x0100 and value == ord("E"))
            else None
        )
        # Slow nameplate OCR must leave the HUD monitor free to interrupt the attack.
        verify = check(self.frame()) if check else None
        with self.frame_lock:
            self.verify_attack_frame = verify
            try:
                return super().post(hwnd, msg, value, param)
            finally:
                self.verify_attack_frame = None

    def stop_monitor(self):
        # Drain in-flight capture before WM_CLOSE. A failure already observed
        # by the worker must still veto closure (including a rare sighting).
        if self._monitor is not None:
            done, worker = self._monitor
            done.set()
            worker.join()
            self._monitor = None
        if self.watch.latched:
            raise MinimapSighting(self.watch.event)
        if self.monitor_error is not None:
            raise self.monitor_error

    @contextmanager
    def monitoring(self):
        self.watch.identity = window_identity(self.bound.hwnd, self.bound.pid)
        done = Event()

        def monitor():
            while not done.wait(0.25):
                try:
                    with self.frame_lock:
                        super(MonitoredSession, self).frame()
                except Exception as exc:
                    with self.frame_lock:
                        self.monitor_error = exc
                    return

        worker = Thread(
            target=monitor, name="azur-" + self.watch.stage + "-hud", daemon=True
        )
        worker.start()
        self._monitor = done, worker
        try:
            yield
        finally:
            self.stop_monitor()


class FarmWatch(MinimapWatch):
    stage = "farm"
    close_on_hit = True


class FarmSession(MonitoredSession):
    farm_map_controls = True
