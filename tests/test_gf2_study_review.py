import sys
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from gf2_study_review import refresh_confirmation, same_confirmation, same_breakthrough
from supervised_evidence import Blocked, stamp


class StudyTests(unittest.TestCase):
    def test_breakthrough_excludes_only_animation_and_keeps_stage_balance_and_quote(self):
        from PIL import Image, ImageDraw
        def picture(point):
            pic=Image.new("RGB",(1920,1080),"black")
            ImageDraw.Draw(pic).rectangle((1230,844,1250,870),fill="white")
            pic.putpixel(point,(40,50,60))
            buf=BytesIO()
            pic.save(buf,format="PNG")
            return buf.getvalue()
        xy=[1241,859]
        original=picture((10,12))
        same_breakthrough(original,picture((1870,26)),xy)
        same_breakthrough(original,picture((1870,26)),xy,"异维构象VIII")
        with self.assertRaises(Blocked):
            same_breakthrough(original,picture((205,934)),xy,"异维构象VIII")
        with self.assertRaises(Blocked):
            same_breakthrough(original,original,xy,"异维构象IX")
        for pt in ((1750,56),(185,773),(960,427),(968,660),(1240,850)):
            with self.assertRaises(Blocked):
                same_breakthrough(original,picture(pt),xy)
        with self.assertRaises(Blocked):
            same_breakthrough(original,original,[730,859])

    def test_modal_must_match_and_balance_digits_must_not_change(self):
        from PIL import Image, ImageDraw
        def frame(sky=0, hud=0, cost=100):
            im = Image.new("RGB", (1920,1080), "black")
            draw = ImageDraw.Draw(im)
            draw.rectangle((0,0,1900,15), fill=(sky,sky,sky))
            draw.rectangle((1700,40,1720,63), fill=(hud,hud,hud))
            draw.rectangle((955,710,978,741), fill=(cost,cost,cost))
            draw.rectangle((1200,925,1220,950), fill="white")
            buf = BytesIO()
            im.save(buf, format="PNG")
            return buf.getvalue()
        original, xy = frame(), [1236,941]
        same_confirmation(original, frame(sky=190,hud=2), xy)
        with self.assertRaisesRegex(Blocked, "balance"):
            same_confirmation(original, frame(hud=80), xy)
        with self.assertRaisesRegex(Blocked, "confirmation changed"):
            same_confirmation(original, frame(cost=101), xy, reviewing_balance=True)
        with self.assertRaisesRegex(Blocked, "layout"):
            same_confirmation(original, original, [825,940])

    def test_refresh_preserves_reviewed_stage_and_rejects_latched_or_repeated_work(self):
        old = {"day":"2026-01-10", "at":"2026-01-10T07:00:00Z", "guest_identity":{"pid":1},
               "binding":{"vm_index":1}, "guest_proof":{"path":"proof"},
               "screens":{"primary":{"path":"before","sha256":"abc"},"orders":{}, "stage":{}},
               "facts":{"stage":"test","stamina":98,"confirm_xy":[1236,941],"runs":2}}
        prior = {"status":"reserved", "before":old, "history":[]}
        now = stamp("2026-01-10T07:02:00Z")
        def fresh(**facts):
            return {**old, "facts":{**old["facts"], **facts},
                    "screens":{"primary":{"path":"after","captured_at":"2026-01-10T07:01:30Z"}}}
        proof = {"integrity_sha256":"c"*64,"frame":{"sha256":"abc"}}
        with TemporaryDirectory() as folder, patch("mumu_guest.proof",return_value=proof), \
                patch("gf2_study_review.same_confirmation"):
            root = Path(folder)
            steps = root/"state/guest-steps"
            steps.mkdir(parents=True)
            for name in ("before","after"):
                (root/name).write_bytes(b"frame")
            for facts in ({"runs":3},{"stage":"other"},{"stamina":97},{"stamina":120}):
                with self.assertRaises(Blocked):
                    refresh_confirmation(root, prior, fresh(**facts), now)
            with self.assertRaises(Blocked):
                refresh_confirmation(root, {**prior,"history":[prior]}, fresh(), now)
            new = fresh(stamina=99)
            refresh_confirmation(root, prior, new, now)
            self.assertEqual(new["screens"]["stage"], old["screens"]["stage"])
            (steps/("c"*64+".json")).touch()
            with self.assertRaisesRegex(Blocked, "already recorded"):
                refresh_confirmation(root, prior, fresh(), now)
