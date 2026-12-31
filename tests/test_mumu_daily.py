import datetime as dt
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mumu_daily as m


class MuMuDailyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "evidence").mkdir()
        self.now = dt.datetime(2030, 1, 10, 2, tzinfo=dt.timezone.utc)
        self.binding = {"serial": "127.0.0.1:12345", "vm_index": 1}
        self.n = 0

    def frame(self, at):
        self.n += 1
        # Tiny synthetic structural fixture, not game data and never persisted in repo.
        raw = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II",16,9)
        raw += bytes([self.n, 0, 0, 0, 0]) + b"\0\0\0\0IEND\xaeB\x60\x82"
        path = self.root / "evidence" / f"{self.n}.png"
        path.write_bytes(raw)
        return {"path": str(path), "captured_at": at.isoformat(), "sha256": m.sha(raw)}

    def review(self, item, outcome="reserve", game="gf2", seconds=0, **specific):
        at = self.now + dt.timedelta(seconds=seconds)
        scope, results = m.item_checks(game,item)
        f = dict.fromkeys((scope + " " + results + " current_exact_item_eligible prior_completion_visually_confirmed exact_ineligibility_visually_confirmed").split(), True)
        f.update(specific)
        d = dict.fromkeys("""supervised exact_mumu_instance_reviewed adb_device official_package_reviewed decoded_fresh_guest_frame no_unhandled_prompt cross_transport_history_reviewed correct_account_home_reviewed expected_foreground_package_reviewed actual_weekly_cycle_reviewed""".split(), True)
        d.update(game=game, item=item, day=m.game_day(at), transport="mumu", package=m.PACKAGES[game],
                 maa_version=m.VERSIONS[game], desktop_state="unlocked",
                 reviewed_period=m.period(item, at), screens={"primary": self.frame(at)}, facts=f, **self.binding)
        if item == "tea":
            f.update(recipe="红枣茶", recipe_level=4, confirmation_recipe="红枣茶",
                     cost_reviewed_free=True, fee_or_premium_prompt=False, free_uses_remaining=1,
                     effect_type="饮品加成", effect_text="每消耗10情报拼图，可获取2~3数据链路",
                     cup_active_reviewed=True, tea_task_progress="1/1")
            d["screens"].update(confirm=self.frame(at), drink_effect=self.frame(at))
            f.update(specific)
        if item == "cooking":
            f.update(menu="常规菜品", recipe="芝士烤土豆", recipe_control="下一步",
                     final_control="确认邀请", first_serving_free_visible=True, fee_or_premium_prompt=False,
                     cooking_task_progress="0/1")
            d["screens"]["recipe"] = self.frame(at)
            f.update(specific)
        return d

    def call(self, item, action, review=None, seconds=0, game="gf2", reason=None):
        return m.mutate(self.root, game, item, action, review or {}, reason,
                        self.now + dt.timedelta(seconds=seconds),
                        authorize=lambda _: None, bind=lambda _: self.binding)

    def test_ur6_multi_batch(self):
        import ark_rerun as ar
        self.now = dt.datetime.fromisoformat(ar.START) + dt.timedelta(hours=1)
        profile = dict(enabled=True, stage="UR-6", event=ar.EVENT, repeat_until_low=True)
        plan = ar.rerun_plan(self.now, profile)
        item, game = plan.pop("item"), "arknights"
        self.assertFalse(ar.rerun_plan(self.now, dict(profile, repeat_until_low=False))["repeat_until_low"])

        def reserve(t, balance, **fields):
            r = self.review(item, game=game, seconds=t, **plan, scheduled_rerun=True,
                            reviewed_batch_limit=10, natural_sanity_before=balance,
                            planned_runs=min(10, balance//21), **fields)
            r["screens"]["event_window"] = self.frame(self.now + dt.timedelta(seconds=t))
            self.call(item, "reserve", r, t, game)

        def verify(t, count, balance):
            r = self.review(item, game=game, seconds=t, **plan, completed_runs=count,
                            observed_sanity_spent=21*count, sanity_after=balance)
            r["screens"]["result"] = self.frame(self.now + dt.timedelta(seconds=t))
            self.call(item, "verify", r, t, game)
            return ar.batch_summary(m.load_record(self.root, game, item, self.now))

        with patch("ark_rerun.rerun_plan", return_value=plan):
            with self.assertRaises(m.Blocked):
                reserve(0, 685, prior_batch="")
            reserve(0, 685)
            with self.assertRaises(m.Blocked):
                reserve(1, 475)
            with self.assertRaises(m.Blocked):
                verify(2, 10, 472)
            first = verify(3, 10, 475)
            self.assertFalse(first["exhausted"])
            for n, digest in ((475, "wrong"), (685, first["last_batch"])):
                with self.assertRaises(m.Blocked):
                    reserve(4, n, prior_batch=digest)
            with patch("ark_rerun.rerun_plan", return_value=dict(plan, repeat_until_low=False)):
                with self.assertRaises(m.Blocked):
                    reserve(4, 475, prior_batch=first["last_batch"])
            for t, n, runs in ((5,475,10), (7,265,10), (9,55,2)):
                reserve(t, n, prior_batch=first["last_batch"])
                first = verify(t+1, runs, n-21*runs)
            self.assertEqual((first["batches"], first["completed_runs"], first["observed_sanity_spent"],
                              first["sanity_after"], first["exhausted"]), (4, 32, 672, 13, True))
            with self.assertRaises(m.Blocked):
                reserve(11, 21, prior_batch=first["last_batch"])

    def install_completion_receipts(self, items=None, *, facts=None):
        # Synthetic, sealed receipts only. No application API, host, or ADB.
        for item in items if items is not None else (*m.GF2_DAILY_REQUIRED, *m.GF2_WEEKLY_CHECKS):
            f = dict.fromkeys(m.item_checks("gf2", item)[1].split(), True)
            if item == "daily-rewards":
                f.update(activity=90, activity_goal=80, claimed_tiers=[20, 40, 60, 80])
            f.update((facts or {}).get(item, {}))
            path = m.path_for(self.root, "gf2", item, self.now)
            path.parent.mkdir(parents=True, exist_ok=True)
            m.save(path, {
                "schema": 1, "game": "gf2", "item": item, "period": m.period(item, self.now),
                "status": "observed_already_done",
                "observation": {"binding": self.binding, "package": m.PACKAGES["gf2"],
                                "maa_version": m.VERSIONS["gf2"], "at": self.now.isoformat(),
                                "screens": {"primary": self.frame(self.now)}, "facts": f},
            })

    def completion(self, when=None):
        return m.gf2_daily_completion(self.root, when or self.now, bind=lambda _: self.binding)

    def test_native_dispatch_covers_exactly_two_empty_slots_without_manual_writes(self):
        import gf2_native as native
        pair=native.MANUAL_LEDGER["dispatch"]
        self.install_completion_receipts([x for x in (*m.GF2_DAILY_REQUIRED,*m.GF2_WEEKLY_CHECKS)
                                          if x not in pair])
        path=native.phase_path(self.root,"dispatch",self.now)
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text("{}",encoding="utf8")
        self.assertTrue(set(pair)<=set(self.completion()["blocked_items"]))
        proof=dict(phase="dispatch",status="native_effect_verified",day=m.game_day(self.now),
                   facts=dict(completed=5,running=5,unchanged_leaders=True))
        with patch.object(native,"verified_scope",return_value=proof):
            rows={r["id"]:r for r in self.completion()["items"]}
            for item in pair:
                self.assertEqual(rows[item]["status"],"native_effect_verified")
                self.assertIsNone(m.load_record(self.root,"gf2",item,self.now))
            self.install_completion_receipts([pair[0]])
            self.assertIn(pair[1],self.completion()["blocked_items"])

    def test_completion_under_80_or_unclaimed_tier_fails_even_with_true_flags(self):
        for f in ({"activity": 70}, {"claimed_tiers": [20, 40, 60]}, {"claimed_tiers": [20, 40, 60, 60]},
                  {"activity_goal": 70}):
            with self.subTest(f=f):
                self.install_completion_receipts(facts={"daily-rewards": f})
                result = self.completion()
                self.assertEqual(result["blocked_items"], ["daily-rewards"])
                self.assertIsNone(result["daily_rewards"])

    def test_autonomous_completion_needs_mail_and_does_not_retry_capacity(self):
        from unittest.mock import patch
        from gf2_cycle import AUTONOMOUS
        self.install_completion_receipts()
        with patch("gf2_cycle.selected_profile",return_value={"profile":AUTONOMOUS}):
            self.assertIn("mail", self.completion()["blocked_items"])
            with patch("gf2_native.verified_scope", return_value={"status":"mail_unavailable_response_not_claimed"}):
                result = self.completion()
                self.assertIn("mail", result["blocked_items"])
                self.assertTrue(next(i for i in result["items"] if i["id"]=="mail")["no_repeat"])
            with patch("gf2_native.verified_scope", return_value={"status":"mail_reward_received_returned"}):
                self.assertNotIn("mail", self.completion()["blocked_items"])

    def test_duty_order_reboot_requires_same_instance_and_completed_frame(self):
        from PIL import Image
        path = self.root/"evidence/first.png"
        image = Image.new("RGB",(1920,1080),"white")
        image.paste("green",(1400,155,1550,1000))
        image.save(path)
        first = dict(path="evidence/first.png",sha256=m.sha(path.read_bytes()))
        old = dict(guest_identity=dict(self.binding,pid=42,boot="a"),screens={"primary":first},
                   day=m.game_day(self.now),at=self.now.isoformat(),binding=self.binding,
                   facts={"stage":"每日要务V","duty_completed_banner":True})
        current = dict(self.binding,pid=43,boot="b")
        time1 = (self.now+dt.timedelta(seconds=1)).isoformat()
        time2 = (self.now+dt.timedelta(seconds=2)).isoformat()
        renewed = dict(first,path="evidence/renewed.png",captured_at=time1)
        new = self.root/renewed["path"]
        image.save(new)
        obs = dict(guest_identity=current,binding=self.binding,day=old["day"],
                   facts=dict(same_squad_and_account_reviewed=True,completed_duty_probe="current.json"),
                   screens=dict(primary=dict(captured_at=time2),completed_duty=renewed))
        probe = dict(identity=current,frame=renewed,captured_at=time1)
        with patch("mumu_guest.proof",return_value=probe):
            self.assertTrue(m.duty_order_session(self.root,dict(after=old),obs))
            current["vm_index"]=2
            self.assertFalse(m.duty_order_session(self.root,dict(after=old),obs))
            current["vm_index"]=1
            image.paste("red",(1400,900,1540,944))
            image.save(new)
            renewed["sha256"]=m.sha(new.read_bytes())
            self.assertFalse(m.duty_order_session(self.root,dict(after=old),obs))

    def test_duty_v_requires_matching_stage_and_all_three_post_frames(self):
        stamp = self.now.isoformat()
        data = {"facts": {"stage":"每日要务V", "deployed":5, "objective":"全部歼灭"},
                "guest_proof":{"path":"fixture"}, "screens":{"stage":{"sha256":"stage"}, "primary":{"sha256":"primary"}}}
        m.specific_review("squad-duty","reserve",data,None)
        for key, value in (("stage","其他要务"),("deployed",4),("objective","其他")):
            with self.assertRaises(m.Blocked):
                m.specific_review("squad-duty","reserve",dict(data,facts=dict(data["facts"],**{key:value})),None)
        result = dict(data, screens={k:dict(sha256=k,captured_at=(self.now+dt.timedelta(seconds=i)).isoformat())
                                     for i,k in enumerate(("result","reward","primary"))})
        m.specific_review("squad-duty","verify",result,{"before":data})
        result["screens"]["reward"]["captured_at"] = stamp
        with self.assertRaises(m.Blocked):
            m.specific_review("squad-duty","verify",result,{"before":data})

    def test_completion_full_success_and_current_receipts_only(self):
        self.install_completion_receipts()
        result = self.completion()
        self.assertTrue(result["verified_complete"])
        self.assertEqual(result["daily_rewards"], {"activity": 90, "goal": 80, "claimed_tiers": [20, 40, 60, 80]})
        self.assertFalse(result["game_action_performed"])
        self.assertFalse(self.completion(self.now + dt.timedelta(days=1))["verified_complete"])

    def test_completion_missing_item_in_flight_and_old_weekly_ineligible(self):
        self.install_completion_receipts()
        path = m.path_for(self.root, "gf2", "dispatch-weekly-25", self.now)
        record = m.read_json(path)
        record.update(status="observed_ineligible", reason="tier_not_yet_unlocked")
        record["observation"]["facts"]["exact_ineligibility_visually_confirmed"] = True
        m.save(path, record)
        result = self.completion()
        self.assertTrue(result["verified_complete"])
        self.assertIn("dispatch-weekly-25", result["ineligible_reviewed"])
        self.assertIn("dispatch-weekly-25", self.completion(self.now + dt.timedelta(days=1))["blocked_items"])
        m.path_for(self.root, "gf2", "cooking", self.now).unlink()
        result = self.completion()
        self.assertFalse(result["verified_complete"])
        self.assertEqual(result["next_review"], "cooking")

    def test_completion_unknown_and_altered_evidence_do_not_pass(self):
        self.install_completion_receipts()
        path = m.path_for(self.root, "gf2", "tea", self.now)
        record = m.read_json(path)
        record.update(status="unknown")
        m.save(path, record)
        tampered = m.read_json(m.path_for(self.root, "gf2", "daily-free-box", self.now))
        Path(tampered["observation"]["screens"]["primary"]["path"]).write_bytes(b"wrong")
        result = self.completion()
        self.assertEqual(result["unresolved_attempts"], ["tea"])
        self.assertEqual(result["blocked_items"], ["daily-free-box", "tea"])

    def test_completion_cli_returns_nonzero_for_partial(self):
        with patch.object(m, "ROOT", self.root), patch.object(m, "binding", return_value=self.binding), patch("builtins.print"):
            self.assertEqual(m.main(["verify-complete", "--game", "gf2"]), 2)

    def test_harvest_ready_flower_is_only_ineligible_with_visible_proof(self):
        reason = "mature_existing_flower_not_waterable"
        f = dict(flower_name="\u7d2b\u9633\u82b1", bloom_value=90, bloom_goal=90,
                 visible_status="\u53ef\u6536\u83b7", water_control="disabled",
                 garden_tooltip_reviewed=True, no_plant_mutation=True)
        for wrong in ({"bloom_value": 89}, {"water_control": "enabled"},
                      {"garden_tooltip_reviewed": False}, {"no_plant_mutation": False}):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(m.Blocked, "mature flower"):
                self.call("watering", "observe", dict(self.review("watering", **(f | wrong)),
                                                       observation="ineligible", reason=reason))
        result = self.call("watering", "observe", dict(self.review("watering", **f),
                                                        observation="ineligible", reason=reason))
        self.assertEqual(result["status"], "observed_ineligible")
        self.assertIn("watering", self.completion()["ineligible_reviewed"])

    def test_route_and_eligibility(self):
        self.assertFalse(m.route("gf2")["native_fallback"])
        self.assertFalse(m.route("gf2")["automatic_game_input"])
        self.assertFalse((self.root/"state").exists())
        item = "sanity-tl9"
        d = self.review(item, game="arknights")
        d.update(observation="ineligible", reason="stage_closed")
        self.call(item, "observe", d, game="arknights")
        self.assertEqual(m.load_record(self.root, "arknights", item, self.now)["status"], "observed_ineligible")
        d["reason"] = "choose_other_stage"
        with self.assertRaises(m.Blocked):
            self.call(item, "observe", d, game="arknights")

    def test_prior_results_and_unknown_block_replay(self):
        item = "tea"
        self.assertEqual(self.call(item, "reserve", self.review(item))["status"], "reserved")
        self.call(item, "mark-unknown", reason="no result")
        with self.assertRaises(m.Blocked):
            self.call(item, "reserve", self.review(item))
        with self.assertRaises(m.Blocked):
            self.call(item, "verify", self.review(item, seconds=4), seconds=4)

    def test_refill_slot_uses_plan_reservation_and_one_permit(self):
        import ark_recruit_refill as r
        item = "recruit-refill-slot-1"
        tags = ["近卫干员", "近战位", "重装干员", "防护", r.TOP]
        # Synthetic minimal calculator input for exercising the actual journal.
        pool = ([(6,"S",frozenset({r.TOP})),(3,"3",frozenset(tags[:-1])),
                 (4,"4",frozenset({"重装干员"})),(5,"5",frozenset({"医疗干员",r.SENIOR}))],"fixture")
        hold = self.review(item, game="arknights", slot=1, slot_state="empty",
                           tags=tags, permit_count=4)
        hold["screens"].update(overview=self.frame(self.now), confirm=self.frame(self.now))
        hold.update(observation="ineligible", reason="top_senior_hold")
        before = self.review(item, game="arknights", slot=1, slot_state="empty",
                             tags=tags[:-1]+["医疗干员"], permit_count=4, paid_prompt=False,
                             selected_tags=["医疗干员"],
                             duration_minutes=540, permit_cost=1, lmd=100, quoted_lmd=0)
        before["screens"].update(overview=self.frame(self.now), confirm=self.frame(self.now))
        with patch.object(r, "read_pool", return_value=pool):
            self.assertEqual(self.call(item, "observe", hold, game="arknights")["status"],
                             "observed_ineligible")
            with self.assertRaisesRegex(m.Blocked, "terminal"):
                self.call(item, "reserve", before, game="arknights")
        item = "recruit-refill-slot-2"
        before.update(item=item)
        before["facts"]["slot"] = 2
        def review(slot, stage, data, record):
            return r.review_slot(slot, stage, data, record, get_pool=lambda: pool, get_policy=lambda: r.POLICY)
        with patch.object(m, "recruit_refill_review", side_effect=review):
            # A permitted empty slot must not depend on slot 1's six-star hold
            # or on a receipt for a separate expedited-recruitment run.
            self.assertEqual(self.call(item, "reserve", before, game="arknights")["status"], "reserved")
            with self.assertRaisesRegex(m.Blocked, "existing attempt"):
                self.call(item, "reserve", before, game="arknights")
            after = self.review(item, game="arknights", seconds=5, slot=2, slot_state="running",
                                permit_count=3, lmd=100, selected_tags=["医疗干员"], remaining_seconds=32395,
                                refresh_or_expedite_used=False)
            after["screens"]["overview"] = self.frame(self.now + dt.timedelta(seconds=5))
            self.assertEqual(self.call(item, "verify", after, seconds=5, game="arknights")["status"], "verified")
            with self.assertRaisesRegex(m.Blocked, "existing attempt"):
                self.call(item, "reserve", before, game="arknights")

    def test_independent_guests_may_reserve_concurrently(self):
        self.call("tea", "reserve", self.review("tea"))
        self.binding = {"serial": "127.0.0.1:12346", "vm_index": 0}
        ark = self.call("base", "reserve", self.review("base", game="arknights"), game="arknights")
        self.assertEqual(ark["status"], "reserved")
        with self.assertRaises(m.Blocked):
            self.call("base", "reserve", self.review("base", game="arknights"), game="arknights")

    def test_reservation_blocks_same_guest_till_reconciled(self):
        self.call("tea", "reserve", self.review("tea"))
        with self.assertRaises(m.Blocked):
            self.call("base", "reserve", self.review("base", game="arknights"), game="arknights")
        self.call("tea", "mark-unknown", reason="typed synthetic note")
        self.call("base", "reserve", self.review("base", game="arknights"), game="arknights")

    def test_current_day_identity_and_evidence(self):
        item = "tea"
        r = self.review(item)
        for key, value in (("maa_version","v2.8.4"), ("package","com.not.official"), ("serial","127.0.0.1:12346"), ("desktop_state","locked"), ("day","2030-01-09")):
            with self.subTest(key=key), self.assertRaises(m.Blocked):
                self.call(item, "reserve", dict(r, **{key:value}))
        self.call(item, "reserve", r)
        with self.assertRaises(m.Blocked):
            self.call(item, "verify", r)
        self.assertEqual(self.call(item, "verify", self.review(item, seconds=2), seconds=2)["status"], "verified")
        Path(r["screens"]["primary"]["path"]).write_bytes(b"broken")
        status = m.reported_state(self.root, "gf2", self.now)
        self.assertIn({"id": item, "period": m.game_day(self.now), "status": "blocked_invalid_receipt"}, status["items"])

    def test_tea_requires_matching_free_confirmation_and_drink_proof(self):
        item = "tea"
        review = self.review(item, recipe_level=3)
        with self.assertRaises(m.Blocked):
            self.call(item, "reserve", review)
        for fields in ({"fee_or_premium_prompt": True}, {"free_uses_remaining": 0},
                       {"confirmation_recipe": "其他饮品"}, {"cost_reviewed_free": False}):
            with self.subTest(fields=fields), self.assertRaises(m.Blocked):
                self.call(item, "reserve", self.review(item, **fields))
        review = self.review(item)
        del review["screens"]["confirm"]
        with self.assertRaises(m.Blocked):
            self.call(item, "reserve", review)
        self.call(item, "reserve", self.review(item))
        for fields in ({"effect_type": "菜品加成"}, {"effect_text": "回复体力"},
                       {"cup_active_reviewed": False}, {"tea_task_progress": "0/1"}):
            with self.subTest(fields=fields), self.assertRaises(m.Blocked):
                self.call(item, "verify", self.review(item, seconds=1, **fields), seconds=1)
        review = self.review(item, seconds=2)
        del review["screens"]["drink_effect"]
        with self.assertRaises(m.Blocked):
            self.call(item, "verify", review, seconds=2)
        self.call(item, "verify", self.review(item, seconds=3), seconds=3)

    def test_tea_cycle_uses_cn_five_not_generic_four(self):
        before = dt.datetime(2030, 1, 10, 20, 59, tzinfo=dt.timezone.utc)
        after = before + dt.timedelta(minutes=1)
        self.assertEqual(m.game_day(before), m.game_day(after))
        self.assertEqual(m.period("tea", before), "2030-01-10")
        self.assertEqual(m.period("tea", after), "2030-01-11")
        self.assertEqual(m.period("cooking", before), m.period("cooking", after))

    def test_cancelled_tea_preserves_reservation_and_never_counts_as_drunk(self):
        self.call("tea","reserve",self.review("tea"))
        original=m.load_record(self.root,"gf2","tea",self.now)
        check={"reservation":original["integrity_sha256"],"reviewed_free_tea_dialog_cancelled":True,
               "reviewed_no_other_submission":True,"cancel_path":"unused"}
        evidence = [self.frame(self.now) for _ in range(5)]
        with patch("gf2_tea.cancelled_before_input",return_value=evidence):
            with self.assertRaises(m.Blocked):
                self.call("tea","review-cancelled-tea",{**check,"reservation":"unrelated"})
            result=self.call("tea","review-cancelled-tea",check)
        self.assertFalse(result["tea_completed"])
        stored=m.load_record(self.root,"gf2","tea",self.now)
        self.assertEqual(stored["history"],[original])
        self.assertEqual(stored["status"],"reviewed_no_submission")
        with self.assertRaises(m.Blocked):
            self.call("tea","verify",self.review("tea",seconds=2),seconds=2)
        with self.assertRaises(m.Blocked):
            self.call("tea","reserve",self.review("tea",seconds=2),seconds=2)

    def test_tea_keeps_same_claim_at_general_reset_and_rejects_prev_cycle_frame(self):
        self.now = dt.datetime(2030, 1, 10, 19, 59, 59, tzinfo=dt.timezone.utc)
        self.call("tea", "reserve", self.review("tea"))
        with self.assertRaises(m.Blocked):
            self.call("tea", "reserve", self.review("tea", seconds=2), seconds=2)
        self.call("tea", "verify", self.review("tea", seconds=2), seconds=2)
        self.now += dt.timedelta(hours=1, seconds=1)
        review = self.review("tea")
        review["screens"]["primary"] = self.frame(self.now-dt.timedelta(seconds=1))
        with self.assertRaisesRegex(m.Blocked, "05:00 reset"):
            self.call("tea", "reserve", review)

    def test_event_exact_window_and_native_result_not_maa(self):
        item, game = "sanity-event-stage", "arknights"
        before = dict(stage="AB-7", mode="native-auto-deploy", event="synthetic event",
                      battle_starts_at=(self.now-dt.timedelta(days=1)).isoformat(),
                      battle_ends_at=(self.now+dt.timedelta(hours=1)).isoformat(),
                      sanity_per_run=18, planned_runs=2, natural_sanity_before=40, refill_or_retry=False)
        for fields in ({"mode":"maa"}, {"stage":"TL-9"}, {"planned_runs":3}, {"refill_or_retry":True},
                       {"battle_ends_at":self.now.isoformat()}):
            review = self.review(item, game=game, **dict(before, **fields))
            review["screens"]["event_window"] = self.frame(self.now)
            with self.subTest(fields=fields), self.assertRaises(m.Blocked):
                self.call(item, "reserve", review, game=game)
        review = self.review(item, game=game, **before)
        review["screens"]["event_window"] = self.frame(self.now)
        self.call(item, "reserve", review, game=game)
        for count, cost in ((1,18),(2,35)):
            attempt = self.review(item, game=game, seconds=3, completed_runs=count, observed_sanity_spent=cost, **before)
            attempt["screens"]["result"] = self.frame(self.now+dt.timedelta(seconds=3))
            with self.assertRaises(m.Blocked):
                self.call(item, "verify", attempt, seconds=3, game=game)
        done = self.review(item, game=game, seconds=4, completed_runs=2, observed_sanity_spent=36, **before)
        done["screens"]["result"] = self.frame(self.now+dt.timedelta(seconds=4))
        result = self.call(item, "verify", done, seconds=4, game=game)
        self.assertFalse(result["game_action_performed"])

    def test_cooking_no_eligible_recipe_is_observation_not_completion(self):
        item = "cooking"
        review = self.review(item, cooking_task_progress="0/1",
                             research_notice="暂无可选择食材", creative_notice="暂无可选择菜谱",
                             archive_recipe="芝士烤土豆", archive_control="前往升级",
                             free_regular_action_absent=True)
        review.update(observation="ineligible", reason="no_eligible_free_recipe")
        with self.assertRaises(m.Blocked):
            self.call(item, "observe", review)
        review["screens"].update(creative=self.frame(self.now), archive=self.frame(self.now))
        with self.assertRaises(m.Blocked):
            self.call(item, "observe", review)
        review["screens"]["regular"] = self.frame(self.now)
        review["facts"].update(reviewed_menu="常规菜品", regular_first_free_unavailable_verified=True,
                               standard_recipe_next_absent_verified=True)
        for fields in ({"regular_first_free_unavailable_verified": False}, {"cooking_task_progress": "1/1"},
                       {"standard_recipe_next_absent_verified": False}, {"reviewed_menu": "创意"}):
            attempt = dict(review, facts=dict(review["facts"], **fields))
            with self.subTest(fields=fields), self.assertRaises(m.Blocked):
                self.call(item, "observe", attempt)
        self.assertEqual(self.call(item, "observe", review)["status"], "observed_ineligible")
        result = m.load_record(self.root, "gf2", item, self.now)
        self.assertNotIn("after", result)
        self.assertNotIn("before", result)
        # An explicitly reviewed free option appearing later is a separate reservation.
        self.call(item, "reserve", self.review(item, seconds=2), seconds=2)

    def test_cooking_actual_free_entry_and_meal_only(self):
        item = "cooking"
        for f in ({"recipe_control": "前往升级"}, {"menu": "创意"}, {"fee_or_premium_prompt": True}):
            with self.assertRaises(m.Blocked):
                self.call(item, "reserve", self.review(item, **f))
        self.call(item, "reserve", self.review(item))
        r = self.review(item, seconds=1, cooking_task_progress="1/1", active_meal_effect_reviewed=True)
        with self.assertRaises(m.Blocked):
            self.call(item, "verify", r, seconds=1)
        r["screens"]["meal_effect"] = self.frame(self.now + dt.timedelta(seconds=1))
        self.assertEqual(self.call(item, "verify", r, seconds=1)["status"], "verified")

    def test_activity_authorization_binding_and_no_replay(self):
        from unittest.mock import patch
        scope = dict(mode="event-stage", activity="synthetic event", stage="S-1", difficulty="normal",
                     cycle="synthetic window", attempt=1, quota_type="free-attempt")
        item = m.scope_key(scope)
        def reviewed(key=item, seconds=0, remaining=2, **updates):
            f = dict(activity_scope=scope, window_start=(self.now-dt.timedelta(days=1)).isoformat(),
                     window_end=(self.now+dt.timedelta(days=3)).isoformat(), stamina_cost=0,
                     stamina=42, purchase_or_refill_prompt=False, quota_remaining=remaining,
                     ticket_per_attempt=0, explicitly_selected_current_attempt=True, entry_tap_xy=[10, 10])
            f.update(updates)
            r = self.review(key, seconds=seconds, **f)
            at = self.now+dt.timedelta(seconds=seconds)
            r["screens"]["quota"] = self.frame(at)
            ref = self.root/"evidence"/"mock-proof.json"
            ref.write_text("{}")
            r["probe_proof"] = str(ref)
            s = r["screens"]["primary"]
            doc = {"frame": {"path": Path(s["path"]).relative_to(self.root).as_posix(), "sha256":s["sha256"]},
                   "captured_at":s["captured_at"], "identity":dict(self.binding,pid=600)}
            return r, doc
        for f in ({"stamina_cost": 1}, {"stamina_cost": False}, {"purchase_or_refill_prompt": True},
                  {"ticket_per_attempt": 1}, {"quota_remaining": 0}, {"window_end": self.now.isoformat()},
                  {"activity_scope": dict(scope, stage="S-2")}):
            r, doc = reviewed(**f)
            with patch("mumu_guest.proof",return_value=doc), self.assertRaises(m.Blocked):
                self.call(item, "reserve", r)
        second = dict(scope, attempt=2)
        second_item = m.scope_key(second)
        r, doc = reviewed(second_item, activity_scope=second)
        with patch("mumu_guest.proof",return_value=doc), self.assertRaisesRegex(m.Blocked,"prior ordered attempt"):
            self.call(second_item, "reserve", r)
        r, doc = reviewed()
        unproved = dict(r); unproved.pop("probe_proof")
        with self.assertRaisesRegex(m.Blocked,"exact GF2 probe"):
            self.call(item, "reserve", unproved)
        with patch("mumu_guest.proof",return_value=doc):
            self.call(item, "reserve", r)
        self.assertIn(item, m.current_items(self.root,"gf2",self.now + dt.timedelta(days=1)))
        for count, sta in ((2, 42), (1, 41)):
            r, doc = reviewed(seconds=1, remaining=count, stamina=sta, result="clear",
                              no_stamina_use_verified=True)
            with patch("mumu_guest.proof",return_value=doc), self.assertRaises(m.Blocked):
                self.call(item, "verify", r, seconds=1)
        r, doc = reviewed(seconds=2, remaining=1, stamina=43, result="clear", no_stamina_use_verified=True)
        with patch("mumu_guest.proof",return_value=doc):
            self.assertEqual(self.call(item,"verify",r,seconds=2)["status"],"verified")
        self.assertEqual(item,m.scope_key(dict(scope,quota_type="existing-ticket")))
        r,doc=reviewed(seconds=86400)
        with patch("mumu_guest.proof",return_value=doc), self.assertRaisesRegex(m.Blocked,"prior completion"):
            self.call(item,"reserve",r,seconds=86400)
        r,doc=reviewed(second_item, seconds=86400, activity_scope=second, remaining=1)
        with patch("mumu_guest.proof",return_value=doc):
            self.assertEqual(self.call(second_item,"reserve",r,seconds=86400)["status"],"reserved")

    def test_reviewed_material_batch_checks_closed_window_quota_and_exact_reward(self):
        from gf2_zero_stamina import MATERIAL_SCOPE, activity_review
        at = "2026-11-26T20:00:00+08:00"
        scope = dict(MATERIAL_SCOPE)
        item = m.scope_key(scope)
        facts = dict(activity_scope=scope, window_start="2026-11-26T04:00:00+08:00",
                     window_end=scope["cycle"], stamina=31, stamina_cost=0,
                     purchase_or_refill_prompt=False, quota_remaining=3, ticket="真爱勋章",
                     ticket_capacity=6, ticket_per_attempt=1, use_existing_ticket_authorized=True,
                     all_three_stage_objectives=True, selected_runs=3, exact_batch_authorized=True,
                     confirmation_title="自律准备", confirmation_control="确认", confirmation_enabled=True,
                     explicitly_selected_current_attempt=True, entry_tap_xy=[10, 10])
        d = dict(facts=facts, guest_identity={"pid":10}, at=at,
                 screens={x: {"captured_at":at} for x in ("primary","quota")})
        for change in ({"ticket": "wrong"}, {"ticket_capacity": 9}, {"quota_remaining": 2},
                       {"quota_remaining": 7}, {"confirmation_title": "购买"}, {"selected_runs": 4},
                       {"window_end": "2026-12-21T04:59:00+08:00"}, {"entry_tap_xy": [True,10]}):
            with self.subTest(change=change), self.assertRaises(m.Blocked):
                activity_review(item,"reserve",dict(d,facts=dict(facts,**change)),None)
        activity_review(item,"reserve",d,None)
        after = dict(facts,quota_remaining=0,result="sweep-complete",no_stamina_use_verified=True,
                     reward_name="粉丝点赞", reward_quantity=3000)
        result = dict(d,facts=after,screens={**d["screens"],"reward":{"captured_at":at}})
        for change in ({"reward_quantity": 2000}, {"reward_name":"wrong"}, {"quota_remaining": 1}, {"stamina": 30}):
            with self.subTest(change=change), self.assertRaises(m.Blocked):
                activity_review(item,"verify",dict(result,facts=dict(after,**change)),{"before":d})
        activity_review(item,"verify",result,{"before":d})
        with self.assertRaises(m.Blocked):
            activity_review(item,"reserve",dict(d,at=scope["cycle"]),None)

        daily_scope = m.daily_material_scope("2026-11-26")
        daily_item = m.scope_key(daily_scope)
        six = dict(facts, activity_scope=daily_scope, quota_remaining=6, selected_runs=6)
        activity_review(daily_item, "reserve", dict(d, facts=six), None)
        for change in ({"quota_remaining":5}, {"selected_runs":7},
                       {"activity_scope":m.daily_material_scope("2026-11-25")}):
            with self.subTest(change=change), self.assertRaises(m.Blocked):
                modified = dict(six, **change)
                activity_review(m.scope_key(modified["activity_scope"]), "reserve", dict(d,facts=modified), None)
        end = dict(after, activity_scope=daily_scope, selected_runs=6, reward_quantity=6000)
        activity_review(daily_item, "verify", dict(result,facts=end), {"before":dict(d,facts=six)})

    def test_gf2_status_hides_used_material_and_pending_inputs_without_changing_receipts(self):
        now = m.stamp("2026-12-17T11:00:00+08:00")
        stage = m.scope_key(m.destiny_scope("2026-12-17"))
        def status(item, state, resolved=False):
            with patch.object(m, "current_items", return_value=[item]), \
                 patch.object(m, "load_record", return_value={"status":state} if state else None), \
                 patch.object(m, "material_reviewed", return_value=resolved):
                return m.reported_state(self.root, "gf2", now)
        fresh = status("breakthrough-sweep", None)
        self.assertEqual(fresh["review_before_input"], [])
        self.assertIn("reviewed_material_batch", fresh["opt_in_activity_scope"])
        for item, state, resolved, expected in (
                ("breakthrough-sweep","reserved",False,["breakthrough-sweep"]),
                (stage,"verified",False,[]), (stage,"unknown",True,[]),
                (stage,"unknown",False,[stage])):
            view = status(item, state, resolved)
            self.assertEqual(view["items"][0]["status"], state)
            self.assertEqual(view["review_before_input"], expected)
            self.assertNotIn("reviewed_material_batch", view["opt_in_activity_scope"])
        with patch.object(m, "load_record", side_effect=m.Blocked("bad evidence")):
            invalid = m.reported_state(self.root, "gf2", now)
            self.assertIn("tea", invalid["review_before_input"])
            self.assertNotIn("reviewed_material_batch", invalid["opt_in_activity_scope"])
        self.assertFalse((self.root/"state").exists())

    def test_lf15_only_accepts_live_material_window_exact_ticket_and_reward(self):
        from gf2_zero_stamina import DESTINY_SCOPE, DESTINY_START, activity_review, destiny_scope
        at = "2026-12-17T05:00:00+08:00"
        scope = destiny_scope("2026-12-17")
        key = m.scope_key(scope)
        def plan(when):
            return m.route("gf2", m.stamp(when))["opt_in_activity_scope"].get("reviewed_material_batch")
        self.assertEqual(plan(at)["scope"], scope)
        self.assertIsNone(plan("2026-12-17T04:59:59+08:00"))
        self.assertIsNone(plan(DESTINY_SCOPE["cycle"]))
        for invalid in (DESTINY_SCOPE, dict(scope, stage="LF-1-4"), dict(scope, activity="直播重连世界海")):
            with self.assertRaises(m.Blocked):
                m.scope_key(invalid)
        shots = {k:dict(captured_at=at) for k in ("primary","quota")}
        facts = dict(activity_scope=scope, window_start=DESTINY_START, window_end=scope["cycle"],
                     stamina_cost=0, stamina=80, quota_remaining=3, ticket="枷锁券", ticket_per_attempt=1,
                     ticket_capacity=6, selected_runs=3, exact_batch_authorized=True, all_three_stage_objectives=True,
                     confirmation_title="自律准备",confirmation_control="确认",confirmation_enabled=True,
                     purchase_or_refill_prompt=False,use_existing_ticket_authorized=True,entry_tap_xy=[11,11],
                     explicitly_selected_current_attempt=True)
        before = dict(facts=facts, guest_identity={"pid":1}, at=at, screens=shots)
        activity_review(key,"reserve",before,None)
        for bad in (dict(ticket="真爱勋章"),dict(stamina_cost=1),dict(selected_runs=4),
                    dict(window_end="2027-02-01T04:59:00+08:00"),dict(all_three_stage_objectives=False)):
            with self.assertRaises(m.Blocked):
                activity_review(key,"reserve",dict(before,facts=dict(facts,**bad)),None)
        result = dict(facts,no_stamina_use_verified=True,quota_remaining=0,result="sweep-complete",
                      reward_name="真理法槌",reward_quantity=3000)
        after = dict(before,facts=result,screens=dict(shots,reward=dict(captured_at=at)))
        activity_review(key,"verify",after,dict(before=before))
        for bad in (dict(reward_name="粉丝点赞"),dict(reward_quantity=1000),dict(quota_remaining=2)):
            with self.assertRaises(m.Blocked):
                activity_review(key,"verify",dict(after,facts=dict(result,**bad)),dict(before=before))

    def test_story_hero_stage_uses_distinct_first_clear_proofs(self):
        from gf2_zero_stamina import HERO_SCOPE, activity_review
        at = "2026-11-26T20:00:00+08:00"
        scope = dict(HERO_SCOPE)
        item = m.scope_key(scope)
        for scope_changes in ({"difficulty": "普通"}, {"quota_type": "free-attempt"},
                              {"mode": "permanent-challenge"}, {"cycle":"different"}):
            with self.subTest(scope_changes=scope_changes), self.assertRaises(m.Blocked):
                m.scope_key(dict(scope,**scope_changes))
        facts = dict(activity_scope=scope, window_start="2026-11-26T04:00:00+08:00",
                     window_end=scope["cycle"], stamina=31, stamina_cost=0,
                     purchase_or_refill_prompt=False, quota_remaining=1, ticket_per_attempt=0,
                     first_clear_pending=True, explicitly_selected_current_attempt=True, entry_tap_xy=[10, 10],
                     challenge_control="挑战", reviewed_story_hero_mode=True, team_and_any_assist_reviewed=True,
                     chapter_objectives=3, chapter_objective_cap=45)
        d = dict(facts=facts, guest_identity={"pid": 10}, at=at,
                 screens={x: {"captured_at": at} for x in ("primary","quota","map","stage")})
        for change in ({"reviewed_story_hero_mode": False}, {"team_and_any_assist_reviewed":False},
                       {"challenge_control": "观看"}, {"stamina_cost": 1}):
            with self.subTest(change=change), self.assertRaises(m.Blocked):
                activity_review(item,"reserve",dict(d,facts=dict(facts,**change)),None)
        activity_review(item,"reserve",d,None)
        after = dict(facts,quota_remaining=0,result="clear",no_stamina_use_verified=True, first_clear_pending=False,
                     win_objective_credited=True, within_eight_rounds_credited=True, at_most_one_allied_loss_credited=True,
                     same_hero_stage_complete_on_map=True, unlocked_stage_id="KS-1-4", chapter_objectives=6,
                     reward_name="坍塌晶条", reward_quantity=50)
        result = dict(d, facts=after, screens={**d["screens"],"reward": {"captured_at":at}})
        for change in ({"chapter_objectives": 5}, {"unlocked_stage_id": "KS-1-5"}, {"reward_quantity": 30},
                       {"at_most_one_allied_loss_credited": False}, {"first_clear_pending": True}):
            with self.subTest(change=change), self.assertRaises(m.Blocked):
                activity_review(item,"verify",dict(result,facts=dict(after,**change)),{"before":d})
        activity_review(item,"verify",result,{"before":d})

    def test_story_hero_branch_requires_seven_rounds_and_exact_next_stage(self):
        from gf2_zero_stamina import HERO_BRANCH_SCOPE, activity_review
        at = "2026-11-26T20:00:00+08:00"
        scope = dict(HERO_BRANCH_SCOPE)
        item = m.scope_key(scope)
        for scope_changes in ({"difficulty": "普通"}, {"quota_type": "free-attempt"},
                              {"mode": "permanent-challenge"}, {"cycle":"different"}):
            with self.subTest(scope_changes=scope_changes), self.assertRaises(m.Blocked):
                m.scope_key(dict(scope,**scope_changes))
        facts = dict(activity_scope=scope, window_start="2026-11-26T04:00:00+08:00",
                     window_end=scope["cycle"], stamina=31, stamina_cost=0,
                     purchase_or_refill_prompt=False, quota_remaining=1, ticket_per_attempt=0,
                     first_clear_pending=True, explicitly_selected_current_attempt=True, entry_tap_xy=[10, 10],
                     challenge_control="挑战", reviewed_story_hero_mode=True, team_and_any_assist_reviewed=True,
                     chapter_objectives=3, chapter_objective_cap=45)
        d = dict(facts=facts, guest_identity={"pid": 10}, at=at,
                 screens={x: {"captured_at": at} for x in ("primary","quota","map","stage")})
        for change in ({"reviewed_story_hero_mode": False}, {"team_and_any_assist_reviewed":False},
                       {"challenge_control": "观看"}, {"stamina_cost": 1}):
            with self.subTest(change=change), self.assertRaises(m.Blocked):
                activity_review(item,"reserve",dict(d,facts=dict(facts,**change)),None)
        activity_review(item,"reserve",d,None)
        after = dict(facts,quota_remaining=0,result="clear",no_stamina_use_verified=True, first_clear_pending=False,
                     win_objective_credited=True, within_seven_rounds_credited=True, at_most_one_allied_loss_credited=True,
                     same_hero_stage_complete_on_map=True, unlocked_stage_id="KZ-1-2", chapter_objectives=6,
                     reward_name="坍塌晶条", reward_quantity=30)
        result = dict(d, facts=after, screens={**d["screens"],"reward": {"captured_at":at}})
        for change in ({"chapter_objectives": 5}, {"unlocked_stage_id": "KZ-1-1"}, {"reward_quantity": 50},
                       {"within_seven_rounds_credited": False, "within_eight_rounds_credited": True}, {"at_most_one_allied_loss_credited": False}, {"first_clear_pending": True}):
            with self.subTest(change=change), self.assertRaises(m.Blocked):
                activity_review(item,"verify",dict(result,facts=dict(after,**change)),{"before":d})
        activity_review(item,"verify",result,{"before":d})

    def test_locked_gf2_needs_exact_guest_proof_and_continuity(self):
        from unittest.mock import patch
        item = "tea"
        r = self.review(item)
        r["desktop_state"] = "locked"
        root = self.root
        folder = root/"evidence/guest"
        folder.mkdir()
        ref = folder/"proof.json"
        ref.write_text("{}")
        with self.assertRaisesRegex(m.Blocked,"current focused guest proof"):
            self.call(item,"reserve",r)
        r["probe_proof"] = str(ref)
        ident = dict(self.binding, pid=100)
        primary = r["screens"]["primary"]
        doc = {"frame":{"path":Path(primary["path"]).relative_to(root).as_posix(),
                        "sha256":primary["sha256"]},"captured_at":primary["captured_at"],"identity":ident}
        with patch("mumu_guest.proof",return_value=doc):
            bad = self.review(item)
            bad.update({"desktop_state":"locked","probe_proof":str(ref)})
            with self.assertRaisesRegex(m.Blocked,"exact current ADB guest frame"):
                self.call(item,"reserve",bad)
            self.call(item,"reserve",r)
        r = self.review(item,seconds=2)
        r.update({"desktop_state":"unknown","probe_proof":str(ref)})
        primary = r["screens"]["primary"]
        doc = {"frame":{"path":Path(primary["path"]).relative_to(root).as_posix(),
                        "sha256":primary["sha256"]},"captured_at":primary["captured_at"],
               "identity":dict(ident,pid=101)}
        with patch("mumu_guest.proof",return_value=doc):
            with self.assertRaisesRegex(m.Blocked,"process/boot changed"):
                self.call(item,"verify",r,seconds=2)
            doc["identity"] = ident
            self.assertEqual(self.call(item,"verify",r,seconds=2)["status"],"verified")

    def test_unknown_guest_gesture_blocks_new_daily_reservation(self):
        from mumu_guest import unresolved
        from supervised_evidence import save
        path = unresolved(self.root)
        path.parent.mkdir(parents=True)
        save(path, {"status":"unknown_after_submission"})
        with self.assertRaisesRegex(m.Blocked, "previous guest input unconfirmed"):
            self.call("watering","reserve",self.review("watering"))

    def test_endfield_none_until_login_workflow_validation(self):
        with self.assertRaises(m.Blocked):
            self.call("daily-rewards", "reserve", self.review("daily-rewards", game="endfield"), game="endfield")
        self.assertFalse((self.root/"state").exists())

    def test_evidence_expired_and_stop(self):
        item = "tea"
        with self.assertRaises(m.Blocked):
            self.call(item, "reserve", self.review(item, seconds=-301))
        (self.root/"STOP").touch()
        with self.assertRaises(m.Blocked):
            self.call(item, "reserve", self.review(item))

    def test_duty_supply_distinct_and_bound_to_independent_log(self):
        item = "squad-duty-supply"
        fields = dict(product="要务补给·一", location=["班组","补给","分配中"], source="委托触发",
                      claim_all=False, selected_claim_available=True, item_reference="chosen synthetic row")
        self.call(item, "reserve", self.review(item, **fields))
        r = self.review(item, seconds=1, **fields)
        with self.assertRaises(m.Blocked):
            self.call(item, "verify", r, seconds=1)
        r["screens"]["log"] = self.frame(self.now + dt.timedelta(seconds=1))
        r["facts"]["item_reference"] = "wrong row"
        with self.assertRaises(m.Blocked):
            self.call(item, "verify", r, seconds=1)
        r["facts"]["item_reference"] = fields["item_reference"]
        self.call(item, "verify", r, seconds=1)
        self.assertIsNone(m.load_record(self.root,"gf2","squad-daily-supply",self.now))

    def test_withdraw_storage_and_production_before_breakthrough(self):
        item = "dispatch-stored-puzzle"
        fields = dict(location=["委托","每日订单","调度室"], selected_method="快速取出调度室储存情报拼图",
                      stored=5, stamina=5, stamina_capacity=10, paid_balance=7)
        with self.assertRaises(m.Blocked):
            self.call(item, "reserve", self.review(item, **dict(fields,stamina=6)))
        with self.assertRaises(m.Blocked):
            self.call("breakthrough-sweep", "reserve", self.review("breakthrough-sweep"))
        self.call(item, "reserve", self.review(item, **fields))
        with self.assertRaises(m.Blocked):
            self.call(item, "verify", self.review(item, seconds=1, **dict(fields,stored=0,stamina=9)), seconds=1)
        self.call(item, "verify", self.review(item, seconds=1, **dict(fields,stored=0,stamina=10)), seconds=1)
        with self.assertRaises(m.Blocked):
            self.call("breakthrough-sweep", "reserve", self.review("breakthrough-sweep", seconds=2), seconds=2)
        d = self.review("dispatch-production", seconds=2)
        d.update(observation="ineligible", reason="nothing_stored")
        self.call("dispatch-production", "observe", d, seconds=2)
        self.call("breakthrough-sweep", "reserve", self.review("breakthrough-sweep", seconds=3), seconds=3)
        self.assertIsNone(m.load_record(self.root,"gf2","dispatch-collect",self.now))

    def test_targeted_study_same_guest_proof_is_not_replayed(self):
        from gf2_cycle import require_targeted_study
        item = "targeted-study"
        guest = {"pid": 8}
        raw = self.review(item, order_progress="2/2")
        raw["observation"] = "already_done"
        with self.assertRaises(m.Blocked):
            self.call(item, "observe", raw)
        with patch.object(m, "frame", return_value=dict(guest_identity=guest, at=self.now.isoformat(),
                screens=raw["screens"], facts=raw["facts"], binding=self.binding, day=m.game_day(self.now))):
            self.call(item, "observe", raw)
            with self.assertRaises(m.Blocked):
                self.call(item, "observe", raw)
        require_targeted_study(self.root, self.now, guest)
        next_day = self.now.replace(hour=21)
        with self.assertRaises(m.Blocked):
            require_targeted_study(self.root, next_day, guest)
        self.assertEqual(m.period(item, next_day-dt.timedelta(seconds=1)), m.period(item, self.now))

    def test_study_level_up_reconcile_requires_same_tap_period_and_four_proofs(self):
        from test_mumu_guest import png
        item = "targeted-study"
        package = m.PACKAGES["gf2"]
        identity = dict(self.binding, game="gf2", package=package, pid=42,
                        activity=package + "/.Main", focus=package + "/.Main",
                        boot="00000000-0000-4000-8000-000000000123")

        def probe(n, offset, pid=42):
            folder = self.root / "evidence/guest"
            folder.mkdir(exist_ok=True)
            image = folder / f"{n}.png"
            image.write_bytes(png(n))
            at = (self.now + dt.timedelta(seconds=offset)).isoformat()
            shot = dict(path=image.relative_to(self.root).as_posix(), sha256=m.sha(image.read_bytes()), raw_size=[320,180])
            doc = m.seal(dict(schema=1, transport="mumu-adb", identity=dict(identity, pid=pid),
                              captured_at=at, frame=shot))
            p = image.with_suffix(".json")
            m.save(p, doc)
            return str(p), dict(shot, captured_at=at), doc["integrity_sha256"]

        start, shot, key = probe(1, 0)
        raw = self.review(item, order_progress="0/2", stage="定向·测试VII", runs=2,
                          cost_per_run=30, quoted_total=60, stamina=72, refill_or_purchase=False, confirm_xy=[1,2])
        raw.update(screens=dict(primary=shot, orders=self.frame(self.now), stage=self.frame(self.now)), probe_proof=start)
        with patch("gf2_cycle.require_cycle_preparation"):
            self.call(item, "reserve", raw)
        before = m.load_record(self.root, "gf2", item, self.now)
        refs = {role: probe(n, n*10)[0] for n, role in enumerate(("level_up","reward","balance","primary"), 2)}
        facts = dict(stage="定向·测试VII", runs=2, stamina=42, order_progress="2/2", commander_level=52,
                     reward_level=52, level_up_stamina=30, level_up_visually_confirmed=True,
                     targeted_order_complete=True, refill_or_purchase=False)
        review = dict(reservation=before["integrity_sha256"], reviewed_same_stage_rewards_and_orders=True,
                      facts=facts, probes=refs)
        latch = self.root / "state/guest-steps" / (key + ".json")
        latch.parent.mkdir(exist_ok=True)
        with self.assertRaises(OSError):
            self.call(item, "reconcile-study", review, seconds=3600)
        m.save(latch, dict(status="reserved_no_replay", action="tap", game="gf2", item=item,
                           probe_sha256=key, submitted_at=(self.now+dt.timedelta(seconds=4)).isoformat()))
        for bad in (dict(reservation="wrong"), dict(probes=dict(refs, reward=refs["balance"])),
                    dict(probes=dict(refs, primary=probe(7, 400)[0])),
                    dict(probes=dict(refs, reward=probe(8, 30, pid=43)[0])),
                    dict(facts=dict(facts, level_up_stamina=31)), dict(facts=dict(facts, stamina=41)),
                    dict(facts=dict(facts, order_progress="1/2")), dict(facts=dict(facts, reward_level=51))):
            with self.subTest(keys=list(bad)), self.assertRaises(m.Blocked):
                self.call(item, "reconcile-study", dict(review, **bad), seconds=3600)
        self.assertEqual(m.load_record(self.root, "gf2", item, self.now), before)
        with self.assertRaises(m.Blocked):
            self.call(item, "reconcile-study", review, seconds=86400)
        result = self.call(item, "reconcile-study", review, seconds=3600)
        self.assertEqual(result["status"], "verified")
        self.assertFalse(result["game_action_performed"])
        saved = m.load_record(self.root, "gf2", item, self.now)
        self.assertEqual(saved["history"], [before])
        self.assertNotEqual(saved["after"]["at"], saved["after"]["reviewed_at"])
        with self.assertRaises(m.Blocked):
            self.call(item, "reconcile-study", review, seconds=3601)

    def test_exact_study_archive_separates_old_debit_from_current_order(self):
        from test_mumu_guest import png
        from gf2_study_review import verify_exact_archive
        item="targeted-study"
        package=m.PACKAGES["gf2"]
        identity=dict(self.binding,game="gf2",package=package,pid=42,activity=package+"/.Main",
                      focus=package+"/.Main",boot="00000000-0000-4000-8000-000000000123")
        def probe(n,offset):
            folder=self.root/"evidence/guest"
            folder.mkdir(exist_ok=True)
            image=folder/f"exact-{n}.png"
            image.write_bytes(png(n))
            at=(self.now+dt.timedelta(seconds=offset)).isoformat()
            shot=dict(path=image.relative_to(self.root).as_posix(),sha256=m.sha(image.read_bytes()),raw_size=[320,180])
            doc=m.seal(dict(schema=1,transport="mumu-adb",identity=identity,captured_at=at,frame=shot))
            path=image.with_suffix(".json")
            m.save(path,doc)
            return str(path),dict(shot,captured_at=at),doc["integrity_sha256"]
        start,shot,key=probe(1,0)
        raw=self.review(item,order_progress="0/2",stage="定向·测试VII",runs=2,cost_per_run=30,quoted_total=60,
                        stamina=72,refill_or_purchase=False,confirm_xy=[1,2])
        raw.update(screens=dict(primary=shot,orders=self.frame(self.now),stage=self.frame(self.now)),probe_proof=start)
        with patch("gf2_cycle.require_cycle_preparation"):
            self.call(item,"reserve",raw)
        before=m.load_record(self.root,"gf2",item,self.now)
        bal,reward,orders=probe(2,10),probe(3,40),probe(4,400)
        facts=dict(stage="定向·测试VII",runs=2,stamina=12,order_progress="2/2",exact_debit=True,
                   targeted_order_complete=True,refill_or_purchase=False)
        review=dict(reservation=before["integrity_sha256"],reviewed_same_stage_rewards_and_orders=True,
                    facts=facts,probes=dict(balance=bal[0],reward=reward[0],primary=orders[0]))
        folder=self.root/"state/guest-steps"; folder.mkdir(exist_ok=True)
        latch=folder/(key+".json")
        m.save(latch,dict(status="reserved_no_replay",action="tap",game="gf2",item=item,probe_sha256=key,
                          submitted_at=(self.now+dt.timedelta(seconds=4)).isoformat()))
        dismissal=folder/(key+"-dismiss.json")
        m.save(dismissal,dict(item=item,original_probe=key,reward=dict(frame=dict(sha256=reward[1]["sha256"]))))
        extra=folder/"other.json"
        m.save(extra,dict(status="reserved_no_replay",action="tap",game="gf2",item="tea",
                          submitted_at=(self.now+dt.timedelta(seconds=100)).isoformat()))
        with self.assertRaises(m.Blocked):
            self.call(item,"reconcile-study",review,seconds=410)
        extra.unlink()
        outcome=self.call(item,"reconcile-study",review,seconds=410)
        self.assertEqual(outcome["status"],"verified")
        saved=m.load_record(self.root,"gf2",item,self.now)
        verify_exact_archive(self.root,saved,self.binding)
        with self.assertRaises(m.Blocked):
            verify_exact_archive(self.root,dict(saved,after=dict(saved["after"],facts=dict(facts,stamina=13))),self.binding)

    def test_event_review_preserves_original_receipts_and_never_replays(self):
        import scheduled_review
        self.now = m.stamp("2026-12-18T11:00:00+08:00")
        items = ["frontline-600", "frontline-puzzle", "frontline-login"]
        for item, status in zip(items, ["verified", "unknown", "verified"]):
            path = m.path_for(self.root, "gf2", item, self.now)
            path.parent.mkdir(parents=True, exist_ok=True)
            m.save(path, dict(schema=1, game="gf2", item=item, period=m.game_day(self.now),
                              status=status, before={"screens": {"primary": self.frame(self.now)}}))
        self.now += dt.timedelta(days=1)
        data = {"game_day": m.game_day(self.now), "results": {"gf2": {"reported": True,
                "evidence": {"checklist": [{"detail": "荣光议程", "completed": "第 4 档已领"}]}}}}
        audit = scheduled_review.overview(self.root, data, ["gf2"], self.now)["games"]["gf2"]
        rows = {r["id"]: r for r in audit["event_review"]["rewards"]}
        self.assertEqual(rows["frontline-600"]["status"], "verified")
        self.assertEqual(rows["frontline-600"]["period"], "2026-12-18")
        self.assertEqual(rows["frontline-login"]["status"], "unreviewed")
        self.assertEqual(rows["glory-signin"]["status"], "unreviewed")
        self.assertIn("prior_report_for_review_only", rows["glory-signin"])
        self.assertEqual(audit["check_before_input"], ["frontline-puzzle"])
        self.assertIn("frontline-puzzle", self.completion()["unresolved_attempts"])
        for item in items[:2]:
            with self.assertRaisesRegex(m.Blocked, "Previous event"):
                self.call(item, "reserve")
            self.assertFalse(m.path_for(self.root, "gf2", item, self.now).exists())
        self.assertNotIn("frontline-600", audit["event_review"]["after_cycle_review"])
        self.assertIn("frontline-login", audit["event_review"]["before_cycle_review"])
        self.assertIn("frontline-800", audit["event_review"]["after_cycle_review"])
        (self.root / "evidence/1.png").write_bytes(b"changed")
        self.assertIn("frontline-600", m.reported_state(self.root, "gf2", self.now)["review_before_input"])
        self.assertIsNone(m.review_record(self.root, "gf2", items[0], m.ANNIVERSARY_END))

    def test_observe_chest_needs_guest_proof_and_can_recheck_after_earning_points(self):
        self.now = m.stamp("2026-12-20T11:00:00+08:00")
        item = "frontline-800"
        with self.assertRaisesRegex(m.Blocked, "observation only"):
            self.call(item, "reserve")
        review = self.review(item, event="前线召集令", objective="800档", price=0,
                             points=790, locked_visible=True, claimed_mark_visible=False)
        review.update(observation="ineligible", reason="insufficient_points")
        with self.assertRaisesRegex(m.Blocked, "full current event proof"):
            self.call(item, "observe", review)
        def observe(review):
            ref = self.root / "evidence/probe.json"
            ref.write_text("{}")
            review["probe_proof"] = str(ref)
            shot = review["screens"]["primary"]
            doc = {"identity":self.binding, "captured_at":shot["captured_at"],
                   "frame":{"path":Path(shot["path"]).relative_to(self.root).as_posix(), "sha256":shot["sha256"]}}
            with patch("mumu_guest.proof", return_value=doc):
                return self.call(item, "observe", review)
        self.assertEqual(observe(review)["status"], "observed_ineligible")
        self.now += dt.timedelta(seconds=5)
        review = self.review(item, event="前线召集令", objective="800档", price=0, points=799)
        review.update(observation="already_done")
        with self.assertRaises(m.Blocked):
            observe(review)
        review["facts"]["points"] = 800
        self.assertEqual(observe(review)["status"], "observed_already_done")
        with self.assertRaises(m.Blocked):
            observe(review)
        self.now += dt.timedelta(days=1)
        self.assertEqual(m.review_record(self.root, "gf2", item, self.now)["status"], "observed_already_done")

    def test_event_observation_boundaries_and_no_paid_or_unreviewed_signins(self):
        from gf2_calendar import check_observation, review_plan
        now = m.stamp("2026-12-21T05:00:00+08:00")
        early = now - dt.timedelta(seconds=1)
        gap = m.event_review(review_plan(early), [])
        self.assertTrue(gap["reset_gap"])
        self.assertFalse(gap["before_cycle_review"] or gap["after_cycle_review"])
        plan = m.event_review(review_plan(now), [])
        self.assertEqual(plan["before_cycle_review"][0], "celebration-supply")
        self.assertEqual(plan["after_cycle_review"][-3:], ["frontline-600", "frontline-800", "frontline-1000"])
        gift = dict(event="庆典补给", objective="星眷庆典专访许可10张", price=0, claimed_mark_visible=True)
        self.assertNotIn("celebration-supply", [c["id"] for c in review_plan(early)["reward_checks"]])
        check_observation("celebration-supply", gift, now, "already_done")
        for when in (early, m.ANNIVERSARY_END):
            with self.assertRaises(m.Blocked):
                check_observation("celebration-supply", gift, when, "already_done")
        sign = dict(gift, event="荣光议程", objective="专访许可", slot=4, current_day_slot=True)
        check_observation("glory-signin", sign, now, "already_done")
        for change in (dict(slot=8), dict(price=True), dict(price=1), dict(current_day_slot=False),
                       dict(confirm_xy=[1,2]), dict(claimed_mark_visible=False), dict(event="回响计划")):
            with self.assertRaises(m.Blocked):
                check_observation("glory-signin", dict(sign, **change), now, "already_done")
        with self.assertRaises(m.Blocked):
            check_observation("glory-signin", sign, early, "already_done")

    def test_daily_treasure_and_free_track_require_every_visible_reward(self):
        when = m.stamp("2026-12-20T12:00:00+08:00")
        common = dict(claimed_mark_visible=True, price=0)
        tea = dict(common, event="巧思茶歇", objective="寻宝时间", page="其他途径", progress="30/30")
        free = dict(common, event="霁色协约", objective="免费档", free_row_only=True,
                    login_days=3, free_slots=[1,2,3])
        for key, facts in (("tea-treasure", tea), ("agreement-free", free)):
            self.assertIn(key, m.OBSERVE_ONLY)
            self.assertNotIn(key, m.ONCE)
            m.check_observation(key, facts, when, "already_done")
        for change in (dict(progress="20/30"), dict(page="获取蛋糕")):
            with self.assertRaises(m.Blocked):
                m.check_observation("tea-treasure", dict(tea, **change), when, "already_done")
        for change in (dict(free_row_only=False), dict(free_slots=[1,3]), dict(free_slots=[True,2,3]),
                       dict(free_slots=[1,2,4]), dict(login_days=True)):
            with self.assertRaises(m.Blocked):
                m.check_observation("agreement-free", dict(free, **change), when, "already_done")
        with self.assertRaises(m.Blocked):
            m.check_observation("agreement-free", free, m.stamp("2026-12-28T05:00:00+08:00"), "already_done")

    def test_calendar_free_reward_requires_exact_event_slot_and_price(self):
        from gf2_calendar import check_event_reward
        now = dt.datetime(2026,12,18,1,tzinfo=dt.timezone.utc)
        facts = dict(event="前线召集令", objective="每日签到", price=0, current_free_reward=True,
                     points_before=100, gain=10, confirm_xy=[1130,290])
        check_event_reward("frontline-login", facts, now)
        for change in (dict(objective="情报拼图900"), dict(price=1), dict(price=False), dict(gain=20),
                       dict(confirm_xy=[1130,470]), dict(current_free_reward=False)):
            with self.assertRaises(m.Blocked):
                check_event_reward("frontline-login", dict(facts,**change), now)
        with self.assertRaises(m.Blocked):
            check_event_reward("frontline-login", facts, now+dt.timedelta(days=50))
        chest = dict(facts, objective="600档", points_before=600, unclaimed_chest=True, confirm_xy=[782,922])
        check_event_reward("frontline-600", chest, now)
        with self.assertRaises(m.Blocked):
            check_event_reward("frontline-600", dict(chest,points_before=599), now)
        sign = dict(facts, event="荣光议程", objective="专访许可", slot=3, confirm_xy=[1040,662])
        check_event_reward("glory-signin", sign, now)
        with self.assertRaises(m.Blocked):
            check_event_reward("glory-signin", dict(sign,slot=4), now)

    def test_calendar_rejects_forward_control_or_changed_points(self):
        from gf2_calendar import check_event_frame
        from PIL import Image, ImageDraw
        import io
        def screen(button, points):
            image = Image.new("RGB",(1920,1080))
            draw = ImageDraw.Draw(image)
            draw.rectangle((1024,261,1236,320),fill=button)
            draw.rectangle((51,911,92,953),fill=points)
            raw = io.BytesIO()
            image.save(raw, format="PNG")
            return raw.getvalue()
        start = screen("#a04444", "white")
        check_event_frame("frontline-login",start, start, [1130,290])
        for changed in (screen("gray","white"),screen("#a04444","black")):
            with self.assertRaises(m.Blocked):
                check_event_frame("frontline-login",start, changed, [1130,290])

    def test_targeted_study_only_missing_runs_and_exact_cost(self):
        item = "targeted-study"
        for n in (1, 2):
            facts = dict(order_progress=f"{2-n}/2", stage="定向·测试VII", runs=n, cost_per_run=30,
                         quoted_total=30*n, stamina=60, refill_or_purchase=False, confirm_xy=[1,2])
            data = dict(facts=facts, screens={"orders":{}, "stage":{}})
            m.specific_review(item, "reserve", data, None)
            for bad in (dict(order_progress="2/2"), dict(runs=3-n), dict(runs=True), dict(quoted_total=0),
                        dict(cost_per_run=29), dict(stamina=29), dict(refill_or_purchase=True)):
                with self.assertRaises(m.Blocked):
                    m.specific_review(item, "reserve", dict(data, facts={**facts, **bad}), None)
            result = dict(facts=dict(facts, order_progress="2/2", stamina=60-30*n),
                          screens={"balance":{}, "reward":{}})
            m.specific_review(item, "verify", result, {"before":data})
            result["facts"]["stamina"] += 1
            with self.assertRaises(m.Blocked):
                m.specific_review(item, "verify", result, {"before":data})

    def test_weekly_free_only_exact_box_and_actual_reset(self):
        item = "weekly-free-box"
        fields = dict(location=["商城","品质甄选","臻品礼包","主题精选"], product="周周乐补给箱",
                      price_text="免费", price=0, paid_balance=7, limit="周限购1/1",
                      control="购买", progress=1, goal=3)
        d = self.review(item, **fields)
        for bad in (dict(d, actual_weekly_cycle_reviewed=False),
                    dict(d, facts=dict(d["facts"], product="每日补给箱")),
                    dict(d, facts=dict(d["facts"], progress=4)),
                    dict(d, facts=dict(d["facts"], progress=True)),
                    dict(d, facts=dict(d["facts"], limit="周限购0/1")),
                    dict(d, facts=dict(d["facts"], price=1))):
            with self.assertRaises(m.Blocked):
                self.call(item, "reserve", bad)
        self.call(item, "reserve", d)
        r = self.review(item, seconds=1, **dict(fields, remaining=0))
        r["screens"]["reward"] = self.frame(self.now + dt.timedelta(seconds=1))
        self.call(item, "verify", r, seconds=1)
        next_day = 86400
        d = self.review(item, seconds=next_day, **fields)
        with self.assertRaises(m.Blocked):
            self.call(item, "reserve", d, seconds=next_day)

    def test_observation_does_not_reserve_then_can_become_eligible(self):
        item = "prewar-signin"
        d = self.review(item)
        d.update(observation="ineligible", reason="not_yet_available")
        self.call(item, "observe", d)
        self.call(item, "reserve", self.review(item, seconds=1), seconds=1)
        self.assertEqual(m.load_record(self.root, "gf2", item, self.now)["history"][0]["reason"], "not_yet_available")


if __name__ == "__main__":
    unittest.main()
