import os
import json
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from subprocess import TimeoutExpired
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import scheduled_daily as batch
from azur.session import wait_daily_frame
from azur_cloud import InputPaused


class CloudRouteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, {"MAA_RUNTIME_ROOT": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        for target, result in (
            ("project_paths.settings", {"cloud_desktop": "verified-rdp"}),
            ("gf2_locked.guest_host_session", {"id": 7, "connection_state": 4, "state": "disconnected"}),
            ("gf2_locked.process_session", 7),
            ("workflow.windows_sessions", (3, 7, 123)),
            ("workflow.active_wts_desktops", []),
            ("workflow.windows_game_processes", {"SessionId": 7, "ShellVisible": True})):
            fixture = patch(target, return_value=result)
            setattr(self, target.split(".")[-1], fixture.start())
            self.addCleanup(fixture.stop)

    @patch("launch_memory.available_mib", return_value=32768)
    def test_wait_selects_only_missing_azur_when_disconnected(self, _memory):
        now = dt.datetime.now(dt.timezone.utc)
        day = batch.game_day(now)
        path = self.root / "state/scheduled-daily" / (day + ".json")
        path.parent.mkdir(parents=True)
        previous = {game: {"reported": True} for game in batch.ORDER[:-1]}
        path.write_text(json.dumps({"game_day": day, "results": previous}), encoding="utf8")
        policy = {"games": [{"game": name} for name in batch.ORDER], "max_attempts": 3}
        result, code = batch.step(SimpleNamespace(action="wait"), self.root, policy,
                                  observe=lambda: [], clock=now, expected_day=day)
        self.assertEqual((code, result["status"], result["game"]), (0, "ready", "azur"))
        self.assertEqual(result["existing_client"], [])
        self.assertIn("--start", result["manual_checklist"][0])
        journal = json.loads(path.read_text("utf8"))
        self.assertEqual(journal["results"], previous)
        self.assertEqual(journal["selected"], "azur")

    def test_cloud_pair_on_retained_original_desktop(self):
        for game in ("azur", "endfield"):
            self.assertEqual(batch.route_ready(game, []), [])
        self.windows_game_processes.assert_called_with(7, 123, cloud=True)

    def test_locked_console_and_locked_rdp(self):
        self.guest_host_session.return_value = {"id": 7, "connection_state": 0, "state": "locked"}
        for console, protocol in ((7, 0), (3, 2)):
            self.windows_sessions.return_value = (console, 7, 123)
            self.active_wts_desktops.return_value = [(7, protocol)]
            self.assertEqual(batch.route_ready("azur", []), [])
        self.active_wts_desktops.return_value = [(7, 2), (3, 0)]
        with self.assertRaises(RuntimeError):
            batch.route_ready("azur", [])

    def test_concurrent_or_changed_desktop_cannot_launch(self):
        self.active_wts_desktops.return_value = [(3, 0)]
        with self.assertRaises((ValueError, RuntimeError)):
            batch.route_ready("azur", [])
        self.active_wts_desktops.return_value = []
        self.windows_sessions.side_effect = [(3, 7, 123), (3, 7, 124)]
        with self.assertRaisesRegex(RuntimeError, "not stable"):
            batch.route_ready("azur", [])

    def test_no_opt_in_and_unverified_owner(self):
        self.settings.return_value = {}
        with self.assertRaises((ValueError, RuntimeError)):
            batch.route_ready("azur", [])
        self.settings.return_value = {"cloud_desktop": "verified-rdp"}
        self.windows_game_processes.side_effect = RuntimeError("unverified owner")
        with self.assertRaisesRegex(RuntimeError, "unverified owner"):
            batch.route_ready("azur", [])

    def test_existing_unreadable_or_duplicate_window_never_relaunches(self):
        host = [{"name":"azp-cloud", "game":"azur", "pid":42}]
        for hits in (host, host * 2):
            with self.assertRaisesRegex(RuntimeError, "no verifiable current frame"):
                batch.route_ready("azur", hits, window=lambda *_: False)
        self.windows_game_processes.assert_not_called()

    def test_stop_and_exploration_scope(self):
        marker = self.root / "state/azur-kibo/STOP"
        marker.parent.mkdir(parents=True)
        marker.write_text("user-paused-azur-exploration-2026-12-01")
        self.assertEqual(batch.route_ready("azur", []), [])
        marker.write_text("rare-sighting")
        with self.assertRaises(InputPaused):
            batch.route_ready("azur", [])


class StartupFrameTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock(window=SimpleNamespace(pid=43, hwnd=12))
        self.client.frame.return_value.getextrema.return_value = [(0, 255)] * 3
        self.tick = 0

    def wait(self):
        def advance(delay):
            self.tick += delay
        wait_daily_frame(self.client, seconds=1, clock=lambda: self.tick, sleep=advance)

    @patch("gf2_locked.process_session", return_value=7)
    @patch("scheduled_window_probe.check_window", side_effect=[False, True])
    def test_wait_for_real_frame(self, probe, session):
        self.wait()
        probe.assert_called_with("azur", 43)
        self.assertEqual(probe.call_count, 2)
        self.client.click.assert_not_called()

    @patch("gf2_locked.process_session", return_value=7)
    @patch("scheduled_window_probe.check_window", side_effect=[TimeoutExpired("probe", 8), False])
    def test_no_frame_no_input(self, probe, session):
        with self.assertRaisesRegex(RuntimeError, "no game-entry input"):
            self.wait()
        self.client.click.assert_not_called()
        self.client.key.assert_not_called()

    @patch("gf2_locked.process_session", return_value=7)
    @patch("scheduled_window_probe.check_window", return_value=True)
    def test_controller_black_after_positive_probe(self, probe, session):
        self.client.frame.return_value.getextrema.return_value = [(2, 4)] * 3
        with self.assertRaisesRegex(RuntimeError, "no game-entry input"):
            self.wait()
        self.client.key.assert_not_called()
        self.client.click.assert_not_called()

    @patch("gf2_locked.process_session", side_effect=[9, 7])
    @patch("scheduled_window_probe.check_window")
    def test_other_session_rejected(self, probe, session):
        with self.assertRaisesRegex(RuntimeError, "Windows session"):
            self.wait()
        probe.assert_not_called()

    @patch("gf2_locked.process_session", return_value=7)
    @patch("scheduled_window_probe.check_window", return_value=True)
    def test_stop_or_replacement_after_capture(self, probe, session):
        self.client.check.side_effect = [None, InputPaused("STOP")]
        with self.assertRaises(InputPaused):
            self.wait()
        self.client.check.side_effect = None
        def replace(*_):
            self.client.window.hwnd += 1
            return True
        probe.side_effect = replace
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.wait()
