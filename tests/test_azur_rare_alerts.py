from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur.rare_alerts import EncounterAlerts, alerts, record, review


try:
    import PIL.Image as Image
except ImportError:
    Image = None


@unittest.skipIf(Image is None, "Pillow is needed to verify screenshot output")
class RareAlerts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.hit = {"source": "field_exclamation", "bbox": [50, 25, 70, 45], "score": .95}
        self.now = datetime(2026, 12, 9, tzinfo=timezone.utc)
        self.frame = Image.new("RGB", (160, 90), "white")

        def save(im, path):
            path.parent.mkdir(parents=True, exist_ok=True)
            im.save(path)

        dependency = patch("azur.rare_alerts.frame_file", side_effect=save)
        dependency.start()
        self.addCleanup(dependency.stop)

    def test_review_and_delivery_are_separate_from_candidate(self):
        result = record(self.root, self.frame, self.hit, stage="quest", now=self.now)
        self.assertEqual(result["status"], "candidate")
        with Image.open(result["marked_image"]) as im:
            self.assertEqual(im.getpixel((47, 22)), (255, 223, 0))
            self.assertEqual(im.getpixel((5, 88)), (0, 0, 0))
            self.assertEqual(self.frame.getpixel((5, 88)), (255, 255, 255))
        with self.assertRaises(ValueError):
            review(self.root, result["id"], "delivered", message_id="sent")
        with self.assertRaises(ValueError):
            review(self.root, result["id"], "confirmed")
        review(self.root, result["id"], "confirmed", label="Checked field marker")
        with self.assertRaises(ValueError):
            review(self.root, result["id"], "delivered")
        review(self.root, result["id"], "delivered", message_id="sent")
        self.assertEqual(alerts(self.root), [])

    def test_repeat_is_deduped_but_new_region_is_kept(self):
        record(self.root, self.frame, self.hit, stage="daily", now=self.now)
        newer = self.frame.copy()
        newer.putpixel((90, 10), (11, 11, 11))
        self.assertIsNone(record(self.root, newer, self.hit, stage="quest", now=self.now + timedelta(seconds=2)))
        self.assertIsNone(record(self.root, self.frame, self.hit, stage="legacy_puzzle", now=self.now + timedelta(minutes=1)))
        new = record(self.root, newer, {**self.hit, "bbox": [90, 30, 110, 50]}, stage="quest",
                     now=self.now + timedelta(seconds=2))
        self.assertEqual(new["stage"], "quest")
        self.assertEqual(len(alerts(self.root)), 2)

    def test_bounds_and_corrupted_image_are_not_deliverable(self):
        self.assertIsNone(record(self.root, self.frame, {**self.hit, "bbox": [-1, 9, 17, 33]}, stage="daily"))
        result = record(self.root, self.frame, self.hit, stage="daily")
        Path(result["marked_image"]).write_bytes(b"not the image")
        self.assertEqual(alerts(self.root), [])
        with self.assertRaises(ValueError):
            review(self.root, result["id"], "confirmed", label="marker")

    def test_moving_frame_with_same_visible_marker_is_not_alerted_repeatedly(self):
        observer = EncounterAlerts(self.root, "daily", Mock(find=Mock(return_value=self.hit)))
        with patch("azur_cloud.world", return_value=True), patch(
            "azur.rare_alerts.monotonic", side_effect=[30, 33, 36, 39, 50]
        ), patch("azur.rare_alerts._time", side_effect=[self.now, self.now + timedelta(seconds=20)]):
            self.assertIsNotNone(observer.observe(self.frame))
            for i in range(3):
                self.frame.putpixel((10, 10), (i, i, i))
                self.assertIsNone(observer.observe(self.frame))
            self.assertIsNotNone(observer.observe(self.frame))
            self.assertEqual(len(alerts(self.root)), 2)

    def test_cloud_capture_calls_observer_without_extra_frame_or_input(self):
        import numpy as np
        from azur_cloud import Cloud
        client = Cloud.__new__(Cloud)
        client.check = Mock()
        client.maa = Mock(cached_image=np.zeros((90, 160, 3), dtype=np.uint8))
        client.sightings = Mock()
        self.assertEqual(client.frame().size, (160, 90))
        client.maa.post_screencap.assert_called_once()
        client.sightings.observe.assert_called_once()
        client.check.assert_called_once()

    def test_observer_requires_world_and_does_not_supply_input(self):
        observer = EncounterAlerts(self.root, "quest", Mock(find=Mock(return_value=self.hit)))
        with patch("azur_cloud.world", return_value=False):
            self.assertIsNone(observer.observe(self.frame))
            self.assertEqual(alerts(self.root), [])
        observer.last_sample = -float("inf")
        with patch("azur_cloud.world", return_value=True):
            event = observer.observe(self.frame)
        self.assertEqual(event["stage"], "quest")
        self.assertIsNone(observer.observe(self.frame))
        self.assertEqual(len(alerts(self.root)), 1)


if __name__ == "__main__":
    unittest.main()
