import sys
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from endfield_cloud import PINS, attempt_file, cloud_attempts, currency_prior, prior_attempts
from endfield_extra_audit import sha
from endfield_cloud_audit import validate_currency


class CurrencyRepeatTest(unittest.TestCase):
    def test_recycle_entrance_failure_is_local_and_remains_recorded(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "runs" / "sample"
            run.mkdir(parents=True)
            (root / "state").mkdir()
            day, step = "2026-01-01", "recycle-valleyiv"
            path = attempt_file(root, day, step)
            req = dict(game_day=day, step=step, controller="CloudWeb",
                       entry="ResourceRecycleStationStart", commit=PINS["endfield"][2])
            (run / "request.json").write_text(json.dumps(req))
            for name in ("before.png", "after.png"):
                (run / name).write_bytes(name.encode())
            trace = run / "recycle-nodes.jsonl"
            nodes = [req["entry"], "ResourceRecycleStationValleyIVSub", "ResourceRecycleStationValleyIVStart"]
            trace.write_text("".join(json.dumps(dict(task_id=1, node=n))+"\n" for n in nodes))
            row = dict(req, run=str(run), status="failed", extra={"region":"valleyiv"},
                       request_sha256=sha(run / "request.json"), before_sha256=sha(run / "before.png"),
                       after_sha256=sha(run / "after.png"), node_traces={trace.name:sha(trace)})
            path.write_text(json.dumps(row))
            self.assertEqual(prior_attempts(root, day, step), [path])
            self.assertEqual(cloud_attempts(root, day), [row])
            self.assertEqual(cloud_attempts(root, day, independent_of=step), [row])
            self.assertEqual(cloud_attempts(root, day, independent_of="credit-claim"), [])
            for other in ("currency-highest", "claim-daily-rewards", "recycle-wuling"):
                self.assertEqual(prior_attempts(root, day, other), [])
            for status in ("unknown", "submitting", "awaiting_visual_verification"):
                path.write_text(json.dumps(dict(row, status=status)))
                self.assertEqual(prior_attempts(root, day, "currency-highest"), [path])
                self.assertEqual(len(cloud_attempts(root, day, independent_of="credit-claim")), 1)
            path.write_text(json.dumps(row))
            trace.write_text(trace.read_text()+json.dumps(dict(task_id=1, node="ResourceRecycleConfirm")))
            self.assertEqual(prior_attempts(root, day, "currency-highest"), [path])
            row["node_traces"][trace.name] = sha(trace)
            path.write_text(json.dumps(row))
            self.assertEqual(prior_attempts(root, day, "currency-highest"), [path])

    def test_overflow_debit_without_regeneration_above_cap(self):
        facts = dict(tier=5, reward="T-Creds", single_reward_verified=True,
                     sanity_cost=80, sanity_remaining=441, evidence_sha256="hash")
        batch = dict(count=4, sanity_start=761)
        validate_currency(facts, "hash", batch=batch)
        for remaining in (440, 442, 761):
            with self.assertRaises(ValueError):
                validate_currency(dict(facts, sanity_remaining=remaining), "hash", batch=batch)

    def test_old_success_is_history_but_pending_repeat_blocks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "state").mkdir()
            day = "2026-12-06"
            base = attempt_file(root, day, "currency-highest")
            repeat = attempt_file(root, day, "currency-highest-repeat-1")
            repeat.touch()
            other = attempt_file(root, day, "elastic-sell")
            with patch("endfield_cloud_audit.checked_step", side_effect=["verified", "unknown"]):
                self.assertEqual(currency_prior(root, day, [base, other]), [other, repeat])
            with patch("endfield_cloud_audit.checked_step", side_effect=["verified", "verified"]):
                self.assertEqual(currency_prior(root, day, [base]), [])
            with patch("endfield_cloud_audit.checked_step", side_effect=["failed", "verified"]):
                self.assertEqual(currency_prior(root, day, [base]), [base])

    def test_batch_requires_exact_spend_with_small_natural_regeneration(self):
        facts = dict(tier=5, reward="T-Creds", single_reward_verified=True,
                     sanity_cost=80, sanity_remaining=16, evidence_sha256="hash")
        batch = dict(count=2, sanity_start=175)
        validate_currency(facts, "hash", batch=batch)
        for remaining in (14, 21, 95, 175):
            with self.assertRaises(ValueError):
                validate_currency(dict(facts, sanity_remaining=remaining), "hash", batch=batch)
