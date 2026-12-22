import datetime as dt
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import gf2_tea as tea
from gf2_prewar import check_journal
from supervised_evidence import Blocked, save, sha


class TeaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.steps = self.root/"state/guest-steps"
        self.steps.mkdir(parents=True)
        self.now = dt.datetime(2030,1,10,20,59,tzinfo=dt.timezone.utc)

    def image(self, change=None):
        from PIL import Image, ImageDraw
        picture = Image.new("RGB",(1920,1080),"white")
        draw = ImageDraw.Draw(picture)
        draw.rectangle((820,475,1060,510),fill=(245,111,26))
        draw.rectangle((1100,780,1340,845),fill="black")
        draw.rectangle((1225,801,1250,831),fill="white")
        if change:
            picture.putpixel(change,(12,34,56))
        buf=BytesIO()
        picture.save(buf,format="PNG")
        return buf.getvalue()

    def test_only_background_changes_pass(self):
        original = self.image()
        tea.same_dialog(original,self.image((900,900)))
        for point in ((1060,488),(1080,525),(1244,813),(105,346),(510,812)):
            with self.subTest(point=point), self.assertRaises(Blocked):
                tea.same_dialog(original,self.image(point))

    def test_confirmation_uses_original_key_and_expires_at_reset(self):
        old=self.image()
        (self.root/"a.png").write_bytes(old)
        identity={"pid":42}
        origin={"identity":identity,"captured_at":self.now.isoformat(),
                "frame":{"path":"a.png","sha256":sha(old)},"integrity_sha256":"a"*64}
        fresh={**origin,"integrity_sha256":"b"*64}
        before={"at":self.now.isoformat(),"facts":{"confirm_xy":[1244,813]}}
        with patch.object(tea,"original_proof",return_value=origin):
            def check(probe=fresh,xy=(1244,813),seconds=2):
                return tea.check_confirmation(self.root,before,probe,old,xy,self.now+dt.timedelta(seconds=seconds))
            self.assertIs(check(),origin)
            for kwargs in ({"seconds":60},{"xy":(1245,813)},{"probe":{**fresh,"identity":{"pid":7}}},
                           {"probe":{**fresh,"navigation_anchor":{"rect":[1,2,3,4]}}}):
                with self.assertRaises(Blocked):
                    check(**kwargs)

    def test_legacy_and_new_submission_keys_cannot_be_replayed(self):
        def step(key,item):
            save(self.steps/(key*64+".json"),{"game":"gf2","item":item,"probe_sha256":key*64,
                                           "submitted_at":self.now.isoformat()})
        def review():
            check_journal(self.root,"2030-01-10","b"*64,item="tea")
        with self.assertRaises(Blocked):
            review()
        step("a",None)
        review()
        step("c","tea")
        with self.assertRaises(Blocked):
            review()
        step("c",None)
        step("b",None)
        with self.assertRaises(Blocked):
            review()
        save(self.steps/("b"*64+".json"),{"action":"tap","item":"tea"})
        with self.assertRaises(Blocked):
            review()

    def test_ambiguous_and_already_submitted_tea_cannot_be_cancelled(self):
        for status in ("unknown","verified","reviewed_no_submission"):
            with self.assertRaises(Blocked):
                tea.cancelled_before_input(self.root,{"status":status},"unused",self.now)
