import datetime as dt
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from maa_source import PINS
from mumu_daily import reviewed_production
from supervised_evidence import Blocked, save, sha


class NativeProductionReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        day = "2026-12-10"
        folder = self.root / "state/gf2-native" / day
        self.path = folder / "dispatch-production.json"
        evidence = folder / "dispatch-production-evidence"
        evidence.mkdir(parents=True)
        start = dt.datetime(2026, 12, 10, 10, tzinfo=dt.timezone.utc)
        self.obs = dict(day=day, guest_identity={"pid": 7}, at=(start + dt.timedelta(hours=1)).isoformat())
        self.receipt = dict(phase="dispatch-production", game_day=day, guest={"pid": 7},
                            source_commit=PINS["gf2"][2], status="native_effect_verified",
                            game_action_performed=True, before=dict(state="ready", stock=4),
                            after=dict(state="empty", stock=0),
                            events=[[1, "DispatchCenter-collectResourceProduction"], [2, "DotGF2CloseReward"]])
        for n, role in enumerate(("before_image", "result_image", "after_image")):
            path = evidence / (role + ".png")
            path.write_bytes(role.encode())
            self.receipt[role] = dict(path=path.relative_to(self.root).as_posix(), sha256=sha(path.read_bytes()),
                                      captured_at=(start + dt.timedelta(seconds=n)).isoformat())
        save(self.path, self.receipt)

    def test_production_proof_binds_original_reward(self):
        proof = reviewed_production(self.root, self.obs)
        self.assertEqual(proof["stock_before"], 4)
        self.assertEqual(proof["reward"], self.receipt["result_image"])
        (self.root/proof["reward"]["path"]).write_bytes(b"altered")
        with self.assertRaises(Blocked):
            reviewed_production(self.root, self.obs)

    def test_mismatched_or_incomplete_proof_rejected(self):
        for changes in (dict(guest={"pid":8}), dict(events=[]), dict(status="effect_unverified"),
                        dict(after={"state":"empty","stock":1}), dict(game_day="2026-12-09")):
            with self.subTest(changes=changes):
                save(self.path, dict(self.receipt, **changes))
                with self.assertRaises(Blocked):
                    reviewed_production(self.root, self.obs)
