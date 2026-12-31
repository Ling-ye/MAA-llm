import sys
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "scripts"))
import gf2_native as gf


class GF2NativeRecognition(unittest.TestCase):
    def test_chests_keep_early_cycle_and_legacy_receipts(self):
        now = datetime.fromisoformat("2026-12-31T04:50:00+08:00")
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            previous = gf.journal_root(root)/"2026-12-30"/"daily-rewards.json"
            early = gf.phase_path(root,"daily-rewards",now)
            current = gf.phase_path(root,"daily-rewards",now.replace(hour=5))
            self.assertEqual(early.parent,current.parent)
            self.assertNotEqual(early,current)
            self.assertEqual(current.name,"daily-rewards.json")
            previous.parent.mkdir(parents=True)
            previous.touch()
            self.assertEqual(gf.phase_path(root,"daily-rewards",now),previous)
            self.assertEqual(gf.phase_path(root,"daily-rewards",now.replace(hour=5)),current)
            current.parent.mkdir(parents=True)
            current.touch()
            self.assertEqual(gf.phase_path(root,"daily-rewards",now),current)
            self.assertEqual(gf.phase_path(root,"dispatch",now).name,"dispatch.json")

    def test_natural_tick_needs_independent_progress_not_a_level_up(self):
        from gf2_study_review import check_natural_tick
        from supervised_evidence import Blocked
        before=dict(order_progress="0/2",runs=2,quoted_total=60,stage="定向·测试",stamina=101)
        after=dict(natural_recovery=1,no_level_up_or_refill_reviewed=True,order_progress="2/2",
                   runs=2,spend_progress="60/60",spend_before="0/60",reward_experience=60,
                   refill_or_purchase=False,stage=before["stage"],stamina=42)
        check_natural_tick(before,after)
        for changes in (dict(stamina=43),dict(spend_progress="30/60"),dict(natural_recovery=True),
                        dict(level_up_stamina=30),dict(refill_or_purchase=True),dict(order_progress="1/2")):
            with self.assertRaises(Blocked):
                check_natural_tick(before,{**after,**changes})

    def test_mail_rollover_rejects_unknown_label_even_when_toast_is_visible(self):
        import io
        from PIL import Image
        from supervised_evidence import Blocked
        def png(mark):
            frame=Image.new("RGB",(1280,720))
            frame.putpixel(mark,(255,255,255))
            out=io.BytesIO()
            frame.save(out,format="PNG")
            return out.getvalue()
        with self.assertRaises(Blocked):
            gf.minute_rollover(png((1139,223)),png((630,315)),png((1140,223)))

    def test_rest_order_allows_minor_settling_only_with_matching_live_frames(self):
        import io
        from PIL import Image, ImageDraw
        from mumu_guest import check_settled_order
        from supervised_evidence import Blocked
        def png(mark=None, level=1):
            frame=Image.new("RGB",(1920,1080))
            pen=ImageDraw.Draw(frame)
            pen.rectangle((1610,445,1810,491),fill=(202,40,40))
            pen.rectangle((1685,458,1720,474),fill="white")
            if mark:
                frame.putpixel(mark,(level,level,level))
            out=io.BytesIO()
            frame.save(out,format="PNG")
            return out.getvalue()
        before=png()
        fresh=png((891,456),15)
        check_settled_order(before,fresh,fresh,(1710,468))
        for moved in (png((891,456),36),png((801,70)),png((1710,468),30)):
            with self.assertRaises(Blocked):
                check_settled_order(before,moved,moved,(1710,468))
        with self.assertRaises(Blocked):
            check_settled_order(before,fresh,before,(1710,468))

    def classify(self,phase,values):
        return gf.classify(phase,lambda roi,p:[*values.get(p,[])])

    def test_dispatch_capacity_is_not_running_and_other_buttons_not_submitted(self):
        d={"^调度考核$":["调度考核"],"5/5":["5/5"]}
        self.assertEqual(self.classify("dispatch",d)["state"],"unknown")
        d.update({gf.DISPATCH_TIMER:["19小时59分"]*5})
        self.assertEqual(self.classify("dispatch",d),{"state":"running","running":5})
        d[gf.DISPATCH_ALL[1]]=["一键领取"]
        self.assertEqual(self.classify("dispatch",d)["state"],"unknown")
        d.update({gf.DISPATCH_TIMER:[], "^派遣完成$":["派遣完成"]*5})
        self.assertEqual(self.classify("dispatch",d),{"state":"ready","completed":5})

    def test_dispatch_no_click_requires_complete_chain_and_no_real_action(self):
        def trace(message, **fields):
            return f"[msg={message}] [details={json.dumps(dict(task_id=41, **fields))}]"
        claim = gf.ROOT_NODES["dispatch"][1][0]
        rows = [
            trace("Tasker.Task.Starting"),
            trace("Node.Action.Starting", name="DotGF2Scope0"),
            trace("Node.Action.Succeeded", name="DotGF2Scope0", action_details={"action":"DoNothing"}),
            trace("Node.Recognition.Failed", name=claim),
            trace("Tasker.Task.Failed"),
        ]
        self.assertTrue(gf.dispatch_no_input_trace("\n".join(rows),41))
        self.assertFalse(gf.dispatch_no_input_trace("\n".join(rows[:-1]),41))
        rows.insert(-1,trace("Node.Action.Starting", name=claim))
        self.assertFalse(gf.dispatch_no_input_trace("\n".join(rows),41))

    def test_daily_activity_score_does_not_prove_claim(self):
        d={k[1]:[value] for k,value in [(gf.ORDERS,"每日订单"),(gf.ORDERS_TITLE,"日活跃度报酬"),(gf.POINTS,"90/80")]}
        self.assertEqual(self.classify("daily-rewards",d)["state"],"unknown")
        d[gf.ALL_CLAIMED[1]]=["已全部领取"]
        self.assertEqual(self.classify("daily-rewards",d)["claimed_tiers"],[20,40,60,80])
        d[gf.POINTS[1]]=["79/80"]
        self.assertEqual(self.classify("daily-rewards",d)["state"],"unknown")

    def test_watering_mature_never_ready(self):
        d={anchor[1]:[value] for anchor,value in [(gf.WATER_STAGE,"生长阶段"),(gf.WATER_DAY,"栽培天数"),
                                                 (gf.WATER_CLICK,"浇灌"),(gf.WATER_AVAILABLE,"0/1")]}
        self.assertEqual(self.classify("watering",d)["state"],"ready")
        d[gf.WATER_MATURE[1]]=["盛放"]
        self.assertEqual(self.classify("watering",d)["state"],"mature")

    def test_mail_toast_never_confirms_a_reward_and_needs_the_mail_page(self):
        anchors = {gf.MAIL[1]: ["邮件"], gf.MAIL_BUTTON[1]: ["领取全部"],
                   gf.MAIL_UNAVAILABLE[1]: ["无可领取物品或有道具库存达到上限"]}
        self.assertEqual(self.classify("mail", anchors), {"state": "unavailable_or_capacity"})
        del anchors[gf.MAIL[1]]
        self.assertEqual(self.classify("mail", anchors), {"state": "unknown"})

    def test_exact_mail_no_claim_recovery_is_bound_to_unmodified_evidence(self):
        from hashlib import sha256
        from supervised_evidence import Blocked, save
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            day = "2026-12-09"
            folder = gf.journal_root(root)/day/"mail-evidence"
            folder.mkdir(parents=True)
            path = folder.parent/"mail.json"
            for name,data in (("before",b"mail"),("result1",b"toast"),("result2",b"mail"),("result3",b"mail")):
                (folder/(name+".png")).write_bytes(data)
            save(path, {"status":"effect_unverified","phase":"mail","game_day":day,
                        "source_commit":gf.PINS["gf2"][2],"do_not_retry":True,
                        "reason":"Native post-state does not prove empty/reward",
                        "game_action_performed":None,"before":{"state":"ready"},
                        "before_image":{"path":(folder/"before.png").relative_to(root).as_posix(),
                                        "sha256":sha256(b"mail").hexdigest()},
                        "events":[[1,"DotGF2Scope0"],[1,"claimAllEmails"],[2,"DotGF2ReadOnly"]]})
            import json
            original_bytes = path.read_bytes()
            original = json.loads(original_bytes)
            with self.assertRaises(Blocked):
                gf.mail_resolution(root,path,original,read_toast=lambda _:{"state":"ready"})
            self.assertFalse(gf.mail_resolution(root,path,original))
            unchanged = gf.reviewed_mail_result(root, path, original, lambda _: {"state":"ready"})
            self.assertEqual(unchanged["status"], "effect_unverified")
            reviewed = gf.reviewed_mail_result(root, path, original, lambda _: {"state":"unavailable_or_capacity"})
            self.assertFalse(reviewed["reward_verified"])
            self.assertTrue(reviewed["do_not_retry"])
            self.assertFalse(reviewed["mailbox_empty_verified"])
            self.assertTrue(gf.mail_resolution(root,path,original,
                                                read_toast=lambda _:{"state":"unavailable_or_capacity"}))
            self.assertTrue(gf.mail_resolution(root,path,original))
            self.assertEqual(path.read_bytes(),original_bytes)
            (folder/"result1.png").write_bytes(b"other toast")
            with self.assertRaises(Blocked):
                gf.mail_resolution(root,path,original)

    def test_positive_mail_reward_needs_a_single_claim_and_stable_return(self):
        from supervised_evidence import Blocked, save, sha
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            base = gf.journal_root(root)/"2026-12-11"/"mail-evidence"
            base.mkdir(parents=True)
            def image(name, data):
                f = base/name
                f.write_bytes(data)
                return {"path":f.relative_to(root).as_posix(), "sha256":sha(data)}
            path = base.parent/"mail.json"
            body = {"status":"effect_unverified", "reason":"Native post-state does not prove empty",
                    "phase":"mail","game_day":base.parent.name,"do_not_retry":True,"source_commit":gf.PINS["gf2"][2],
                    "game_action_performed":None,"before":{"state":"ready"},
                    "before_image":image("before.png",b"pre"),"result_image":image("result1.png",b"reward"),
                    "events":[[1,"DotGF2Scope0"],[1,"claimAllEmails"],[2,"DotGF2ReadOnly"],
                              [3,"DotGF2CloseReward"],[3,"closeClaimAllEmailsPopup"]]}
            pkg = "com.Sunborn.SnqxExilium"
            binding = {"serial":"127.0.0.1:5555","vm_index":1}
            body["guest"] = dict(binding, game="gf2", package=pkg, pid=1,
                                 boot="a"*36, focus=pkg+"/A", activity=pkg+"/A")
            image("after2.png",b"idle")
            image("after3.png",b"idle")
            save(path,body)
            original = json.loads(path.read_text("utf8"))
            with self.assertRaises(Blocked):
                gf.mail_resolution(root,path,original,read_toast=lambda f: {"state":"unknown"})
            check = lambda f: {"state":"reward" if f.name=="result1.png" else "ready"}
            self.assertEqual(gf.mail_resolution(root,path,original,read_toast=check),"mail_reward_received_returned")
            self.assertTrue(gf.mail_resolution(root,path,original))
            from datetime import datetime, timezone
            now = datetime(2026,12,11,6,tzinfo=timezone.utc)
            result = gf.verified_scope(root, "mail", now, binding)
            self.assertEqual(result["status"], "mail_reward_received_returned")
            self.assertEqual(result["facts"], {"reward_verified":True, "mailbox_empty_verified":False})
            with self.assertRaises(Blocked):
                gf.verified_scope(root, "mail", now, {**binding, "vm_index":2})
            (base/"after2.png").write_bytes(b"unexpected")
            with self.assertRaises(Blocked):
                gf.verified_scope(root, "mail", now, binding)
            with self.assertRaises(Blocked):
                gf.mail_resolution(root,path,original)

    def test_other_source_tasks_are_inspection_only(self):
        for phase in gf.READ_ONLY:
            self.assertFalse(self.classify(phase,{})["authorized_to_click"])

    def test_failed_action_globally_blocks_even_after_day_rollover(self):
        from supervised_evidence import Blocked
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            p=gf.journal_root(root)/"2026-12-03"/"dispatch.json"
            p.parent.mkdir(parents=True)
            p.write_text('{"status":"effect_unverified"}')
            with self.assertRaises(Blocked):
                gf.guard_pending(root)
            p.write_text('{"status":"native_effect_verified"}')
            gf.guard_pending(root)

    def test_old_unverified_cycle_is_retained_but_does_not_block_new_day(self):
        from supervised_evidence import Blocked
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            p = gf.journal_root(root) / "2026-12-05" / "cycle-guarded.json"
            p.parent.mkdir(parents=True)
            raw = '{"phase":"cycle","game_day":"2026-12-05","status":"effect_unverified","do_not_retry":true}'
            p.write_text(raw)
            # Dec 6 04:59 CN is still the Dec 5 cycle day.
            with self.assertRaises(Blocked):
                gf.guard_pending(root, now=datetime(2026, 12, 5, 20, 59, tzinfo=timezone.utc))
            gf.guard_pending(root, now=datetime(2026, 12, 5, 21, tzinfo=timezone.utc))
            self.assertEqual(p.read_text(), raw)

    def test_old_cycle_with_active_reservation_or_mismatched_date_still_blocks(self):
        import json
        from supervised_evidence import Blocked
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            p = gf.journal_root(root) / "2026-12-05" / "cycle-guarded.json"
            p.parent.mkdir(parents=True)
            now = datetime(2026, 12, 9, tzinfo=timezone.utc)
            for status, day in (("cycle_monitor_deferred", "2026-12-05"),
                                ("reserved_no_replay", "2026-12-05"),
                                ("effect_unverified", "2026-12-06")):
                with self.subTest(status=status, day=day):
                    p.write_text(json.dumps({"status": status, "phase": "cycle", "game_day": day}))
                    with self.assertRaises(Blocked):
                        gf.guard_pending(root, now=now)
