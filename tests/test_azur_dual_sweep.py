import math
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur.sweep import CITY_MAP, MAPS, Survey, RADIUS, SPACING, INTERVAL, CORE_PX
from azur.patrol_area import CITY_CENTER, bypass, excluded, segment_allowed
from azur.session import Watch, Sighting
from azur_flight_scan import lanes, SCENES


class DualSurveyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def sample(self, s, x, y):
        return {
            "event": "sample",
            "map": s.key,
            "xy": [x * s.scale, y * s.scale],
            "inliers": 17,
            "from": 2,
            "to": 3,
            "flying": True,
        }

    def test_geometry_and_legacy_default(self):
        self.assertEqual((SPACING, RADIUS, INTERVAL), (160, 100, 1.0))
        for key, count in zip(MAPS, (14, 16)):
            s = Survey(key, self.root, [])
            self.assertEqual(len(s.cols), count)
            self.assertTrue(all(b - a == 160 for a, b in zip(s.cols, s.cols[1:])))
            self.assertLessEqual(max(s.cols[0], s.width - s.cols[-1]), 80)
            a, b = list(lanes(SCENES[key]))[:2]
            self.assertEqual(b[0][0] - a[0][0], 80)

    def test_reload_credits_each_disk_once_and_keeps_gap(self):
        s = Survey(MAPS[0], self.root, [])
        s.append(self.sample(s, 500, 500))
        s.append(self.sample(s, 500, 900))
        s.append(dict(event="obstacle", xy=[100, 200]))
        reloaded = Survey(s.key, self.root, [])
        self.assertEqual(s.summary(), reloaded.summary())
        self.assertEqual(len(reloaded.gaps), 1)
        self.assertTrue(reloaded.open[70, 50])
        self.assertFalse(reloaded.open[50, 50])
        self.assertTrue(reloaded.open[50, 59])  # Farthest corner is outside 100 m.
        remaining = int(reloaded.open.sum())
        reloaded.credit(self.sample(s, 500, 500))
        self.assertEqual(int(reloaded.open.sum()), remaining)
        self.assertFalse(Survey(CITY_MAP, self.root, []).samples)

    def test_rejected_observations_do_not_count(self):
        s = Survey(MAPS[0], self.root, [])
        for bad in ({"map": CITY_MAP}, {"flying": False}, {"from": 3}, {"inliers": 7}, {"xy": [0, math.nan]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                s.credit({**self.sample(s, 200, 200), **bad})
        self.assertEqual(s.samples, 0)
        self.assertEqual(s.summary()["remaining"], s.total)

    def test_group_priority_adds_no_coverage_and_preserves_night_flag(self):
        from azur.sweep_groups import group_locations

        rows = [
            {
                "worldId": 100,
                "members": [
                    {"position": [-1028, 0, 995]},
                    {"position": [-1027, 0, 994], "night": True},
                    {"position": [510, 0, 905], "boss": True},
                ],
            },
            {"worldId": 101, "members": [{"position": [0, 0, 0]}]},
        ]
        self.assertEqual(group_locations(rows, "100000", 10), [(211, 3)])
        s = Survey(MAPS[0], self.root, [(42, 42)] * 4, {(1, 1): 3, (12, 12): 1})
        self.assertEqual(s.summary()["local_groups"], 1)
        self.assertEqual(s.summary()["groups_left"], 2)
        self.assertEqual(s.summary()["night_spatial_gaps"], 1)
        self.assertEqual(s.total, int(s.open.sum()))
        self.assertFalse(s.summary()["complete"])
        s.credit(self.sample(s, 15, 15))
        self.assertEqual(s.summary()["groups_left"], 1)
        self.assertEqual(s.summary()["night_spatial_gaps"], 0)
        self.assertFalse(s.summary()["complete"])

    def test_low_survey_never_inherits_horizontal_only_data(self):
        from azur.sweep import radius_for_fix
        from azur.sweep_audit import audit

        old = Survey(MAPS[0], self.root, [])
        old.append(self.sample(old, 100, 100))
        s = Survey(MAPS[0], self.root, [], low=True)
        self.assertEqual(s.samples, 0)
        sample = self.sample(s, 100, 100)
        with self.assertRaises(ValueError):
            s.credit(sample)
        proof = dict(stable_pairs=2, xy=sample["xy"], age_s=2.0)
        for change in (dict(age_s=14), dict(stable_pairs=1), dict(xy=[0, 0])):
            with self.assertRaises(ValueError):
                s.credit(dict(sample, surface={**proof, **change}))
        s.append(dict(event="height_check", stable_pairs=2, xy=proof["xy"]))
        s.append(dict(sample, surface=proof))
        self.assertEqual(radius_for_fix(dict(sample, surface=proof), s.scale), 90)
        self.assertTrue(audit({s.key: s})[s.key]["identical_coverage"])
        self.assertGreater(int(s.open.sum()), int(old.open.sum()))

    def test_surface_probe_rejects_blank_or_descending_background(self):
        import numpy as np
        from PIL import Image
        from azur.sweep_height import surface_pair

        blank = Image.new("L", (1280, 720))
        self.assertFalse(surface_pair(blank, blank))
        rng = np.random.default_rng(13)
        pixels = rng.integers(0, 256, (144, 256), dtype=np.uint8)
        base = Image.fromarray(pixels).resize((1280, 720))
        self.assertTrue(surface_pair(base, Image.fromarray(np.roll(np.asarray(base), 4, axis=1))))
        self.assertFalse(surface_pair(base, Image.fromarray(np.roll(np.asarray(base), 9, axis=0))))

    def test_transient_flight_loss_releases_and_invalidates_descent(self):
        from azur.sweep_height import probe

        c = Mock()
        with (
            patch(
                "azur.sweep_height.mount_mode", side_effect=["flying", "unsafe", "flying", "flying", "flying"]
            ),
            patch(
                "azur_cloud.observed_hud",
                return_value=dict(
                    in_combat=False, loading=False, confirm_dialog=False, hazard_vignette=False
                ),
            ),
            patch("azur.sweep_height.time.sleep"),
        ):
            _, event = probe(c, attempts=1)
        self.assertEqual(event["stable_pairs"], 0)
        self.assertEqual(c.backend.key_down.call_count, 1)
        self.assertGreaterEqual(c.release.call_count, 3)

    def test_dated_flight_ledger_does_not_import_yesterdays_flight(self):
        first = Survey(MAPS[0], self.root, [])
        first.append(self.sample(first, 100, 100))
        today = self.root / "2026-12-14"
        today.mkdir()
        fresh = Survey(MAPS[0], today, [], charts=self.root)
        self.assertEqual(fresh.samples, 0)
        fresh.append(self.sample(fresh, 800, 800))
        self.assertEqual(Survey(MAPS[0], today, [], charts=self.root).samples, 1)
        self.assertEqual(Survey(MAPS[0], self.root, []).samples, 1)
        self.assertTrue(fresh.open[10, 10])

    def test_pre_recovery_samples_stay_in_log_but_cannot_close_holes(self):
        from azur.sweep_audit import audit

        s = Survey(MAPS[0], self.root, [], low=True)
        sample = self.sample(s, 550, 620)
        s.append(dict(event="height_check", stable_pairs=2, xy=sample["xy"]))
        s.append(dict(event="obstacle", xy=sample["xy"], reason="no_progress"))
        s.append(dict(sample, surface=dict(stable_pairs=2, xy=sample["xy"], age_s=3.5)))
        copy = Survey(MAPS[0], self.root, [], low=True)
        report = audit({s.key: copy})[s.key]
        self.assertEqual((report["samples"], report["excluded_unconfirmed"]), (0, 1))
        self.assertTrue(report["identical_coverage"])
        self.assertEqual(report["remaining"], s.total)
        self.assertEqual(len(s.track.read_text("utf8").splitlines()), 3)

    def test_edge_arrow_requires_concentric_ring(self):
        from PIL import Image, ImageDraw
        from azur_navigation import edge_player_ring

        im = Image.new("RGB", (1280, 720))
        draw = ImageDraw.Draw(im)
        draw.ellipse((618, 308, 662, 352), outline=(240, 175, 66), width=4)
        self.assertIsNone(edge_player_ring(im))
        draw.polygon([(630, 330), (646, 319), (647, 340)], fill=(255, 205, 70))
        self.assertLess(math.dist(edge_player_ring(im), (640, 330)), 2)

    def test_stationary_sample_requires_two_matching_positions(self):
        from azur.sweep_audit import replay

        s = Survey(MAPS[0], self.root, [])
        sample = dict(
            self.sample(s, 100, 100),
            basis="stationary_map_pair",
            inliers=310,
            before_inliers=102,
            before_xy=[102 * s.scale, 100 * s.scale],
        )
        for bad in ({"before_inliers": 12}, {"inliers": 10}, {"before_xy": [400, 800]}, {"basis": "guess"}):
            with self.assertRaises(ValueError):
                s.credit({**sample, **bad})
        s.credit(sample)
        self.assertEqual(s.samples, 1)
        self.assertTrue(replay(s, [sample])["identical_coverage"])

    def test_fill_uses_uncovered_cells_and_routes_around_failed_approach(self):
        s = Survey(MAPS[0], self.root, [])
        s.scope = "reviewed_perimeter_plus_margin"
        s.open[:] = False
        s.open[30:35, 30:36] = True
        s.open[60, 60] = True
        s.habitat_mask[60, 60] = True
        _, first, end = s.target([0, 0])
        self.assertEqual(first, end)
        self.assertLessEqual(math.dist(first, (605 * s.scale, 605 * s.scale)), 75 * s.scale)
        _, other, _ = s.target([0, 0], skip=[first])
        self.assertGreater(math.dist(other, first), 70 * s.scale)
        self.assertEqual(int(s.open.sum()), 31)

    def test_boss_bypass_preserves_cells_and_avoids_each_guard(self):
        from azur.quests.boss_retreat import _clear

        s = Survey(MAPS[0], self.root, [], bosses=[(4000, 4000), (4480, 3940)])
        start, end = (3200, 4000), (5200, 4000)
        via = s.route(start, end)
        self.assertTrue(via)
        self.assertTrue(s.unsafe((4000, 4000)))
        self.assertEqual(s.total, 44100)
        for a, b in zip([start, *via], [*via, end]):
            self.assertTrue(_clear(a, b, s.hazards))

    def test_independent_audit_detects_extra_credit_and_never_fills_a_hole(self):
        from azur.sweep_audit import replay

        s = Survey(MAPS[0], self.root, [])
        rows = [
            dict(self.sample(s, 140, 200), interval_s=1.04),
            dict(event="map_fix", xy=[50, 120]),
            dict(self.sample(s, 740, 900), interval_s=2.4),
        ]
        for row in rows:
            s.append(row)
        result = replay(s, rows)
        self.assertTrue(result["identical_coverage"])
        self.assertEqual(result["over_2s"], 1)
        self.assertEqual(result["events"]["sample"], 2)
        s.open[50, 50] = False
        self.assertFalse(replay(s, rows)["identical_coverage"])
        self.assertEqual(replay(s, rows)["different_cells"], 1)

    def test_dense_flight_closes_valley_grid_but_one_lost_strip_does_not(self):
        s = Survey(MAPS[0], self.root, [])
        for x in s.cols:
            if x != s.cols[3]:
                for y in range(20, s.width, 30):
                    s.credit(self.sample(s, x, y))
        self.assertFalse(s.summary()["complete"])
        self.assertIsNotNone(s.target([0, 0]))
        for y in range(20, s.width, 30):
            s.credit(self.sample(s, s.cols[3], y))
        self.assertTrue(s.summary()["complete"])
        self.assertIsNone(s.target([0, 0]))

    def test_dual_sighting_respects_existing_pause_and_sends_no_escape(self):
        from PIL import Image

        watcher = Watch(self.root, Mock())
        watcher.survey = True
        watcher.detector.find.return_value = {
            "source": "community_minimap_candidate",
            "bbox": [60, 55, 83, 79],
            "score": 0.91,
        }
        stop = self.root / "state/azur-kibo/STOP"
        stop.parent.mkdir(parents=True)
        original = "user-paused-azur-exploration-2000-01-01"
        stop.write_text(original, encoding="utf8")
        frame = Image.new("RGB", (1280, 720))
        release, menu = Mock(), Mock()
        with patch("azur.session.world", return_value=False), patch("azur.session.frame_file"):
            watcher.observe(frame, release, menu)
        release.assert_not_called()
        with (
            patch("azur.session.world", return_value=True),
            patch("azur.session.frame_file"),
            patch("azur.rare_alerts.record", return_value=None),
            self.assertRaises(Sighting),
        ):
            watcher.observe(frame, release, menu)
        release.assert_called_once()
        menu.assert_not_called()
        self.assertTrue(stop.read_text("utf8").startswith(original + "\nRare Kibo candidate"))
        self.assertTrue(watcher.latched)

    def test_tracked_marker_latches_hover_and_records_alert(self):
        from PIL import Image

        watcher = Watch(self.root, Mock())
        watcher.survey = True
        watcher.detector.find.return_value = dict(
            source="field_special_marker", bbox=[350, 320, 373, 347], score=0.75
        )
        calls = []

        def hover(frame):
            calls.append("brake")
            return dict(status="hover_confirmed")

        watcher.hover = hover
        frame = Image.new("RGB", (1280, 720))

        def save(im, path):
            path.parent.mkdir(parents=True, exist_ok=True)
            im.save(path)

        with (
            patch("azur.session.world", return_value=True),
            patch("azur.session.frame_file", save),
            patch("azur.rare_alerts.frame_file", save),
            self.assertRaises(Sighting),
        ):
            watcher.observe(frame, lambda: calls.append("release"), Mock())
        event = json.loads((self.root / "state/azur/latest-sighting.json").read_text("utf8"))
        self.assertEqual(calls, ["release", "brake"])
        self.assertEqual(event["hover"]["status"], "hover_confirmed")
        self.assertIn("rare_alert_id", event)
        self.assertNotIn("minimap_icon_projection", event)

    def test_city_bypass_preserves_the_whole_grid_and_old_teleport_buffer(self):
        x, y = CITY_CENTER
        inner_landmark = (x + 225, y)
        self.assertTrue(excluded(CITY_MAP, inner_landmark))
        self.assertFalse(excluded(CITY_MAP, inner_landmark, CORE_PX))
        start, end = (x, y - 500), (x, y + 500)
        via = bypass(CITY_MAP, start, end, CORE_PX)
        self.assertTrue(via)
        for p, q in zip([start, *via], [*via, end]):
            self.assertTrue(segment_allowed(CITY_MAP, p, q, CORE_PX))
        s = Survey(CITY_MAP, self.root, [inner_landmark])
        self.assertEqual(s.total, 62500)
        self.assertEqual(s.summary()["habitats_left"], 1)
        for x in s.cols:
            for y in range(20, s.width, 25):
                if not excluded(CITY_MAP, (x * s.scale, y * s.scale), CORE_PX):
                    s.credit(self.sample(s, x, y))
        self.assertEqual(s.summary()["habitats_left"], 0)
        self.assertTrue(s.summary()["complete"])

    def test_scope_does_not_grant_other_world_stages_input(self):
        from azur.session import connect

        for flags in (
            {"survey_under_exploration_pause": True},
            {"survey": True, "farm": True},
            {"survey": True, "quest": True},
        ):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                with connect(True, **flags):
                    self.fail("Unexpected game session")

    def test_travel_has_no_coverage_without_a_confirmed_switch(self):
        s = Survey(MAPS[0], self.root, [])
        s.append(dict(event="map_fix", xy=[500, 500], inliers=305))
        s.append(dict(event="dim_badges", xy=[700, 700], target=2))
        s.append(dict(event="unchanged_leader", xy=[1000, 1000], leader=2, target=3))
        report = Survey(s.key, self.root, []).summary()
        self.assertEqual((report["samples"], report["pct"]), (0, 0))

    def test_boundary_is_tied_to_local_evidence_and_never_drops_hosts(self):
        folder = self.root / "state/azur/dual-160m"
        folder.mkdir(parents=True)
        proofs = self.root / "evidence/azur/dual-reviews"
        proofs.mkdir(parents=True)
        images = []
        for f in ("n.png", "s.png"):
            (proofs / f).write_bytes(f.encode())
            images.append(dict(inliers=200, file=f, sha256=hashlib.sha256(f.encode()).hexdigest()))
        points = [
            [2000, 2000],
            [3000, 2000],
            [4100, 2000],
            [5000, 2000],
            [5000, 3000],
            [5000, 5000],
            [4200, 5000],
            [3350, 5000],
            [2200, 5000],
            [2000, 5000],
            [2000, 3200],
        ]
        path = folder / "bounds-100000.json"
        path.write_text(
            json.dumps(
                dict(map="100000", basis="reviewed_map_red_perimeter", sources=images, atlas_xy=points)
            ),
            encoding="utf-8",
        )
        s = Survey("100000", folder, [(1300, 1600)])
        self.assertLess(s.total, 44100)
        self.assertTrue(s.open[s.habitats[0]])
        self.assertEqual(s.summary()["habitats_left"], 1)
        (proofs / "n.png").write_bytes(b"altered")
        with self.assertRaises(ValueError):
            Survey("100000", folder, [])

    def test_sighting_close_checks_exact_timestamp_and_original_scope(self):
        from azur.handoff import close_after_share

        event_id = "b" * 32
        folder = self.root / "evidence/azur/sightings" / event_id
        folder.mkdir(parents=True)
        image = folder / "hit.png"
        image.touch()
        latest = self.root / "state/azur/latest-sighting.json"
        latest.parent.mkdir(parents=True)
        latest.write_text(json.dumps(dict(id=event_id, screenshot=str(image), time="T", window={"hwnd": 1})))
        marker = self.root / "state/azur-kibo/STOP"
        marker.parent.mkdir(parents=True)
        prefix = "user-paused-azur-exploration-2000-01-01\n"
        with patch("azur.handoff._close", return_value={"status": "closed"}) as close:
            for invalid in (prefix + "Rare Kibo candidate at other", "other\nRare Kibo candidate at T"):
                marker.write_text(invalid)
                with self.assertRaises(RuntimeError):
                    close_after_share(self.root, event_id, True)
            close.assert_not_called()
            marker.write_text(prefix + "Rare Kibo candidate at T\n")
            self.assertEqual(close_after_share(self.root, event_id, True)["status"], "closed")
            close.assert_called_once()
