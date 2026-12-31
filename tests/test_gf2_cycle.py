import datetime as dt
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from argparse import Namespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gf2_cycle as cycle
import workflow


class CycleTests(unittest.TestCase):
    def detect(self, phase, *anchors):
        allowed = {(tuple(roi), pattern) for roi, pattern in anchors}
        return cycle.classify(phase, lambda roi, expr: ["hit"] if (tuple(roi), expr) in allowed else [])

    def test_restarted_process_requires_full_original_and_new_session_evidence(self):
        from supervised_evidence import Blocked
        now = dt.datetime(2030,1,8,10,tzinfo=dt.timezone.utc)
        old = {"boot":"same", "pid":23, "serial":"local", "vm_index":1}
        current = dict(old, pid=45)
        prior = {"status":"verified", "after":{"guest_identity":old, "at":(now-dt.timedelta(hours=3)).isoformat()},
                 "integrity_sha256":"original"}
        review = dict(same_account_reviewed=True, order_progress="2/2", drink="红枣茶", meal="芝士烤土豆",
                      current_effects_reviewed=True, study_disabled=True, probes={})
        with TemporaryDirectory() as tmp, patch("mumu_daily.binding", return_value={}), \
                patch("mumu_daily.load_record", return_value=prior), \
                patch.object(cycle, "require_cycle_preparation") as preparation, \
                patch.object(cycle, "require_targeted_study") as study, \
                patch("mumu_guest.proof", side_effect=lambda root, path, *a: json.loads(path.read_text())):
            root = Path(tmp).resolve()
            folder = root / "evidence/guest"
            folder.mkdir(parents=True)
            for n,role in enumerate(("orders","effects","queue")):
                path = folder / (role+".json")
                path.write_text(json.dumps({"identity":current, "frame":{"sha256":role},
                                            "captured_at":(now-dt.timedelta(seconds=40-n*10)).isoformat()}))
                review["probes"][role] = str(path)
            result = cycle.recheck_cycle_session(root, now, current, review)
            self.assertEqual(result["original_study"], "original")
            preparation.assert_called_once_with(root, now, old)
            study.assert_called_once_with(root, now, old)
            for bad in (dict(study_disabled=False), dict(order_progress="1/2"), dict(same_account_reviewed=False),
                        dict(probes=dict(review["probes"],effects=review["probes"]["orders"]))):
                with self.assertRaises(Blocked):
                    cycle.recheck_cycle_session(root, now, current, dict(review, **bad))
            for wrong in (old, dict(current, boot="changed"), dict(current,pid=46), dict(current,vm_index=0)):
                with self.assertRaises(Blocked):
                    cycle.recheck_cycle_session(root, now, wrong, review)
            with self.assertRaises(Blocked):
                cycle.recheck_cycle_session(root, now+dt.timedelta(minutes=6), current, review)

    def test_guest_reboot_binds_old_commander_and_new_views(self):
        from supervised_evidence import Blocked, seal
        from gf2_reboot_review import ROLES
        now = dt.datetime(2030,1,8,10,tzinfo=dt.timezone.utc)
        def before(seconds):
            return (now-dt.timedelta(seconds=seconds)).isoformat()
        old = dict(boot="one",pid=23,serial="local",vm_index=1)
        current = dict(old,boot="two",pid=45)
        study = seal(dict(status="verified",after=dict(at=before(500),guest_identity=old)))
        with TemporaryDirectory() as tmp, patch("mumu_daily.binding", return_value={}), \
                patch("mumu_daily.load_record", return_value=study), \
                patch.object(cycle, "require_cycle_preparation"), patch.object(cycle, "require_targeted_study"), \
                patch("mumu_guest.proof", side_effect=lambda root, path, *a: json.loads(path.read_text())):
            root = Path(tmp).resolve()
            folder = root / "evidence/guest"
            folder.mkdir(parents=True)
            refs, digests = {}, {}
            for role, seconds in zip(ROLES,(540,115,80,60,25)):
                doc = seal(dict(captured_at=before(seconds),identity=old if role=="prior" else current,
                                frame=dict(sha256=role,raw_size=[1920,1080])))
                refs[role] = str(folder/(role+".json"))
                Path(refs[role]).write_text(json.dumps(doc))
                digests[role] = doc["integrity_sha256"]
            restart = dict(at=before(10),study=study["integrity_sha256"],digests=digests)
            review = seal(dict(same_account_reviewed=True,order_progress="2/2",drink="红枣茶",meal="芝士烤土豆",
                               current_effects_reviewed=True,study_disabled=True,probes=refs,restart=restart))
            self.assertIn("queue",cycle.recheck_cycle_session(root,now,current,review)["evidence"])
            for bad in (dict(current,vm_index=2),dict(current,boot="three"),dict(current,pid=77)):
                with self.assertRaises(Blocked):
                    cycle.recheck_cycle_session(root,now,bad,review)
            for bad in (dict(restart=None), dict(restart=dict(restart,study="other")),
                        dict(probes=dict(refs,current=refs["prior"])),dict(probes=dict(refs,queue=refs["orders"]))):
                with self.assertRaises(Blocked):
                    cycle.recheck_cycle_session(root,now,current,seal(dict(review,**bad)))
            for later in (190,86400):
                with self.assertRaises(Blocked):
                    cycle.recheck_cycle_session(root,now+dt.timedelta(seconds=later),current,review)
            path = Path(refs["effects"])
            path.write_text(json.dumps(seal(dict(json.loads(path.read_text()),changed=True))))
            with self.assertRaises(Blocked):
                cycle.recheck_cycle_session(root,now,current,review)

    def test_names_and_invalid_profile(self):
        self.assertEqual(cycle.profile(cycle.LEGACY)["name"], "非自主循环自动化")
        self.assertEqual(cycle.profile(cycle.AUTONOMOUS)["name"], "自主循环自动化")
        with self.assertRaises(ValueError):
            cycle.profile("guess")

    def test_both_profiles_keep_independent_reward_checks(self):
        for mode in (cycle.LEGACY, cycle.AUTONOMOUS):
            items = cycle.profile(mode)["supplements"]
            self.assertIn("班组补给领取", items)
            self.assertIn("调度收益领取", items)

    def test_targeted_order_precedes_cycle_and_remainder(self):
        with patch("builtins.print") as output:
            self.assertEqual(workflow.main(["plan", "--game", "gf2", "--gf2-profile", "autonomous"]), 0)
        plan = json.loads(output.call_args.args[0])
        order = [s["id"] for s in plan["steps"]]
        i = order.index("tea")
        self.assertEqual(order[i:i+5], ["tea", "cooking", "targeted-study", "autonomous-cycle", "breakthrough-sweep"])
        self.assertEqual(plan["daily_profile"]["before_start"], order[i:i+3])
        self.assertNotIn("event-material", order)
        for item in ("rest-room-order", "dorm-recreation-rewards"):
            self.assertEqual(order.count(item),1)
            self.assertLess(order.index(item),order.index("daily-rewards"))
        self.assertFalse(plan["supervised_review"]["automatic_input"])

    def test_cn_activity_windows_are_separate(self):
        from gf2_calendar import review_plan
        from mumu_daily import route
        def at(value):
            return dt.datetime.fromisoformat(value + "+08:00")
        old = "直播重连世界海（仅兑换）"
        for minute, active in (("08:58",True),("08:59",False)):
            opt = route("gf2", at("2026-12-15T"+minute))["opt_in_activity_scope"]
            self.assertEqual("reviewed_material_batch" in opt,active)
        early = review_plan(at("2026-12-21T04:59"))
        self.assertIn(old,early["exchange"])
        self.assertNotIn("庆典补给", early["signins"])
        self.assertIn("运动转播站第二场开放状态", early["check_availability"])
        self.assertTrue(any("裂变" in name for name in early["check_availability"]))
        self.assertNotIn("运动转播站第三场开放状态", early["check_availability"])
        new = review_plan(at("2026-12-21T05:00"))
        self.assertIn("庆典补给",new["signins"])
        self.assertIn("运动转播站第三场开放状态", new["check_availability"])
        self.assertFalse(any("裂变" in name for name in new["check_availability"]))
        self.assertTrue(any("索米的关怀" in name for name in new["check_availability"]))
        self.assertTrue(any("同行预演" in name for name in new["check_availability"]))
        self.assertIn("活动层寻宝 30 份，回看其他途径", new["check_availability"])
        self.assertNotIn(old,new["exchange"])
        self.assertNotIn("回响计划",review_plan(at("2027-01-01T05:00"))["signins"])
        late = review_plan(at("2027-01-27T12:00"))
        self.assertIn("天命终轨",late["exchange"])
        self.assertNotIn("活动层寻宝 30 份，回看其他途径", late["check_availability"])
        self.assertFalse(any("索米的关怀" in name for name in late["check_availability"]))
        self.assertNotIn("枷锁券库存与 LF 物资首通", late["check_availability"])
        self.assertFalse(review_plan(at("2027-02-01T05:00"))["exchange"])
        self.assertNotIn("event-material",[x["id"] for x in route("gf2",at("2026-12-17T05:00"))["checklist"]])
        self.assertFalse(review_plan(at("2027-02-01T05:00"))["signins"])
        with self.assertRaises(ValueError):
            review_plan(dt.datetime(2026,12,17))

    def test_offer_reset_labels_and_expiry_are_separate_read_only_checks(self):
        from gf2_calendar import review_plan
        from mumu_daily import route
        now = dt.datetime.fromisoformat("2026-12-17T11:00:00+08:00")
        plan = review_plan(now)
        self.assertEqual(route("gf2", now)["supervised_review"], plan)
        self.assertNotIn("supervised_review", route("arknights", now))
        self.assertFalse(plan["automatic_input"])
        self.assertIn("48 小时", "".join(plan["before_cycle"]))
        offers = plan["shop_checks"]
        self.assertIn("每日补给箱", "".join(offers["daily"]))
        self.assertIn("周周乐", "".join(offers["weekly"]))
        self.assertIn("增域存量条", "".join(offers["weekly"]))
        self.assertNotIn("调度商店", "".join(offers["monthly"]))
        self.assertIn("讯段交易查访问许可", offers["monthly"])
        self.assertTrue(any("讯段交易查基原信息核" in t for t in offers["weekly"]))
        self.assertIn("荣誉商行", "".join(offers["limited"]))

    def test_targeted_order_gate_requires_same_guest_and_day(self):
        from supervised_evidence import Blocked
        now = dt.datetime(2026, 12, 15, 9, tzinfo=dt.timezone.utc)
        guest = {"pid": 1}
        view = dict(at=now.isoformat(), guest_identity=guest,
                    facts=dict(order_progress="2/2", targeted_order_complete=True))
        with patch("mumu_daily.load_record") as load:
            for status, field in (("verified", "after"), ("observed_already_done", "observation")):
                load.return_value = {"status": status, field: view}
                cycle.require_targeted_study(None, now, guest)
            for invalid in (None, {"status":"unknown"}, {"status":"reserved"},
                            {"status":"verified", "after":dict(view, guest_identity={"pid":2})},
                            {"status":"verified", "after":dict(view, at=(now-dt.timedelta(days=1)).isoformat())},
                            {"status":"verified", "after":dict(view, facts=dict(order_progress="1/2"))}):
                load.return_value = invalid
                with self.assertRaises(Blocked):
                    cycle.require_targeted_study(None, now, guest)

    def test_start_needs_page_and_button_no_modal(self):
        self.assertEqual(self.detect("cycle", cycle.START)["state"], "unknown")
        self.assertEqual(self.detect("cycle", *cycle.WRITE_ANCHORS["cycle"])["state"], "ready")
        self.assertEqual(self.detect("cycle", *cycle.WRITE_ANCHORS["cycle"], cycle.DENY)["state"], "modal")

    def test_existing_result_is_never_ready(self):
        self.assertEqual(self.detect("cycle", cycle.END, cycle.END_CONFIRM)["state"], "ended")
        self.assertEqual(self.detect("dismiss-cycle-result", cycle.END_CONFIRM)["state"], "unknown")

    def test_running_and_two_anchor_settlement(self):
        self.assertEqual(self.detect("cycle", cycle.RUNNING)["state"], "running")
        self.assertEqual(self.detect("cycle", cycle.END)["state"], "unknown")
        self.assertEqual(self.detect("cycle", cycle.END, cycle.END_CONFIRM)["state"], "ended")

    def watch(self, states, seconds, signatures, row):
        feed=iter(states)
        def capture(label):
            state=next(feed)
            return {"state":state}, {"path":label+".png","captured_at":label}
        with patch.object(cycle, "cycle_signature", side_effect=signatures):
            cycle.monitor_cycle(capture,Path("."),row,"day",lambda:"day",
                                clock=lambda:next(seconds),wait=lambda _:None)

    def test_active_visual_change_and_running_extend_beyond_original_timeout(self):
        row={}
        self.watch(["running","unknown","unknown","ended","ended"],
                   iter([0,110,220,320,326,332]),
                   [bytes(16),bytes([40])*16,bytes([100])*16,bytes([100])*16],row)
        self.assertEqual(row["status"],"native_effect_verified")
        self.assertEqual(len(row["settlement_images"]),2)

    def test_motion_does_not_equal_settlement(self):
        row={}
        with self.assertRaisesRegex(RuntimeError, "settlement not observed"):
            self.watch(["running","unknown","unknown"],
                       iter([0,50,125,171]),[bytes(16)]*3,row)
        self.assertNotIn("status",row)
        self.assertIn("after_image",row)

    def test_static_running_banner_remains_running_past_stall_limit(self):
        row={}
        self.watch(["running","running","running","ended","ended"],
                   iter([0,1,60,122,200,206]),[bytes(16)]*4,row)
        self.assertEqual(row["status"],"native_effect_verified")

    def test_running_banner_wins_over_background_modal_text(self):
        self.assertEqual(self.detect("cycle", cycle.RUNNING, cycle.DENY)["state"], "running")

    def test_active_cycle_at_hard_limit_is_paused_not_failed_or_complete(self):
        row={}
        self.watch(["running", "unknown"], iter([0,1,cycle.CYCLE_HARD_LIMIT]),
                   [bytes(16),bytes([75])*16],row)
        self.assertEqual(row["status"],"cycle_monitor_deferred")
        self.assertTrue(row["do_not_retry"])
        self.assertNotIn("settlement_images",row)

    def test_motion_signature_needs_no_optional_image_library(self):
        import struct
        import zlib
        def chunk(tag, body):
            return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag+body))
        def png(value):
            dims=struct.pack(">IIBBBBB",1280,720,8,2,0,0,0)
            rows=(b"\x00" + bytes([value])*3840)*720
            return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR",dims) + chunk(b"IDAT",zlib.compress(rows)) + chunk(b"IEND",b"")
        with TemporaryDirectory() as tmp:
            frame=Path(tmp)/"sample.png"
            frame.write_bytes(png(50))
            first=cycle.cycle_signature(frame)
            frame.write_bytes(png(100))
            second=cycle.cycle_signature(frame)
        self.assertEqual(first,bytes([50])*576)
        self.assertTrue(cycle.cycle_moved(first,second))

    def test_guarded_dorm_accepts_the_inherited_ocr_replacement(self):
        import re

        roi, pattern = cycle.DORM_CLAIM
        self.assertEqual(cycle.WRITE_ANCHORS["dorm"][-1], (roi, pattern))
        for text in ("一键领取", "一一键领取"):
            self.assertIsNotNone(re.fullmatch(pattern, text))
        for text in ("领取", "未领取", "一键购买"):
            self.assertIsNone(re.fullmatch(pattern, text))

    def test_dorm_missing_button_not_verified(self):
        self.assertEqual(self.detect("dorm", cycle.DORM_CLAIM)["state"], "unknown")
        self.assertEqual(self.detect("dorm", cycle.EVENT_TAB, cycle.EVENT_HEADER, cycle.EVENT_PROGRESS)["state"],
                         "claim_not_visible")
        self.assertEqual(self.detect("dorm", *cycle.WRITE_ANCHORS["dorm"])["state"], "ready")

    def test_existing_attempt_not_resubmitted(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = cycle.journal_root(root) / "2026-12-04" / "cycle-guarded.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"status":"reserved_no_replay"}))
            with patch.object(cycle, "click_once") as click:
                result = cycle.run_scope(root, "cycle", None, None, None, None, None,
                                         lambda: "2026-12-04", None)
                self.assertEqual(result["status"], "already_reserved_no_replay")
                click.assert_not_called()

    def test_prestart_cancellation_requires_all_exact_anchors(self):
        self.assertEqual(self.detect("cancel-prestart", *cycle.PRESTART)["state"], "prestart_prompt")
        for index in range(len(cycle.PRESTART)):
            self.assertEqual(self.detect("cancel-prestart", *(cycle.PRESTART[:index] +
                             cycle.PRESTART[index+1:]))["state"], "unknown")

    def test_preparation_requires_exact_active_same_guest_and_day_in_order(self):
        from supervised_evidence import Blocked
        now = dt.datetime(2026, 12, 9, 12, tzinfo=dt.timezone.utc)
        guest = {"pid":1}
        def evidence(minutes, identity=guest):
            return {"at":(now - dt.timedelta(minutes=minutes)).isoformat(), "guest_identity":identity,
                    "facts":{"effect_verified":True,"active_meal_effect_reviewed":True}}
        tea = {"status":"verified","after":evidence(10)}
        meal = {"status":"observed_already_done","observation":evidence(5)}
        rows = {"tea":tea,"cooking":meal}
        read=lambda root, game, item, clock: rows.get(item)
        cycle.require_cycle_preparation(None, now, guest, read=read)
        for bad in ({}, {"status":"reserved"}, {**meal,"observation":evidence(15)},
                    {**meal,"observation":evidence(5,{"pid":2})},
                    {**meal,"observation":evidence(25*60)}):
            rows["cooking"] = bad
            cycle.require_cycle_preparation(None, now, guest, read=read, full=False)
            with self.assertRaises(Blocked):
                cycle.require_cycle_preparation(None, now, guest, read=read)
        rows["tea"]={}
        with self.assertRaises(Blocked):
            cycle.require_cycle_preparation(None, now, guest, read=read, full=False)

    def test_no_new_cycle_reservation_or_click_without_preparation(self):
        from supervised_evidence import Blocked
        with TemporaryDirectory() as tmp, patch.object(cycle, "click_once") as click:
            root = Path(tmp)
            now = dt.datetime(2026,12,9,12,tzinfo=dt.timezone.utc)
            with self.assertRaises(Blocked):
                cycle.run_scope(root, "cycle", {"pid":1}, None, None, None,
                                lambda:now, lambda:"2026-12-09", None)
            click.assert_not_called()
            self.assertFalse(cycle.journal_root(root).exists())

    def test_workflow_start_requires_settings_review(self):
        step = workflow.GF_PROFILE_STEPS["autonomous-cycle"]
        with self.assertRaises(ValueError):
            workflow.step_command("gf2", step, Namespace(reviewed_settings=False), "execute")
        cmd = workflow.step_command("gf2", step, Namespace(reviewed_settings=True), "execute")
        self.assertIn("--reviewed-settings", cmd)
        self.assertIn("--execute", cmd)
        self.assertNotIn("--execute", workflow.step_command("gf2", step, Namespace(), "preview"))
