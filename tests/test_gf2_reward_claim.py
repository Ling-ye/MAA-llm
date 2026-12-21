import unittest
import datetime as dt
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mumu_daily as daily
from gf2_reward_claim import ACTIVITY, BALANCE, BOX, BUY, FREE, LIMIT, ORDERS, REST, TITLE, WATER, claim_controls
from gf2_zero_stamina import MATERIAL_SCOPE, daily_material_scope, scope_key


class ClaimTests(unittest.TestCase):
    def test_free_box_needs_every_offer_fact_and_numeric_balance(self):
        terms = {a[1]:["hit"] for a in (TITLE, FREE, LIMIT, BUY)}
        scan = lambda roi, regex: terms.get(regex, [])
        for amount in (321, 1234):
            with self.subTest(amount=amount):
                terms[r"^[0-9]+\s*[+＋]?$"] = [f"{amount}+"]
                self.assertEqual(claim_controls(BOX, scan)[-2:],
                                 [(BALANCE, rf"^{amount}\s*[+＋]?$"), BUY])
                for anchor in (TITLE, FREE, LIMIT, BUY):
                    with self.subTest(missing=anchor):
                        self.assertFalse(claim_controls(
                            BOX, lambda roi, expr: [] if expr == anchor[1] else scan(roi, expr)
                        ))

    def test_weekly_uses_recognition_not_coordinates(self):
        import workflow
        import argparse
        step = dict(id="weekly-free-box",adapter="gf2-ledger")
        args = argparse.Namespace(probe_proof="reviewed.json")
        self.assertEqual(workflow.step_command("gf2",step,args,"execute")[1], "source-free-claim")
        args.xy = [10,10]
        with self.assertRaises(ValueError):
            workflow.step_command("gf2",step,args,"execute")

    def test_weekly_uses_only_its_own_free_offer(self):
        import gf2_reward_claim as claim
        terms = {a[1]:["hit"] for a in (claim.WEEK_TITLE, FREE, claim.WEEK_LIMIT, BUY)}
        terms[r"^[0-9]+\s*[+＋]?$"] = ["77+"]
        scan = lambda _, key: terms.get(key, [])
        self.assertFalse(claim_controls(BOX, scan))
        self.assertEqual(claim_controls(claim.WEEK_BOX, scan)[-1], BUY)
        for key in terms:
            self.assertFalse(claim_controls(claim.WEEK_BOX, lambda _, k: [] if k == key else scan(_,k)))

    def test_completed_water_row_cannot_claim_another_rows_button(self):
        controls = {(tuple(a[0]),a[1]) for a in (ORDERS,ACTIVITY)}
        controls |= {((482,236,362,40),WATER), ((397,222,88,51),r"^1\s*/\s*1$"),
                     ((1045,315,192,62),"^领取$")}
        scan = lambda roi, expr: ["match"] if (tuple(roi),expr) in controls else []
        self.assertFalse(claim_controls(REST, scan))
        controls.add(((1045,215,192,62),"^领取$"))
        self.assertEqual(claim_controls(REST, scan)[-1][0],[1045,215,192,62])

    def test_fixed_event_legacy_and_daily_keys_are_distinct(self):
        keys = [scope_key(MATERIAL_SCOPE)]
        keys.extend(scope_key(daily_material_scope(day)) for day in ("2026-12-10","2026-12-11"))
        self.assertEqual(len(set(keys)),3)

    def test_material_receipt_from_same_day_or_unsettled_day_blocks(self):
        now = dt.datetime(2026, 12, 11, 10, tzinfo=dt.timezone.utc)
        current = scope_key(daily_material_scope("2026-12-11"))
        legacy = scope_key(MATERIAL_SCOPE)
        for status, day, allowed in (("verified", "2026-12-10", True),
                                     ("verified", "2026-12-11", False),
                                     ("unknown", "2026-12-10", False),
                                     ("reserved", "2026-12-10", False)):
            record = {"status":status, "before":{"day":day, "facts":{"activity_scope":MATERIAL_SCOPE}}}
            with self.subTest(status=status,day=day), patch.object(daily,"current_items",return_value=[legacy]), patch.object(daily,"load_record",return_value=record):
                if allowed:
                    daily.check_material_history(None,current,now)
                else:
                    with self.assertRaises(daily.Blocked):
                        daily.check_material_history(None,current,now)
