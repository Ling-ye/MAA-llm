"""Offline replay of two-map routing, safety gates, transactions and visual solvers."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur import exploration as exp, explore_plan as plan, explore_actions as actions
from azur import explore_games as games, explore_daily as schedule, explore_review as review
from azur.state import Journal, read
from azur_cloud import InputPaused, ScreenTimeout
from runner import TZ, atomic_json
import azur_workflow


def point(task="chest", name="100000/11", x=20, y=40):
    return {"id":name, "task":task, "kind":"守护稻草人" if task=="challenge" else task, "x":x, "y":y}


def region(name, value=1, total=2):
    return {"region": name, "ok": True, **{k:{"completed":value,"total":total} for k in plan.COUNTERS.values()}}


def args(**kw):
    return SimpleNamespace(**dict({"limit":None, "locked_trial":False, "execute":True, "start":True},**kw))


class ExploreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, {"MAA_RUNTIME_ROOT":str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        self.pts = {m:[point(name=m+"/11")] for m in plan.MAPS}

    def test_catalogue_duplicate_object_ids_across_types(self):
        rows = [{"id":15,"x":15,"y":35,"t":t,"sub":s,"n":"x"}
                for t,s in ((4,2),(7,2),(7,4),(5,3),(6,4))]
        path = self.root/"markers_101.json"
        atomic_json(path, rows)
        with patch("azur_kibo.guide_markers",return_value=[]):
            self.assertEqual(plan.counts(plan.catalog("101000", self.root)), {"puzzle":1,"star":1})
            atomic_json(path, rows+[rows[0]])
            with self.assertRaises(ValueError):
                plan.catalog("101000", self.root)
            with self.assertRaises(ValueError):
                plan.catalog("200000", self.root)

    def test_preview_is_offline_even_with_start(self):
        with patch.object(exp,"catalog",side_effect=self.pts.get), patch("azur.session.connect") as connect:
            result,code = azur_workflow.main(["world","--full-explore","--start"])
            self.assertEqual(code,0)
            self.assertFalse(result["input_sent"])
            self.assertEqual(result["maps"],list(plan.MAPS))
            self.assertFalse(list(self.root.iterdir()))
            connect.assert_not_called()

    def test_cli_guards(self):
        with patch("sys.stderr"):
            for flag in (["--stage","egg"], ["--id","55"], ["--dual-scan"], ["--map","200000"],
                         ["--limit","0"], ["--under-exploration-pause"], ["--close-on-finish"]):
                with self.assertRaises(SystemExit):
                    azur_workflow.main(["world","--full-explore",*flag])
            with self.assertRaises(SystemExit):
                azur_workflow.main(["world","--locked-trial"])

    def test_old_pending_and_nearby_alias_not_replayed(self):
        a=point("puzzle","100000/p10-2")
        a["page"]=10
        b=point("puzzle","100000/55",23)
        for state in ("pending_verification","unconfirmed_cast","verified","observed_no_increment"):
            self.assertEqual(list(plan.candidates([a,b],"day",{}, {a["id"]:{"status":state}},{})),[])
        a["element"]="fire"
        puzzle={a["id"]:{"status":"observed_no_increment","element":"water","earlier_elements":["fire"]}}
        self.assertEqual(list(plan.candidates([a],"d",{},puzzle,{})),[])
        a["element"]="wind"
        self.assertEqual(list(plan.candidates([a],"d",{},puzzle,{})),[a])

    def test_old_chest_reopens_next_day_permanent_stays_done(self):
        a,b=point(),point("wumi")
        world={plan.key(p,"d"):{"status":"verified"} for p in [a,b]}
        self.assertEqual(list(plan.candidates([a,b],"d",world,{},{})),[])
        self.assertEqual(list(plan.candidates([a,b],"d2",world,{},{})),[a])
        world[plan.key(a,"d")]["status"]="unknown"
        self.assertEqual(plan.unresolved_world(world), [plan.key(a,"d")])

    def test_target_selection(self):
        points=[point("boss",x=0), point("star",x=25),point("chest",x=60)]
        self.assertEqual(plan.nearest(points,(0,40)),points[-1])
        self.assertEqual(plan.nearest([], (1,2)),None)

    def test_marker_adjusts_navigation_only_for_a_unique_nearby_site(self):
        site=point("puzzle",x=1989,y=4671)
        pin=[2009,4668]
        result=plan.pinned_puzzle([site],[pin],(2000,4600))
        self.assertEqual(result["id"],site["id"])
        self.assertEqual(plan.xy(result),tuple(pin))
        self.assertEqual(site["x"],1989)
        other=point("puzzle","100000/33",2030,4668)
        self.assertIsNone(plan.pinned_puzzle([site,other],[pin],(0,0)))
        self.assertIsNone(plan.pinned_puzzle([site],[[2080,4620]],(0,0)))

    def test_uncatalogued_map_pin_must_be_stable_and_not_an_alias(self):
        atlas=SimpleNamespace(map={"Id":"100000"})
        client=Mock()
        first=[[1684,4122]]
        def select(second,history,known):
            with patch.object(plan,"map_puzzle_markers",side_effect=[first,second]):
                return plan.confirmed_map_site(client,atlas,known,[],[1670,4150],history)
        self.assertEqual(select([[1685,4121]],{},[])["id"],"100000/live-1684-4122")
        self.assertIsNone(select([[1697,4121]],{},[]))
        self.assertIsNone(select(first,{"100000/live-1681-4122":{"status":"pending_verification"}},[]))
        self.assertIsNone(select(first,{},[point("puzzle",x=1690,y=4121)]))

    def test_progress_is_not_candidate_coverage(self):
        rows={str(i):region(str(i),2) for i in range(5)}
        self.assertEqual(plan.completed_categories("100000",rows), set(plan.COUNTERS))
        self.assertFalse(plan.map_full("100000",rows))
        for v in rows.values():
            v["progress"]=plan.progress_text(["地图探索度","100.0%"])
        self.assertTrue(plan.map_full("100000",rows))
        self.assertFalse(plan.map_full("101000",rows))
        for s in ("探索度100.1%","探索度10级","地图等级10","地图等级9/100","探索度0%"):
            self.assertFalse(plan.progress_text([s])["full"])
        self.assertIsNone(plan.progress_text(["战斗等级100%"]))

    def test_real_panel_has_separate_unlabelled_percent(self):
        rows=[{"text":"狼嚎平原","score":.86,"center":[1599,107]},
              {"text":"82%","score":1,"center":[1602,157]}]
        with patch.object(exp,"words",return_value=rows):
            self.assertEqual(exp.region_progress(None,"狼嚎平原"),{"text":"探索度82%","full":False})
            self.assertIsNone(exp.region_progress(None,"丰饶谷地"))
            rows[1]["text"]="100%"
            self.assertTrue(exp.region_progress(None,"狼嚎平原")["full"])
            rows[1]["center"]=[1200,157]
            self.assertIsNone(exp.region_progress(None,"狼嚎平原"))

    def test_dual_badges_require_complete_pair_and_banner(self):
        import importlib.util
        if not importlib.util.find_spec("numpy"):
            self.skipTest("requires NumPy for visual recognition")
        import numpy
        from PIL import Image, ImageDraw
        from azur_affinity import puzzle_wheel
        fallback={"ok":False,"reason":"unrecognized_wheel_layout","elements":{}}
        frame=Image.new("RGB",(1280,720))
        pen=ImageDraw.Draw(frame)
        for x,y,color in [(627,257,(132,193,243)),(650,257,(236,127,127)),
                          (527,310,(153,128,198)),(550,310,(140,157,241)),
                          (726,310,(137,211,211)),(749,310,(205,155,119)),
                          (424,364,(164,213,96)),(447,364,(205,155,119)),
                          (627,364,(236,159,91)),(650,364,(220,204,112))]:
            pen.ellipse((x-5,y-5,x+5,y+5),fill=color)
        with patch.dict(sys.modules,{"azp.kibo_wheel":SimpleNamespace(inspect_wheel=lambda _:fallback)}):
            self.assertEqual(puzzle_wheel(frame)["elements"]["grass"],(654,519))
            fallback["reason"]="wheel_banner_not_detected"
            self.assertFalse(puzzle_wheel(frame)["ok"])
            fallback["reason"]="unrecognized_wheel_layout"
            pen.rectangle((441,358,453,370),fill="black")
            self.assertFalse(puzzle_wheel(frame)["ok"])

    def test_same_region_and_single_increment_only(self):
        self.assertTrue(plan.increment(region("a"),region("a",2),"star"))
        for after in (region("a"),region("a",2,3),region("b",2),region("a",3),{}):
            self.assertFalse(plan.increment(region("a"),after,"star"))

    def test_delayed_settlement_requires_two_same_region_reads(self):
        from azur_kibo import landing_result
        old, new = region("same",9,23), region("same",10,23)
        self.assertEqual(landing_result(old,new,new),"verified")
        self.assertEqual(landing_result(old,old,old),"observed_no_increment")
        for a,b in ((new,{}),(new,old),(region("same",11,23),)*2,
                    (region("same",10,24),)*2,(region("other",10,23),)*2):
            self.assertEqual(landing_result(old,a,b),"pending_verification")

    def test_region_audit_never_certifies_incomplete_cycle(self):
        client=Mock()
        client.wait.return_value="second"
        with patch.object(exp,"panel",return_value=("first",region("a"))), \
                patch.object(exp,"read_region_progress",return_value=region("a")), \
                patch.object(exp,"words",return_value=[]), patch.object(exp,"frame_file"):
            with self.assertRaisesRegex(RuntimeError,"Incomplete"):
                exp.audit(client,"101000",self.root)
        self.assertFalse((self.root/"regions.json").exists())

    def test_pause_both_kinds_prevent_any_start(self):
        with patch.object(exp,"catalog",side_effect=self.pts.get), patch("azur.session.connect") as connect:
            for marker in exp.stops(self.root):
                marker.parent.mkdir(parents=True,exist_ok=True)
                marker.write_text("user-paused-azur-exploration-2026-01-01", encoding="utf8")
                self.assertEqual(exp.run(args())[1],3)
                self.assertTrue(marker.is_file())
                marker.unlink()
            connect.assert_not_called()

    def test_unresolved_day_blocks_launch(self):
        atomic_json(self.root/"state/azur"/("daily-"+exp.game_day()+".json"),
                    {"home-cook-bobo/job-0":{"status":"pending"}})
        with patch.object(exp,"catalog",side_effect=self.pts.get), patch("azur.session.connect") as connect:
            result, code=exp.run(args())
            self.assertEqual(code,2)
            self.assertIn("home-cook-bobo",result["reason"])
            connect.assert_not_called()

    def test_scoped_resume_rejects_changed_pause_rare_and_global_stop(self):
        shared, local=exp.stops(self.root)
        local.parent.mkdir(parents=True)
        local.write_text("user-paused-azur-exploration-2026-01-05",encoding="utf8")
        token=exp.exploration_pause_id(local)
        self.assertTrue(token)
        exp.check_exploration_pause(self.root,token)
        self.assertTrue(local.exists())
        with self.assertRaises(InputPaused):
            exp.check_exploration_pause(self.root)
        shared.touch()
        with self.assertRaises(InputPaused):
            exp.check_exploration_pause(self.root,token)
        shared.unlink()
        os.utime(local,(100,100))
        with self.assertRaises(InputPaused):
            exp.check_exploration_pause(self.root,token)
        local.write_text("Rare Kibo candidate at test",encoding="utf8")
        self.assertIsNone(exp.exploration_pause_id(local))
        with self.assertRaises(InputPaused):
            exp.check_exploration_pause(self.root,token)

    def test_lock_must_be_same_session(self):
        before = {"id":1,"state":"locked","connection_state":0}
        with patch("gf2_locked.process_session",return_value=1), \
                patch("gf2_locked.guest_host_session",side_effect=[before,dict(before,state="unlocked"),dict(before,id=2)]):
            self.assertEqual(exp.locked_state(),before)
            for _ in range(2):
                with self.assertRaises(InputPaused):
                    exp.locked_state(before)

    def test_locked_trial_requires_both_receipts(self):
        session=exp.Expedition(self.root,args(locked_trial=True),self.pts)
        session.report["locked_start"]={"id":1}
        session.client=Mock()
        with patch.object(exp,"daily_state",return_value="idle"),patch.object(exp,"locked_state",return_value={"id":1}):
            session.record("100000",point(),{"status":"verified"})
            session.record("100000",point("puzzle"),{"status":"no_hint_at_site"})
            self.assertIsNone(session.boundary())
            session.record("100000",point("puzzle"),{"status":"verified"})
            self.assertIsNone(session.boundary())
            session.report["flight_trial"]={"airborne":True}
            self.assertEqual(session.boundary(),"trial_verified")

    def test_travel_crash_does_not_replay(self):
        session=exp.Expedition(self.root,args(),self.pts)
        session.teleport("test")
        self.assertEqual(exp.unresolved(self.root),["travel"])
        session.teleport("test",(1,2))
        self.assertFalse(exp.unresolved(self.root))

    def test_old_pause_is_not_authority_to_pass_a_later_sighting(self):
        folder=self.root/"state/azur"
        event="b"*32
        atomic_json(folder/"latest-sighting.json",{"rare_alert_id":event})
        for status in (None,"candidate","confirmed"):
            if status:
                atomic_json(folder/"rare-alerts"/(event+".json"),{"id":event,"status":status})
            self.assertEqual(exp.unresolved(self.root),["rare_review/"+event])
        with patch.object(exp,"catalog",side_effect=self.pts.get),patch("azur.session.connect") as connect:
            self.assertEqual(exp.run(args())[1],2)
            connect.assert_not_called()

    def test_chest_fresh_reward_only_and_no_replay(self):
        client=Mock()
        ledger=Journal("world",self.root)
        with patch("azur.state.frame_file"),patch.object(actions,"interaction",return_value=True), \
                patch.object(actions,"open_chest",return_value={"ok":True,"input_sent":True}) as submit:
            self.assertEqual(actions.chest(client,ledger,"chest/d/100000/11",Mock())["status"],"unknown")
            with self.assertRaises(RuntimeError):
                actions.chest(client,ledger,"chest/d/100000/11",Mock())
            self.assertEqual(submit.call_count,1)
            submit.return_value={"ok":True,"reason":"reward_verified"}
            self.assertEqual(actions.chest(client,ledger,"chest/d/101000/44",Mock())["status"],"verified")

    def test_multiple_sonar_marks_keep_the_aligned_chest(self):
        def mark(d,err,score=.93):
            return {"kind":"chest","distance_m":d,"err_x":err,"score":score}
        seen=[mark(58,-597),mark(61,-32),mark(69,-552)]
        first=actions.chest_target(seen)
        self.assertEqual(first,seen[1])
        current=mark(54,-26)
        self.assertEqual(actions.chest_target([current,mark(58,-605)],first),current)
        self.assertIsNone(actions.chest_target([mark(55,-17),mark(55,-45)],first))
        self.assertIsNone(actions.chest_target([mark(83,0),mark(7,0),mark(60,0,.52)],first))
        self.assertIsNone(actions.chest_target([mark(None,11)]))

    def test_ladder_requires_same_prompt_on_foot_before_submission(self):
        site = dict(point("challenge"),kind="祖赞卡之梯")
        def arrive(*args, **kwargs):
            kwargs["on_arrival"]()
            return "hint"

        for after in ("missing","unknown","on_foot","remounted"):
            with self.subTest(after=after):
                client, ledger = Mock(), Mock()
                client.frame.side_effect = ["grounded_mount",after,
                                            "grounded_mount" if after=="remounted" else after]
                def mode(f):
                    return "on_foot" if f in ("missing","remounted") else f
                def submit(k, before, act, **kw):
                    self.assertEqual(mode(before),"on_foot")
                    return act()[0]
                ledger.submit.side_effect = submit
                with patch.object(actions,"approach",side_effect=arrive), \
                        patch.object(actions,"panel",return_value=("panel",{})), \
                        patch.object(actions,"labels",return_value="搭建祖赞卡之梯"), \
                        patch.object(actions,"interaction",side_effect=lambda f,p:f!="missing"), \
                        patch.object(actions,"play",side_effect=ScreenTimeout("no start")), \
                        patch("azur.takeoff.mount_mode",side_effect=mode), \
                        patch("azur.flight.land_on_foot",return_value=True) as land:
                    if after=="on_foot":
                        with self.assertRaises(ScreenTimeout):
                            actions.visit(client,Mock(),site,ledger,"day")
                        client.key.assert_called_once_with("f")
                        ledger.submit.assert_called_once()
                        land.assert_called_once_with(client,above_confirmed=True)
                        continue
                    outcome=actions.visit(client,Mock(),site,ledger,"day")
                land.assert_called_once_with(client,above_confirmed=True)
                if after in ("missing","unknown"):
                    ledger.submit.assert_not_called()
                else:
                    ledger.submit.assert_called_once()
                client.key.assert_not_called()
                self.assertEqual(outcome["status"],"unobserved")

    def test_chest_chase_recovers_from_tree_then_lands(self):
        from azur import flight
        client=Mock()
        distances=iter([32,32,32,32,22,13,5])
        def marks(*_,**kw):
            return [{"kind":"chest","score":.95,"err_x":-8,"distance_m":next(distances),"y":530}]
        with patch.dict(sys.modules,{"azp.screen_semantics":SimpleNamespace(detect_floating_markers=marks)}), \
                patch.object(actions,"interaction",side_effect=[False]*7+[True]), \
                patch.object(actions,"safe",return_value=True),patch("azur_cloud.output"),patch("time.sleep"), \
                patch.object(actions,"observed_hud",return_value={"is_flying":True}), \
                patch.object(flight,"takeoff",return_value=True) as up, \
                patch.object(flight,"climb",return_value=True) as rise, \
                patch.object(flight,"land_on_foot",return_value=True) as land:
            self.assertTrue(actions.chase(client,"chest"))
            up.assert_called_once()
            rise.assert_called_once()
            land.assert_called_once()
            client.key.assert_not_called()

    def test_chest_detour_stops_if_scene_changes(self):
        client=Mock()
        with patch("azur.takeoff.mount_mode",return_value="on_foot"),patch("time.sleep"), \
                patch.object(actions,"safe",side_effect=[True,True,False]):
            self.assertFalse(actions.sidestep(client,{"err_x":-20},0))
        client.backend.hold_keys.assert_called_once_with(["a"],1.05,gw=client.window)
        client.key.assert_not_called()

    def test_live_puzzle_requires_repeatable_glyph_and_separate_identity(self):
        import numpy as np
        client=Mock()
        atlas=SimpleNamespace(map={"Id":"100000"})
        loc=(2420,2120)
        mini=(np.array(loc),23,np.eye(3)[:2])
        with patch.object(actions,"safe",return_value=True),patch.object(actions,"kibo_hint",return_value=True), \
                patch("azur_navigation.minimap_position",return_value=mini), \
                patch("azur_navigation.nearest_symbol",return_value=(2422,2122)) as symbol:
            live=actions.nearby_puzzle(client,atlas,loc,[],{})
            self.assertEqual(live["id"],"100000/live-2422-2122")
            self.assertIsNone(actions.nearby_puzzle(client,atlas,loc,[point("puzzle",x=2450,y=2122)],{}))
            self.assertIsNone(actions.nearby_puzzle(client,atlas,loc,[],{"100000/live-2420-2119":{}}))
            symbol.side_effect=[(2422,2122),(2430,2120)]
            self.assertIsNone(actions.nearby_puzzle(client,atlas,loc,[],{}))

    def test_daily_yield_and_wait(self):
        t=dt.datetime(2026,12,16,4,55,tzinfo=TZ)
        self.assertEqual(schedule.daily_state(self.root,t),"due")
        path=self.root/"state/scheduled-daily/2026-12-16.json"
        data={"game_day":"2026-12-16","selected":"azur"}
        atomic_json(path,data)
        self.assertEqual(schedule.daily_state(self.root,t),"wait")
        data["results"]={k:{"reported":True,"evidence":{}} for k in ("arknights","gf2","endfield","azur")}
        atomic_json(path,data)
        self.assertEqual(schedule.daily_state(self.root,t),"blocked")
        data["results"]["azur"]["evidence"]["exit_verified"]=True
        atomic_json(path,data)
        self.assertEqual(schedule.daily_state(self.root,t),"done")

    def test_waiter_never_resumes_after_stop_or_new_run(self):
        folder=self.root/"state/azur"
        atomic_json(folder/"exploration.json",{"run":"run","status":"yielded"})
        path=folder/"explore/handoff.json"
        atomic_json(path,{"ticket":"t","run":"run","day":exp.game_day(),"status":"waiting"})
        (self.root/"STOP").touch()
        with patch("time.sleep"),patch("subprocess.call") as call:
            self.assertEqual(schedule.wait_for_daily("wrong"),2)
            self.assertEqual(schedule.wait_for_daily("t"),3)
            call.assert_not_called()

    def test_reconnect_is_bounded_without_unresolved_input(self):
        def abort(_):
            raise exp.CloudDisconnected("1020")
        with patch.object(exp,"catalog",side_effect=self.pts.get),patch.object(exp,"daily_state",return_value="idle"), \
                patch("azur.session.connect") as connect,patch.object(exp.Expedition,"explore",abort):
            connect.return_value.__enter__.return_value.explore_cold_start=True
            self.assertEqual(exp.run(args())[1],2)
            self.assertEqual(connect.call_count,2)

    def test_review_is_opt_in_bound_and_bounded(self):
        client=Mock()
        client.window=SimpleNamespace(pid=5,hwnd=11)
        img=Mock()
        img.tobytes.return_value=b"non-identifying crop"
        with patch.dict(os.environ, {"AZUR_EXPLORE_REVIEW":"codex"}), \
                patch.object(review,"executable",return_value="test"),patch.object(review,"crop",return_value=img), \
                patch.object(review,"classify",return_value="fire") as classifier:
            self.assertEqual(review.advise(client,self.root,point("puzzle"),["fire"],lambda _:True),"fire")
            self.assertIsNone(review.advise(client,self.root,point("puzzle"),["fire"],lambda _:True))
            self.assertEqual(classifier.call_count,1)

    def test_solver_math(self):
        self.assertEqual(games.pipe_turns([[1,8]]),[1,0])
        self.assertIsNone(games.pipe_turns([[1,1,1]]))
        self.assertEqual(games.flame_taps([[0,0],[0,1]]),[0])
        self.assertEqual(len(games.tile_path({(0,0),(0,1),(1,1)},(0,0))),3)
        self.assertIsNone(games.tile_path({(0,0),(2,2)},(0,0)))

    def test_excluded_inputs(self):
        for text in ("消耗原初之流","提交材料","复活","充值时长","购买","兑换","完成星结契约"):
            self.assertRegex(text,games.DANGER)

    def test_freeze_applies_only_after_dispatch(self):
        from azur.session import ExplorationFrames
        from PIL import Image
        frame = Image.new("L",(320,180),20)
        frames = ExplorationFrames()
        with self.assertRaises(InputPaused):
            frames.observe(frame)
        frame.putpixel((10,10),250)
        frames.observe(frame)
        with patch("time.monotonic",return_value=10):
            frames.observe(frame)
            frames.submitted()
        with patch("time.monotonic",return_value=16):
            with self.assertRaisesRegex(InputPaused,"unchanged"):
                frames.observe(frame)
            frame.putpixel((200,90),190)
            frames.observe(frame)
            self.assertIsNone(frames.sent)

    def test_lock_overlay_has_vertical_bands_and_horizontal_pointer(self):
        import importlib.util
        if not importlib.util.find_spec("cv2"):
            self.skipTest("OpenCV unavailable")
        from PIL import Image, ImageDraw
        from azur.explore_timing import lock_parts
        image = Image.new("RGB",(1920,1080))
        draw = ImageDraw.Draw(image)
        draw.rectangle((1312,330,1330,410),fill="white")
        draw.rectangle((1231,360,1274,375),fill="white")
        bands,key=lock_parts(image)
        self.assertEqual(bands,[(1321,330,81)])
        self.assertEqual(key,368)
        draw.rectangle((1231,560,1274,575),fill="white")
        self.assertIsNone(lock_parts(image)[1])

    def test_no_retry_after_pending_travel_even_after_1020(self):
        def abort(session):
            session.teleport("test")
            raise exp.CloudDisconnected("1020")
        with patch.object(exp,"catalog",side_effect=self.pts.get),patch.object(exp,"daily_state",return_value="idle"), \
                patch("azur.session.connect") as connect,patch.object(exp.Expedition,"explore",abort):
            connect.return_value.__enter__.return_value.explore_cold_start=True
            self.assertEqual(exp.run(args())[1],2)
            self.assertEqual(connect.call_count,1)

    def test_lost_window_invalidates_model_answer(self):
        client=Mock()
        client.window=SimpleNamespace(pid=1,hwnd=2)
        def answer(*_):
            client.window.hwnd=3
            return "fire"
        img=Mock()
        img.tobytes.return_value=b"crop"
        with patch.dict(os.environ,{"AZUR_EXPLORE_REVIEW":"codex"}), \
                patch.object(review,"executable",return_value="test"),patch.object(review,"crop",return_value=img), \
                patch.object(review,"classify",side_effect=answer):
            self.assertIsNone(review.advise(client,self.root,point("puzzle"),["fire"],lambda _:True))

    def test_scan_and_resume_are_independent_of_site_completion(self):
        session=exp.Expedition(self.root,args(),self.pts)
        session.ledger=Journal("world",self.root)
        session.client=Mock()
        seen=[]
        def fake_visit(client,atlas,p,ledger,day):
            seen.append(p["id"])
            return {"status":"unobserved","reason":"no_hint_at_site"}
        def audit(client,m,folder):
            return {str(i):region(str(i)) for i in range(plan.REGIONS[m])}
        def scan(atlas):
            session.report["maps"][atlas.map["Id"]]["scan_complete"]=True
        def atlas(_,m):
            return SimpleNamespace(map={"Id":m,"Teleports":[]})
        with patch.object(exp,"Atlas",side_effect=atlas),patch.object(exp,"map_fit",return_value=None), \
                patch.object(exp,"open_map"),patch.object(exp,"field"),patch.object(exp,"audit",side_effect=audit), \
                patch.object(exp,"position",return_value=((20,22),10)),patch.object(session,"enter"), \
                patch.object(session,"sweep",side_effect=scan),patch.object(exp,"daily_state",return_value="idle"), \
                patch.object(games,"safe",return_value=True),patch.object(actions,"visit",side_effect=fake_visit), \
                patch("azur.handoff.close_bound_window",return_value={"status":"closed"}):
            self.assertEqual(session.explore(),"partial")
            self.assertCountEqual(seen,["100000/11","101000/11"])
            self.assertEqual(session.explore(),"partial")
            self.assertEqual(len(seen),2)

    def test_waiter_consumes_ticket_once(self):
        folder=self.root/"state/azur"
        atomic_json(folder/"exploration.json",{"run":"run","status":"yielded"})
        path=folder/"explore/handoff.json"
        atomic_json(path,{"ticket":"t","run":"run","day":exp.game_day(),"status":"waiting"})
        with patch("time.sleep"),patch("subprocess.call",return_value=0) as call, \
                patch("scheduled_daily.inventories",return_value=[]),patch.object(schedule,"daily_state",return_value="done"):
            self.assertEqual(schedule.wait_for_daily("t"),0)
            self.assertEqual(schedule.wait_for_daily("t"),2)
            self.assertEqual(call.call_count,1)

    def test_stale_review_never_submits_cost(self):
        img = Mock()
        img.tobytes.return_value=b"safe"
        with patch("azur_cloud.words",return_value=[{"text":"UID1234567"}]):
            self.assertIsNone(review.crop(img))
        with patch("subprocess.run",return_value=SimpleNamespace(returncode=0)), \
                patch.object(review,"read",return_value={"decision":"buy","confident":True}):
            self.assertIsNone(review.classify("test",img,{"fire"},"puzzle"))

    def test_waiting_ignores_unlocked_until_idle_and_stops_on_pause(self):
        import exploration_wait as wait
        state = {"state":"locked", "id":2}
        def pause(_):
            (self.root/"STOP").touch()
        with patch.object(exp,"locked_state",return_value=state),patch("scheduled_daily.inventories",return_value=[{"game":"azur"}]), \
                patch.object(wait,"daily_state",return_value="idle"),patch("time.sleep",side_effect=pause), \
                patch("subprocess.call") as launch:
            self.assertEqual(wait.wait_for_lock(),3)
            launch.assert_not_called()
        self.assertEqual(read(self.root/"state/azur/explore/awaiting-lock.json",{})["status"],"paused")

    def test_waiter_rechecks_lock_and_does_not_promote_false_success(self):
        import exploration_wait as wait
        state = {"state":"locked","id":3}
        for receipt in ({},{"chest":1},{"puzzle":1,"chest":1}):
            def finish(cmd,**kw):
                if "--locked-trial" in cmd:
                    atomic_json(self.root/"state/azur/exploration.json",dict(
                        run="run"+str(len(receipt)),status="trial_verified",cold_start=True,
                        locked_start=state,locked_end=state,flight_trial={"airborne":True},verified=receipt))
                return 0
            with patch.object(exp,"locked_state",return_value=state),patch("scheduled_daily.inventories",return_value=[]), \
                    patch.object(wait,"daily_state",return_value="idle"),patch("subprocess.call",side_effect=finish) as launch:
                self.assertEqual(wait.wait_for_lock(),0 if len(receipt)==2 else 2)
                self.assertEqual(launch.call_count,2 if len(receipt)==2 else 1)

    def test_review_rejects_unrecognised_commands(self):
        with patch.dict(os.environ,{"AZUR_EXPLORE_REVIEW":"off"}),patch("subprocess.run") as command:
            self.assertIsNone(review.advise(Mock(),self.root,point(),[],lambda _: True))
            command.assert_not_called()
