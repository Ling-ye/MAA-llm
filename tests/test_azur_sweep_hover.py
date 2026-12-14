import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur.sweep_hover import stop_and_verify


class FlightStopTests(unittest.TestCase):
    def test_ingress_avoids_recent_landing_without_marking_it_scanned(self):
        import tempfile
        from azur.sweep import Survey
        with tempfile.TemporaryDirectory() as folder:
            area = Survey("100000",Path(folder),[(340,340),(360,360),(3000,3000)])
            area.gaps = [{"xy":[7000,7000]}]
            first = area.ingress()
            self.assertNotEqual(first,area.ingress([first]))
            self.assertEqual(area.samples,0)

    def test_pulsing_player_ring_near_northern_boundary(self):
        from PIL import Image, ImageDraw
        from azur_navigation import edge_player_ring
        image = Image.new("RGB", (1280,720))
        draw = ImageDraw.Draw(image)
        draw.ellipse((620,317,659,355),outline=(250,185,60),width=5)
        self.assertIsNone(edge_player_ring(image))
        draw.polygon([(630,327),(631,341),(650,343)], fill=(255,205,70))
        self.assertIsNotNone(edge_player_ring(image))

    def test_inside_guard_requests_reposition_before_moving(self):
        from azur.sweep import Pilot
        c, area = Mock(), Mock()
        area.unsafe.return_value = True
        with self.assertRaisesRegex(RuntimeError, "Reposition before"):
            Pilot(c, Mock(), area, Mock(), [22, 19], Mock()).run()
        area.target.assert_not_called()
        c.release.assert_called_once()
        c.backend.key_down.assert_not_called()

    def run_probe(self, motion, *, mode="flying", frozen=False):
        frame = Mock()
        capture = Mock(return_value=frame) if frozen else Mock(side_effect=lambda: Mock())
        brake = Mock()
        with patch("azur.sweep_hover.mount_mode", return_value=mode), patch(
            "azur.sweep_hover.minimap_translation",
            side_effect=[((d, 0), 16) if d is not None else None for d in motion],
        ):
            result = stop_and_verify(frame, capture, brake, sleep=lambda _: None)
        return result, brake.call_count

    def test_brake_and_verify(self):
        result, taps = self.run_probe([0.1, 0.2, 0.1])
        self.assertEqual((result["status"], taps), ("hover_confirmed", 1))

    def test_second_brake_requires_two_positive_motion_readings(self):
        result, taps = self.run_probe([4, 3, 0.1, 0.2, 0.2])
        self.assertEqual((result["status"], taps), ("hover_confirmed", 2))
        result, taps = self.run_probe([3] * 6)
        self.assertEqual((result["status"], taps), ("unconfirmed", 2))

    def test_uncertain_frozen_or_ground_frames_do_not_confirm_hover(self):
        for motion, frozen in (([None]*6, False), ([0]*6, True)):
            result, taps = self.run_probe(motion, frozen=frozen)
            self.assertEqual((result["status"], taps), ("unconfirmed", 1))
        self.assertEqual(self.run_probe([],mode="on_foot")[1], 0)
