import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import azur_workflow
from azur import DAILY, WORLD
from azur.seeds import offers, seed_name, validate_quote
from azur.session import Sighting, Watch, connect
from azur.state import Journal, status, stops
from azur.world import explore, reach_scan_waypoint, visit
from azur.daily_tasks import free_gift


class AzurWorkflowTest(unittest.TestCase):
    def test_refill_preview_distinguishes_game_days_and_purchase_from_refill(self):
        from scheduled_review import cloud_review
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, MAA_RUNTIME_ROOT=tmp), \
             patch.object(azur_workflow,"game_day",return_value="2026-12-22"):
            old=Journal("daily-2026-12-14")
            old.save("home-refill-seeds",status="pending")
            original=old.path.read_bytes()
            today=Journal("daily-2026-12-22")
            today.save("home-shop",status="verified")
            for state in ("not_recorded","pending","unknown","verified"):
                if state!="not_recorded":
                    today.save("home-refill-seeds",status=state)
                report,_=azur_workflow.main(["daily","--stage","home-refill-seeds"])
                review=report["refill_review"]
                self.assertEqual(review,cloud_review(Path(tmp),"azur","2026-12-22")["refill_review"])
                self.assertEqual((review["shop"],review["refill"]),("verified",state))
                self.assertEqual(review["unresolved_today"],["home-refill-seeds"] if state in ("pending","unknown") else [])
                self.assertFalse(report["input_sent"])
            self.assertEqual(old.path.read_bytes(),original)

    def test_default_daily_work_orders_final_reward_checks_after_every_job(self):
        order = []
        def step(name):
            def run(*args):
                order.append(name)
                return {"status":"verified"}
            return run
        with patch.object(azur_workflow,"Journal",return_value=Mock(rows={})), \
             patch("azur.weapons.run_weapon",side_effect=step("weapon-dungeon")), \
             patch("azur.daily_tasks.harvest",side_effect=step("harvest")), \
             patch("azur.home_crops.crop_harvest",side_effect=step("home-crop-harvest")), \
             patch("azur.home_production.produce_order",side_effect=lambda c,j,p:step(p.key)()), \
             patch("azur.daily_tasks.free_gift",side_effect=step("free-gift")), \
             patch("azur.seeds.buy_seeds",side_effect=step("home-shop")), \
             patch("azur.home_crops.refill_seeds",side_effect=step("home-refill-seeds")), \
             patch("azur.seed_priority.prioritize_seeds",side_effect=step("home-seed-priority")), \
             patch("azur.daily_return.finish",side_effect=step("return-morphole")), \
             patch("azur.travelogue.travelogue",side_effect=step("travelogue")), \
             patch("azur.home_food.cook_bobo",side_effect=step("home-cook-bobo")), \
             patch("azur.home_food.fill_bobo_trough",side_effect=step("home-feed-bobo")), \
             patch("azur.daily_tasks.activity",side_effect=lambda c,j,k,**kwargs:step(k)()):
            out = azur_workflow.run_daily(Mock(), DAILY)
        self.assertEqual(order,["weapon-dungeon","harvest","home-crop-harvest","home-mill","home-workshop","free-gift","home-shop","home-refill-seeds",
                                "home-seed-priority","home-feed-bobo","daily-activity",
                                "weekly-activity","travelogue","return-morphole"])
        self.assertEqual(list(out),order)
        self.assertEqual(azur_workflow.main(["plan"])[0]["daily"], order)
        self.assertEqual(azur_workflow.main(["daily","--stage","home-cook-bobo"])[0]["stages"],["home-cook-bobo"])
        self.assertEqual(azur_workflow.main(["daily"])[0]["stages"],order)
        self.assertEqual(azur_workflow.main(["daily","--stage","weekly-activity"])[0]["stages"],["weekly-activity"])

    def test_reward_checks_continue_only_after_safe_failure(self):
        for pending in (False,True):
            ledger=Mock(rows={})
            def fail(*args):
                if pending:
                    ledger.rows["seed/example"]={"status":"pending"}
                raise RuntimeError("unavailable shop")
            with self.subTest(pending=pending), patch.object(azur_workflow,"Journal",return_value=ledger), \
                 patch("azur.daily_tasks.daily_field",return_value=True), \
                 patch("azur.seeds.buy_seeds",side_effect=fail), \
                 patch("azur.daily_tasks.activity",return_value={"status":"nothing_available"}) as activity:
                result=azur_workflow.run_daily(Mock(),("home-shop","daily-activity","weekly-activity"))
            self.assertEqual(result["home-shop"]["status"],"blocked")
            self.assertEqual(activity.call_count,0 if pending else 2)
            self.assertEqual(result["weekly-activity"]["status"],"skipped" if pending else "nothing_available")

    def test_fixed_activity_recovery_preserves_seed_receipt_and_never_runs_other_jobs(self):
        pending = {"status": "pending", "evidence": "original", "time": "original"}
        ledger = Mock(rows={"home-refill-seeds": pending.copy()})
        stages = ("home-refill-seeds", "home-cook-bobo", *azur_workflow.ACTIVITY_REWARDS,
                  "travelogue", "return-morphole")
        with patch.object(azur_workflow, "Journal", return_value=ledger), \
             patch("azur.daily_tasks.activity_recovery_ready", return_value=True) as gate, \
             patch("azur.daily_tasks.activity", return_value={"status": "verified"}) as activity, \
             patch("azur.home_crops.refill_seeds") as refill, \
             patch("azur.home_food.cook_bobo") as cook:
            results = azur_workflow.run_daily(Mock(), stages)
        self.assertEqual(ledger.rows, {"home-refill-seeds": pending})
        self.assertEqual([call.args[2] for call in activity.call_args_list],
                         list(azur_workflow.ACTIVITY_REWARDS))
        self.assertEqual(gate.call_count, 2)
        for name in ("home-refill-seeds", "home-cook-bobo", "travelogue", "return-morphole"):
            self.assertEqual(results[name]["status"], "skipped")
        refill.assert_not_called()
        cook.assert_not_called()

    def test_same_reward_or_unrelated_unknown_blocks_activity_recovery(self):
        for key in ("daily-activity", "weekly-activity", "home-shop", "weapon-dungeon"):
            ledger = Mock(rows={"home-refill-seeds": {"status": "pending"},
                                key: {"status": "unknown"}})
            with self.subTest(key=key), patch.object(azur_workflow, "Journal", return_value=ledger), \
                 patch("azur.daily_tasks.activity_recovery_ready") as gate, \
                 patch("azur.daily_tasks.activity") as activity:
                results = azur_workflow.run_daily(Mock(), azur_workflow.ACTIVITY_REWARDS,
                                                activity_only=True)
            gate.assert_not_called()
            activity.assert_not_called()
            self.assertTrue(all(row["status"] == "skipped" for row in results.values()))

    def test_ambiguity_or_different_recent_surface_blocks_recovery_without_input(self):
        from azur.daily_tasks import activity_recovery_ready
        for first, second in ((None, None), ("day", "field"), ("week", None)):
            client = Mock()
            with self.subTest(first=first, second=second), \
                 patch("azur.daily_tasks.activity_recovery_surface", side_effect=(first, second)):
                self.assertFalse(activity_recovery_ready(client))
            client.key.assert_not_called()
            client.click.assert_not_called()

        with patch.object(azur_workflow, "Journal", return_value=Mock(rows={})), \
             patch("azur.daily_tasks.activity_recovery_ready", return_value=False), \
             patch("azur.daily_tasks.activity") as activity, \
             patch("azur.daily_tasks.stow_companion_for_daily") as stow:
            startup = {}
            results = azur_workflow.run_daily(Mock(), azur_workflow.ACTIVITY_REWARDS,
                                            activity_only=True, startup=startup)
        activity.assert_not_called()
        stow.assert_not_called()
        self.assertEqual(startup["stow_companion"]["reason"], "activity_only")
        self.assertEqual(results["daily-activity"]["status"], "blocked")
        self.assertEqual(results["weekly-activity"]["status"], "skipped")

    def test_seed_warehouse_over_safe_home_hud_must_not_authorize_rewards(self):
        from azur.daily_tasks import activity_recovery_surface
        with patch("azur.daily_tasks.observed_hud", return_value={"in_world_hud": True}), \
             patch("azur.daily_tasks.close_receipt_point", return_value=None), \
             patch("azur.daily_tasks.point", return_value=None), \
             patch("azur.home_crops.warehouse", return_value=True), \
             patch("azur.daily_tasks.daily_field", return_value=True) as field:
            self.assertIsNone(activity_recovery_surface(Mock()))
            field.assert_not_called()

    def test_activity_pending_after_click_blocks_other_tab(self):
        ledger = Mock(rows={"home-refill-seeds": {"status": "pending"}})
        def fail(*args):
            ledger.rows["daily-activity"] = {"status": "pending", "evidence": "new"}
            raise RuntimeError("lost reward screen after click")
        with patch.object(azur_workflow, "Journal", return_value=ledger), \
             patch("azur.daily_tasks.activity_recovery_ready", return_value=True), \
             patch("azur.daily_tasks.activity", side_effect=fail) as activity:
            results = azur_workflow.run_daily(Mock(), azur_workflow.ACTIVITY_REWARDS,
                                            activity_only=True)
        self.assertEqual(activity.call_count, 1)
        self.assertEqual(results["daily-activity"]["status"], "partial")
        self.assertEqual(results["weekly-activity"]["status"], "skipped")

    def test_activity_only_preview_has_fixed_scope_and_rejects_other_actions(self):
        result, code = azur_workflow.main(["daily", "--activity-only-recovery"])
        self.assertEqual(code, 0)
        self.assertEqual(tuple(result["stages"]), azur_workflow.ACTIVITY_REWARDS)
        self.assertFalse(result["input_sent"])
        for args in (["--start"], ["--close-on-finish"], ["--stage", "harvest"]):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                azur_workflow.main(["daily", "--activity-only-recovery", *args])

    def test_activity_chest_audit_separates_claimed_locked_and_unknown(self):
        from azur.daily_tasks import activity_chest_review
        centers=[100,300,500,700,900]
        layout={"ChestCenters":centers,"ChestAlertSearch":{"X":100,"Y":100,"Width":40,"Height":25},
                "ChestAlertOffset":{"X":0,"Y":0}}
        def point(_, group, name, box):
            if name=="chest-alert-week" and box[0]==100:
                return (111,110)
            if name=="chest-open-week" and box[0] in (243,643,843):
                return (box[0]+57,972)
            if name=="chest-locked" and box[0] in (443,843):
                return (box[0]+57,972)
        with patch("azur.daily_tasks.point",side_effect=point),patch("azur.daily_tasks.red_badge",return_value=True):
            states, ready=activity_chest_review(Mock(),"week",layout)
        self.assertEqual(list(states.values()),["claimable","claimed","locked","claimed","unknown"])
        self.assertEqual(ready,{"chest-0":(111,110)})

    def test_crop_refill_requires_exact_panel_unique_control_and_no_purchase(self):
        from azur.home_crops import refill_view, refill_confirm
        frame=Mock()
        with patch("azur.home_crops.panel",return_value=False),patch("azur.home_crops.text",
                return_value={"一键补充":[(50,50)]}):
            self.assertEqual(refill_view(frame)["state"],"unknown")
        with patch("azur.home_crops.panel",return_value=True),patch("azur.home_crops.text",
                return_value={"一键补充作物种子":[(100,80)]}):
            self.assertEqual(refill_view(frame),{"state":"ready","target":(100,80)})
        with patch("azur.home_crops.panel",return_value=True),patch("azur.home_crops.text",
                return_value={"一键补充":[(100,80)],"购买种子":[(40,50)]}):
            self.assertEqual(refill_view(frame)["state"],"unknown")
            self.assertIsNone(refill_confirm(frame))
        with patch("azur.home_crops.text",return_value={"确认补充种子":[(50,30)],
                "取消":[(60,90)],"确定":[(120,90)]}):
            self.assertEqual(refill_confirm(frame),(120,90))

    def test_warehouse_refill_deltas_ignore_normal_sowing_and_guard_item_identity(self):
        from azur.home_crops import warehouse_increases
        before,after=Mock(),Mock()
        old={(0,0):220,(1,4):12,(1,5):67}
        newer={(0,0):215,(1,4):259,(1,5):300}
        with patch("azur.home_crops.warehouse",return_value=True), \
             patch("azur.home_crops.warehouse_counts",return_value=newer), \
             patch("azur.home_crops.matching_slot_icon",side_effect=lambda b,a,slot:slot!=(1,5)):
            self.assertEqual(warehouse_increases(before,after,old),{"2:5":[12,259]})

    def test_grounded_mount_takes_off_once_without_mount_toggle(self):
        from types import SimpleNamespace
        from azur_navigation import rise
        mode = Mock(side_effect=lambda frame,hud:"flying" if frame=="air" else "unknown")
        client=Mock()
        client.backend.hold_keys.return_value=True
        client.wait.side_effect=lambda predicate,**kw: "air" if predicate("air") else None
        with patch.dict(sys.modules,azp=SimpleNamespace(flight=SimpleNamespace(detect_mount_state=mode))), \
             patch("azur_navigation.observed_hud",return_value={}), \
             patch("azur_navigation.grounded_mount",return_value=True):
            self.assertTrue(rise(client,"ground"))
            client.key.assert_not_called()
            client.backend.hold_keys.assert_called_once_with(["space"],1.0,gw=client.window)

    def test_blank_preset_can_be_on_a_different_scroll_page(self):
        import importlib.util
        if not all(importlib.util.find_spec(lib) for lib in ("cv2", "numpy")):
            self.skipTest("requires OpenCV and NumPy")
        import numpy as np
        from azur_flight_trial import roster_list_proof
        rng = np.random.default_rng(8)
        selected = np.zeros((720, 1280, 3), dtype=np.uint8)
        reference = selected.copy()
        for columns, radius, companions in (((103, 258, 414), 14, False), ((169, 324, 480), 12, True)):
            shape = (2*radius+1, 2*radius+1, 3)
            blank = rng.integers(0, 256, shape, dtype=np.uint8)
            for x in columns:
                crop = np.s_[256-radius:257+radius, x-radius:x+radius+1]
                reference[crop] = blank
                selected[crop] = blank if companions else rng.integers(0, 256, shape, dtype=np.uint8)
        def verified():
            return roster_list_proof(selected, 200, 200, reference_rgb=reference, allow_third=True)["ok"]
        self.assertTrue(verified())
        selected[244:269, 157:182] = 0
        self.assertFalse(verified())

    def test_scan_waypoint_uses_world_metres_and_confirms_on_big_map(self):
        from azur_flight_scan import SCENES
        with patch("azur.world.approach", return_value="arrived") as walk, \
                patch("azur.world.position", side_effect=[([19, 20], 50), ([12, 20], 61)]), \
                patch("azur.world.field"):
            result = reach_scan_waypoint(Mock(), Mock(map={"Id":"101000"}), {"x": 10, "y": 20},
                                         SCENES["101000"], Mock())
            self.assertEqual(result, "arrived")
            self.assertEqual(walk.call_count, 2)
            self.assertAlmostEqual(walk.call_args.kwargs["position_radius_px"], 2*8192/2500)

    def test_preview_and_status_never_connect_or_create_state(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, MAA_RUNTIME_ROOT=tmp):
            for action, stages in (("daily", DAILY), ("world", WORLD)):
                for stage in stages:
                    report, code = azur_workflow.main([action, "--stage", stage])
                    self.assertEqual((code, report["input_sent"], report["stages"]), (0, False, [stage]))
            self.assertFalse(azur_workflow.main(["status"])[0]["stopped"])
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_old_stop_precedes_any_live_import(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, MAA_RUNTIME_ROOT=tmp):
            marker = stops(Path(tmp))[1]
            marker.parent.mkdir(parents=True)
            marker.write_text("existing pause")
            with self.assertRaisesRegex(RuntimeError, "STOP"), connect(True):
                self.fail("connected")
            self.assertEqual(marker.read_text(), "existing pause")

    def test_daily_opt_in_never_clears_the_exploration_stop(self):
        from azur_cloud import InputPaused, check_input_pause
        with tempfile.TemporaryDirectory() as tmp:
            shared, marker = stops(Path(tmp))
            marker.parent.mkdir(parents=True)
            scoped = "user-paused-azur-exploration-2026-12-01\n"
            marker.write_text(scoped)
            check_input_pause(shared, marker, allow_daily_under_exploration_pause=True)
            self.assertEqual(marker.read_text(), scoped)
            with self.assertRaisesRegex(InputPaused, "azur_STOP"):
                check_input_pause(shared, marker)
            with self.assertRaisesRegex(ValueError, "Only the daily"), connect(True, allow_daily_under_exploration_pause=True):
                self.fail("world bypassed pause")
            with self.assertRaisesRegex(InputPaused, "operator_takeover"):
                check_input_pause(shared, marker, Mock(is_interrupted=Mock(return_value=True)),
                                  allow_daily_under_exploration_pause=True)
            shared.touch()
            with self.assertRaisesRegex(InputPaused, "shared_STOP"):
                check_input_pause(shared, marker, allow_daily_under_exploration_pause=True)
            shared.unlink()
            for reason in ("Rare Kibo candidate at 2026-12-01", "user stopped all game input", ""):
                marker.write_text(reason)
                with self.assertRaisesRegex(InputPaused, "azur_STOP"):
                    check_input_pause(shared, marker, allow_daily_under_exploration_pause=True)

    def test_airborne_preflight_checks_landing_before_opening_formation(self):
        from azur.rare import verify_pair
        with patch("azur.rare.field"), patch("azur.rare.observed_hud") as hud, \
                patch("azur.rare.position", return_value=([10, 20], 25)), \
                patch("azur.rare.patrol_travel", return_value={"position": [40, 55]}) as travel:
            hud.side_effect = [{"is_flying": True, "in_combat": False, "hazard_vignette": False},
                               {"is_flying": True, "in_combat": True, "hazard_vignette": False}]
            client, atlas = Mock(), Mock()
            atlas.map = {"Id":"101000"}
            with self.assertRaisesRegex(RuntimeError, "Safe ground"):
                verify_pair(client, atlas)
            travel.assert_called_once_with(client, atlas, [10, 20])
            client.key.assert_not_called()

    def test_real_cloud_badges_do_not_infer_a_leader_while_all_are_dim(self):
        from azur.rare import badge_leader, parse_max_hp
        self.assertIsNone(badge_leader((70.38, 66.86, 78.91)))
        self.assertEqual(badge_leader((52.88, 159.20, 150.90)), 1)
        self.assertEqual(badge_leader((136.49, 63.52, 158.14)), 2)
        self.assertEqual(badge_leader((126, 62, 0)), 2)
        self.assertEqual(parse_max_hp("234542345"), 2345)
        self.assertEqual(parse_max_hp("1500/2345"), 2345)
        self.assertEqual(parse_max_hp("2345123号5", (2345, 3210)), 2345)
        self.assertIsNone(parse_max_hp("2345123号5"))
        self.assertIsNone(parse_max_hp("234512335", (2345, 3210)))
        self.assertIsNone(parse_max_hp("2345"))
        self.assertIsNone(parse_max_hp("3000/2345"))

    def test_interrupted_purchase_survives_restart(self):
        with tempfile.TemporaryDirectory() as tmp, patch("azur.state.frame_file"):
            ledger = Journal("daily-example", Path(tmp))
            with self.assertRaises(OSError):
                ledger.submit("seed/item", object(), Mock(side_effect=OSError("lost window")))
            again = Journal("daily-example", Path(tmp))
            with self.assertRaisesRegex(RuntimeError, "Unresolved"):
                again.submit("seed/item", None, Mock())

    def test_sighting_blocks_during_menu_and_records_same_frame_position(self):
        import types
        # Keep the orchestration test runnable in standard-library-only environments.
        array = types.SimpleNamespace(asarray=lambda im: im)
        frame = Mock()
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, numpy=array), \
                patch("azur.session.world", return_value=True), \
                patch("azur.session.frame_file") as save, patch("azur_navigation.minimap_position") as locate:
            root = Path(tmp)
            detector = Mock()
            detector.find.return_value = {"source": "field_exclamation", "bbox": [1, 2, 3, 4]}
            watch = Watch(root, detector)
            atlas = Mock()
            atlas.map = {"Id": "101000"}
            watch.fix(atlas, (40, 50))
            xy = Mock()
            xy.tolist.return_value = [41, 52]
            locate.return_value = (xy, 12, None)
            actions = []
            def menu(im):
                folder = Path(status(root)["latest_sighting"]["evidence"])
                self.assertTrue(stops(root)[1].is_file())
                save.assert_called_once_with(frame, folder / "hit.png")
                self.assertEqual(status(root)["latest_sighting"]["screenshot"], str(folder / "hit.png"))
                with self.assertRaises(Sighting):
                    watch.observe(im, lambda: self.fail(), lambda _: self.fail())
                actions.append("menu")
                return False
            with self.assertRaises(Sighting):
                watch.observe(frame, lambda: actions.append("release"), menu)
            self.assertEqual(actions, ["release", "menu"])
            event = status(root)["latest_sighting"]
            self.assertEqual(event["player_at_sighting"]["atlas_xy"], [41, 52])
            self.assertEqual(event["last_player_fix"]["atlas_xy"], [40, 50])
            self.assertFalse(event["menu_confirmed"])
            save.assert_called_once()

    def test_patrol_does_not_save_a_normal_frame_or_an_icon_on_an_unconfirmed_screen(self):
        import types
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, numpy=types.SimpleNamespace(asarray=lambda im: im)), \
                patch("azur.session.world", return_value=False), patch("azur.session.frame_file") as save:
            detector = Mock()
            detector.find.side_effect = [None, {"source": "field_exclamation"}]
            watch = Watch(Path(tmp), detector)
            release, menu = Mock(), Mock()
            watch.observe(Mock(), release, menu)
            release.assert_not_called()
            with self.assertRaises(Sighting):
                watch.observe(Mock(), release, menu)
            release.assert_called_once()
            menu.assert_not_called()
            save.assert_not_called()

    def test_close_after_share_only_targets_the_same_latest_sighting_once(self):
        from azur.handoff import close_after_share
        from runner import atomic_json
        with tempfile.TemporaryDirectory() as tmp, patch("azur.handoff._close", return_value={"status": "closed"}) as close:
            root = Path(tmp)
            event_id = "a"*32
            folder = root / "evidence/azur/sightings" / event_id
            folder.mkdir(parents=True)
            image = folder / "hit.png"
            image.touch()
            atomic_json(root / "state/azur/latest-sighting.json",
                        {"id": event_id, "screenshot": str(image), "time": "stamp", "window": {"hwnd": 101}})
            self.assertEqual(close_after_share(root, event_id)["status"], "preview")
            with self.assertRaises(RuntimeError):
                close_after_share(root, "b"*32, True)
            stop = stops(root)[1]
            stop.parent.mkdir(parents=True)
            stop.write_text("Rare Kibo candidate at stamp\n", encoding="utf-8")
            close.assert_not_called()
            for _ in range(2):
                self.assertEqual(close_after_share(root, event_id, True)["status"], "closed")
            close.assert_called_once()

    def test_seed_offers_pair_rows_and_reject_non_seed_details(self):
        rows = [("金麦种子*10", (359, 282)), ("本日限购：25", (358, 409)), ("10", (361, 458)),
                ("新月薯种子*10", (538, 282)), ("本日限购：15", (538, 409)), ("40", (540, 458)),
                ("种子礼盒", (715, 282)), ("本日限购：8", (714, 409)), ("50", (718, 458)),
                ("果树种子", (359, 517)), ("50000", (359, 691))]
        a, b = offers(rows)
        self.assertEqual([(x["name"], x["stock"], x["price"]) for x in (a, b)],
                         [("金麦种子", 25, 10), ("新月薯种子", 15, 40)])
        self.assertIsNone(seed_name("种子兑换券"))
        q = {"name": "金麦种子", "quantity": 2, "cost": 20, "balance": 24, "button": (40, 30)}
        self.assertTrue(validate_quote(q, a, 2))
        for field, value in (("quantity", 3), ("name", "新月薯种子"), ("cost", 2), ("balance", 19),
                             ("button", None)):
            self.assertFalse(validate_quote({**q, field: value}, a, 2))

    def test_paid_gift_slot_never_clicked(self):
        frame = object()
        client = Mock()
        client.wait.side_effect = lambda predicate, **kw: frame if predicate(frame) else self.fail()
        def point(_im, group, key, roi=None):
            return (900, 180) if key in ("title", "close", "featured-tab-selected", "limited-tab",
                                         "selected-marker", "price-yuan") else None
        with tempfile.TemporaryDirectory() as tmp, patch("azur.daily_tasks.enter", return_value=frame), \
                patch("azur.daily_tasks.point", side_effect=point), patch("azur.daily_tasks.exit_to_field"):
            result = free_gift(client, Journal("day", Path(tmp)))
        self.assertEqual(result["status"], "nothing_available")
        client.click.assert_not_called()

    def test_explicit_world_run_returns_pause_without_scheduling_other_tasks(self):
        from contextlib import nullcontext
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, MAA_RUNTIME_ROOT=tmp), \
                patch("azur.session.connect", return_value=nullcontext(Mock())), \
                patch("azur.world.explore", side_effect=Sighting("candidate")) as stage, \
                patch("azur.handoff.close_finished_patrol") as close:
            result, code = azur_workflow.main(["world", "--stage", "rare", "--close-on-finish", "--execute"])
        self.assertEqual((code, result["status"]), (3, "paused"))
        self.assertEqual(stage.call_count, 1)
        close.assert_not_called()

    def test_normal_rare_patrol_can_close_without_a_screenshot(self):
        from contextlib import nullcontext
        with patch("azur.session.connect", return_value=nullcontext(Mock())), \
                patch("azur.world.explore", return_value={"status": "route_traversed"}), \
                patch("azur.handoff.close_finished_patrol", return_value={"status": "closed"}) as close:
            result, code = azur_workflow.main(["world", "--stage", "rare", "--map", "101000",
                                               "--close-on-finish", "--execute"])
        self.assertEqual((code, result["window_close"]["status"]), (0, "closed"))
        close.assert_called_once()

    def test_no_replay_of_unknown_chest_or_unsupported_challenge(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, MAA_RUNTIME_ROOT=tmp), \
                patch("azur.world.Atlas"), patch("azur.world.sites") as sites, patch("azur.world.open_map") as open_map:
            sites.return_value = [{"id": "100000/1", "kind": "战斗挑战"}]
            client = Mock()
            report = explore(client, "100000", "challenge")
            self.assertEqual(report["sites"], {"unsupported": 1})
            from runner import game_day
            Journal("world").save(f"chest/{game_day()}/100000/1", status="unknown")
            report = explore(client, "100000", "chest")
            self.assertEqual(report["sites"], {"unknown": 1})
            open_map.assert_not_called()

    def test_wumi_requires_same_region_and_exact_increment(self):
        with tempfile.TemporaryDirectory() as tmp, patch("azur.state.frame_file"), \
                patch("azur_cloud.close_receipt_point", return_value=None), \
                patch("azur.world.prompt", return_value=True), patch("azur.world.approach") as approach, \
                patch("azur.world.panel") as panel:
            approach.side_effect = lambda *a, on_arrival, **kw: (on_arrival(), "hint")[1]
            ledger = Journal("world", Path(tmp))
            def counted(region, n):
                return Mock(), {"region": region, "wumi": {"completed": n, "total": 10}}
            for index, (region, n, expected) in enumerate([("甲地", 4, "verified"), ("乙地", 4, "unknown"),
                                                          ("甲地", 3, "unknown"), ("甲地", 5, "unknown")]):
                panel.side_effect = [counted("甲地", 3), counted(region, n)]
                p = {"id": str(index), "x": 2, "y": 3, "kind": "发现乌咪"}
                self.assertEqual(visit(Mock(), Mock(), "wumi", p, ledger, p["id"])["status"], expected)
