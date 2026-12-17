import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gf2_material_review as review
import gf2_reward_claim as claim
import mumu_daily as daily
from supervised_evidence import Blocked, save


class MaterialRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = dt.datetime(2026, 12, 18, 0, 2, tzinfo=daily.TZ)
        self.day = daily.game_day(self.now)
        self.scope = review.destiny_scope(self.day)
        self.key = review.scope_key(self.scope)
        self.old = dict(status="unknown", integrity_sha256="old", finished_at="2026-12-17T11:20:00+08:00",
                        before=dict(day=self.day,binding={"vm_index": 1}, facts=dict(activity_scope=self.scope, quota_remaining=1)))
        self.facts = dict(activity_scope=self.scope, quota_remaining=1, selected_runs=1,
                          reviewed_no_submit_sha256="old", explicit_recovery_authorized=True)
        self.obs = dict(binding={"vm_index":1}, guest_identity={"pid":123}, facts=self.facts,
                        screens={k:dict(captured_at=self.now.isoformat()) for k in ("primary","quota","balance")})

    def check(self):
        review.check_lf_recovery(self.root,self.key,self.now,self.old,self.obs)

    def test_requires_reviewed_no_input_and_same_stock(self):
        with self.assertRaises(Blocked):
            self.check()
        with patch.object(review,"resolved",return_value=True):
            self.check()
            for changes in (dict(selected_runs=2),dict(quota_remaining=0),dict(reviewed_no_submit_sha256="wrong"),
                            dict(explicit_recovery_authorized=False),dict(activity_scope={})):
                with patch.dict(self.facts,changes), self.assertRaises(Blocked):
                    self.check()
            with patch.dict(self.old,lf_original="old"), self.assertRaises(Blocked):
                self.check()
            path=review.recovery_file(self.root,self.key)
            path.parent.mkdir(parents=True)
            save(path, {"status":"unknown"})
            with self.assertRaises(Blocked):
                self.check()

    def test_bound_recovery_is_visible_without_changing_original(self):
        path = daily.path_for(self.root, "gf2", self.key, self.now)
        path.parent.mkdir(parents=True)
        save(path, self.old)
        original = path.read_bytes()
        prior = review.read_json(path)
        sidecar = review.recovery_file(self.root, self.key)
        record = dict(lf_original=prior["integrity_sha256"], schema=1, game="gf2", item=self.key,
                      period="activities", status="verified", before=self.obs)
        save(sidecar, record)
        with patch("mumu_daily.material_reviewed", return_value=True):
            self.assertEqual(daily.load_record(self.root, "gf2", self.key, self.now)["status"], "verified")
            save(sidecar, dict(record, lf_original="unrelated"))
            with self.assertRaises(Blocked):
                daily.load_record(self.root, "gf2", self.key, self.now)
        self.assertEqual(path.read_bytes(), original)

    def test_no_replay_after_native_latch(self):
        directory=self.root/"state/guest-steps"
        directory.mkdir(parents=True)
        (directory/f"gf2-{self.day}-{self.key}-lf-recovery.json").touch()
        with patch.object(review,"resolved",return_value=True), self.assertRaises(Blocked):
            self.check()

    def test_no_click_preflight_uses_both_exact_digits(self):
        for count in range(1,7):
            tasker=Mock()
            tasker.post_task.return_value=Mock(done=True,succeeded=True)
            claim.preflight_material(tasker,self.root,count)
            graph=tasker.post_task.call_args.args[1]
            self.assertNotIn("Click",str(graph))
            node=graph["ReadMaterialQuote"]
            self.assertEqual(node["action"],"DoNothing")
            for i in (2,4):
                self.assertTrue(node["all_of"][i]["only_rec"])
                self.assertEqual(node["all_of"][i]["expected"],[f"^{count}$"])
            self.assertEqual(node["all_of"][node["box_index"]]["expected"],["^确认$"])

    def test_rejected_quote_fails_before_submission(self):
        tasker=Mock()
        tasker.post_task.return_value=Mock(done=True,succeeded=False)
        with self.assertRaises(RuntimeError):
            claim.preflight_material(tasker,self.root,1)
        self.assertEqual(tasker.post_task.call_count,1)
