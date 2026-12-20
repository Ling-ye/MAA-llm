import datetime as dt
import re
import sys
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gf2_calendar as events
import gf2_reward_claim as claim
import mumu_daily as daily
import scheduled_review
import workflow


class RelicSupplyTests(unittest.TestCase):
    item = events.RELIC_SUPPLY
    now = dt.datetime(2026, 12, 18, 19, tzinfo=events.CN)

    def setUp(self):
        self.facts = dict(event="危区探遗", page="索米的关怀", objective="每日补给",
                          price=0, depth=2, control="领取")
        self.doc = dict(at=self.now.isoformat(), facts=self.facts, guest_proof={"path":"proof"},
                        screens={"primary":{"captured_at":self.now.isoformat()}})

    def test_no_click_coordinates_or_unavailable_claims(self):
        step = workflow.GF_PROFILE_STEPS[self.item]
        args = Namespace(probe_proof="test")
        self.assertEqual(workflow.step_command("gf2",step,args,"execute")[1], "source-free-claim")
        args.xy = [1,2]
        with self.assertRaises(ValueError):
            workflow.step_command("gf2",step,args,"execute")
        daily.specific_review(self.item, "reserve", self.doc, None)
        for bad in (dict(depth=4),dict(depth=True),dict(price=1),dict(control="今日已领取"),
                    dict(objective="每日紧急援助"),dict(confirm_xy=[1,2])):
            with self.assertRaises(daily.Blocked):
                daily.specific_review(self.item,"reserve",dict(self.doc,facts=dict(self.facts,**bad)),None)

    def test_cake_dismissal_requires_original_full_frame_and_correct_tap(self):
        facts = dict(event="巧思茶歇", objective="获取蛋糕", price=0, current_free_reward=True,
                     cake_before=20, earned=5, confirm_xy=[1662,995], claimable_task_points_only=True)
        before = dict(at=self.now.isoformat(), facts=facts, guest_identity={"pid":42},
                      screens={"primary":{"sha256":"frame"}})
        last = dict(item=claim.CAKE, action="tap", probe_sha256="original")
        source = dict(identity={"pid":42}, integrity_sha256="original", frame={"sha256":"frame"})
        claim.check_event_submission(claim.CAKE, before, last, source)
        for change in (dict(action="swipe"), dict(item="glory-signin"), dict(probe_sha256="other")):
            with self.assertRaises(daily.Blocked):
                claim.check_event_submission(claim.CAKE, before, dict(last, **change), source)
        for change in (dict(identity={"pid":43}), dict(frame={"sha256":"other"}), dict(navigation_anchor={"x":1})):
            with self.assertRaises(daily.Blocked):
                claim.check_event_submission(claim.CAKE, before, last, dict(source, **change))
        with self.assertRaises(daily.Blocked):
            claim.check_event_submission(claim.CAKE, dict(before, facts=dict(facts, price=1)), last, source)

    def test_glory_dismissal_requires_matching_free_slot_and_original_receipt(self):
        facts = dict(event="荣光议程", objective="专访许可", price=0, current_free_reward=True,
                     slot=3, confirm_xy=[1040,662])
        before = dict(at=self.now.isoformat(), facts=facts, guest_identity={"pid":42},
                      screens={"primary":{"sha256":"screen"}})
        last = dict(item=claim.GLORY, action="tap", probe_sha256="original")
        source = dict(identity={"pid":42}, integrity_sha256="original", frame={"sha256":"screen"})
        claim.check_event_submission(claim.GLORY, before, last, source)
        for change in (dict(price=1), dict(slot=2), dict(current_free_reward=False)):
            with self.assertRaises(daily.Blocked):
                claim.check_event_submission(claim.GLORY, dict(before, facts=dict(facts, **change)), last, source)
        for change in (dict(item=claim.CAKE), dict(probe_sha256="other"), dict(action="swipe")):
            with self.assertRaises(daily.Blocked):
                claim.check_event_submission(claim.GLORY, before, dict(last, **change), source)

    def test_native_match_requires_exact_depth_and_claim(self):
        anchors = claim.relic_controls(2)
        for (_, pattern), text in zip(anchors, ["索米的关怀","当前探遗深度2，可获取以下权益","每日补给","领取"]):
            self.assertTrue(re.fullmatch(pattern, text))
        self.assertFalse(re.fullmatch(anchors[1][1], "当前探遗深度3，可获取以下权益"))
        self.assertFalse(re.fullmatch(anchors[-1][1], "今日已领取"))
        with self.assertRaises(daily.Blocked):
            claim.relic_controls(4)

    def test_day_boundary_and_expiry(self):
        early = self.now.replace(hour=4,minute=59)
        reset = self.now.replace(hour=5,minute=0)
        self.assertNotEqual(daily.period(self.item,early), daily.period(self.item,reset))
        self.assertIn(self.item,events.review_plan(reset)["optional_claims"])
        for when in (early,dt.datetime(2027,1,25,5,tzinfo=events.CN)):
            self.assertNotIn(self.item,events.review_plan(when)["optional_claims"])
            with self.assertRaises(daily.Blocked):
                daily.specific_review(self.item,"reserve",dict(self.doc,at=when.isoformat()),None)

    def test_verify_needs_two_ordered_frames_and_same_depth(self):
        claimed = dict(self.doc, facts=dict(self.facts,control="今日已领取"))
        row = {"before":self.doc}
        with self.assertRaises(daily.Blocked):
            daily.specific_review(self.item,"verify",claimed,row)
        claimed["screens"]["reward"] = {"captured_at":(self.now-dt.timedelta(seconds=5)).isoformat()}
        daily.specific_review(self.item,"verify",claimed,row)
        claimed["facts"]["depth"] = 1
        with self.assertRaises(daily.Blocked):
            daily.specific_review(self.item,"verify",claimed,row)

    def test_audit_does_not_offer_completed_or_pending_work(self):
        for status in ("unreviewed","verified","reserved","unknown","observed_already_done"):
            state = {"items":[{"id":self.item,"status":status}],"opt_in_activity_scope":{},
                     "supervised_review":events.review_plan(self.now)}
            with patch.object(daily, "reported_state", return_value=state):
                result = scheduled_review.mumu_review(Path("."), "gf2", self.now)
            self.assertEqual(result["optional_claims_to_review"], [self.item] if status=="unreviewed" else [])
