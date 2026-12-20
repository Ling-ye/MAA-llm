import hashlib
import json
from pathlib import Path
import sys
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gf2_locked as gf
import mumu_guest as guest
from mumu_guest import same_glyph, title_text
from supervised_evidence import Blocked


class FakeGuest:
    package = "com.Sunborn.SnqxExilium"
    game = "gf2"
    cfg = {"mumu_cli": "mumu-cli.exe", "adb_path": "adb.exe", "vm_index": 1,
           "serial": "127.0.0.1:16416"}

    def __init__(self, root):
        self.root, self.calls = root, []
        self.running = False
        self.launch_port = 16416
        self.ps = b"NAME\ninit\n"
        self.devices = b"List of devices attached\n"

    def command(self, cmd):
        self.calls.append(cmd)
        if cmd[1] == "info":
            return json.dumps({"error_code": 0, "index": "1", "created_timestamp": 123,
                               "is_main": False, "is_android_started": self.running, "pid": 123,
                               "is_process_started": self.running, "adb_host_ip": "127.0.0.1",
                               "adb_port": self.launch_port}).encode()
        if cmd[1] == "connect":
            return b"connected to 127.0.0.1:16416"
        if cmd[1] == "devices":
            return self.devices
        if cmd[4] in ("launch", "shutdown"):
            self.running = cmd[4] == "launch"
        if cmd[4] == "app":
            return b'{"errcode":0}'
        return b""

    def capture(self):
        return "frame"

    def identity(self):
        return {"boot": "same-boot", "package": self.package}

    def adb(self, *args):
        self.calls.append(list(args))
        if args[0] == "get-state":
            return b"device\n"
        if args[1] == "getprop":
            return b"1\n"
        if args[1] == "cat":
            return b"same-boot\n"
        if args[1] == "pm":
            return b"package:/test.apk\n"
        return self.ps


def locked():
    return {"id": 1, "state": "locked"}


def session_of(_):
    return 1


class CommissionEntryTests(unittest.TestCase):
    def test_exact_fixed_scope_and_unknown_exit_code(self):
        import contextlib
        import io
        from types import SimpleNamespace
        frame = (None, b"fake-png", None, (1920, 1080))
        fake = SimpleNamespace(root=Path("synthetic"), capture=lambda: frame)
        with patch.object(gf,"Guest",return_value=fake), patch.object(gf,"config"), patch.object(
            gf,"require_execution"
        ) as authorized, patch.object(guest,"checked_png",return_value=((1920,1080),{})) as checked, patch.object(
            gf,"record_frame",return_value={"probe":"synthetic-receipt"}
        ) as record, patch.object(guest,"gesture",return_value={"status":"unknown_after_submission"}) as tap:
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                self.assertEqual(gf.main(["enter-commission"]),3)
            self.assertEqual(json.loads(stream.getvalue())["status"],"unknown_after_submission")
            authorized.assert_called_once_with("gf2")
            checked.assert_called_once_with(frame[1],guest.COMMISSION_RECT,guest.COMMISSION_TEXT)
            record.assert_called_once_with(fake.root,frame,guest.COMMISSION_RECT,guest.COMMISSION_TEXT)
            tap.assert_called_once_with(fake.root,fake,"tap","synthetic-receipt",(1254,1002),
                                        reviewed=True,navigation=True,item=None)

    def test_non_home_frame_never_reserves_input(self):
        from types import SimpleNamespace
        fake = SimpleNamespace(root=Path("synthetic"), capture=lambda: (None,b"fake-png"))
        with patch.object(guest,"checked_png",side_effect=Blocked("not home")), patch.object(
            gf,"record_frame"
        ) as record, patch.object(guest,"gesture") as tap:
            with self.assertRaisesRegex(Blocked,"not home"):
                gf.enter_commission(fake)
            record.assert_not_called()
            tap.assert_not_called()


class LockedLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.guest = FakeGuest(self.root)
        ram = patch("launch_memory.available_mib", return_value=32768)
        ram.start()
        self.addCleanup(ram.stop)

    def test_disconnected_session_is_allowed_only_for_guest_lifecycle(self):
        raw = gf.c.create_string_buffer(struct.pack("<I4xIIi", 1, 1, 4, -1))

        def query(_, sid, kind, buffer, length):
            self.assertEqual((sid, kind), (1, 25))
            gf.c.cast(buffer, gf.c.POINTER(gf.c.c_void_p))[0] = gf.c.addressof(raw)
            gf.c.cast(length, gf.c.POINTER(gf.w.DWORD))[0] = len(raw)
            return True

        wts = Mock()
        wts.WTSQuerySessionInformationW.side_effect = query
        with patch.object(gf.c, "WinDLL", side_effect=[Mock(), wts, Mock(), wts], create=True), \
             patch.object(gf, "process_session", return_value=1):
            with self.assertRaisesRegex(Blocked, "session is unavailable"):
                gf.host_session()
            self.assertEqual(gf.guest_host_session(), {"id": 1, "connection_state": 4, "state": "disconnected"})

    @patch.object(gf, "record_frame", return_value={"probe": "frame.json"})
    def test_start_only_exact_dedicated_guest(self, _record):
        res = gf.start_locked(self.guest, check=locked, pid_session=session_of, wait=lambda _: None)
        self.assertEqual(res["status"], "locked_focused_guest_ready")
        self.assertIn(["mumu-cli.exe", "control", "-v", "1", "launch"], self.guest.calls)
        self.assertIn(["mumu-cli.exe", "control", "-v", "1", "app", "launch", "-pkg", self.guest.package],
                      self.guest.calls)
        self.assertEqual(res["host_before"]["id"], res["host_after"]["id"])
        with self.assertRaisesRegex(Blocked, "already running"):
            gf.start_locked(self.guest, check=locked, pid_session=session_of)

    def test_no_launch_request_when_memory_is_insufficient(self):
        with patch("launch_memory.available_mib", return_value=1), self.assertRaisesRegex(RuntimeError, "waiting_memory"):
            gf.start_locked(self.guest, check=locked, pid_session=session_of)
        self.assertNotIn("control", [cmd[1] for cmd in self.guest.calls])

    def test_wrong_serial_never_connects(self):
        self.guest.launch_port = 1234
        with self.assertRaisesRegex(Blocked, "different ADB endpoint"):
            gf.start_locked(self.guest, check=locked, pid_session=session_of)
        self.assertNotIn("connect", [cmd[1] for cmd in self.guest.calls])

    def test_session_change_never_launches(self):
        checks = iter([locked(), {"id": 4, "state": "locked"}])
        with self.assertRaisesRegex(Blocked, "original Windows session"):
            gf.start_locked(self.guest, check=lambda: next(checks))
        self.assertNotIn("control", [cmd[1] for cmd in self.guest.calls])

    def test_wrong_player_session_never_launches_package(self):
        with self.assertRaisesRegex(Blocked, "different Windows session"):
            gf.start_locked(self.guest, check=locked, pid_session=lambda _: 2)
        self.assertNotIn("app", [cmd[4] for cmd in self.guest.calls if cmd[1] == "control"])

    def do_close(self, *, gone=lambda _: True, **kwargs):
        self.guest.running = True
        folder = self.root / "evidence" / "guest"
        folder.mkdir(parents=True)
        (folder / "pre.json").write_text("{}")
        with patch.object(gf, "proof", return_value={"identity": self.guest.identity()}):
            return gf.close_locked(self.guest, "evidence/guest/pre.json", check=locked, pid_session=session_of, gone=gone,
                                   wait=lambda _: None, **kwargs)

    def test_close_requires_exact_app_and_verified_guest_shutdown(self):
        res = self.do_close()
        self.assertEqual(res["status"], "locked_guest_stopped")
        self.assertTrue(res["app_stopped"] and res["vm_stopped"] and res["adb_no_live_device"])
        self.assertIn(["shell", "am", "force-stop", self.guest.package], self.guest.calls)
        self.assertFalse(self.guest.running)
        self.assertTrue((self.root / res["close_proof"]).is_file())

    @staticmethod
    def partial_coverage(root, now):
        return {"day": "2030-01-01", "status": "partial", "verified_complete": False,
                "blocked_items": ["daily-rewards"]}

    def test_arknights_handoff_holds_its_own_controller_lock(self):
        self.guest.game = "arknights"
        self.guest.package = "com.hypergryph.arknights"
        with patch.object(gf, "game_lock", wraps=gf.game_lock) as lock:
            result = self.do_close()
        lock.assert_called_once_with(self.root, "arknights")
        self.assertTrue(result["vm_stopped"])

    def test_busy_arknights_controller_blocks_handoff_before_input(self):
        self.guest.game = "arknights"
        with gf.game_lock(self.root, "arknights"):
            with self.assertRaisesRegex(RuntimeError, "holds the lock"):
                self.do_close()
        self.assertFalse(self.guest.calls)

    def test_partial_daily_prevents_default_close_before_input(self):
        with self.assertRaisesRegex(Blocked, "daily incomplete"):
            self.do_close(completion_check=self.partial_coverage)
        self.assertTrue(self.guest.running)
        self.assertFalse(self.guest.calls)

    def test_explicit_partial_close_still_does_not_report_completion(self):
        result = self.do_close(completion_check=self.partial_coverage, partial_reason="Authorized handoff")
        self.assertTrue(result["vm_stopped"])
        self.assertFalse(result["daily_coverage"]["verified_complete"])
        self.assertEqual(result["daily_coverage"]["partial_close_reason"], "Authorized handoff")

    def test_remaining_package_worker_prevents_vm_shutdown(self):
        self.guest.ps += (self.guest.package + ":worker\n").encode()
        with self.assertRaisesRegex(Blocked, "app exit unverified"):
            self.do_close()
        self.assertTrue(self.guest.running)

    def test_ambiguous_loopback_does_not_mark_success(self):
        with self.assertRaisesRegex(Blocked, "not fully verified"):
            self.do_close(gone=lambda _: False)
        receipts = list((self.root / "evidence" / "guest").glob("*-close.json"))
        self.assertEqual(len(receipts), 1)
        self.assertEqual(json.loads(receipts[0].read_text())["status"], "close_started_no_retry")

    def test_only_exact_serial_counts_towards_adb_shutdown(self):
        self.guest.devices += b"127.0.0.1:16384\tdevice\n127.0.0.1:16416\toffline\n"
        self.assertTrue(gf.endpoint_gone(self.guest))
        self.guest.devices = self.guest.devices.replace(b"offline", b"device")
        self.assertFalse(gf.endpoint_gone(self.guest))

    def test_title_anchor_ignores_background_motion_but_not_text_shift(self):
        def sample(bg, dx=0):
            pixels = [bg] * (130 * 51)
            for start in (8, 37, 67, 96):
                for y in range(13, 40):
                    for x in range(start+dx, start+dx+20):
                        pixels[y*130+x] = 240
            return title_text(130, 51, pixels)

        self.assertTrue(same_glyph(sample(36), sample(91)))
        self.assertFalse(same_glyph(sample(36), sample(91, 1)))
        with self.assertRaises(Blocked):
            title_text(130, 51, [120] * (130 * 51))

    def test_commission_requires_exact_foreground_mask(self):
        indices = list(range(900, 1280))
        fingerprint = hashlib.sha256(b"".join(struct.pack(">I", i) for i in indices)).hexdigest()
        pixels = [80] * (87 * 50)
        for i in indices:
            pixels[i] = 200
        with patch.object(guest, "COMMISSION_SHAPES", frozenset((fingerprint,))):
            self.assertEqual(guest.commission_text(87, 50, pixels)["pixels"], set(indices))
            pixels[900], pixels[899] = pixels[899], pixels[900]
            with self.assertRaisesRegex(Blocked, "did not match"):
                guest.commission_text(87, 50, pixels)
