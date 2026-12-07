import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from endfield_cloud import attempt_file, currency_prior
from endfield_cloud_audit import validate_currency


class CurrencyRepeatTest(unittest.TestCase):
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
