import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ark_operations_v2 as ops


class NavigationProofTests(unittest.TestCase):
    def setUp(self):
        self.rows = []
        for i in range(4):
            for task in ['RecruitBegin'] + (['ReturnButton'] if i else []) + ['Recruit','Recruit-Entry','ToggleSettingsMenu']:
                for msg in ([20001] if task=='Recruit' else [20001,20002]):
                    self.rows.append(dict(msg=msg,details=dict(details=dict(task=task))))
        self.rows.extend(dict(msg=m) for m in [10000,3,5])

    def test_only_navigation(self):
        self.assertTrue(ops.navigation_only(self.rows))

    def test_no_confirmation_or_partial_trace(self):
        for task in ['RecruitConfirm','RecruitRefreshConfirm','RecruitNowConfirm','RecruitHire']:
            row=dict(msg=20002,details=dict(details=dict(task=task)))
            self.assertFalse(ops.navigation_only([row]+self.rows))
        self.assertFalse(ops.navigation_only(self.rows[:-1]))
        self.assertFalse(ops.navigation_only(self.rows[1:]))

    def test_out_of_order_events_are_not_a_navigation_proof(self):
        self.rows[0], self.rows[1] = self.rows[1], self.rows[0]
        self.assertFalse(ops.navigation_only(self.rows))
