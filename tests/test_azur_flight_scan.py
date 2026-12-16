import importlib.util
import io
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur_cloud import CloudWindowTakeover
from azur_flight_height import FlightDisplacement, reset_near_surface, stationary_terrain_patches
from azur_flight_scan import (
    FlightIcons, GUIDE, MAP_ICON, MARKERS, Patrol, RouteFailureCounter, SCENES, SpecialIcon,
    guide_file, lanes, map_icon_file, next_adjacent_lane, rehearse, route_plan,
)


FLIGHT = dict(in_field=True, flying=True, companions_stowed=True,
              safe_switch_pair=True, combat=False, leader=1)


class CloudTakeoverTests(unittest.TestCase):
    def test_lock_and_restore_focus_without_new_input_do_not_pause(self):
        monitor = Mock()
        monitor.last_physical_ts = 10
        # A hook event from earlier input can stay set during the whole run.
        monitor.is_interrupted.return_value = True
        foreground = Mock(return_value=True)
        guard = CloudWindowTakeover(monitor, foreground)
        self.assertFalse(guard.is_interrupted())
        foreground.return_value = False
        self.assertFalse(guard.is_interrupted())
        foreground.return_value = True
        self.assertFalse(guard.is_interrupted())

    def test_other_window_input_is_not_reused_on_passive_foreground_restore(self):
        monitor = Mock()
        monitor.last_physical_ts = 10
        monitor.is_interrupted.return_value = True
        foreground = Mock(return_value=False)
        guard = CloudWindowTakeover(monitor, foreground)
        monitor.last_physical_ts = 11
        self.assertFalse(guard.is_interrupted())
        foreground.return_value = True
        self.assertFalse(guard.is_interrupted())

    def test_new_physical_input_selecting_game_pauses_and_pause_stays_latched(self):
        monitor = Mock()
        monitor.last_physical_ts = 10
        monitor.is_interrupted.return_value = True
        monitor.physical_idle_seconds.return_value = 0.1
        foreground = Mock(return_value=False)
        guard = CloudWindowTakeover(monitor, foreground)
        monitor.last_physical_ts = 11
        foreground.return_value = True
        self.assertTrue(guard.is_interrupted())
        foreground.return_value = False
        self.assertTrue(guard.is_interrupted())

    def test_stale_unobserved_input_does_not_count_on_foreground_restore(self):
        monitor = Mock()
        monitor.last_physical_ts = 10
        monitor.is_interrupted.return_value = True
        monitor.physical_idle_seconds.return_value = 60
        foreground = Mock(return_value=False)
        guard = CloudWindowTakeover(monitor, foreground)
        monitor.last_physical_ts = 11
        foreground.return_value = True
        self.assertFalse(guard.is_interrupted())

    def test_untouched_foreground_game_can_fly_and_yields_on_input(self):
        monitor = Mock()
        monitor.last_physical_ts = 10
        monitor.is_interrupted.return_value = False
        guard = CloudWindowTakeover(monitor, lambda: True)
        self.assertFalse(guard.is_interrupted())
        monitor.last_physical_ts = 11
        monitor.is_interrupted.return_value = True
        self.assertTrue(guard.is_interrupted())


class TerrainResetTests(unittest.TestCase):
    @unittest.skipUnless(all(importlib.util.find_spec(m) for m in ("cv2", "numpy", "PIL")),
                         "requires OpenCV and Pillow")
    def test_low_contrast_stationary_terrain_is_distinct_from_motion_and_blank_frames(self):
        import numpy as np
        from PIL import Image

        rng = np.random.default_rng(7)
        pixels = rng.integers(98, 111, (360, 640), dtype=np.uint8)
        frame = Image.fromarray(pixels)
        self.assertTrue(stationary_terrain_patches(frame, frame))
        self.assertFalse(stationary_terrain_patches(frame, Image.fromarray(np.roll(pixels, 4, axis=0))))
        flat = Image.new("L", frame.size, 100)
        self.assertFalse(stationary_terrain_patches(flat, flat))

    def test_stall_depends_on_registered_motion_and_actual_forward_input(self):
        meter = FlightDisplacement()
        self.assertIsNone(meter.observe((0, 0), 0))
        self.assertIsNone(meter.observe((0.1, 0.1), 0))
        self.assertIsNone(meter.observe((0.2, 0), 1))
        report = meter.observe((0.1, 0.1), 2.2)
        self.assertTrue(report["stalled"])
        self.assertEqual(report["maximum_displacement_m"], 0.2)
        self.assertIsNone(meter.observe((0, 0), 2.2))
        self.assertIsNone(meter.observe((3, 0), 3.1))
        # A detour can return to its starting point without having been stationary.
        self.assertFalse(meter.observe((0, 0), 4.3)["stalled"])

    def run_reset(self, initial_mode, remount=True, oversized_first=False,
                  known_ground=None, marker_only=False):
        elapsed = 0
        current = initial_mode
        keys = []
        motions = []
        client = Mock()

        def key(value):
            nonlocal current
            keys.append(value)
            if oversized_first and len(keys) == 1:
                return
            current = "on_foot" if current == "flying" or not remount else "flying"

        def frame():
            nonlocal elapsed
            elapsed += 0.2
            return current

        client.key.side_effect = key
        response = {"bands": [{"scale": 1, "motion_px": 0}] * 2}
        with patch("azur_flight_height.time.monotonic", side_effect=lambda: elapsed), \
             patch("azur_flight_height.terrain_response", return_value=None if marker_only else response), \
             patch("azur_flight_height.stationary_terrain_patches", return_value=False):
            notice = (lambda _f: "体型过大，无法在此上坐骑" if len(keys) == 1 else "") if oversized_first else None
            result = reset_near_surface(client, frame, lambda f: f, motions.append,
                                        read_mount_notice=notice, known_ground=known_ground,
                                        read_ground_markers=(lambda _f: [(39, (818, 591))]) if marker_only else None)
        return keys, motions, result

    def test_natural_landing_precedes_remount_and_bounded_lift(self):
        keys, motions, result = self.run_reset("flying")
        self.assertEqual(keys, ["t", "t"])
        self.assertGreaterEqual(result["landing_seconds"], 1.8)
        self.assertGreaterEqual(result["still_pairs"], 3)
        self.assertEqual(motions[-1], None)
        self.assertEqual(set(motions[:-1]), {"space"})

    def test_on_foot_resume_only_requests_mount_once(self):
        keys, _, result = self.run_reset("on_foot")
        self.assertEqual(keys, ["t"])
        self.assertEqual(result["mode_after"], "flying")

    def test_known_ground_skips_a_redundant_fall_only_when_already_on_foot(self):
        keys, _, result = self.run_reset("on_foot", known_ground="verified_clearance_walk")
        self.assertEqual((keys, result["still_pairs"]), (["t"], 0))
        self.assertEqual(result["landing_basis"], "verified_clearance_walk")
        _, _, flight = self.run_reset("flying", known_ground="verified_clearance_walk")
        self.assertEqual(flight["landing_basis"], "stable_terrain")

    def test_marker_stability_requires_separated_ground_observations(self):
        _, _, result = self.run_reset("flying", marker_only=True)
        self.assertEqual(result["landing_basis"], "nearby_world_marker_stable")
        self.assertGreater(result["landing_seconds"], 6.5)

    def test_size_refusal_repositions_before_retry_and_releases_before_lifting(self):
        keys, motions, result = self.run_reset("on_foot", oversized_first=True)
        self.assertEqual(keys, ["t", "t"])
        walk, = result["clearance_walks"]
        self.assertIn(walk["direction"], ("w", "a", "s", "d"))
        self.assertLessEqual(walk["seconds"], 3)
        self.assertLess(motions.index(walk["direction"]), motions.index(None))
        self.assertLess(motions.index(None), motions.index("space"))

    def test_unknown_and_failed_remount_stop(self):
        with self.assertRaisesRegex(RuntimeError, "unknown mode"):
            self.run_reset("unknown")
        with self.assertRaisesRegex(RuntimeError, "no lift sent"):
            self.run_reset("on_foot", remount=False)


class FlightPlanTests(unittest.TestCase):
    def test_each_map_covers_both_edges_with_continuous_alternating_passes(self):
        for key, scene in SCENES.items():
            for entry in (None, (scene.east, scene.south)):
                with self.subTest(map=key, entry=entry):
                    route = list(lanes(scene, entry))
                    xs = sorted(a[0] for a, _ in route)
                    self.assertTrue(0 < xs[0] - scene.west <= 40)
                    self.assertTrue(0 < scene.east - xs[-1] <= 40)
                    for a, b in route:
                        self.assertEqual(a[0], b[0])
                        self.assertEqual({a[1], b[1]}, {scene.north, scene.south})
                    for (_, b), (c, _) in zip(route, route[1:]):
                        self.assertEqual(b[1], c[1])
                        self.assertEqual(abs(b[0] - c[0]), 80)
                    if entry:
                        self.assertEqual(route[0][0], (xs[-1], scene.south))
                    expected = sum(math.dist(a, b) for a, b in route) + 80 * (len(route) - 1)
                    self.assertEqual(route_plan(key, False, entry)["distance_m"], expected)

    def test_reference_world_coordinates_project_to_published_atlas_positions(self):
        anchors = (
            ("100000", (-227.32, -602.82), (3166.3, 6275.9)),
            ("101000", (648.93, 574.60), (4256.3, 4179.2)),
            ("200000", (-29.11, -61.35), (1311.4, 678.4)),
            ("701001", (-69.33, -2.98), (4061.1, 3284.6)),
        )
        for key, point, expected in anchors:
            with self.subTest(map=key):
                self.assertLess(math.dist(SCENES[key].atlas_xy(*point), expected), 0.08)


class PatrolTests(unittest.TestCase):
    def test_menu_frame_only_confirms_pause_and_never_runs_the_icon_detector(self):
        rows = [{"t": 0, "frame": "field.png", "hud": {"in_field": True}},
                {"t": 0.5, "frame": "menu.png", "hud": {}}]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sequence.json"
            path.write_text(json.dumps(rows), encoding="utf8")
            with patch.dict(sys.modules, {"rapidocr_onnxruntime": Mock()}), \
                 patch("azur_flight_scan.menu_visible", return_value=True), \
                 patch("azur_flight_scan.read_frame", return_value={"sighting": {"source": "field"}}) as read:
                events = rehearse(path, Mock())["events"]
        self.assertEqual(read.call_count, 1)
        self.assertTrue(events[0]["guidance_observable"])
        self.assertFalse(events[1]["guidance_observable"])
        self.assertIsNone(events[1]["sighting"])
        self.assertEqual(events[1]["actions"], ("notify_menu_confirmed",))

    def test_handoff_uses_the_adjacent_lane_in_planned_direction(self):
        self.assertEqual(next_adjacent_lane(42, [42, 39, 38], 70), 41)
        self.assertEqual(next_adjacent_lane(42, [42, 45], 70), 43)
        self.assertEqual(next_adjacent_lane(69, [], 70), 68)
        self.assertEqual(next_adjacent_lane(68, [], 70, direction=-1), 67)
    def test_fifth_distinct_failure_triggers_across_reload_only_on_same_lane(self):
        tracker = RouteFailureCounter()
        tracker.progress("100000/43", [10, 10], 30)
        for i in range(4):
            self.assertFalse(tracker.failed("100000/43", str(i), "blocked", [1, 2]))
        reloaded = RouteFailureCounter(tracker.state.copy())
        self.assertFalse(reloaded.failed("100000/43", "3", "same report", [1, 2]))
        self.assertTrue(reloaded.failed("100000/43", "4", "blocked", [1, 2]))
        self.assertEqual(len(reloaded.state["failures"]), 5)
        self.assertFalse(reloaded.failed("100000/44", "5", "blocked", [9, 2]))

    def test_hover_or_detour_does_not_clear_failures_but_registered_advance_does(self):
        tracker = RouteFailureCounter()
        tracker.progress("M/1", [0, 20], 16)
        tracker.failed("M/1", "one", "blocked", [0, 4])
        self.assertFalse(tracker.progress("M/1", [0, 20], 17))
        self.assertFalse(tracker.progress("M/1", [0, 20], 15.5))
        self.assertEqual(len(tracker.state["failures"]), 1)
        self.assertTrue(tracker.progress("M/1", [0, 20], 13.5))
        self.assertEqual(tracker.state["failures"], [])

    def test_two_second_switches_require_observed_new_leader(self):
        p = Patrol(2)
        self.assertEqual(p.observe(1.999, **FLIGHT), ("follow_lane",))
        self.assertEqual(p.observe(2, **FLIGHT), ("release_motion", "switch_leader_2"))
        self.assertEqual(p.observe(2.05), ())
        self.assertEqual(p.observe(2.1, **FLIGHT), ())
        second = {**FLIGHT, "leader": 2}
        self.assertEqual(p.observe(2.2, **second), ("follow_lane",))
        self.assertEqual(p.observe(4, **second), ("release_motion", "switch_leader_1"))
        self.assertEqual(p.observe(6, **second), ("release_motion", "notify_switch_unconfirmed"))

    def test_companion_appearance_after_switch_stops_without_waiting_for_timeout(self):
        p = Patrol(2)
        p.observe(2, **FLIGHT)
        self.assertEqual(p.observe(2.05, companions_stowed=False),
                         ("release_motion", "notify_unsafe_state"))
        self.assertEqual(p.observe(4, **FLIGHT), ())

    def test_sighting_wins_switch_deadline_and_latches_before_menu_confirmation(self):
        p = Patrol(2)
        self.assertEqual(p.observe(2, sighting=True, **FLIGHT),
                         ("release_motion", "open_menu_once", "notify_sighting"))
        self.assertEqual(p.observe(2.1, sighting=True, **FLIGHT), ())
        self.assertEqual(p.observe(2.3, menu=True), ("notify_menu_confirmed",))
        self.assertEqual(p.phase, "menu_open")
        self.assertEqual(p.observe(20, **FLIGHT), ())

    def test_sighting_after_switch_stops_even_during_visual_transition(self):
        p = Patrol(2)
        p.observe(2, **FLIGHT)
        self.assertIn("open_menu_once", p.observe(2.1, sighting=True, in_field=True))
        self.assertEqual(p.observe(4.1), ("notify_menu_unconfirmed",))
        self.assertEqual(p.observe(10, **FLIGHT), ())

    def test_already_open_menu_is_never_toggled_and_unknown_screen_gets_an_alert(self):
        self.assertEqual(Patrol(2).observe(2, sighting=True, menu=True),
                         ("release_motion", "notify_unsafe_state"))
        self.assertEqual(Patrol(2).observe(2, sighting=True),
                         ("release_motion", "notify_sighting", "notify_menu_unconfirmed"))

    def test_no_switch_or_navigation_on_unknown_party_flight_or_combat(self):
        for field, value in (("companions_stowed", False), ("safe_switch_pair", None),
                             ("flying", False), ("combat", True), ("combat", None),
                             ("leader", None), ("in_field", False)):
            with self.subTest(field=field):
                p = Patrol(2)
                self.assertEqual(p.observe(2, **{**FLIGHT, field: value}),
                                 ("release_motion", "notify_unsafe_state"))
                self.assertEqual(p.observe(4, **FLIGHT), ())


@unittest.skipUnless((MARKERS / GUIDE).is_file() and all(importlib.util.find_spec(x)
                     for x in ("cv2", "numpy", "PIL")), "requires the verified visual asset and OpenCV")
class OfflineIconTests(unittest.TestCase):
    def test_red_exclamation_with_only_a_pale_rim_is_not_a_white_backed_prompt(self):
        import cv2
        import numpy as np

        detector = SpecialIcon(guide_file())
        tile = np.full((*detector.red.shape, 3), 145, dtype=np.uint8)
        rim = cv2.dilate(detector.red, np.ones((3, 3), np.uint8)) != 0
        tile[detector.ink] = (200, 110, 95)
        tile[detector.paper & rim] = (239, 239, 235)
        frame = np.zeros((720, 1280, 3), np.uint8)
        h, w = tile.shape[:2]
        frame[270:270+h, 610:610+w] = tile
        self.assertIsNone(detector.find(frame))

    def test_warm_fabric_with_a_red_shaped_shadow_lacks_contrasting_ink(self):
        import numpy as np

        detector = SpecialIcon(guide_file())
        tile = np.full((49, 40, 3), (55, 70, 80), dtype=np.uint8)
        tile[detector.paper] = (231, 212, 210)
        tile[detector.ink] = (164, 131, 129)
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[200:249, 600:640] = tile
        self.assertIsNone(detector.find(frame))

    @unittest.skipUnless((MARKERS / MAP_ICON).is_file(), "requires the community map sprite")
    def test_special_map_marker_is_only_recognized_within_minimap(self):
        import numpy as np
        from PIL import Image

        detector = FlightIcons()
        with Image.open(map_icon_file()) as im:
            sprite = im.convert("RGBA").resize((21, 24), Image.Resampling.LANCZOS)
        frame = Image.new("RGBA", (1920, 1080), (73, 100, 127, 255))
        frame.alpha_composite(sprite, (900, 400))
        self.assertIsNone(detector.find(np.asarray(frame.convert("RGB"))))
        frame.alpha_composite(sprite, (120, 74))
        hit = detector.find(np.asarray(frame.convert("RGB")))
        self.assertEqual(hit["source"], "community_minimap_candidate")
        self.assertLess(math.dist(hit["bbox"][:2], (120, 74)), 3)

    @unittest.skipUnless((MARKERS / MAP_ICON).is_file(), "requires the community map sprite")
    def test_distance_marker_in_world_and_minimap_only_isolation(self):
        import numpy as np
        from PIL import Image, ImageDraw

        frame = Image.new("RGBA", (1280, 720), (40, 68, 50, 255))
        with Image.open(map_icon_file()) as im:
            sprite = im.convert("RGBA").resize((23, 27), Image.Resampling.LANCZOS)
        frame.alpha_composite(sprite, (510, 318))
        detector = FlightIcons()
        self.assertIsNone(detector.find(np.asarray(frame.convert("RGB"))))
        ImageDraw.Draw(frame).text((510, 352), "73m", fill="white")
        for width in (1280, 1920):
            rgb = np.asarray(frame.convert("RGB").resize((width, width * 9 // 16)))
            with self.subTest(width=width):
                result = detector.find(rgb)
                self.assertEqual(result["source"], "field_special_marker")
                self.assertLess(math.dist(result["bbox"][:2], [v * width / 1280 for v in (510, 318)]), 4)
                self.assertIsNone(FlightIcons(minimap_only=True).find(rgb))

    def test_low_contrast_distance_requires_separated_strokes(self):
        import numpy as np
        from azur_flight_scan import distance_glyphs
        from PIL import Image, ImageDraw

        image = Image.new("L",(36,18))
        ImageDraw.Draw(image).line((1,7,34,17),fill=255,width=2)
        self.assertFalse(distance_glyphs(np.asarray(image)>145))
        image = Image.new("L",(36,18))
        ImageDraw.Draw(image).rectangle((10,9,25,17),fill=255)
        self.assertFalse(distance_glyphs(np.asarray(image)>145))
        for tag in ("3m","61m","132m"):
            image = Image.new("L",(36,18))
            ImageDraw.Draw(image).text((6,3),tag,fill=255)
            self.assertTrue(distance_glyphs(np.asarray(image)>145),tag)

    def test_guide_compressed_at_different_scales_and_without_its_annotation_ring(self):
        import numpy as np
        from PIL import Image

        source = guide_file()
        detector = SpecialIcon(source)
        with Image.open(source) as image:
            glyph = image.convert("RGB").crop((682, 253, 722, 302))
        for scale in (0.65, 1, 1.65):
            frame = Image.new("RGB", (1280, 720), (58, 83, 89))
            frame.paste(glyph.resize((round(glyph.width * scale), round(glyph.height * scale)),
                                     Image.Resampling.LANCZOS), (220, 180))
            data = io.BytesIO()
            frame.save(data, format="JPEG", quality=80)
            with Image.open(data) as compressed, self.subTest(scale=scale):
                hit = detector.find(np.asarray(compressed))
                self.assertIsNotNone(hit)
                self.assertLess(math.dist(hit["bbox"][:2], (220, 180)), 4)
        # Erase the dot but preserve the prominent stem and white backing.
        frame = Image.new("RGB", (1280, 720))
        glyph.paste((238, 238, 234), (10, 31, 24, 44))
        frame.paste(glyph, (220, 180))
        self.assertIsNone(detector.find(np.asarray(frame)))


if __name__ == "__main__":
    unittest.main()
