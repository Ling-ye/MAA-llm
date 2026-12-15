import json
import sys
import tempfile
from unittest.mock import patch
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ark_operations_v2 as ops


class NavigationProofTests(unittest.TestCase):
    def setUp(self):
        self.chain = dict(taskchain="Recruit", taskid=1, uuid="guest")
        self.rows = [dict(msg=10001, details=self.chain)]
        for i in range(4):
            for task in ['RecruitBegin'] + (['ReturnButton'] if i else []) + ['Recruit','Recruit-Entry','ToggleSettingsMenu']:
                for msg in ([20001] if task=='Recruit' else [20001,20002]):
                    self.rows.append(dict(msg=msg,details=dict(self.chain, subtask="ProcessTask", details=dict(task=task))))
        self.rows.extend([dict(msg=10000, details=self.chain),
                          dict(msg=3, details=dict(self.chain, finished_tasks=[1])),
                          dict(msg=5, details={})])

    def test_bound_stop_during_teardown_only(self):
        stop = dict(msg=10004, details=dict(self.chain, finished_tasks=[1]))
        self.rows.insert(-1, stop)
        self.assertTrue(ops.navigation_only(self.rows))
        for invalid in (dict(uuid="other"), dict(taskid=2), dict(finished_tasks=[2]), dict(taskchain="Mall")):
            bad = dict(stop, details=dict(stop["details"], **invalid))
            self.assertFalse(ops.navigation_only(self.rows[:-2] + [bad, self.rows[-1]]))
        self.assertFalse(ops.navigation_only(self.rows[:-1] + [stop, self.rows[-1]]))
        self.assertFalse(ops.navigation_only(self.rows[:-3] + [stop, self.rows[-3], self.rows[-1]]))
        self.assertFalse(ops.navigation_only([self.rows[0], dict(msg=20003, details=self.chain), *self.rows[1:]]))

    def test_ark_checklist(self):
        import mumu_daily as daily
        from supervised_evidence import Blocked
        names = [item["id"] for item in daily.checklist("arknights")]
        self.assertLess(names.index("recruit-ready-hire"), names.index("public-recruit"))
        self.assertLess(names.index("base"), names.index("reception"))
        self.assertLess(names.index("reception"), names.index("credit-claim"))
        self.assertNotIn("reception", daily.ITEMS["gf2"])
        for value in (None, 0, True):
            with self.assertRaises(Blocked):
                daily.specific_review("reception", "observe", {"facts": {"exchange_remaining_seconds": value}}, None)
        daily.specific_review("reception", "observe", {"facts": {"exchange_remaining_seconds": 600}}, None)

    def test_review_hash_and_single_recovery_preserve_original(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ops, "ROOT", Path(tmp)):
            ledger = ops.ledger_path("recruit")
            run = Path(tmp)/"runs"/"entry"
            stage = run/"0-Recruit"
            cfg = ops.base.read_json(Path(__file__).resolve().parents[1]/"config.example"/"ark-operations-v2.json")
            cfg["operations_stage"] = "recruit"
            ops.base.atomic_json(run/"config.json", cfg)
            ops.base.atomic_json(stage/"task.json", ops.make_plan(cfg)[0])
            ops.base.atomic_json(stage/"worker-state.json", {"status": "unknown"})
            events = stage/"events.jsonl"
            events.write_text("\n".join(map(json.dumps, self.rows)), encoding="utf8")
            digest = ops.evidence.sha(events)
            attempt = dict(status="unknown", run_dir=str(run))
            ops.base.atomic_json(ledger, attempt)
            ops.base.atomic_json(run/"summary.json", dict(
                attempt, game="arknights", stage="recruit", day=ops.base.game_day(), ended=ops.base.now(),
                config_sha256=ops.evidence.sha(run/"config.json"),
                tasks=[dict(type="Recruit", status="unknown", task_sha256=ops.evidence.sha(stage/"task.json"))]))
            for invalid in (None, "0"*64):
                with self.assertRaises(RuntimeError):
                    ops.reviewed_guard("recruit", invalid)
            self.assertFalse(ledger.with_suffix(".navigation-review").exists())
            recovery = ops.reviewed_guard("recruit", digest)
            self.assertEqual(ledger.with_suffix(".navigation-review").read_text(), digest)
            self.assertEqual(recovery.name, ledger.name + ".reviewed-page")
            recovery.touch()
            with self.assertRaises(RuntimeError):
                ops.reviewed_guard("recruit", digest)
            self.assertEqual(ops.base.read_json(ledger), attempt)

    def test_only_navigation(self):
        self.assertTrue(ops.navigation_only(self.rows))

    def test_no_confirmation_or_partial_trace(self):
        for task in ['RecruitConfirm','RecruitRefreshConfirm','RecruitNowConfirm','RecruitHire']:
            row=dict(msg=20002,details=dict(details=dict(task=task)))
            self.assertFalse(ops.navigation_only([row]+self.rows))
        self.assertFalse(ops.navigation_only(self.rows[:-1]))
        self.assertFalse(ops.navigation_only(self.rows[1:]))

    def test_out_of_order_events_are_not_a_navigation_proof(self):
        self.rows[1], self.rows[2] = self.rows[2], self.rows[1]
        self.assertFalse(ops.navigation_only(self.rows))
