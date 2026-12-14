import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur.sweep import Pilot, Survey, TrialEnd, checkpoint
from azur.sweep_height import classify_pair, probe, terrain_tiles


class TerrainTests(unittest.TestCase):
    def test_three_frame_tracks_reject_descent_and_frozen_feed(self):
        import numpy as np
        from PIL import Image
        from azur.sweep_height import stable_tracks

        a = np.random.default_rng(15).integers(0, 256, (720, 1280), dtype=np.uint8)

        def shift(x, y):
            return Image.fromarray(np.roll(a, (y, x), axis=(0, 1)))

        self.assertTrue(stable_tracks(shift(0, 0), shift(3, 1), shift(4, 1)))
        self.assertFalse(stable_tracks(shift(0, 0), shift(3, 8), shift(4, 8)))
        self.assertFalse(stable_tracks(shift(0, 0), shift(3, 1), shift(3, 1)))

    def test_two_dry_ends_defer_neighbouring_strips(self):
        import math

        with tempfile.TemporaryDirectory() as directory:
            survey = Survey("100000", Path(directory), [])
            loc = [1300, 1200]
            for point in (loc, [1350, 1250]):
                survey.plan.remember(dict(event="strip_end", gain=0, xy=point))
            _, a, b = survey.plan.target(loc)
            self.assertGreaterEqual(min(math.dist(loc, p) for p in (a, b)), 250 * survey.scale)
            self.assertEqual(survey.samples, 0)

    def test_measured_transfer_cost_filters_marginal_saving(self):
        with tempfile.TemporaryDirectory() as directory:
            s = Survey("100000", Path(directory), [])
            dest = [600 * s.scale, 0]
            nodes = [dict(Name="new", ArrivalMapId=s.key, LandingX=dest[0], LandingY=0)]
            self.assertIsNotNone(s.plan.transfer([0, 0], dest, nodes))
            for name in ("a", "b"):
                s.plan.remember(dict(event="landing_reserved", node=name, time="2026-01-01T10:00:00"))
                s.plan.remember(dict(event="landing_used", node=name, time="2026-01-01T10:00:55"))
            self.assertIsNone(s.plan.transfer([0, 0], dest, nodes))

    @staticmethod
    def frames(dy=1, right=True):
        from PIL import Image
        import numpy as np

        rng = np.random.default_rng(375)
        a, b = (rng.integers(0, 256, (720, 1280), dtype=np.uint8) for _ in range(2))
        # Moving foreground leaves holes through which only a few rocks are visible.
        for x in [205, 365, 818, 978] if right else [205, 285, 365]:
            for y in (302, 458):
                b[y + dy - 3 : y + dy + 55, x + 3 : x + 73] = a[y - 3 : y + 55, x - 3 : x + 67]
        return Image.fromarray(a), Image.fromarray(b)

    def test_small_ground_patches_survive_local_occlusion(self):
        self.assertEqual(classify_pair(*self.frames()), "tiles")

    def test_motion_one_sided_or_stale_frames_cannot_confirm_height(self):
        from PIL import Image

        a, b = self.frames(dy=-7)
        self.assertEqual(classify_pair(a, b), "vertical")
        self.assertEqual(classify_pair(a, a), "frozen")
        self.assertEqual(terrain_tiles(*self.frames(right=False)), "occluded")
        self.assertEqual(terrain_tiles(a, Image.new("L", a.size)), "occluded")

    def test_intervening_motion_resets_streak(self):
        client = Mock()
        with (
            patch("azur.sweep_height.mount_mode", return_value="flying"),
            patch("azur.sweep_height.time.sleep"),
            patch("azur.sweep_height.time.monotonic", side_effect=range(0, 200, 5)),
            patch("azur.sweep_height.classify_pair", side_effect=["tiles", "vertical", "legacy", "tiles"]),
        ):
            _, event = probe(client, attempts=4)
        self.assertEqual(event["stable_pairs"], 2)
        self.assertEqual(event["pairs"], ["tiles", "vertical", "legacy", "tiles"])
        self.assertEqual(client.backend.key_down.call_count, 4)

    def test_extension_has_hard_limit_and_stops_on_verified_reroute(self):
        client = Mock(survey_deadline=20, survey_extra=10, survey_rerouted=False)
        with patch("azur.sweep.time.monotonic", return_value=24):
            checkpoint(client)
            client.release.assert_not_called()
            client.survey_rerouted = True
            with self.assertRaises(TrialEnd):
                checkpoint(client)
        client.survey_rerouted = False
        with patch("azur.sweep.time.monotonic", return_value=30), self.assertRaises(TrialEnd):
            checkpoint(client)

    def test_live_path_needs_successor_and_a_real_position_change(self):
        with tempfile.TemporaryDirectory() as directory:
            survey = Survey("100000", Path(directory), [], low=True)
            loc = [500, 500]
            client = Mock(survey_deadline=None, survey_rerouted=False, survey_pending_reroute=None)
            pilot = Pilot(client, Mock(), survey, Mock(), loc, Mock())
            survey.append(dict(event="strip_start", section=[0, 0]))
            for _ in range(2):
                survey.append(dict(event="height_check", stable_pairs=0, xy=loc))

            def failed():
                survey.append(dict(event="height_check", stable_pairs=0, xy=loc))

            with patch.object(pilot, "level", side_effect=failed):
                self.assertFalse(pilot.leg(loc, 0))
            self.assertFalse(client.survey_rerouted)
            survey.append(dict(event="strip_start", section=[0, 1]))
            pilot.next_descent = float("inf")
            with patch.object(pilot, "observe", return_value=True):
                self.assertTrue(pilot.leg(loc, 0))
                self.assertFalse(client.survey_rerouted)
                pilot.loc = [650, 500]
                self.assertTrue(pilot.leg(pilot.loc, 0))
            self.assertTrue(client.survey_rerouted)
            self.assertEqual(survey.samples, 0)
            self.assertIn("reroute_confirmed", survey.track.read_text("utf8"))
