import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_cloud
import scheduled_daily


class RetainedDesktopTests(unittest.TestCase):
    def setUp(self):
        for target, kwargs in (
            ("project_paths.settings", {"return_value": {"cloud_desktop": "verified-rdp"}}),
            ("gf2_locked.guest_host_session", {"return_value": {
                "id": 1, "connection_state": 4, "state": "disconnected"}}),
            ("gf2_locked.process_session", {"return_value": 1}),
            ("workflow.windows_sessions", {"return_value": (2, 1, 2764)}),
            ("workflow.active_wts_desktops", {"return_value": []}),
            ("workflow.windows_game_processes", {"return_value": {"SessionId": 1, "ShellVisible": True}}),
            ("scheduled_daily.check_cloud_launch", {"side_effect": ValueError("strict active path")}),
        ):
            mock = patch(target, **kwargs)
            self.addCleanup(mock.stop)
            setattr(self, target.split(".")[-1], mock.start())

    def test_endfield_route_can_try_retained_desktop_without_launching(self):
        self.assertEqual(scheduled_daily.route_ready("endfield", []), [])
        self.windows_game_processes.assert_called_once_with(1, 2764, cloud=True)
        self.check_cloud_launch.assert_not_called()

    def test_another_active_desktop_wrong_shell_or_missing_opt_in_cannot_fallback(self):
        self.active_wts_desktops.return_value = [(2, 0)]
        with self.assertRaisesRegex(ValueError, "strict active path"):
            scheduled_daily.check_endfield_cloud_launch()
        self.active_wts_desktops.return_value = []
        self.process_session.return_value = 2
        with self.assertRaisesRegex(ValueError, "strict active path"):
            scheduled_daily.check_endfield_cloud_launch()
        self.process_session.return_value = 1
        self.settings.return_value = {}
        with self.assertRaisesRegex(ValueError, "strict active path"):
            scheduled_daily.check_endfield_cloud_launch()
        self.windows_game_processes.assert_not_called()

    def test_shell_owner_error_visibility_and_reconnect_fail_safe(self):
        self.windows_game_processes.side_effect = RuntimeError("another owner")
        with self.assertRaisesRegex(RuntimeError, "another owner"):
            scheduled_daily.check_endfield_cloud_launch()
        self.windows_game_processes.side_effect = None
        self.windows_game_processes.return_value = {"SessionId": 1, "ShellVisible": False}
        with self.assertRaisesRegex(RuntimeError, "not stable"):
            scheduled_daily.check_endfield_cloud_launch()
        self.windows_game_processes.return_value = {"SessionId": 1, "ShellVisible": True}
        self.windows_sessions.side_effect = [(2, 1, 2764), (2, 1, 1234)]
        with self.assertRaisesRegex(RuntimeError, "not stable"):
            scheduled_daily.check_endfield_cloud_launch()

    def test_existing_mismatched_or_dark_window_no_fresh_launch(self):
        host = [{"game": "endfield", "name": "maaend-cloud", "pid": 321}]
        with self.assertRaisesRegex(RuntimeError, "no verifiable current frame"):
            scheduled_daily.route_ready("endfield", host, window=lambda *_: False)
        self.windows_game_processes.assert_not_called()


class LaunchFrameTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.tick = 0

    def wait(self):
        def sleep(n):
            self.tick += n
        return endfield_cloud.wait_launch_frame(self.root, self.root,
                                               clock=lambda: self.tick, sleep=sleep, seconds=1)

    def test_verifies_exact_live_window_pid_before_eligibility(self):
        with patch("endfield_cloud.window", return_value=13), patch(
                "endfield_cloud.window_pid", return_value=42), patch(
                "scheduled_window_probe.check_window", return_value=True) as proof:
            self.assertEqual(self.wait(), (13, 42))
            proof.assert_called_once_with("endfield", 42)

    def test_dark_frame_or_changed_window_never_enters(self):
        for sequence, visible in (([13, 13], False), ([13, 12, 13, 12], True)):
            with self.subTest(sequence=sequence, visible=visible), patch(
                    "endfield_cloud.window", side_effect=sequence), patch(
                    "endfield_cloud.window_pid", return_value=42), patch(
                    "scheduled_window_probe.check_window", return_value=visible):
                self.tick = 0
                with self.assertRaisesRegex(RuntimeError, "no game-entry input sent"):
                    self.wait()

    def test_stop_during_positive_frame_still_prevents_entry(self):
        def ready(*_):
            (self.root / "STOP").touch()
            return True
        with patch("endfield_cloud.window", return_value=13), patch(
                "endfield_cloud.window_pid", return_value=42), patch(
                "scheduled_window_probe.check_window", side_effect=ready):
            with self.assertRaisesRegex(RuntimeError, "STOP"):
                self.wait()

    def test_captured_frame_turns_black_after_probe_no_native_input(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Cloud PNG reader unavailable")
        from types import SimpleNamespace
        from unittest.mock import Mock

        task = Mock()
        def blank_capture(_, path):
            Image.new("RGB", (1280, 720)).save(path)
            return path
        entry = endfield_cloud.INSPECTION_ENTRIES["world"]
        with patch("endfield_cloud.catalog", return_value={"controller": {}}), patch(
                "endfield_cloud.bind_source_tasker",
                return_value=(None, SimpleNamespace(node_list=[entry]), task)), patch(
                "endfield_cloud.capture", side_effect=blank_capture), patch(
                "endfield_cloud.free_cloud_start", return_value={}):
            with self.assertRaisesRegex(RuntimeError, "capture became blank"):
                endfield_cloud.inspect_page(self.root, self.root, "world", expected_window=(13, 42))
        task.post_task.assert_not_called()
