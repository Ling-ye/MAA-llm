import datetime as dt
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gf2_locked
import gf2_material_review as review
import mumu_daily as daily
from supervised_evidence import Blocked, save, seal, sha


class MaterialRolloverTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = dt.datetime(2026, 12, 11, 4, tzinfo=daily.TZ)
        self.at = self.now - dt.timedelta(minutes=5)
        day = daily.game_day(self.at)
        scope = daily.daily_material_scope(day)
        self.item = daily.scope_key(scope)
        self.identity = dict(game="gf2", package=daily.PACKAGES["gf2"], pid=123, boot="boot")
        before = dict(day=day, at=self.at.isoformat(), guest_identity=self.identity,
                      package=daily.PACKAGES["gf2"], maa_version=daily.VERSIONS["gf2"],
                      facts=dict(activity_scope=scope, quota_remaining=3, selected_runs=3),
                      screens={"primary":{"sha256":"initial"}})
        self.record = seal(dict(schema=1, game="gf2", item=self.item, period="activities",
                                status="unknown", before=before, reason="game_action_performed=false",
                                finished_at=(self.at+dt.timedelta(seconds=30)).isoformat()))
        self.path = daily.path_for(self.root, "gf2", self.item, self.now)
        self.path.parent.mkdir(parents=True)
        save(self.path, self.record)
        self.data = dict(original=self.record["integrity_sha256"], confirmation_still_open=True,
                         cancelled_without_sweep=True, remaining=3, confirmation=self.probe(20), returned=self.probe(40))
        self.sidecar = review.review_path(self.root, self.item)

    def probe(self, seconds, pid=123):
        directory = self.root/"evidence/guest"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory/f"{seconds}.json"
        frame = path.with_suffix(".png")
        frame.write_bytes(str(seconds).encode())
        save(path, dict(transport="mumu-adb", identity=dict(self.identity, pid=pid),
                        captured_at=(self.at+dt.timedelta(seconds=seconds)).isoformat(),
                        frame=dict(path=frame.relative_to(self.root).as_posix(),sha256=sha(frame.read_bytes()))))
        return dict(path=path.relative_to(self.root).as_posix(), sha256=sha(path.read_bytes()))

    def check(self):
        with patch.object(gf2_locked, "utcnow", return_value=self.now), patch.object(gf2_locked, "guard_replay"):
            gf2_locked.no_pending(self.root)

    def test_old_unknown_only_released_after_review(self):
        original = self.path.read_bytes()
        with self.assertRaises(Blocked):
            self.check()
        save(self.sidecar, self.data)
        self.check()
        daily.check_material_history(self.root, "different", self.now)
        result = daily.gf2_daily_completion(self.root, self.now, bind=lambda _: {})
        self.assertEqual(result["unresolved_attempts"], [])
        self.assertFalse(result["verified_complete"])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(daily.load_record(self.root, "gf2", self.item, self.now)["status"], "unknown")
        self.now -= dt.timedelta(seconds=1)
        with self.assertRaises(Blocked):
            self.check()

    def test_uncertain_or_changed_evidence_stays_blocked(self):
        for changes in [dict(remaining=2), dict(cancelled_without_sweep=False), dict(original="changed"),
                        dict(returned=self.probe(50,pid=987)),dict(returned=self.data["confirmation"])]:
            with self.subTest(changes=changes):
                save(self.sidecar, dict(self.data, **changes))
                with self.assertRaises(Blocked):
                    self.check()
        save(self.sidecar,self.data)
        (self.root/"evidence/guest/40.png").write_bytes(b"changed")
        with self.assertRaises(Blocked):
            self.check()

    def test_actual_submission_or_reservation_stays_blocked(self):
        save(self.sidecar,self.data)
        latch=self.root/"state/guest-steps"/f"gf2-{self.record['before']['day']}-{self.item}.json"
        latch.parent.mkdir()
        latch.write_text("{}")
        with self.assertRaises(Blocked):
            self.check()
        save(self.path, dict(self.record, status="reserved"))
        with self.assertRaises(Blocked):
            self.check()
