import json
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import endfield_cloud as cloud
import endfield_weekly as weekly


class WeeklyTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((ROOT / "config.example/endfield-weekly.json").read_text("utf8"))
        cases = {}
        for task in self.plan["tasks"]:
            for key, value in task["option"].items():
                options = cases.setdefault(key, {"cases": []})
                options["cases"].append({"name": value[0] if isinstance(value, list) else value})
        self.defs = cases

    def test_each_day(self):
        for i, task in enumerate(self.plan["tasks"]):
            day = date(2026, 12, 7) + timedelta(days=i)
            self.assertEqual(weekly.select(self.plan, self.defs, day.isoformat()), task["option"])
        self.assertEqual(len(self.plan["tasks"]), 7)

    def test_duplicate_and_medication_rejected(self):
        self.plan["tasks"].append(self.plan["tasks"][0])
        with self.assertRaises(ValueError):
            weekly.select(self.plan, self.defs, "2026-12-07")
        self.plan["tasks"].pop()
        self.plan["tasks"][0]["option"]["ProtocolSpaceUseSpMedication"] = "Use"
        with self.assertRaises(ValueError):
            weekly.select(self.plan, self.defs, "2026-12-07")


class CreditTimeoutTests(unittest.TestCase):
    def test_requires_review_and_real_artifacts_and_never_unlocks_credit(self):
        day = "2026-12-08"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / "runs" / "sample"
            run.mkdir(parents=True)
            original = cloud.attempt_file(root, day, "credit-TCreds-0")
            original.parent.mkdir(exist_ok=True)
            record = dict(status="failed", commit=cloud.PINS["endfield"][2], game_day=day,
                          step="credit-TCreds-0", controller="CloudWeb", entry="CreditShoppingShopping", run=str(run))
            for name in ("before.png", "after.png", "request.json"):
                (run / name).write_bytes(name.encode())
                record[Path(name).stem + "_sha256"] = cloud.navigation.digest(run / name)
            original.write_text(json.dumps(record))
            def eligible(step):
                return cloud.independent_credit_timeout(root, day, original, step)
            self.assertFalse(eligible("visit-friends"))
            original.with_suffix(".review").write_text(cloud.navigation.digest(original))
            self.assertFalse(eligible("visit-friends"))
            original.with_suffix(".trace").write_text("[]")
            self.assertFalse(eligible("credit-review"))
            self.assertFalse(eligible("credit-TCreds-0"))
            with self.assertRaises(ValueError):
                eligible("visit-friends")
            with patch.object(cloud.navigation, "validate_label_click") as validate:
                self.assertTrue(eligible("visit-friends"))
                validate.assert_called_once()
                (run / "after.png").write_bytes(b"changed")
                self.assertFalse(eligible("visit-friends"))
