import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from gf2_calendar import event_review, review_plan
from gf2_modes import PHASES, CHALLENGE, END, assess, encounter_preview, influence_target, review_modes, sport_progress
from supervised_evidence import Blocked


class AnniversaryModeTests(unittest.TestCase):
    now = dt.datetime.fromisoformat("2026-12-20T12:00:00+08:00")

    def test_each_boundary_uses_cn_time_and_is_read_only(self):
        for index, (start, phase) in enumerate(PHASES):
            with self.subTest(phase=phase):
                plan = event_review(review_plan(start.astimezone(dt.timezone.utc)), [])["mode_review"]
                self.assertFalse(plan["automatic_input"])
                self.assertEqual(plan.get("frontier", {}).get("phase"), phase)
                prior = review_modes(start - dt.timedelta(seconds=1))
                self.assertEqual(prior.get("frontier", {}).get("phase"), PHASES[index-1][1])
                if phase:
                    self.assertEqual(plan["frontier"]["check_exploration"], phase.startswith("拓荒期"))
                    self.assertEqual(plan["frontier"]["check_suppression"], phase == "征讨期")
        self.assertFalse(review_modes(END))

    def test_frontier_distinguishes_earned_score_from_excavations_and_settlement(self):
        data = dict(phase="拓荒期1", score=1358, excavations=0, settled=False, region="十字区",
                    eligible=["十字区","红石区"], marked=[], already_invested=False)
        result = assess("frontier",data,self.now)
        self.assertEqual((result["remaining_to_s"], result["remaining_excavations"]), (642,2))
        self.assertTrue(result["settlement_pending"])
        self.assertIsNone(result["region_to_review"])
        self.assertEqual(assess("frontier",dict(data,region="红石区"),self.now)["remaining_to_s"],1242)
        self.assertNotIn("remaining_to_s",assess("frontier",dict(data,phase="拓荒期2"),PHASES[3][0]))
        confirmed = dict(data, score=2010, settled=True, excavations=2, marked=["十字区"])
        self.assertEqual(assess("frontier",confirmed,self.now)["region_to_review"],"十字区")
        for moment in [self.now.replace(hour=4), self.now]:
            held = dict(confirmed, already_invested=moment == self.now)
            self.assertIsNone(assess("frontier",held,moment).get("region_to_review"))
        with self.assertRaises(Blocked):
            assess("frontier",data,PHASES[2][0])
        with self.assertRaises(Blocked):
            assess("frontier",dict(data,excavations=True),self.now)
        self.assertEqual(influence_target(["红石区"],[]),"红石区")
        self.assertIsNone(influence_target(["红石区"],["十字区"]))
        self.assertIsNone(influence_target(["红石区","十字区"],["红石区","十字区"]))

    def test_warning_and_supply_override_even_when_quick_is_visible(self):
        self.assertIn("换队",encounter_preview(30000,77000,8,True,True,False))
        self.assertIn("换队",encounter_preview(80000,77000,0,True,True,False))
        self.assertIn("换队",encounter_preview(80000,77000,8,True,True,True))
        self.assertIn("陷阱",encounter_preview(68000,110000,8,True,False,False))
        self.assertIn("预览",encounter_preview(68000,77000,8,True,True,False))
        with self.assertRaises(Blocked):
            encounter_preview(68000,77000,8,1,True,False)

    def test_redstone_needs_occupied_neighbors_and_a_second_combat_check(self):
        preview = encounter_preview(48000, 110000, 12, True, False, False)
        self.assertIn("换队", preview)
        self.assertIn("同时驻守所有相邻点", encounter_preview(69000, 110000, 12, True, False, False))
        self.assertIn("对阵页", encounter_preview(76500, 110000, 12, True, True, False))
        self.assertIn("对阵页", encounter_preview(56000, 110000, 12, True, True, False))
        self.assertIn("撤回", encounter_preview(48000, 100000, 0, False, True, True))

    def test_hero_failures_cannot_be_scheduled_as_unattempted_or_as_challenge_success(self):
        data = dict(original_hero=False, current_hero=True, challenge_open=True,
                    stages={"LA-1-7":"failed","LZ-1-3":"cleared","LT-1-1":"unattempted","LT-1-2":"unknown"})
        early = assess("destiny",data,CHALLENGE-dt.timedelta(seconds=1))
        self.assertFalse(early["stage_review"])
        self.assertTrue(early["restore_switch"])
        self.assertFalse(assess("destiny",dict(data,challenge_open=False),CHALLENGE)["stage_review"])
        after = assess("destiny",data,CHALLENGE)
        self.assertEqual(after["stage_review"],["LT-1-1"])
        self.assertEqual(after["hold"],["LA-1-7","LT-1-2"])
        normal = dict(data, current_hero=False, stages={"LA-1-7":"unattempted"})
        self.assertEqual(assess("destiny",normal,self.now)["hold"],["LA-1-7"])
        self.assertFalse(assess("destiny",normal,self.now)["restore_switch"])
        self.assertEqual(assess("destiny",dict(normal,current_hero=True),self.now)["stage_review"],["LA-1-7"])
        with self.assertRaises(Blocked):
            assess("destiny",dict(data,stages={"KA-1-2":"cleared"}),self.now)

    def test_sport_wins_and_effects_are_not_derived_from_attempts(self):
        data = dict(sport="卧推", played=2, won=0, broadcasts=1, triggers=1)
        r = assess("sports",data,self.now)
        self.assertEqual((r["check_broadcasts"],r["won"],r["remaining_broadcasts"],r["remaining_to_five"]),
                         (2,0,2,4))
        self.assertEqual(r["athlete_checks"], [])
        next_day = assess("sports",data,self.now.replace(day=21,hour=5))
        self.assertEqual(next_day["check_broadcasts"], 3)
        self.assertEqual(len(next_day["athlete_checks"]), 1)
        self.assertEqual(len(assess("sports",data,self.now.replace(day=23,hour=5))["athlete_checks"]), 2)
        for bad in [(1,2,1,1),(1,0,True,1),(1,0,0,-1)]:
            with self.assertRaises(Blocked):
                sport_progress(*bad)
