import datetime as dt
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ark_friend_navigation as friend
import ark_rerun as event
import mumu_guest
from supervised_evidence import Blocked, save, sha


class RerunTests(unittest.TestCase):
    def test_battle_cutoff_and_opt_in(self):
        start, end = map(dt.datetime.fromisoformat, (event.START, event.END))
        profile = dict(event=event.EVENT, stage="UR-6", enabled=True)
        self.assertEqual(event.rerun_plan(start, {})["status"], "disabled")
        self.assertEqual(event.rerun_plan(start, dict(profile, stage="UR-7"))["status"], "unsupported")
        for now in (start-dt.timedelta(seconds=1), end, end+dt.timedelta(days=2)):
            self.assertNotIn("stage", event.rerun_plan(now, profile))
        self.assertEqual(event.rerun_plan(start, profile)["stage"], "UR-6")

    def test_cost_and_count(self):
        now = dt.datetime.fromisoformat(event.START)
        plan = event.rerun_plan(now, dict(event=event.EVENT, stage="UR-6", enabled=True))
        facts = dict(plan, natural_sanity_before=210, planned_runs=10, reviewed_batch_limit=10)
        with patch.object(event, "rerun_plan", return_value=plan):
            event.check_scheduled_batch(facts, now)
            for change in (dict(stage="UR-7"), dict(sanity_per_run=18), dict(refill_or_retry=True),
                           dict(planned_runs=11), dict(natural_sanity_before=209), dict(reviewed_batch_limit=11)):
                with self.assertRaises(ValueError):
                    event.check_scheduled_batch(dict(facts, **change), now)


class FriendTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.steps = self.root / "state/guest-steps"
        self.steps.mkdir(parents=True)
        self.identity = dict(vm_index=0, serial="127.0.0.1:12345")
        self.previous = dict(status="unknown", integrity_sha256="original", finished_at=event.END,
                             before=dict(binding=self.identity, at=event.START))
        self.obs = dict(binding=self.identity, day="2026-12-26",
                        facts=dict(reviewed_receipt_sha256="original", navigation_only_reviewed=True,
                                   visit_task_zero_of_one=True),
                        screens={k: dict(path=k, captured_at="2026-12-26T04:10:00+08:00") for k in ("primary","daily")})
        for name in ("primary","card"):
            (self.root / name).write_bytes(name.encode())
        save(self.root / "proof.json", dict(identity=self.identity, frame=dict(path="card", sha256=sha(b"card"))))
        self.prefix = "ark-2026-12-26-friend-"
        save(self.steps / (self.prefix+"friends.json"), dict(identity=self.identity, stage="friends",
             status="captured_unverified", submitted_at=event.START, after_probe="proof.json"))

    def test_only_card_interruption_can_resume(self):
        def masks(pixels):
            return ("", friend.LIST, "") if pixels == b"card" else (friend.HOME, "", "")
        with patch.object(friend, "screen_masks", side_effect=masks):
            friend.check_recovery(self.root, self.previous, self.obs)
            for change in (dict(history=[{}]), dict(status="verified"), dict(integrity_sha256="changed")):
                with self.assertRaises(Blocked):
                    friend.check_recovery(self.root, dict(self.previous, **change), self.obs)
            for stage in ("list", "visit", "resume-friends"):
                path = self.steps / (self.prefix+stage+".json")
                path.touch()
                with self.assertRaises(Blocked):
                    friend.check_recovery(self.root, self.previous, self.obs)
                path.unlink()

    def test_animated_avatar_but_stable_identity(self):
        from PIL import Image
        old = Image.new("RGB", (1024, 400))
        self.assertFalse(friend.same_first_friend(old, old))
        old.paste("white", (600, 190, 820, 220))
        new = old.copy()
        new.paste("red", (390, 174, 550, 310))
        self.assertTrue(friend.same_first_friend(old, new))
        new.putpixel((770, 210), (1, 0, 0))
        self.assertFalse(friend.same_first_friend(old, new))

    @patch("ark_friend_navigation.time.sleep")
    def test_blank_loading_frame_never_repeats_input(self, sleep):
        guest = Mock(root=self.root)
        guest.capture.side_effect = [Blocked("guest PNG flat or blank"), (self.identity, b"base")]
        path = self.steps / "visit.json"
        with patch("mumu_guest.record_frame", return_value={"probe": "after"}):
            result = friend.submit_once(guest, "visit", (1, 2), self.identity, path, {})
        self.assertTrue(result["visit_submitted"])
        guest.adb.assert_called_once()
        with self.assertRaises(FileExistsError):
            friend.submit_once(guest, "visit", (1, 2), self.identity, path, {})
        guest.adb.assert_called_once()

    @patch("ark_friend_navigation.time.sleep")
    def test_uncertain_input_and_failed_capture_preserve_latch(self, sleep):
        for sent in (None, True):
            guest = Mock(root=self.root)
            if sent is None:
                guest.adb.side_effect = Blocked("timeout")
            guest.capture.side_effect = Blocked("identity changed")
            path = self.steps / f"{sent}.json"
            result = friend.submit_once(guest, "visit", (1, 2), self.identity, path, {})
            self.assertEqual(result["status"], "unknown_after_submission")
            self.assertIs(result["game_action_performed"], sent)
            self.assertTrue(path.exists())
            guest.adb.assert_called_once()

    def test_wrong_step_never_taps(self):
        guest = Mock(root=self.root, game="arknights", cfg=self.identity)
        record = dict(status="reserved", before=dict(binding=self.identity, day="today"))
        with patch("mumu_guest.guard_replay"), patch("scheduled_daily.inventories",return_value=[]), \
             patch("mumu_daily.game_day",return_value="today"), patch("mumu_daily.load_record",return_value=record), \
             patch("mumu_guest.proof",return_value={"frame":{"path":"primary"}}), \
             patch.object(friend,"screen_masks",return_value=("",friend.LIST,"")), \
             patch("runner.exclusive_lock"):
            with self.assertRaisesRegex(Blocked,"Explicit friend stage"):
                friend.checked_step(guest, "proof", Mock(), expected="visit")
        guest.adb.assert_not_called()
