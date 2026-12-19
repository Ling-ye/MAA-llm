import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_explore_storage as storage


class Backpack(unittest.TestCase):
    def test_extra_pairs_must_remain_in_bag_and_depot(self):
        pair = (storage.BAG[4], storage.DEPOT[7])
        self.assertEqual(storage.reviewed_pairs([[list(p) for p in pair]]), [pair])
        for wrong in [((941, 650), pair[1]), (pair[0], (480, 521)), pair[::-1]]:
            with self.assertRaises(ValueError):
                storage.reviewed_pairs([wrong])

    def test_transfer_requires_matching_proofs_and_no_unresolved_action(self):
        import json
        from endfield_explore import Journal
        from PIL import Image

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            book = Journal(root)
            book.bind("owner")
            runs = root / "runs"
            runs.mkdir()
            ref = runs / "reference.png"
            Image.new("RGB", (1280, 720)).save(ref)
            (book.directory / "materials.local.json").write_text(
                json.dumps(
                    {"account": "owner", "image": "runs/reference.png", "sha256": storage.digest(ref)}
                ),
                encoding="utf8",
            )
            game = Mock(root=root, owner="owner")
            game.wait.return_value = True

            def save(label):
                image = runs / (label + ".png")
                image.write_bytes(label.encode())
                return image

            game.save.side_effect = save
            pair = storage.MATERIALS[0]
            with (
                patch("time.sleep"),
                patch.object(storage, "inspect_bag", side_effect=[(40, True)] * 3 + [(39, True)] * 2),
                patch.object(storage, "find_stack", side_effect=[pair, pair, None, None]),
            ):
                self.assertEqual(storage.store_here(game, book), 39)
            game.ctl.post_click.assert_called_once_with(*pair[0])
            game.ctl.post_key_up.assert_called_once_with(16)
            self.assertNotIn("storage_pending", book.data)
            self.assertFalse(Journal(root).audit())
            self.assertEqual(book.data["storage"][0]["remaining"], 39)
            (runs / "store-after.png").write_bytes(b"changed")
            self.assertTrue(Journal(root).audit())
            book.data["storage_pending"] = {"status": "submitting"}
            with self.assertRaises(RuntimeError):
                storage.store_here(game, book)
            game.ctl.post_click.assert_called_once_with(*pair[0])

    def test_capacity_recheck_requires_matching_number_and_label(self):
        g = Mock()
        for zoom in ("38/40", "容量39/40", "容量40/40", "容量38/401"):
            g.observe.side_effect = ["背包|38/40|武陵仓库|一键存放", zoom]
            with self.assertRaises(RuntimeError):
                storage.inspect_bag(g)
        g.observe.side_effect = ["背包|38/40|武陵仓库|一键存放", "容量38/40"]
        self.assertEqual(storage.inspect_bag(g), (38, True))
        g.ctl.post_click.assert_not_called()

    def test_capacity(self):
        self.assertEqual(storage.capacity("背包 容量 40/40"), 40)
        self.assertEqual(storage.capacity("容量34/40背包"), 34)
        for value in ("背包容量41/40", "容量40/40", "背包容量4/4000", "背包容量40/40容量31/40"):
            with self.assertRaises(RuntimeError):
                storage.capacity(value)

    def test_pending_prevents_input(self):
        g = Mock()
        book = SimpleNamespace(data={"storage_pending": {"status": "submitting"}})
        with self.assertRaises(RuntimeError):
            storage.ensure_space(g, book, None)
        g.ctl.post_click.assert_not_called()
        g.ctl.post_click_key.assert_not_called()

    def test_expense_or_loss(self):
        g = Mock()
        for text in ("丢弃", "销毁", "出售", "购买扩容", "消耗", "确认"):
            g.observe.return_value = "武陵仓库 背包 容量40/40 一键存放" + text
            with self.assertRaises(RuntimeError):
                storage.inspect_bag(g)

    def test_room_keeps_stacks_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = SimpleNamespace(data={}, directory=Path(tmp))
            (book.directory / "materials.local.json").touch()
            g = Mock()
            g.current.location = {}
            g.observe.return_value = "背包容量39/40"
            with patch.object(storage, "bag_toggle") as toggle:
                self.assertFalse(storage.ensure_space(g, book, Mock()))
            self.assertEqual(toggle.call_count, 2)
            g.ctl.post_click.assert_not_called()
            g.walk.assert_not_called()

    def test_similar_icon_and_ambiguous_target(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("requires numpy")
        ref = np.zeros((720, 1280, 3), dtype=np.uint8)
        (x, y), (u, w) = storage.MATERIALS[1]
        pattern = np.random.default_rng(1).integers(0, 256, (35, 48, 3), dtype=np.uint8)
        ref[y - 23 : y + 12, x - 24 : x + 24] = pattern
        ref[w - 23 : w + 12, u - 24 : u + 24] = pattern
        frame = ref.copy()
        self.assertEqual(storage.find_stack(frame, ref), ((x, y), (u, w)))
        frame[w - 23 : w + 12, u - 24 : u + 24] = 0
        self.assertIsNone(storage.find_stack(frame, ref))
        frame = ref.copy()
        frame[y - 23 : y + 12, 802 - 24 : 802 + 24] = pattern
        self.assertIsNone(storage.find_stack(frame, ref))
