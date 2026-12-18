import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_cloud as cloud
from endfield_cloud_shopping import auto_shop, resume_refresh


class CreditRecovery(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "state").mkdir()
        self.day = "2026-01-05"
        self.before = dict(balance=55, remaining=1, refresh_price=200, claim="empty", cards=[])
        self.now = dict(self.before, balance=405)
        review = dict(shelf_cycle=3, balance=55, next_refresh_price=200, outcome="refresh_unaffordable")
        self.old = dict(status="observed", extra=dict(review=review, outcome=review["outcome"], reserved_cost=0))

    def write(self, step, data):
        path = cloud.attempt_file(self.root, self.day, step)
        path.write_text(json.dumps(data), encoding="utf8")
        return path

    def test_exhausted_live_counter_is_not_already_reviewed(self):
        self.write("credit-review", self.old)
        live = dict(self.now, remaining=0, refresh_price=None, balance=135)
        with patch("runner.game_day", return_value=self.day), \
                patch("endfield_cloud_shopping.native_shelf", return_value=(None, live)), \
                patch.object(cloud, "run_task") as submit:
            with self.assertRaisesRegex(ValueError, "counter"):
                auto_shop(self.root, None)
            submit.assert_not_called()

    def test_resumed_refresh_then_purchase_and_new_review(self):
        from endfield_cloud_shopping import TITLES
        screen = self.root / "screen"
        screen.write_bytes(b"fixture")
        proof = dict(path=str(screen), sha256=cloud.navigation.digest(screen))
        self.old.update(step="credit-review", verification_evidence=proof)
        self.old["extra"].update(phase="credit-review")
        self.old["extra"]["review"]["evidence"] = proof
        old_path = self.write("credit-review", self.old)
        original = cloud.navigation.digest(old_path)

        def record(step, review, outcome):
            self.write(step, dict(step=step, status="observed" if not review.get("price") else "visually_verified",
                                  extra=dict(review=review, phase=review["phase"], cycle=review.get("cycle", 0),
                                             unit=review.get("unit"), outcome=outcome,
                                             reserved_cost=review.get("price", 0))))

        record("credit-claim", dict(phase="credit-claim"), "nothing_claimable")
        for cycle, price in enumerate((80, 120, 160)):
            record(f"credit-refresh-{cycle}", dict(phase="credit-refresh", cycle=cycle, price=price), "refreshed")
        for unit in TITLES:
            record(f"credit-{unit}-3", dict(phase="credit-buy", cycle=3, unit=unit), "not_on_shelf")

        def submit(root, src, step, path, req, **kwargs):
            record(step, req, "refreshed" if req["phase"] == "credit-refresh" else "purchased")
            return dict(status="awaiting_visual_verification", run=str(self.root))

        def observe(root, step, req, **kwargs):
            if step == "credit-review":
                self.assertEqual(cloud.current_credit_review(root, self.day).name,
                                 f"endfield-cloud-{self.day}-credit-review-after-4.attempt.json")
            else:
                record(step, req, req["outcome"])

        offer = dict(unit="TCreds", title="折金票", price=35, sold=False, discount="-75%",
                     card_roi=[82,106,149,191], item_name_roi=[95,279,124,18], discount_roi=[172,107,58,28])
        last = dict(self.now, cards=[offer], remaining=0, refresh_price=None, balance=205)
        sold = dict(last, balance=170, cards=[dict(offer, sold=True)])
        frames = [(screen, frame) for frame in (self.now, self.before, last, sold)]
        def check(root, day, step, **kwargs):
            return "recorded_limited" if step == "credit-review" else "verified"

        with patch("runner.game_day", return_value=self.day), \
                patch("endfield_cloud_shopping.native_shelf", side_effect=frames), \
                patch("endfield_cloud_audit.checked_step", side_effect=check), \
                patch.object(cloud, "run_task", side_effect=submit), \
                patch.object(cloud, "verify_visual"), patch.object(cloud, "observe_extra", side_effect=observe):
            result = auto_shop(self.root, None)
        self.assertEqual([a["step"] for a in result["actions"]], ["credit-refresh-3", "credit-TCreds-4"])
        self.assertEqual(result["remaining_credit"], 170)
        self.assertEqual(cloud.navigation.digest(old_path), original)

    def test_orphan_review_stops_without_a_refresh(self):
        self.write("credit-review-after-4", self.old)
        with self.assertRaises(ValueError):
            cloud.current_credit_review(self.root, self.day)

    def test_only_bound_terminal_reception_timeout_is_independent(self):
        run = self.root / "runs" / "original"
        run.mkdir(parents=True)
        row = dict(step="dijiang-cabins", entry="DijiangRewards", status="failed",
                   controller="CloudWeb", game_day=self.day, commit=cloud.PINS["endfield"][2], run=str(run))
        for key, name in (("before", "before.png"), ("after", "after.png"), ("request", "request.json")):
            (run / name).write_bytes(b"fixture")
            row[key + "_sha256"] = cloud.navigation.digest(run / name)
        path = self.write("dijiang-cabins", row)
        path.with_suffix(".review").write_text(cloud.navigation.digest(path))
        ids = dict(entry="DijiangRewards", task_id=1, hash="h", uuid="u")
        trace = [[0, 1, "Tasker.Task.Starting", ids],
                 [1, 1, "Node.PipelineNode.Failed", dict(name="ReceptionRoomSendCluesClueCollectionOpen")],
                 [2, 1, "Tasker.Task.Failed", dict(ids, reason="recognition_timeout")]]
        path.with_suffix(".trace").write_text(json.dumps(trace))
        self.assertEqual(cloud.prior_attempts(self.root, self.day, "credit-refresh-3"), [])
        self.assertEqual(cloud.prior_attempts(self.root, self.day, "dijiang-cabins"), [path])
        trace.insert(1, [0, 1, "Node.Action.Starting", dict(name="CreditShoppingBuyConfirm")])
        path.with_suffix(".trace").write_text(json.dumps(trace))
        self.assertEqual(cloud.prior_attempts(self.root, self.day, "credit-refresh-3"), [path])

    def test_only_balance_change_can_resume(self):
        self.assertEqual(resume_refresh(self.old, self.before, self.now, 200), 3)
        for delta in (dict(balance=199), dict(remaining=0), dict(refresh_price=160),
                      dict(claim="claimable"), dict(cards=[dict(sold=True)])):
            with self.assertRaises(ValueError):
                resume_refresh(self.old, self.before, self.now | delta, 200)
        with self.assertRaises(ValueError):
            resume_refresh(self.old, self.before, self.now, 199)
        self.old["extra"]["outcome"] = "reviewed_policy_stop"
        with self.assertRaises(ValueError):
            resume_refresh(self.old, self.before, self.now, 200)

    def test_never_refresh_past_an_affordable_target(self):
        self.before["cards"].append(dict(unit="Oroberyl", sold=False, price=210, card_roi=[1]))
        with self.assertRaises(ValueError):
            resume_refresh(self.old, self.before, self.now, 500)

    def test_verified_monitor_retry_does_not_unlock_unknown_credit_or_cabins(self):
        original = self.write("environment-monitoring", dict(status="failed"))
        cloud.navigation.retry_file(original).write_text('{"status":"visually_verified"}')
        cabin = self.write("dijiang-cabins", dict(status="failed"))
        unknown = self.write("credit-refresh-2", dict(status="unknown"))
        with patch("endfield_cloud_audit.checked_step", return_value="verified") as check:
            for step in ("credit-review", "credit-refresh-3", "credit-TCreds-4", "credit-Oroberyl-4-slot2"):
                self.assertEqual(set(cloud.prior_attempts(self.root, self.day, step)), {cabin, unknown})
            check.return_value = "failed"
            self.assertIn(original, cloud.prior_attempts(self.root, self.day, "credit-review"))

    def test_only_verified_link_advances_review_without_rewriting_original(self):
        old = self.write("credit-review", self.old)
        link = cloud.navigation.digest(old)
        refresh = dict(extra=dict(outcome="refreshed", review=dict(resume_review_sha256=link)))
        self.write("credit-refresh-3", refresh)
        with patch("endfield_cloud_audit.checked_step", side_effect=["recorded_limited", "verified"]):
            new = cloud.current_credit_review(self.root, self.day)
            self.assertNotEqual(new, old)
            self.assertFalse(new.exists())
        self.assertEqual(cloud.navigation.digest(old), link)
        with patch("endfield_cloud_audit.checked_step", side_effect=["recorded_limited", "unknown"]):
            with self.assertRaises(ValueError):
                cloud.current_credit_review(self.root, self.day)
        old.write_text("{}")
        with self.assertRaises(ValueError):
            cloud.current_credit_review(self.root, self.day)
