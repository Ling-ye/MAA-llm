import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from gf2_calendar import review_plan
from gf2_periodic import CHECKS, CN, periodic_review, review_one
from supervised_evidence import Blocked


class PeriodicReview(unittest.TestCase):
    now = dt.datetime(2026,12,21,2,30,tzinfo=CN)

    def test_no_assumption_of_monday_or_anniversary_expiry(self):
        self.assertEqual(set(review_plan(self.now.replace(year=2027))["periodic_checks"]), set(CHECKS))
        captured = self.now - dt.timedelta(days=2)
        reset = self.now.replace(hour=5, minute=0)
        row = dict(progress=[3,3], tickets=0, objectives=[3,5], reset_at=reset.isoformat())
        result = review_one("boss", row, captured, self.now)
        self.assertEqual(result["remaining_progress"], 0)
        self.assertEqual(result["remaining_objectives"], 2)
        self.assertEqual(result["rewards"], "unknown")
        self.assertEqual(review_one("boss", row, captured, reset), {"status": "expired"})
        self.assertEqual(review_one("peak", {"progress":[2,35]}, captured, reset)["status"], "check_reset")
        drill = {"progress":[10,40], "reset_at": (reset+dt.timedelta(days=8)).isoformat()}
        self.assertEqual(review_one("drill", drill, captured, reset)["remaining_progress"], 30)

    def test_peak_stage_clear_does_not_claim_period_reward(self):
        result = review_one("peak", {"progress": [3,35]}, self.now, self.now)
        self.assertEqual(result["rewards"], "unknown")
        pending = review_one("peak", {"progress": [3,35], "rewards": "claimable"}, self.now, self.now)
        self.assertEqual(pending["rewards"], "claimable")
        self.assertEqual(result["remaining_progress"], pending["remaining_progress"])

    def test_invalid_readings(self):
        for row in (dict(progress=[True,5]),dict(objectives=[6,5]),dict(progress=[2,0]),
                    dict(progress="20"),dict(tickets=-1),dict(rewards="complete"),
                    dict(reset_at="2026-12-21T02:40"),dict(reset_at=self.now.isoformat())):
            with self.subTest(row=row), self.assertRaises(Blocked):
                review_one("boss",row,self.now,self.now)
        with self.assertRaises(Blocked):
            review_one("peak",{},self.now+dt.timedelta(hours=1),self.now)

    def test_missing_bad_and_reviewed_frames_are_independent(self):
        with tempfile.TemporaryDirectory() as root:
            def entries():
                result = periodic_review(root,self.now)
                self.assertFalse(result["automatic_input"])
                return {item["id"]:item for item in result["checks"]}
            self.assertTrue(all(r["status"]=="unreviewed" for r in entries().values()))
            folder = Path(root)/"state/gf2-periodic"
            folder.mkdir(parents=True)
            ref = "evidence/guest/"+"a"*32+".json"
            (Path(root)/"evidence/guest").mkdir(parents=True)
            (Path(root)/ref).write_text("{}",encoding="utf8")
            (folder/"boss.json").write_text("{}",encoding="utf8")
            (folder/"peak.json").write_text(json.dumps(dict(id="peak",probe=ref,progress=[2,35],
                rewards="claimable",reset_at="2026-12-25T05:00+08:00")),encoding="utf8")
            (folder/"drill.json").write_text(json.dumps(dict(id="drill",probe="../bad.json")),encoding="utf8")
            with patch("mumu_daily.binding",return_value={}), \
                 patch("mumu_guest.load",return_value={"captured_at":self.now.isoformat()}), \
                 patch("mumu_guest.proof",return_value={}) as proof:
                result = entries()
                self.assertEqual(next(iter(result)), "peak")
                self.assertEqual(result["peak"]["remaining_progress"], 33)
                self.assertEqual(result["drill"]["status"], "invalid_evidence")
                self.assertEqual(result["boss"]["status"], "invalid_evidence")
                self.assertEqual(result["enhanced"]["status"], "unreviewed")
                for key, name in (("branch-01", "要塞伯爵"), ("branch-02", "冰海舰骸"),
                                  ("branch-03", ""), ("branch-00", "无效编号")):
                    row = dict(id=key, probe=ref, boss_name=name, objectives=[1,5],
                               rewards="claimable" if key=="branch-02" else "claimed_available")
                    (folder/f"{key}.json").write_text(json.dumps(row), encoding="utf8")
                (folder/"branch.json").write_text(json.dumps(
                    dict(id="branch", probe=ref, objectives=[5,5])), encoding="utf8")
                result = entries()
                self.assertEqual(result["branch"]["status"], "unreviewed")
                self.assertEqual(result["branch-01"]["remaining_objectives"], 4)
                self.assertEqual(result["branch-01"]["rewards"], "claimed_available")
                self.assertEqual(result["branch-02"]["boss_name"], "冰海舰骸")
                self.assertEqual(result["branch-02"]["rewards"], "claimable")
                self.assertEqual(result["branch-03"]["status"], "invalid_evidence")
                self.assertNotIn("branch-00", result)
                proof.side_effect = Blocked("changed image")
                self.assertEqual(entries()["peak"]["status"], "invalid_evidence")
