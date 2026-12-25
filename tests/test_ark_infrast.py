import sys
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import ark_infrast as base


class BaseRecoveryTests(unittest.TestCase):
    def test_private_entry_never_selects_settings_or_accepts_unknown_directory(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(base,"pinned_bytes") as pinned:
            overlay = base.base_entry_resource(tmp,tmp)
            self.assertEqual(pinned.call_count,2)
            nodes = json.loads((overlay/"resource/tasks/base-entry.json").read_bytes())
            self.assertEqual(nodes["Infrast-Entry"]["onErrorNext"],[])
            self.assertNotIn("SwitchTheme",json.dumps(nodes))
            self.assertTrue(nodes["ReviewedBaseLabel"]["fullMatch"])
            self.assertEqual(nodes["ReviewedBaseLabel"]["maxTimes"],1)
            with self.assertRaises(FileExistsError):
                base.base_entry_resource(tmp,tmp)

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None


@unittest.skipUnless(Image, "Pillow required for live base recognition")
class BasePageTests(unittest.TestCase):
    @staticmethod
    def png(image):
        stream = BytesIO()
        image.save(stream, format="PNG")
        return stream.getvalue()

    def setUp(self):
        self.money = Image.new("RGB", (184, 84), "blue")
        ImageDraw.Draw(self.money).rectangle((15, 7, 90, 75), "gold")
        self.assist = Image.new("RGB", (177, 52), "grey")
        ImageDraw.Draw(self.assist).rectangle((5, 5, 55, 50), "purple")
        markers = {"InfrastTradeMoneyFlag.png":self.png(self.money),
                   "InfrastNotification.png":self.png(self.assist),
                   "DroneAssistTrade.png":self.png(self.assist), "tasks.json":b"{}"}
        mock = patch.object(base, "pinned_bytes", side_effect=lambda path, _: markers[path.name])
        mock.start()
        self.addCleanup(mock.stop)

    def page(self, money=True, assist=True, moved=0):
        frame = Image.new("RGB", (1280, 720))
        frame.paste(self.money if money else Image.new("RGB", self.money.size, "red"), (1007, 603))
        if assist:
            frame.paste(self.assist, (317+moved, 464))
        return self.png(frame.resize((1920, 1080)))

    def test_collection_requires_stable_visible_notice(self):
        def notice(y):
            frame=Image.new("RGB",(1280,720))
            if y is not None:
                frame.paste(self.assist,(1101,y))
            return self.png(frame.resize((1920,1080)))
        good=notice(42)
        base.check_page(".", "infrast-collect",good,good)
        for changed in (notice(None),notice(66)):
            with self.assertRaises(RuntimeError):
                base.check_page(".", "infrast-collect",good,changed)

    def test_money_and_assist_required_both_times(self):
        good = self.page()
        base.check_page(".", "infrast-drones", good, good)
        for old,new in ((good,self.page(False)), (self.page(False),good),
                        (good,self.page(assist=False)), (good,self.page(moved=20))):
            with self.assertRaises(RuntimeError):
                base.check_page(".", "infrast-drones", old, new)

    def test_resource_override_is_rejected(self):
        with patch.object(Path, "exists", return_value=True), self.assertRaisesRegex(RuntimeError,"override"):
            base.check_page(".", "infrast-drones", b"", b"")
