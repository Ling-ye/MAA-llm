import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_mxu_basic as mxu
import endfield_extras as extra


class Recovery(unittest.TestCase):
    def test_recovery_never_queues_a_fight_or_other_rewards(self):
        task = mxu.activity_rewards_task()
        self.assertEqual((task["entry"], task["selected_task_id"]),
                         ("DailyRewardStart", "dot-v330-activity-rewards-only"))
        options = json.loads(task["pipeline_override"])
        for key in ("DailyEmailRewardSub", "DailyClaimDeliveryJobsRewardSub",
                    "DailyProtocolPassRewardSub", "DailyEventRewardSub", "DailyTaskUpgradeWeapon"):
            self.assertIs(options[key]["enabled"], False)

    def test_recovery_refuses_running_tampered_unknown_other_session_or_prior_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = "2026-01-01"
            run = root / "runs" / "inventory"
            run.mkdir(parents=True)
            state = root / "state"
            state.mkdir()
            report = run / "summary.json"
            pointer = state / f"endfield-{day}-inventory.attempt.json"
            fight, reward = "dot-v330-inventory", "dot-v330-activity-rewards-only"
            identity = {"pid": 1, "created_filetime": 2, "path": "Endfield.exe"}
            r = dict(game="endfield", game_day=day, phase=mxu.INVENTORY, status="failed",
                     maa_version=mxu.VERSION, framework_version=mxu.FRAMEWORK, game_process=identity,
                     submission_attempted=True, response={"taskIds": [7, 8]},
                     state={"is_running": False, "task_run_state": {
                          "pending_task_ids": [7, 8], "mappings": {"7": fight, "8": reward},
                          "statuses": {fight: "succeeded", reward: "failed"}}})
            def save():
                report.write_text(json.dumps(r))
                pointer.write_text(json.dumps(dict(phase=mxu.INVENTORY, status="failed",
                    run_dir=str(run), summary_sha256=mxu.digest(report))))
            save()
            target = mxu.rewards_recovery(root, day, identity)
            with self.assertRaises(RuntimeError):
                mxu.rewards_recovery(root, day, {**identity, "created_filetime": 3})
            target.with_suffix(".json.interrupted").touch()
            with self.assertRaises(RuntimeError):
                mxu.rewards_recovery(root, day, identity)
            target.with_suffix(".json.interrupted").unlink()
            report.write_text(json.dumps({**r, "tampered": True}))
            with self.assertRaises(RuntimeError):
                mxu.rewards_recovery(root, day, identity)
            r["state"]["is_running"] = True
            save()
            with self.assertRaises(RuntimeError):
                mxu.rewards_recovery(root, day, identity)
            r["state"]["is_running"] = False
            r["state"]["task_run_state"]["statuses"][fight] = "unknown"
            save()
            with self.assertRaises(RuntimeError):
                mxu.rewards_recovery(root, day, identity)


class Credit(unittest.TestCase):
    def test_reviewed_stop_needs_both_targets_and_correct_refresh_cycle(self):
        limits = extra.policy()["limits"]
        records = [
            {"phase":"credit-claim","cycle":0,"unit":None,"reserved_cost":0},
            {"phase":"credit-refresh","cycle":0,"unit":None,"reserved_cost":limits["refresh_costs"][0]},
            {"phase":"credit-buy","cycle":1,"unit":"Oroberyl","reserved_cost":0,"outcome":"sold_out"},
            {"phase":"credit-buy","cycle":1,"unit":"ArsenalTicket","reserved_cost":0,"outcome":"item_price_limit"},
        ]
        plan = {"phase": "credit-review", "cycle": 0}
        review = {"targets_reviewed_first":True, "outcome":"reviewed_policy_stop",
                  "shelf_cycle":1,"currency":"Credits","balance":270,
                  "next_refresh_price":limits["refresh_costs"][1],"leave_current_shelf":True}
        with patch.object(extra, "validate_review", return_value=0), patch.object(extra, "previous", return_value=records):
            self.assertEqual(extra.preflight_budget(plan, review), 0)
            for bad in ({"shelf_cycle":0}, {"leave_current_shelf":False}, {"outcome":"refresh_unaffordable"}):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    extra.preflight_budget(plan, dict(review, **bad))
            records.pop()
            with self.assertRaises(ValueError):
                extra.preflight_budget(plan, review)
            records.append({"phase":"credit-review"})
            with self.assertRaisesRegex(ValueError, "already closed"):
                extra.preflight_budget(plan, review)


class Checklist(unittest.TestCase):
    def test_missing_scopes_are_not_hidden_by_core_and_cleanup(self):
        from endfield_pc_review import review
        rows = [{"stage":f"endfield.{stage}", "game":"endfield", "status":"recorded_verified"}
                for stage in ("daily", "cleanup")]
        view = review(None, Path("."), report=lambda *_: {"game_day":"2026-01-01", "stages":rows})
        self.assertFalse(view["verified_complete"])
        self.assertEqual(view["cleanup"]["status"], "recorded_verified")
        missing = [row["stage"] for row in view["checks"] if row["status"] == "review_required"]
        self.assertIn("endfield.visits", missing)
        self.assertIn("endfield.cabins", missing)
        self.assertEqual(sum(".extra.delivery." in stage for stage in missing), 5)

    def test_other_discount_does_not_discharge_exact_eighty(self):
        from endfield_pc_review import review
        prefix = "endfield.extra.gifts.valleyiv.breeze_of_kjersch."
        rows = [{"stage":prefix + "50", "game":"endfield", "status":"recorded_verified"}]
        def results(*_):
            return {"game_day":"2026-01-01", "stages":rows}
        self.assertIn(prefix + "0", {r["stage"] for r in review(None, Path("."), report=results)["checks"]})
        rows.append({"stage":prefix + "80", "game":"endfield", "status":"recorded_verified"})
        checks = {r["stage"]:r["status"] for r in review(None, Path("."), report=results)["checks"]}
        self.assertNotIn(prefix + "0", checks)
        self.assertEqual(checks[prefix + "80"], "recorded_verified")

    def test_same_day_mxu_close_proof_is_separate_from_daily_completion(self):
        from endfield_pc_review import review
        day = "2026-01-01"
        report = lambda *_: {"game_day":day, "stages":[]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "state"
            state.mkdir()
            receipt = state / f"endfield-{day}-mxu-close.json"
            record = {"game":"endfield", "game_day":day, "status":"closed", "game_closed":True}
            receipt.write_text(json.dumps(record), encoding="utf-8")
            result = review(day, root, report=report)
            self.assertFalse(result["verified_complete"])
            self.assertEqual(result["cleanup"]["status"], "recorded_verified")
            self.assertTrue(result["cleanup"]["game_closed"])

    def test_missing_preserves_legacy_but_pending_invalid_or_wrong_day_do_not_confirm(self):
        from endfield_pc_review import review
        day = "2026-01-01"
        legacy = {"game":"endfield", "stage":"endfield.cleanup", "status":"recorded_verified"}
        report = lambda *_: {"game_day":day, "stages":[legacy]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "state"
            state.mkdir()
            receipt = state / f"endfield-{day}-mxu-close.json"
            self.assertEqual(review(day, root, report=report)["cleanup"], legacy)
            base = {"game":"endfield", "game_day":day, "status":"closed", "game_closed":True}
            cases = [dict(base, status="close_requested", game_closed=False),
                     dict(base, status="unconfirmed", game_closed=False),
                     dict(base, game_day="2025-12-31"), dict(base, game_closed=1), []]
            for case in cases:
                with self.subTest(case=case):
                    receipt.write_text(json.dumps(case), encoding="utf-8")
                    self.assertEqual(review(day, root, report=report)["cleanup"]["status"], "review_required")
            receipt.write_text("{", encoding="utf-8")
            self.assertEqual(review(day, root, report=report)["cleanup"]["status"], "review_required")
