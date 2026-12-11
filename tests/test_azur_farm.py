from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur_navigation import NavigationResult
from azur import map_difficulty
from azur import farm, farm_combat as combat, farm_map, minimap_watch as farm_watch, rare_alerts
from azur.session import Sighting
from azur.state import read, stops
import azur_workflow


class FarmTest(unittest.TestCase):
    def test_valley_catalog_excludes_boss_rows_but_keeps_roaming_and_shared_species(
        self,
    ):
        ids = list(farm_map.PETS)
        data = {
            "scene": {"id": 100},
            "difficulties": [{"id": 1}],
            "kibos": [{"id": v} for v in ids],
            "k": [[10, 1, 2, 3, 0, 0, 0, [[i, 1] for i in range(8)], [[35, 35]]]],
            "r": [[33, 1, 2, 3, 0, 7, 0, 1], [34, 1, 2, 13, 0, 7, 0, 1]],
            "b": [[11, 1, 2, 3, 0, "boss", "", 0, [[7, 1]], 0, [[45, 45]]]],
        }
        sites = farm_map.locations(data, [])
        self.assertEqual(len(sites), 2)
        self.assertEqual(set(sites[0]["species"]), set(combat.FAMILIES))
        self.assertEqual(sites[0]["records"], ["spawn-10", "roaming-33"])
        self.assertTrue(sites[0]["cave"])
        for level, expected in [(35, True), (45, False), (None, False)]:
            target = combat.Target("怯影之翼", 950, 520, 45, level)
            self.assertEqual(combat.ordinary(target, sites[0]), expected)

    def test_explicit_preview_does_not_connect(self):
        with (
            patch.object(
                farm_map, "load_sites", return_value=[{"id": "a", "x": 10, "y": 10}]
            ),
            patch("azur.session.connect", side_effect=AssertionError),
        ):
            result, code = azur_workflow.main(["farm"])
        self.assertEqual(
            (code, result["map"], result["wait_seconds"], result["input_sent"]),
            (0, "100000", 600, False),
        )

    def test_level_one_verified_before_recall(self):
        client, atlas = Mock(), Mock()

        def label(text, x, y):
            return {"text": text, "score": 0.9, "center": (x, y)}

        def words(frame, roi):
            if roi == map_difficulty.BADGE:
                return [
                    label("L初之星潮" if frame == "done" else "II启之星泉", 145, 170)
                ]
            if frame == "options":
                return [label("Ⅰ初之星潮", 550, 341)]
            return []

        frames = iter(["options", "done", "done"])

        def wait(predicate, **kw):
            frame = next(frames)
            self.assertTrue(predicate(frame))
            return frame

        client.wait.side_effect = wait
        with (
            patch.object(map_difficulty, "select_map", return_value="before"),
            patch.object(map_difficulty, "map_fit", return_value=True),
            patch.object(map_difficulty, "words", side_effect=words),
            patch.object(combat, "field"),
            patch("azur.flight.flight_mode",return_value="on_foot"),
            patch.object(
                combat, "stow_companion_for_daily", return_value={"status": "verified"}
            ),
        ):
            self.assertEqual(
                combat.prepare_field(client, atlas)["difficulty"], "level_one_verified"
            )
        self.assertEqual(client.click.call_count, 2)

    def test_no_recall_on_unreadable_level(self):
        with (
            patch.object(map_difficulty, "select_map"),
            patch.object(map_difficulty, "words", return_value=[]),
            patch.object(combat, "stow_companion_for_daily") as stow,
        ):
            with self.assertRaisesRegex(RuntimeError, "difficulty"):
                combat.prepare_field(Mock(), Mock())
            stow.assert_not_called()

    def test_cave_empty_panorama_without_layer_proof_is_unresolved(self):
        client = Mock()
        with (
            patch.object(combat, "ordinary_bars", return_value=False),
            patch.object(combat, "inspect_scene", return_value=(False, [], False, [])),
            patch.object(combat, "observed_hud", return_value={"in_combat": False}),
            patch.object(combat, "turn"),
            patch.object(combat, "background_motion", return_value=10),
        ):
            site = {"cave": True, "species": ["夜蝠"], "bosses": []}
            self.assertEqual(
                combat.scan_site(client, site)["reason"], "cave_interior_unverified"
            )
            self.assertEqual(
                combat.scan_site(client, site, known_view=lambda f: True)["status"],
                "observed_empty",
            )

    def test_failed_attack_remains_unresolved_after_target_disappears(self):
        state, site = farm.new_round(), {"id": "a"}
        self.assertFalse(
            farm.sweep(
                state,
                [site],
                lambda *_: {"status": "unresolved", "reason": "defeat_unconfirmed"},
                lambda: None,
            )
        )
        self.assertFalse(
            farm.sweep(
                state, [site], lambda *_: {"status": "observed_empty"}, lambda: None
            )
        )

    def test_single_hud_frame_interrupts_attack_before_second_input(self):
        client = Mock()
        target = combat.Target("夜蝠", 960, 495, 55, 25)
        site = {"bosses": [], "levels": {}}

        def click(point):
            client.attack_check(client.frame())

        client.click.side_effect = click
        client.frame.side_effect = ["visible", "still_visible", Sighting("marker")]
        with (
            patch.object(
                combat, "inspect_scene", return_value=(False, [target], False, [])
            ),
            patch.object(combat.time, "sleep"),
            patch.object(combat, "final_attack_check"),
        ):
            with self.assertRaises(Sighting):
                combat.engage(client, target, site)
        client.click.assert_called_once()

    def test_single_sighting_in_ninth_minute_preempts_next_round(self):
        now = [0.0]

        def read_frame():
            if now[0] >= 540:
                raise Sighting("single frame")
            return "field"

        client = Mock()
        client.frame.side_effect = read_frame
        with (
            patch.object(farm, "world", return_value=True),
            self.assertRaises(Sighting),
        ):
            farm.idle(
                client,
                600,
                clock=lambda: now[0],
                sleep=lambda n: now.__setitem__(0, now[0] + n),
            )
        self.assertEqual(now[0], 540)
        client.click.assert_not_called()

    def test_sighting_queues_actual_frame_and_closes_only_bound_window(self):
        from PIL import Image

        frame = Image.new("RGB", (200, 120), "blue")
        hit = {"source": "community_minimap_candidate", "bbox": [95, 20, 111, 40]}
        timeline = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            watch = farm_watch.FarmWatch(root, Mock(find=Mock(return_value=hit)))
            watch.identity = {"hwnd": 21, "pid": 71, "created": "bound"}

            def save(im, path):
                path.parent.mkdir(parents=True, exist_ok=True)
                im.save(path)
                timeline.append("screenshot")

            def close(identity, path, req):
                self.assertEqual(identity, watch.identity)
                self.assertTrue(stops(root)[1].exists())
                timeline.append("close")
                return {**req, "status": "closed"}

            with (
                patch.dict(sys.modules, {"numpy": Mock()}),
                patch.object(farm_watch, "world", return_value=True),
                patch.object(farm_watch, "_close", side_effect=close),
                patch.object(rare_alerts, "frame_file", side_effect=save),
            ):
                with self.assertRaises(Sighting):
                    watch.observe(
                        frame,
                        lambda: timeline.append("release"),
                        Mock(side_effect=AssertionError),
                    )
                with self.assertRaises(Sighting):
                    watch.observe(frame, Mock(side_effect=AssertionError), Mock())
            self.assertEqual(timeline, ["release", "screenshot", "close"])
            event = read(root / "state/azur/latest-sighting.json", {})
            self.assertEqual(event["window_close"]["status"], "closed")
            (queued,) = rare_alerts.alerts(root)
            self.assertEqual(queued["id"], event["rare_alert_id"])
            rare_alerts.review(
                root, queued["id"], "delivered", message_id="test-message"
            )
            self.assertEqual(rare_alerts.alerts(root), [])

    def test_stop_denies_connection_before_game_modules_load(self):
        from azur.session import connect
        from azur_cloud import InputPaused

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict("os.environ", MAA_RUNTIME_ROOT=tmp),
        ):
            marker = stops(Path(tmp))[1]
            marker.parent.mkdir(parents=True)
            marker.write_text("operator pause", encoding="utf-8")
            with self.assertRaises(InputPaused), connect(True, farm=True):
                self.fail("paused farm connected")
            self.assertEqual(marker.read_text(encoding="utf-8"), "operator pause")

    def test_close_failure_keeps_queued_frame_and_stop(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frame = Image.new("RGB", (120, 90), "blue")
            hit = {"source": "community_minimap_candidate", "bbox": [12, 12, 22, 22]}
            watcher = farm_watch.FarmWatch(root, Mock(find=Mock(return_value=hit)))
            watcher.identity = {"pid": 5, "hwnd": 6, "created": "old"}

            def save(im, path):
                path.parent.mkdir(parents=True, exist_ok=True)
                im.save(path)

            with (
                patch.dict(sys.modules, {"numpy": Mock()}),
                patch.object(farm_watch, "world", return_value=True),
                patch.object(
                    farm_watch, "_close", side_effect=RuntimeError("window changed")
                ),
                patch.object(rare_alerts, "frame_file", side_effect=save),
                self.assertRaises(Sighting),
            ):
                watcher.observe(frame, Mock(), Mock())
            result = read(root / "state/azur/latest-sighting.json", {})
            self.assertEqual(result["window_close"]["status"], "close_unconfirmed")
            self.assertTrue(Path(result["screenshot"]).is_file())
            self.assertTrue(stops(root)[1].is_file())

    def test_last_dispatch_frame_interrupts_mouse_down(self):
        from threading import RLock
        from types import SimpleNamespace
        from azur.farm_watch import FarmSession

        protocol = SimpleNamespace(
            WM_KEYDOWN=256,
            WM_KEYUP=257,
            WM_LBUTTONDOWN=513,
            WM_LBUTTONUP=514,
            WM_RBUTTONDOWN=516,
            WM_RBUTTONUP=517,
        )
        client = FarmSession.__new__(FarmSession)
        client.bound = SimpleNamespace(hwnd=31)
        client.frame_lock = RLock()
        client.check = Mock()
        client.raw = Mock()
        client.challenge_screen = None
        client.watch = Mock()
        client.frame = Mock(
            side_effect=["nameplate", Sighting("marked on the final frame")]
        )
        client.attack_check = Mock(return_value=Mock())
        with (
            patch.dict(sys.modules, {"azp.cloud_protocol": protocol}),
            self.assertRaises(Sighting),
        ):
            client.post(31, 513, 1, 0)
        client.raw._post.assert_not_called()

    def test_empty_native_pass_waits_then_asks_the_map_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.object(farm, "Atlas"),
                patch.object(farm, "open_map"),
                patch.object(farm, "map_fit", return_value=True),
                patch.object(farm, "prepare_field", return_value={}),
                patch.object(
                    farm, "follow_native_sites", side_effect=[1, 0, Sighting("stop")]
                ) as follow,
                patch.object(farm, "field"),
                patch.object(farm, "idle") as idle,
                self.assertRaises(Sighting),
            ):
                farm.run(Mock(), Path(tmp), [{"id": "a"}])
            self.assertEqual(follow.call_count, 3)
            self.assertAlmostEqual(idle.call_args.args[1], 600, delta=2)

    def test_tracking_absence_not_confused_with_confirmation(self):
        from azur.farm_tracking import not_found_notice

        for text in ("当前区域未找到该奇波", "暂无可追踪目标", "没有找到"):
            self.assertEqual(not_found_notice([{"text": text}], "夜蝠"), text)
        self.assertIsNone(not_found_notice([{"text": "是否追踪该奇波"}], "夜蝠"))

    def test_detour_follows_gradual_height_and_keeps_unconnected_layer_unresolved(self):
        scene = farm_map.SCENES["100000"]
        site = {"id": "cave", "wx": 110, "wz": 0, "height": 11}
        points = {(0, 0, 0), (55, 0, 6), (110, 0, 11)}
        with patch.object(
            farm_map, "terrain_anchors", return_value=(points, [(0, 0, 0)])
        ):
            path = farm_map.ground_detour(scene.atlas_xy(0, 0), site)
            self.assertEqual([(p["x"], p["y"]) for p in path], [scene.atlas_xy(55, 0)])
            self.assertEqual(
                farm_map.ground_detour(scene.atlas_xy(0, 0), {**site, "height": 90}), []
            )

    def test_orbit_one_matches_level_50_caption_above_node(self):
        def row(t, x, y):
            return {"text": t, "center": (x, y), "score": 0.92}

        panel = [row("敌人等级", 500, 447), row("野生奇波平均资质", 1060, 447)]
        orbit = [
            row("I", 202, 253),
            row("Lv.50", 190, 202),
            row("I", 523, 202),
            row("LV70", 516, 146),
        ]
        with patch.object(map_difficulty, "words", side_effect=[panel, orbit]):
            self.assertEqual(map_difficulty.orbit_one("field"), [orbit[0]])

    def test_neutral_plate_recognized_without_red_bar(self):
        rows = [
            {
                "text": "Lv.28",
                "score": 0.98,
                "center": (1250, 777),
                "box": (1195, 757, 1305, 798),
            },
            {
                "text": "浮蝶",
                "score": 0.99,
                "center": (1273, 824),
                "box": (1231, 802, 1316, 847),
            },
        ]
        with (
            patch.object(combat, "world", return_value=True),
            patch.object(combat, "words", return_value=rows),
            patch.object(combat, "red_rows", return_value=0),
        ):
            boss, targets, uncertain, _ = combat.inspect_scene("world")
        self.assertFalse(boss or uncertain)
        self.assertEqual(targets, [combat.Target("浮蝶", 1273, 824, 0, 28)])

    def test_existing_exploration_hold_also_records_new_rare_stop(self):
        from PIL import Image
        from azur_cloud import InputPaused, check_input_pause

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            global_stop, marker = stops(root)
            marker.parent.mkdir(parents=True)
            marker.write_text(
                "user-paused-azur-exploration-2026-12-01", encoding="utf-8"
            )
            check_input_pause(
                global_stop, marker, allow_daily_under_exploration_pause=True
            )
            watch = farm_watch.FarmWatch(
                root,
                Mock(
                    find=Mock(
                        return_value={
                            "source": "community_minimap_candidate",
                            "bbox": [1, 2, 12, 15],
                        }
                    )
                ),
            )
            watch.identity = {"pid": 1, "hwnd": 2, "created": "original"}
            with (
                patch.dict(sys.modules, {"numpy": Mock()}),
                patch.object(farm_watch, "world", return_value=True),
                patch.object(
                    farm_watch,
                    "record",
                    return_value={"id": "test", "marked_image": "sample"},
                ),
                patch.object(farm_watch, "_close", return_value={"status": "closed"}),
                patch.object(farm_watch, "output"),
                self.assertRaises(Sighting),
            ):
                watch.observe(Image.new("RGB", (32, 32)), Mock(), Mock())
            self.assertIn(
                "user-paused-azur-exploration-", marker.read_text(encoding="utf-8-sig")
            )
            with self.assertRaises(InputPaused):
                check_input_pause(
                    global_stop, marker, allow_daily_under_exploration_pause=True
                )

    def test_only_native_tracking_confirmation_is_accepted(self):
        from azur.farm_tracking import confirm_prompt

        yes = {"text": "确认", "center": (1259, 662)}
        self.assertEqual(
            confirm_prompt([{"text": "是否追踪该奇波"}, yes]), yes["center"]
        )
        self.assertIsNone(confirm_prompt([{"text": "是否取消追踪该奇波"}, yes]))
        self.assertIsNone(confirm_prompt([{"text": "是否星结该奇波"}, yes]))
        self.assertIsNone(confirm_prompt([{"text": "是否追踪该奇波"}, yes, yes]))

    def test_tracked_pin_prioritizes_live_coordinate_and_preserves_different_layers(
        self,
    ):
        from azur.farm_tracking import tracked_site

        sites = [
            {
                "id": "a",
                "x": 200,
                "y": 100,
                "species": ["小浮蝶"],
                "cave": False,
                "height": 10,
                "boss_levels": {},
                "bosses": [],
            }
        ]
        result = {"status": "tracking", "name": "小浮蝶", "atlas_xy": [209, 102]}
        near = tracked_site(result, sites)
        self.assertEqual((near["id"], near["x"], near["y"]), ("a", 209, 102))
        far = tracked_site({**result, "atlas_xy": [700, 800]}, sites)
        self.assertTrue(far["id"].startswith("tracked-小浮蝶"))
        self.assertIsNone(far["height"])
        self.assertEqual(sites[0]["x"], 200)
        self.assertIsNone(tracked_site({"status": "marker_unconfirmed"}, sites))

    def test_shared_scan_needs_same_recent_position_and_floor(self):
        previous = {"position": [150, 175], "height": 30, "time": 100}
        site = {"x": 160, "y": 173, "cave": False, "height": 31}
        self.assertTrue(farm.shared_scan(site, [150, 175], previous, 102))
        for variant in ({"height": 40}, {"height": None}, {"x": 200}, {"cave": True}):
            self.assertFalse(
                farm.shared_scan({**site, **variant}, [150, 175], previous, 102)
            )
        self.assertFalse(farm.shared_scan(site, [140, 145], previous, 102))
        self.assertFalse(farm.shared_scan(site, [150, 175], previous, 171))

    def test_calibrated_minimap_prevents_reopening_map_for_short_moves(self):
        client, atlas = Mock(), Mock()
        client.farm_calibration = {
            "atlas": atlas,
            "position": [9, 12],
            "offset": [1, -1],
        }
        client.watch.last_fix = {"atlas_xy": [9, 12]}
        with (
            patch.object(farm, "world", return_value=True),
            patch(
                "azur_navigation.minimap_position", return_value=([12, 20], 22, None)
            ),
            patch.object(farm, "position", side_effect=AssertionError),
        ):
            self.assertEqual(farm.farm_position(client, atlas), ([13.0, 19.0], 22))

    def test_hp_bar_preempts_farm_mount_and_navigation(self):
        from azur.farm_tracking import approach_tracked

        client = Mock()
        with (
            patch("azur_cloud.world", return_value=True),
            patch("azur_cloud.observed_hud", return_value={"is_flying": False}),
            patch.object(combat, "is_boss", return_value=False),
            patch.object(combat, "fighting", return_value=True),
            patch("azur.farm_tracking.farm_takeoff", side_effect=AssertionError),
        ):
            self.assertIs(
                approach_tracked(
                    client, {"native_tracking": "浮蝶", "cave": False}, lambda f: False
                ), NavigationResult.ENCOUNTER
            )
        client.backend.hold_keys.assert_not_called()

    def test_field_exclamation_does_not_pause_farm(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            watch = farm_watch.FarmWatch(
                root, Mock(find=Mock(return_value={"source": "field_exclamation"}))
            )
            release = Mock()
            with (
                patch.dict(sys.modules, {"numpy": Mock()}),
                patch.object(farm_watch, "_close") as close,
            ):
                watch.observe(Mock(), release, Mock())
            release.assert_not_called()
            close.assert_not_called()
            self.assertFalse(watch.latched)
            self.assertFalse(stops(root)[1].exists())

    def test_unavailable_species_advances_to_next_tracking_request(self):
        from azur import farm_tracking

        state = farm.new_round()
        state["tracking"] = {"浮蝶": {"status": "portrait_not_found"}}
        with (
            patch.object(
                farm_tracking,
                "activate",
                side_effect=lambda c, a, n: {
                    "status": "game_not_found",
                    "name": n,
                    "notice": "未找到该奇波",
                },
            ) as select,
            patch.object(farm, "visit", side_effect=AssertionError),
            patch("azur_cloud.output"),
        ):
            self.assertEqual(
                farm.follow_native_sites(Mock(), Mock(), [], state, Mock()), 0
            )
        self.assertEqual(
            [c.args[2] for c in select.call_args_list],
            [n for pair in zip(combat.FAMILIES[4:], combat.FAMILIES[:4]) for n in pair],
        )
        self.assertEqual(state["tracking"]["浮蝶"]["notice"], "未找到该奇波")

    def test_blocked_flight_climbs_travels_and_lands_before_return(self):
        from azur import farm_tracking as navigation

        client, atlas = Mock(), Mock()
        stages = []
        with (
            patch("azur_cloud.world", return_value=True),
            patch.object(combat, "fighting", return_value=False),
            patch("azur.takeoff.mount_mode", return_value="flying"),
            patch.object(
                navigation,
                "farm_takeoff",
                side_effect=lambda *a: stages.append("mount") or True,
            ),
            patch(
                "azur.farm_tracking.climb",
                side_effect=lambda *a: stages.append("climb") or True,
            ),
            patch.object(
                navigation,
                "fly_to_marker",
                side_effect=lambda *a: stages.append("fly") or NavigationResult.ABOVE_TARGET,
            ),
            patch.object(
                navigation,
                "land_for_farm",
                side_effect=lambda *a, **kw: stages.append("land") or True,
            ),
            patch("azur_cloud.output"),
        ):
            self.assertIs(
                navigation.fly_over_blockage(
                    client,
                    atlas,
                    {"id": "p", "x": 21, "y": 11},
                ), NavigationResult.ARRIVED
            )
        self.assertEqual(stages, ["mount", "climb", "fly", "land"])
