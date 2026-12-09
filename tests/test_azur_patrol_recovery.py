import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import ANY, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import azur_workflow
from azur.rare import Refresh, open_formation
from azur.patrol_area import CITY_CENTER, CITY_MAP, bypass, eligible_node, excluded, segment_allowed
from azur.session import Watch, connect
from azur.state import patrol_status, read, stops
from azur.takeoff import mount_card, recover, select_flying_mount
from azur.world import search_lanes
from azur_cloud import InputPaused, ScreenTimeout, check_input_pause
from azur_flight_scan import Patrol, ScanRoute, SCENES
from azur_navigation import finish_node_selection
from runner import atomic_json


class PatrolRecoveryTests(unittest.TestCase):
    def test_patrol_detour_stays_outside_city_and_rejects_city_waypoint(self):
        x, y = CITY_CENTER
        origin, goal = (x-1100,y), (x+1100,y)
        self.assertFalse(segment_allowed(CITY_MAP, origin, goal))
        self.assertIsNone(bypass(CITY_MAP, origin, CITY_CENTER))
        route = bypass(CITY_MAP, origin, goal)
        self.assertTrue(route)
        points = [origin, *route, goal]
        self.assertTrue(all(segment_allowed(CITY_MAP,a,b) for a,b in zip(points, points[1:])))
        self.assertEqual(bypass("100000", origin, goal), [])
        self.assertFalse(eligible_node(CITY_MAP, {"LandingX":x,"LandingY":y}))
        self.assertTrue(eligible_node(CITY_MAP, {"LandingX":x+1500,"LandingY":y}))

    def test_city_skip_and_sighting_are_not_patrol_coverage(self):
        route = ScanRoute(SCENES[CITY_MAP])
        cursor = route.start(CITY_CENTER, 1)
        site = route.current(cursor)
        self.assertTrue(excluded(CITY_MAP,(site["x"],site["y"])))
        route.advance(cursor, site, "excluded_multiplayer_city")
        self.assertEqual(cursor["gaps"], [])
        self.assertEqual(cursor["consecutive_misses"], 0)
        self.assertEqual(len(cursor["excluded"]), 1)
        watch = Watch(Path("."), Mock())
        watch.verify_patrol_area = True
        watch.observe(None, Mock(), Mock())
        watch.fix(Mock(map={"Id":CITY_MAP}), CITY_CENTER)
        watch.observe(None, Mock(), Mock())
        watch.detector.find.assert_not_called()

    def test_masked_portrait_tracks_a_moved_slot_but_rejects_duplicates(self):
        try:
            import cv2
            import numpy as np
            from PIL import Image
        except ImportError:
            self.skipTest("mount portrait image dependencies unavailable")
        pixels = np.random.default_rng(43).integers(0, 255, (28, 30, 3), dtype=np.uint8)
        portrait = Image.fromarray(pixels).convert("RGBA")
        screen = Image.new("RGB", (1280, 720), (120, 130, 140))
        screen.paste(portrait, (744, 211))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "portrait.png"
            portrait.save(path)
            self.assertEqual(mount_card(screen, path), (1, (1138, 338)))
            screen.paste(portrait, (625, 157))
            self.assertIsNone(mount_card(screen, path))

    def test_selects_only_the_same_named_portrait_on_fresh_wheel_frames(self):
        client = Mock()
        client.backend.hold_keys.return_value = True
        client.wait.side_effect = ["first", "flying"]
        client.frame.return_value = "second"
        record = Mock()
        with patch("azur.takeoff.mount_mode", return_value="on_foot"), \
                patch("azur.takeoff.mount_wheel", return_value=True), \
                patch("azur.takeoff.mount_card", side_effect=[(2, (92, 332)), (2, (94, 330))]):
            self.assertEqual(select_flying_mount(client,"field","template",record), "flying")
        client.click.assert_called_once_with((94, 330))
        record.assert_called_once_with({"phase":"configured_mount_selected","mount":"森彩林蝶","slot":3})

    def test_rejects_mount_slot_that_changes_before_click(self):
        client = Mock()
        client.backend.hold_keys.return_value = True
        with patch("azur.takeoff.mount_mode", return_value="grounded_mount"), \
                patch("azur.takeoff.mount_wheel", return_value=True), \
                patch("azur.takeoff.mount_card", side_effect=[(1, (100, 200)), (4, (100, 200))]):
            with self.assertRaisesRegex(RuntimeError, "森彩林蝶"):
                select_flying_mount(client,"field","template",Mock())
        client.click.assert_not_called()

    def test_clearance_retries_from_a_different_direction_and_stops_on_flight(self):
        client, atlas = Mock(), Mock()
        atlas.map = {"Id":"100000"}
        client.backend.hold_keys.return_value = True
        client.frame.return_value = "grounded_mount"
        client.wait.side_effect = [ScreenTimeout("no flight"), "grounded_mount", "flying"]
        events = []
        with patch("azur.takeoff.mount_mode", side_effect=lambda f: f), \
                patch("azur.takeoff.random.sample", return_value=["a", "w", "s", "d"]), \
                patch("azur.takeoff.minimap_translation", return_value=([3, 4], 10)), \
                patch("azur.takeoff.travel") as travel:
            self.assertEqual(recover(client, atlas, "grounded_mount", events.append), "flying")
        self.assertEqual([c.args[0] for c in client.backend.hold_keys.call_args_list],
                         [["space"], ["a"], ["space"]])
        self.assertEqual(events[1]["minimap_shift_px"], 5)
        travel.assert_not_called()

    def test_grounded_failures_use_one_alternate_teleport_then_verify_flight(self):
        client, atlas = Mock(), Mock()
        client.backend.hold_keys.return_value = True
        client.frame.return_value = "grounded_mount"
        client.wait.side_effect = [ScreenTimeout("no flight")] + [
            item for _ in range(4) for item in ("grounded_mount", ScreenTimeout("no flight"))
        ] + ["flying"]
        atlas.map = {"Id": "map", "Teleports": [
            {"ArrivalMapId": "map", "Name": "origin", "LandingX": 1, "LandingY": 2},
            {"ArrivalMapId": "map", "Name": "alternate", "LandingX": 101, "LandingY": 102},
        ]}
        with patch("azur.takeoff.mount_mode", side_effect=lambda f: f), \
                patch("azur.takeoff.minimap_translation", return_value=None), \
                patch("azur.takeoff.position", return_value=([1, 2], 9)), \
                patch("azur.takeoff.field", return_value="grounded_mount"), \
                patch("azur.takeoff.travel", return_value={"node":"alternate","position":[101,102]}) as travel:
            self.assertEqual(recover(client, atlas, "grounded_mount", lambda _: None), "flying")
        travel.assert_called_once_with(client, atlas, [1, 2], exclude="origin")
        client.watch.fix.assert_called_once_with(atlas, [101,102])
        moves = [c.args[0][0] for c in client.backend.hold_keys.call_args_list if c.args[0] != ["space"]]
        self.assertCountEqual(moves, ("w", "a", "s", "d"))

    def test_ordinary_flight_can_recover_to_city_without_patrol_filter(self):
        client, atlas = Mock(), Mock()
        client.backend.hold_keys.return_value = True
        client.frame.return_value = "grounded_mount"
        client.wait.side_effect = [ScreenTimeout("no flight"), "flying"]
        x, y = CITY_CENTER
        atlas.map = {"Id": CITY_MAP, "Teleports": [
            {"ArrivalMapId": CITY_MAP, "Name": "origin", "LandingX": x + 1000, "LandingY": y},
            {"ArrivalMapId": CITY_MAP, "Name": "center", "LandingX": x, "LandingY": y},
        ]}
        with patch("azur.takeoff.mount_mode", side_effect=lambda f: f), \
                patch("azur.takeoff.random.sample", return_value=[]), \
                patch("azur.takeoff.position", return_value=([x + 1000, y], 9)), \
                patch("azur.takeoff.field", return_value="grounded_mount"), \
                patch("azur.takeoff.travel", return_value={"node":"center","position":[x,y]}) as travel:
            self.assertEqual(recover(client, atlas, "grounded_mount", lambda _: None,
                                     avoid_patrol_city=False), "flying")
        travel.assert_called_once_with(client, atlas, [x + 1000, y], exclude="origin")
        client.watch.fix.assert_called_once_with(atlas, [x, y])

    def test_takeoff_never_recovers_past_stop_or_unsafe_hud(self):
        client, atlas = Mock(), Mock()
        with patch("azur.takeoff.mount_mode", return_value="unsafe"), patch("azur.takeoff.travel") as travel:
            with self.assertRaisesRegex(RuntimeError, "no blind movement"):
                recover(client, atlas, "modal")
        travel.assert_not_called()
        client.backend.hold_keys.assert_not_called()
        client.key.assert_not_called()
        with patch("azur.takeoff.mount_mode", return_value="grounded_mount"):
            client.check.side_effect = InputPaused("operator_takeover")
            with self.assertRaises(InputPaused):
                recover(client, atlas, "ground")
        client.backend.hold_keys.assert_not_called()

    def test_slow_teleport_observes_without_resubmitting(self):
        client = Mock()
        node = {"Name": "城邦·简易节点", "LandingX": 100, "LandingY": 200, "ArrivalRadius": 15}
        labels = [{"text": "城邦", "center": (1510, 185)}, {"text": "传送", "center": (1650, 990)}]
        client.wait.side_effect = ["drawer", ScreenTimeout("world"), "world"]
        with patch("azur_navigation.words", return_value=labels), patch("azur_navigation.time.sleep"), \
                patch("azur_navigation.position", return_value=([102, 202], 50)):
            self.assertEqual(finish_node_selection(client, None, node)["position"], [102, 202])
        client.click.assert_called_once_with((1650, 990))

    def test_formation_reuses_the_verified_landing(self):
        client, atlas = Mock(), Mock()
        atlas.map = {"Id":"101000"}
        clear = {"is_flying": True, "in_combat": False, "hazard_vignette": False}
        with patch("azur.rare.field"), patch("azur.rare.observed_hud", side_effect=[clear, dict(clear, is_flying=False)]), \
                patch("azur.rare.patrol_travel") as transfer, patch("azur.rare.position") as locate:
            open_formation(client, atlas, landing={"position": [19, 29]}, destination=[100, 110])
        transfer.assert_not_called()
        locate.assert_not_called()
        client.watch.fix.assert_called_once_with(atlas, [19, 29])
        client.key.assert_called_once_with("l")

    def test_transient_hud_and_delayed_ack_send_only_one_switch(self):
        refresh = Refresh.__new__(Refresh)
        refresh.client = Mock()
        refresh.confirmed_switches = 0
        refresh.patrol = Patrol(0)
        refresh.leader = lambda frame: {"clear": 1, "ack": 2}[frame]
        clear = {"in_world_hud": True, "is_flying": True, "loading": False,
                 "confirm_dialog": False, "in_combat": False, "hazard_vignette": False}
        def hud(frame):
            return dict(clear, loading=frame == "transition")
        sequences = iter([("transition", "clear"), ("transition", "clear", "ack")])
        def wait(predicate, **kwargs):
            return next(f for f in next(sequences) if predicate(f))
        refresh.client.wait.side_effect = wait
        with patch("azur.rare.observed_hud", side_effect=hud):
            result = refresh.observe("transition", Mock(), [2, 3])
        self.assertEqual(result, "ack")
        refresh.client.key.assert_called_once_with("2")
        self.assertEqual(refresh.confirmed_switches, 1)
        self.assertIsNone(refresh.patrol.expected_leader)

    def test_transient_hud_does_not_mask_operator_takeover(self):
        refresh = Refresh.__new__(Refresh)
        refresh.client = Mock()
        refresh.client.wait.side_effect = InputPaused("operator_takeover")
        with self.assertRaisesRegex(InputPaused, "operator_takeover"):
            refresh.flight_sample(expected=2)
        refresh.client.key.assert_not_called()

    def test_mount_control_can_confirm_flight_but_not_override_combat(self):
        refresh = Refresh.__new__(Refresh)
        refresh.client = Mock()
        refresh.leader = Mock(return_value=2)
        clear = {"in_world_hud": True, "is_flying": False, "loading": False, "confirm_dialog": False,
                 "in_combat": False, "hazard_vignette": False}
        flight = ModuleType("azp.flight")
        flight.detect_mount_state = Mock(return_value="flying")
        with patch.dict(sys.modules, {"azp.flight": flight}), patch("azur.rare.observed_hud") as hud:
            hud.return_value = clear
            _, sample = refresh.flight_sample("mounted")
            self.assertEqual((sample["flying"], sample["leader"]), (True, 2))
            hud.return_value = dict(clear, in_combat=True)
            refresh.client.wait.side_effect = ScreenTimeout("still in combat")
            with self.assertRaisesRegex(ScreenTimeout, "'combat': True"):
                refresh.flight_sample("hostile")
        flight.detect_mount_state.assert_called_once()
        refresh.client.key.assert_not_called()

    def test_each_waypoint_is_visited_once_in_a_completed_pass(self):
        route = ScanRoute(SCENES["200000"])
        for start in (0, route.steps//2, route.steps):
            cursor = {"pass": 1, "start_lane": 2, "start_waypoint": start, "segments_done": 0,
                      "waypoint": start, "gaps": []}
            seen = set()
            while site := route.current(cursor):
                self.assertNotIn(site["id"], seen)
                seen.add(site["id"])
                route.advance(cursor, site, "arrived")
            self.assertEqual(len(seen), len(route.lines)*(route.steps+1))

    def test_isolated_miss_keeps_the_lane_and_persistent_misses_record_the_remaining_gap(self):
        route = ScanRoute(SCENES["101000"])
        cursor = {"pass": 1, "start_lane": 7, "start_waypoint": 62, "segments_done": 0,
                  "waypoint": 62, "gaps": []}
        route.advance(cursor, route.current(cursor), "approach_stalled")
        self.assertEqual(route.current(cursor)["id"], "lane-7/63")
        route.advance(cursor, route.current(cursor), "arrived")
        for _ in range(5):
            route.advance(cursor, route.current(cursor), "approach_stalled")
        self.assertEqual(route.current(cursor)["id"], "lane-8/0")
        self.assertEqual(cursor["gaps"][-1]["unvisited_waypoints"], [69, route.steps])

    def test_paused_approach_resumes_the_same_target_and_only_commits_verified_arrival(self):
        atlas, client = Mock(), Mock()
        atlas.map = {"Id": "101000"}
        initial = {"pass": 1, "start_lane": 7, "start_waypoint": 62, "segments_done": 0,
                   "waypoint": 62, "gaps": []}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, MAA_RUNTIME_ROOT=tmp), \
                patch("azur.world.map_fit", return_value=None), patch("azur.world.open_map"), \
                patch("azur.world.travel", return_value={"node": "A", "position": [5, 6]}) as travel, \
                patch("azur.rare.Refresh") as prepare, patch("azur.world.position", return_value=([5, 6], 40)), \
                patch("azur.world.reach_scan_waypoint") as reach:
            root = Path(tmp)
            path = root / "state/azur/rare-route-101000-80m.json"
            atomic_json(path, initial)
            client.watch = Watch(root, Mock())
            prepare.return_value.confirmed_switches = 2
            reach.side_effect = InputPaused("azur_STOP")
            with self.assertRaises(InputPaused):
                search_lanes(client, atlas, 1)
            self.assertEqual(read(path, None), initial)
            report = patrol_status(root)["101000"]["last_attempt"]
            self.assertEqual((report["status"], report["phase"], report["verified"]), ("paused", "approach", 0))
            self.assertEqual(report["target"]["id"], "lane-7/62")
            self.assertEqual(report["last_fix"]["atlas_xy"], [5., 6.])
            def arrive(client, atlas, site, scene, refresh):
                client.watch.fix(atlas, (site["x"], site["y"]))
                return "arrived"
            reach.side_effect = arrive
            result = search_lanes(client, atlas, 1)
            view = patrol_status(root)["101000"]
            self.assertEqual(view["next_waypoint"]["id"], "lane-7/63")
            self.assertEqual(view["last_verified"]["id"], "lane-7/62")
            self.assertEqual(result["verified_waypoints_this_run"], 1)
            self.assertEqual(len(list((root/"runs/azur/rare/101000").glob("*.json"))), 2)
            destination = (report["target"]["x"], report["target"]["y"])
            travel.assert_called_with(client, atlas, destination, allowed_node=ANY)
        prepare.assert_called_with(client, atlas, landing=travel.return_value, destination=destination,
                                   record_takeoff=ANY)

    def test_start_preview_and_stop_do_not_launch_or_import_the_sdk(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, MAA_RUNTIME_ROOT=tmp):
            root = Path(tmp)
            args = ["world", "--stage", "rare", "--map", "101000", "--start"]
            preview, _ = azur_workflow.main(args)
            self.assertTrue(preview["start_requested"])
            self.assertFalse(preview["input_sent"])
            self.assertEqual(list(root.iterdir()), [])
            shared, game = stops(root)
            game.parent.mkdir(parents=True)
            game.touch()
            self.assertEqual(azur_workflow.main(args+["--execute"]), ({"status":"paused","reason":"azur_STOP"}, 3))
            shared.touch()
            self.assertEqual(azur_workflow.main(args+["--execute"])[0]["reason"], "shared_STOP")
            shared.unlink()
            game.unlink()
            guard = Mock()
            guard.is_interrupted.return_value = True
            with self.assertRaisesRegex(InputPaused, "operator_takeover"):
                check_input_pause(shared, game, guard)

    def test_started_session_uses_guarded_backend_and_releases_it_if_login_stops(self):
        from contextlib import nullcontext
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fork = root / "upstream"
            (fork / "azp").mkdir(parents=True)
            for name in ("cloud_session.py", "kibo_wheel.py"):
                (fork / "azp" / name).touch()
            azp = ModuleType("azp")
            azp.cloud = Mock()
            azp.coop = Mock()
            azp.coop.PhysicalInputMonitor.return_value = nullcontext(Mock())
            original = azp.cloud.get_active_cloud_backend.return_value
            with patch.dict(os.environ, MAA_RUNTIME_ROOT=tmp, AZP_ROOT=str(fork)), \
                    patch.dict(sys.modules, {"azp":azp}), patch("azur.session.Session") as session, \
                    patch("azur_flight_scan.FlightIcons"), patch("azur.session.entrance") as login:
                login.side_effect = InputPaused("operator_takeover")
                with self.assertRaises(InputPaused), connect(True, start=True):
                    self.fail("Login was interrupted")
                client = session.return_value
                login.assert_called_once_with(client)
                self.assertTrue(session.call_args.kwargs["start"])
                client.release.assert_called_once()
                self.assertEqual([c.args[0] for c in azp.cloud.set_active_cloud_backend.call_args_list],
                                 [client.backend, original])
                self.assertNotIn(str(fork), sys.path)
