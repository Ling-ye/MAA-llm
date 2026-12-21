import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_cloud_audit as a
from maa_source import PINS


class CloudAuditTests(unittest.TestCase):
    day = "2026-12-02"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "state").mkdir()

    def receipt(self, step):
        return self.root / "state" / f"endfield-cloud-{self.day}-{step}.attempt.json"

    def test_empty_ledger_and_one_claim_do_not_complete_full_day(self):
        self.receipt("recover-activity-rewards").write_text(json.dumps(
            dict(game_day=self.day, step="recover-activity-rewards", controller="CloudWeb", status="running")))
        out = a.audit(self.root, self.day)
        self.assertEqual(out["checks"]["recover-activity-rewards"], "running")
        self.assertEqual(out["checks"]["elastic-sell"], "missing")
        self.assertEqual(out["checks"]["transfer-WulingCity"], "missing")
        self.assertFalse(out["verified_complete"])

    def test_unused_shelves_are_optional_and_actual_failed_refresh_blocks(self):
        with (patch.object(a, "checked_step", return_value="verified"),
              patch("endfield_cloud_regions.review", return_value={
                      "verified_complete": True, "checks": {"rebuild": {"exclusion-zone-rewards": "verified"}},
                      "tickets": {k: {"status": "verified"} for k in ("valleyiv", "wuling")}})):
            complete = a.audit(self.root, self.day)
            self.assertTrue(complete["verified_complete"])
            self.assertIn("exclusion-zone-rewards", complete["checks"])
            self.assertNotIn("credit-refresh-0", complete["checks"])
            self.assertIn("credit-ArsenalTicket-0", complete["checks"])
        self.receipt("credit-refresh-0").touch()
        with patch.object(a, "checked_step", side_effect=lambda root, day, step:
                          "unknown" if step == "credit-refresh-0" else "verified"):
            audit = a.audit(self.root, self.day)
        self.assertFalse(audit["verified_complete"])
        self.assertIn("credit-Oroberyl-1", audit["checks"])
        self.assertNotIn("credit-Oroberyl-2", audit["checks"])

    def test_reward_audit_is_bound_to_source_request_before_after_and_actual_five_tiers(self):
        step = "claim-daily-rewards"
        run = self.root / "runs" / "one"
        run.mkdir(parents=True)
        checked = {"step": step, "commit": PINS["endfield"][2], "game_day": self.day, "controller":"CloudWeb",
                   "status":"visually_verified","run":str(run),"entry":"DailyTaskStart","observation":"synthetic reward-page review"}
        for key, name in (("before_sha256","before.png"),("after_sha256","after.png"),("request_sha256","request.json")):
            # Minimal format accepted by the repository's PNG header/dimension/hash check.
            data = b"\x89PNG\r\n\x1a\n" + b"\0"*8 + struct.pack("!II",1280,720) + key.encode()
            if name.endswith(".json"):
                data = json.dumps({k:checked[k] for k in ("step","game_day","controller","commit","entry")}).encode()
            (run / name).write_bytes(data)
            checked[key] = hashlib.sha256(data).hexdigest()
        checked["verification_evidence"] = {"path":str(run/"after.png"),"sha256":checked["after_sha256"]}
        checked["result_review"] = {"activity":100,"claimed_tiers":[20,40,60,80],"evidence_sha256":checked["after_sha256"]}
        self.receipt(step).write_text(json.dumps(checked))
        self.assertEqual(a.checked_step(self.root, self.day, step), "partial_activity")
        checked["result_review"]["claimed_tiers"].append(100)
        self.receipt(step).write_text(json.dumps(checked))
        self.assertEqual(a.checked_step(self.root, self.day, step), "verified")
        (run/"request.json").write_bytes(b"changed")
        self.assertIn("invalid", a.audit(self.root, self.day)["checks"][step])

    def test_observation_cannot_replace_an_executed_sell(self):
        self.receipt("elastic-sell").write_text(json.dumps(
            dict(game_day=self.day,step="elastic-sell",controller="CloudWeb",status="observed")))
        with self.assertRaisesRegex(ValueError, "gameplay"):
            a.checked_step(self.root, self.day, "elastic-sell")
