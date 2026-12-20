"""Offline checks for interrupted challenges and same-window frame recovery."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from azur import exploration as exp, explore_recovery as recovery
from azur.state import Journal, read
from azur_cloud import InputPaused
from runner import atomic_json
import azur_workflow


class RecoveryTests(unittest.TestCase):
    def test_double_space_only_for_stable_ground_prompt(self):
        from azur import takeoff
        c = Mock(use_current_mount=True)
        c.frame.return_value = "ground"
        c.backend.hold_keys.return_value = True
        hints = [{"text":t, "score":.99} for t in ("起飞 双击","Space","退出骑乘")]
        with patch.object(takeoff,"mount_mode",return_value="grounded_mount"), \
                patch.object(takeoff,"mount_wheel",return_value=False), \
                patch.object(takeoff,"words",side_effect=[hints,[],hints,hints]), \
                patch.object(takeoff.time,"sleep") as delay:
            self.assertFalse(takeoff.launch_from_ground(c,"ground"))
            c.key.assert_not_called()
            c.backend.hold_keys.assert_not_called()
            self.assertTrue(takeoff.launch_from_ground(c,"ground"))
        c.key.assert_called_once_with("space")
        delay.assert_called_once_with(.23)
        c.backend.hold_keys.assert_called_once_with(["space"],.9,gw=c.window)

    def test_takeover_between_jump_and_ascent_keeps_keys_released(self):
        from azur import takeoff
        c = Mock(use_current_mount=True)
        c.check.side_effect = InputPaused("operator_takeover")
        with patch.object(takeoff,"mount_mode",return_value="grounded_mount"), \
                patch.object(takeoff,"mount_wheel",return_value=False),patch.object(takeoff.time,"sleep"), \
                patch.object(takeoff,"words",return_value=[{"text":"起飞双击Space退出骑乘","score":1}]), \
                self.assertRaises(InputPaused):
            takeoff.launch_from_ground(c,"ground")
        c.backend.hold_keys.assert_not_called()

    def test_current_mount_does_not_open_patrol_wheel(self):
        from azur import flight, takeoff
        portrait = self.root/"config/azur/rare-flight-mount.png"
        portrait.parent.mkdir(parents=True)
        portrait.touch()
        with patch.object(takeoff,"mount_mode",side_effect=lambda f:f), \
                patch.object(takeoff,"recover",return_value="flying") as recover:
            for current, expected in [(True,None),(False,portrait)]:
                self.assertTrue(flight.takeoff(Mock(use_current_mount=current),"on_foot"))
                self.assertEqual(recover.call_args.kwargs["template"],expected)

    def test_shifted_mount_wheel_blocks_takeoff(self):
        from azur import takeoff
        c = Mock(use_current_mount=True)
        def words(frame, area):
            return [{"text":t,"score":1} for t,y in (("坐骑",166),("点击编辑轮盘",594))
                    if area[1]<y<area[3]]
        with patch.object(takeoff,"mount_mode",return_value="grounded_mount"), \
                patch.object(takeoff,"words",side_effect=words):
            self.assertFalse(takeoff.launch_from_ground(c,"wheel"))
        c.key.assert_not_called()
        c.backend.hold_keys.assert_not_called()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, {"MAA_RUNTIME_ROOT": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        self.site = "101000/123"
        self.key = "challenge/"+self.site
        self.intent = {"task":"challenge","site":self.site,"kind":"深藏器中·乌咪"}
        self.points = {"101000":[dict(self.intent,id=self.site,x=30,y=60)],"100000":[]}
        self.args = SimpleNamespace(defer_challenge=self.site,limit=1,locked_trial=False,start=True,execute=True)
        self.folder = self.root/"evidence/azur/a"
        self.folder.mkdir(parents=True)
        self.row = {"time":"2026-12-10T04:04:05+00:00","evidence":str(self.folder),
                    "status":"pending","intent":self.intent}
        self.ledger = Journal("world", self.root)
        self.ledger.save(self.key, **self.row)
        atomic_json(self.folder/"receipt.json",{"task":self.key,**self.row})
        from PIL import Image
        Image.new("RGB",(64,36),"navy").save(self.folder/"before.png")
        self.client=Mock()
        self.client.window=self.client.bound=SimpleNamespace(hwnd=10,pid=15)

    def test_resume_requires_specific_challenge_and_retains_original(self):
        e=exp.Expedition(self.root,self.args,self.points)
        self.assertEqual(e.blockers(),[])
        self.assertEqual(exp.unresolved(self.root),[self.key])
        self.assertEqual(read(self.ledger.path,{}),{self.key:self.row})
        self.assertEqual(list(exp.candidates(self.points["101000"],"day",self.ledger.rows,{},{})),[])
        self.ledger.save("chest/day/101000/54",status="unknown")
        self.assertEqual(e.blockers(),["chest/day/101000/54"])
        (self.folder/"before.png").write_bytes(b"changed")
        with self.assertRaises(InputPaused):
            e.blockers()

    def test_preview_shows_second_blocker_and_skips_deferred_kind_on_both_maps(self):
        other = "challenge/100000/555"
        self.ledger.save(other, status="pending")
        for m, points in self.points.items():
            points.extend([dict(self.intent, id=m+"/456"),
                           dict(self.intent, id=m+"/789", kind="祖赞卡之梯")])
        before = self.ledger.path.read_bytes()
        with patch.object(exp,"daily_state",return_value="done"):
            preview = exp.preview(self.root,self.points,self.args)
            self.assertCountEqual(preview["blocking_inputs"],[self.key,other])
            self.assertEqual(preview["remaining_blockers"],[other])
            self.assertFalse(preview["input_sent"])
            for m in self.points:
                self.assertEqual(preview["remaining_candidates"][m],{"challenge":1})
            with patch.object(exp,"catalog",side_effect=self.points.get),patch("azur.session.connect") as connect:
                report, code = exp.run(self.args)
                self.assertEqual((code,report["status"]),(2,"blocked"))
                self.assertIn(other,report["reason"])
                connect.assert_not_called()
            self.args.defer_challenge = None
            preview = exp.preview(self.root,self.points,self.args)
            self.assertEqual(preview["remaining_blockers"],preview["blocking_inputs"])
            self.assertEqual(preview["remaining_candidates"]["100000"],{"challenge":2})
        self.assertEqual(before,self.ledger.path.read_bytes())

    def test_run_outcomes_separate_maps_daily_checkpoint_and_sweep(self):
        session = exp.Expedition(self.root,self.args,self.points)
        session.report["maps"]["101000"] = {"visited":{"verified":9}}
        with patch.object(exp,"output"):
            session.record("101000",dict(task="chest",id="101000/7"),{"status":"verified"})
            session.record("101000",dict(task="chest",id="lane"),{"status":"scanned"},scan=True)
            session.record("100000",dict(task="chest",id="100000/2"),{"status":"unobserved"})
            session.report["current"] = self.key
            with self.assertRaises(InputPaused):
                session.record("101000",self.points["101000"][0],{"status":"unknown"})
            session.end("paused","unresolved_action")
        saved = read(session.path,{})
        self.assertEqual(saved["current"],self.key)
        self.assertEqual(saved["visits"],4)
        self.assertEqual(saved["verified"],{"chest":1})
        self.assertEqual(saved["maps"]["101000"],{
            "visited":{"verified":9},"run_scan":{"chest":{"scanned":1}},
            "run_sites":{"chest":{"verified":1},"challenge":{"unknown":1}}})
        self.assertEqual(saved["maps"]["100000"]["run_sites"],{"chest":{"unobserved":1}})
        self.assertEqual(exp.Expedition(self.root,self.args,self.points).report["maps"],{})

    def test_wrong_or_missing_original_is_not_an_exemption(self):
        for site in ["", "101000/999", "challenge/"+self.site, "100000/123"]:
            with self.assertRaises(ValueError):
                recovery.challenge_hold(self.root,self.points,site)
        atomic_json(self.folder/"receipt.json",dict(self.row,task="another"))
        with self.assertRaises(ValueError):
            recovery.challenge_hold(self.root,self.points,self.site)

    def test_no_defer_by_default_and_no_defer_for_locked_trial(self):
        self.args.defer_challenge=None
        with patch.object(exp,"catalog",side_effect=self.points.get),patch("azur.session.connect") as connect:
            self.assertEqual(exp.run(self.args)[1],2)
            connect.assert_not_called()
        with patch("sys.stderr"),self.assertRaises(SystemExit):
            azur_workflow.main(["world","--full-explore","--locked-trial","--defer-challenge",self.site])

    def test_resumed_challenge_cannot_skip_field_gate(self):
        with patch.object(exp,"catalog",side_effect=self.points.get),patch("azur.session.connect") as connect, \
                patch.object(exp,"daily_state",return_value="idle"),patch.object(exp.Expedition,"explore") as run, \
                patch.object(exp,"confirm_field",side_effect=InputPaused("overlay")):
            connect.return_value.__enter__.return_value.explore_cold_start=True
            result,code=exp.run(self.args)
            self.assertEqual((result["reason"],code),("overlay",3))
            run.assert_not_called()

    def test_reward_animation_is_not_a_live_field_for_recovery(self):
        hud = {"text":"骑乘", "center":[1734,660]}
        loot = {"text":"获 得", "center":[959.5,463]}
        with patch("azur.explore_games.safe",return_value=True), \
                patch("azur.takeoff.mount_wheel",return_value=False), \
                patch.object(recovery,"words",side_effect=[[hud,loot],[hud]]):
            self.assertFalse(recovery.clear_field(object()))
            self.assertTrue(recovery.clear_field(object()))

    def test_reward_on_second_frame_stops_before_navigation(self):
        with patch.object(recovery,"map_title",return_value=False), \
                patch.object(recovery,"read_region_progress",return_value={}), \
                patch.object(recovery,"clear_field",side_effect=[True,False]),patch("time.sleep"):
            with self.assertRaisesRegex(InputPaused,"safe_live_field_not_confirmed"):
                recovery.confirm_field(self.client,self.root)
            self.client.key.assert_not_called()
            self.client.click.assert_not_called()

    def test_frame_wait_never_resubmits_original_input(self):
        with patch("gf2_locked.process_session",return_value=2), \
                patch("gf2_locked.guest_host_session",return_value={"id":2,"state":"locked"}), \
                patch("azur.takeoff.mount_wheel",return_value=False),patch.object(recovery,"confirm_field",return_value="time"), \
                patch.object(recovery,"sample",side_effect=[b"one",b"two"]):
            self.client.frame.side_effect=[InputPaused("cloud_frame_unchanged_after_input"),Mock(),Mock()]
            self.assertEqual(recovery.wait_for_motion(self.client,self.root,lambda:False,sleep=lambda _:None),"time")
            self.client.release.assert_called_once()
            self.client.click.assert_not_called()
            self.client.key.assert_not_called()

    def test_replacement_stop_timeout_and_daily_interrupt(self):
        with patch("gf2_locked.process_session",return_value=2), \
                patch("gf2_locked.guest_host_session",return_value={"id":2,"state":"disconnected"}):
            with self.assertRaisesRegex(InputPaused,"timeout"):
                recovery.wait_for_motion(self.client,self.root,lambda:False,timeout=0)
            with self.assertRaisesRegex(InputPaused,"daily_due"):
                recovery.wait_for_motion(self.client,self.root,lambda:True)
            self.client.frame.side_effect=InputPaused("shared_STOP")
            with self.assertRaisesRegex(InputPaused,"shared_STOP"):
                recovery.wait_for_motion(self.client,self.root,lambda:False)
            self.client.window=SimpleNamespace(hwnd=11,pid=15)
            with self.assertRaisesRegex(InputPaused,"session_changed"):
                recovery.wait_for_motion(self.client,self.root,lambda:False)
            self.client.key.assert_not_called()

    def test_new_pending_blocks_recovery(self):
        e=exp.Expedition(self.root,self.args,self.points)
        def freeze():
            self.ledger.save("chest/day/101000/32",status="pending")
            raise InputPaused("cloud_frame_unchanged_after_input")
        with patch.object(e,"explore",side_effect=freeze),patch.object(exp,"wait_for_motion") as wait:
            with self.assertRaises(InputPaused):
                e.explore_with_recovery()
            wait.assert_not_called()

    def test_frozen_wheel_rechecks_before_exiting_and_never_selects_again(self):
        with patch("gf2_locked.process_session",return_value=2), \
                patch("gf2_locked.guest_host_session",return_value={"id":2,"state":"locked"}), \
                patch("azur.takeoff.mount_wheel",side_effect=[True,True]), \
                patch.object(recovery,"confirm_field",return_value="time"), \
                patch.object(recovery,"sample",side_effect=[b"one",b"two"]):
            recovery.wait_for_motion(self.client,self.root,lambda:False,sleep=lambda _:None)
            self.client.key.assert_called_once_with("esc")
            self.client.click.assert_not_called()

    def test_parallel_daily_batch_owns_the_window_before_first_result(self):
        from azur import explore_daily
        path=self.root/"state/scheduled-daily"/(exp.game_day()+".json")
        atomic_json(path,{"game_day":exp.game_day(),"results":{},"active":["azur","endfield"]})
        self.assertEqual(explore_daily.daily_state(self.root),"wait")

    def test_challenge_handoff_binds_old_evidence(self):
        from azur import explore_daily
        hold=recovery.challenge_hold(self.root,self.points,self.site)
        folder=self.root/"state/azur"
        atomic_json(folder/"exploration.json",{"run":"original","status":"yielded","deferred_challenge":hold})
        path=folder/"explore/handoff.json"
        ticket={"ticket":"grant","run":"original","day":exp.game_day(),"status":"waiting"}
        with patch("time.sleep"),patch("subprocess.call",return_value=0) as call, \
                patch("azur.explore_plan.catalog",side_effect=self.points.get), \
                patch("scheduled_daily.inventories",return_value=[]),patch.object(explore_daily,"daily_state",return_value="done"):
            atomic_json(path,ticket)
            self.assertEqual(explore_daily.wait_for_daily("grant"),0)
            self.assertEqual(call.call_args.args[0][-2:],["--defer-challenge",self.site])
            hold["before_sha256"]="bad"
            atomic_json(folder/"exploration.json",{"run":"original","status":"yielded","deferred_challenge":hold})
            atomic_json(path,ticket)
            self.assertEqual(explore_daily.wait_for_daily("grant"),3)
            self.assertEqual(call.call_count,1)

    def test_takeover_never_restarts(self):
        e=exp.Expedition(self.root,self.args,self.points)
        with patch.object(e,"explore",side_effect=InputPaused("operator_takeover")), \
                patch.object(exp,"wait_for_motion") as wait:
            with self.assertRaisesRegex(InputPaused,"operator_takeover"):
                e.explore_with_recovery()
            wait.assert_not_called()

    def test_render_gate_only_requires_motion_for_disconnected_desktop(self):
        with patch("gf2_locked.guest_host_session",return_value={"state":"disconnected"}), \
                patch.object(recovery,"sample",side_effect=[b"a",b"a",b"b"]):
            recovery.require_rendering(self.client,sleep=lambda _:None)
        self.assertEqual(self.client.frame.call_count,3)
        with patch("gf2_locked.guest_host_session",return_value={"state":"disconnected"}):
            with self.assertRaisesRegex(InputPaused,"not_refreshing"):
                recovery.require_rendering(self.client,seconds=0)
        with patch("gf2_locked.guest_host_session",return_value={"state":"locked"}):
            recovery.require_rendering(self.client,seconds=0)
        self.client.key.assert_not_called()

    def test_flow_continues_after_fresh_field_and_skips_challenge_kind(self):
        second={"id":"101000/456","kind":"深藏器中·乌咪","task":"challenge","x":40,"y":75}
        chest={"id":"101000/77","kind":"宝箱","task":"chest","x":170,"y":230}
        self.points["101000"].extend([second,chest])
        def visit(session):
            session.report["maps"]["101000"]={}
            session.visit_map(SimpleNamespace(map={"Id":"101000","Teleports":[]}),{})
            return "partial"
        with patch.object(exp,"catalog",side_effect=self.points.get),patch("azur.session.connect") as connect, \
                patch.object(exp,"daily_state",return_value="idle"),patch.object(exp,"confirm_field",return_value="checked"), \
                patch.object(exp,"position",return_value=((30,60),12)),patch.object(exp.Expedition,"explore",visit), \
                patch("azur.explore_actions.visit",return_value={"status":"unobserved"}) as act:
            self.client.explore_cold_start=False
            connect.return_value.__enter__.return_value=self.client
            result,code=exp.run(self.args)
            self.assertEqual((result["field_checked"],result["visits"],code),("checked",1,2))
            self.assertEqual(act.call_args.args[2],chest)
            self.assertEqual(read(self.ledger.path,{}),{self.key:self.row})

    def test_wait_and_reenter_restores_journal_but_refuses_new_submission(self):
        for pending in (False,True):
            session=exp.Expedition(self.root,self.args,self.points)
            def recover(*_):
                self.ledger.save("chest/day/101000/90",status="pending" if pending else "verified")
                return "recovered"
            with patch.object(session,"explore",side_effect=[InputPaused("cloud_frame_unchanged_after_input"),"partial"]), \
                    patch.object(exp,"wait_for_motion",side_effect=recover):
                if pending:
                    with self.assertRaisesRegex(InputPaused,"unresolved_after_freeze"):
                        session.explore_with_recovery()
                else:
                    self.assertEqual(session.explore_with_recovery(),"partial")
                    self.assertIn("chest/day/101000/90",session.ledger.rows)

    def test_dorm_confirmation_requires_exact_action(self):
        def row(text):
            return {"text":text,"center":[500,600],"score":.95}
        for text in ["是否离开宿舍？","消费后离开宿舍？"]:
            with patch.object(recovery,"dorm_controls",return_value=True), \
                    patch.object(recovery,"words",return_value=[row(text),row("取消"),row("确认")]):
                if text.startswith("消费"):
                    with self.assertRaises(InputPaused):
                        recovery.leave_residence(self.client,"dorm")
                else:
                    recovery.leave_residence(self.client,"dorm")
        self.client.click.assert_called_once_with([500,600])

    def test_exploration_leaves_home_once_then_requires_world(self):
        from azur_cloud import entrance
        cloud = SimpleNamespace(_resume_screen=lambda im: ("waiting",None))
        client = self.client
        client.explore_frames = object()
        client.frame.side_effect = ["home","home","modal","world","world","world"]
        client.wait.side_effect = ["modal","world"]
        def rows(im,area):
            names = {"home":["家园中枢","离开家园","H"],
                     "modal":["提示","是否要离开家园？","取消","确认","X"]}
            return [dict(text=s,center=[1250,660],score=.96) for s in names[im]]
        with patch.dict(sys.modules,{"azp.cloud_session":cloud}), patch("time.sleep"), \
                patch("azur_cloud.world",side_effect=lambda f:f=="world"), \
                patch("azur_cloud.map_title",return_value=False),patch("azur_cloud.words",return_value=[]), \
                patch("azur_cloud.check_duplicate_login"),patch("azur_cloud.read_region_progress",return_value={"ok":False}), \
                patch.object(recovery,"words",side_effect=rows):
            self.assertEqual(entrance(client),{"actions":["leave_home"],"screen":"world"})
        client.key.assert_called_once_with("h")
        client.click.assert_called_once_with([1250,660])
        self.assertIs(client.wait.call_args.args[0],recovery.clear_field)

    def test_home_rejects_changed_controls_or_wrong_confirmation(self):
        def rows(*names):
            return [dict(text=s,score=.96,center=[1250,660]) for s in names]
        with patch.object(recovery,"words",return_value=rows("离开家园","H")):
            with self.assertRaisesRegex(InputPaused,"home_controls_changed"):
                recovery.leave_residence(self.client,"home")
        self.client.key.assert_not_called()
        modal = rows("是否要离开家园？","取消","确认")
        for second in (rows("是否离开宿舍？","取消","确认"), modal+rows("消耗"),
                       modal+rows("确认"), [*modal[:-1],dict(modal[-1],center=[1050,600])]):
            with patch.object(recovery,"home_controls",return_value=True), \
                    patch.object(recovery,"words",side_effect=[modal,second]), \
                    self.assertRaisesRegex(InputPaused,"home_dialog_changed"):
                recovery.leave_residence(self.client,"home")
        self.client.click.assert_not_called()
