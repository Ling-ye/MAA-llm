"""Offline contract tests for the scoped anniversary overview return."""
import io
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gf2_anniversary as a
import mumu_guest as g
import gf2_locked


def save(im):
    out = io.BytesIO()
    im.save(out,format="PNG")
    return out.getvalue()


def fixture():
    # Synthetic UI layout. Public text-mask signatures are painted as mere
    # square tiles; no original image (nor account data) ships in the tests.
    im = Image.new("RGB",(1920,1080),(48,30,74))
    art = Image.frombytes("RGB",a.ART_SIZE,a.ART)
    x,y,x2,y2 = a.ART_BOX
    im.paste(art.resize((x2-x,y2-y),Image.Resampling.NEAREST),(x,y))
    for box,pattern in a.LABELS:
        x,y,x2,y2=box
        mask=a.unpack(pattern)
        cols=(x2-x+3)//4
        for i in range(mask.bit_length()):
            if mask>>i&1:
                xx=x+4*(i%cols); yy=y+4*(i//cols)
                for dx,dy in ((0,0),(1,0),(0,1)):
                    if xx+dx<x2 and yy+dy<y2:
                        im.putpixel((xx+dx,yy+dy),(255,255,255))
    mask=a.unpack(a.ARROW)
    for i in range(mask.bit_length()):
        if mask>>i&1:
            im.putpixel((a.RECT[0]+i%80,a.RECT[1]+i//80),(255,255,255))
    return im


class AnniversaryPageTests(unittest.TestCase):
    def test_positive_and_animated_arrow_background(self):
        im=fixture()
        shape=a.overview_shape(save(im))
        mask=a.unpack(a.ARROW)
        # Move the surrounding colour without changing arrow or page identity.
        for yy in range(74):
            for xx in range(80):
                if not mask>>(yy*80+xx)&1:
                    im.putpixel((a.RECT[0]+xx,a.RECT[1]+yy),(65,40,90))
        other=a.overview_shape(save(im))
        self.assertTrue(g.same_control(a.PROFILE,shape,other))

    def test_reject_arrow_alone_shifted_arrow_and_overlay(self):
        for kind in ("arrow-only","shifted","dimmed","modal","wrong-caption"):
            with self.subTest(kind=kind):
                im=fixture()
                if kind=="arrow-only":
                    arrow=im.crop(a.RECT)
                    im=Image.new("RGB",im.size,(48,30,74))
                    im.paste(arrow,a.RECT[:2])
                elif kind=="shifted":
                    arrow=im.crop(a.RECT)
                    ImageDraw.Draw(im).rectangle(a.RECT,fill=(48,30,74))
                    im.paste(arrow,(a.RECT[0]+3,a.RECT[1]))
                elif kind=="dimmed":
                    im=im.point(lambda v:int(v*.6))
                elif kind=="modal":
                    ImageDraw.Draw(im).rectangle((600,370,1350,750),fill=(70,70,70))
                else:
                    ImageDraw.Draw(im).rectangle(a.LABELS[0][0],fill=(48,30,74))
                with self.assertRaises(g.Blocked):
                    a.overview_shape(save(im))

    def test_home_requires_both_calibrated_controls(self):
        with patch.object(g,"checked_png",side_effect=[None,g.Blocked("not activity")]) as read:
            self.assertFalse(a.home_verified(b"fixture"))
            self.assertEqual(read.call_count,2)
        with patch.object(g,"checked_png",return_value=None) as read:
            self.assertTrue(a.home_verified(b"fixture"))
            self.assertEqual(read.call_count,2)


class AnniversaryCommandTests(unittest.TestCase):
    def setUp(self):
        from test_mumu_guest import GuestCliTests
        self.fake=GuestCliTests(methodName="runTest")
        self.fake.setUp()
        self.addCleanup(self.fake.doCleanups)
        self.fake.image=save(fixture())

    def probe(self):
        result=self.fake.cli("probe","--anchor",*map(str,a.RECT),"--anchor-profile",a.PROFILE)
        self.assertEqual(result[0],0,result)
        return result[1]

    def tap(self,p):
        return self.fake.cli("tap","--probe-proof",p["probe"],"--reviewed-frame","--navigation","--xy",*map(str,a.POINT))

    def test_one_per_process_and_two_home_frames(self):
        p=self.probe()
        with patch.object(a,"home_verified",side_effect=[False,True,True]) as home:
            code,result=self.tap(p)
        self.assertEqual(code,0,result)
        self.assertEqual(result["status"],"anniversary_home_verified")
        self.assertEqual(home.call_count,3)
        receipt=g.load(self.fake.root/result["anniversary_result"])
        self.assertEqual(receipt["status"],"anniversary_home_verified")
        self.assertEqual(len(receipt["home_probes"]),2)
        self.assertNotEqual(*receipt["home_probes"])
        g.guard_replay(self.fake.root)  # ordinary next step remains enabled
        self.assertEqual(len(self.fake.inputs),1)
        self.fake.expect_blocked(self.tap(self.probe()),"already submitted in this guest")
        self.assertEqual(len(self.fake.inputs),1)

    def test_unknown_home_does_not_resend(self):
        p=self.probe()
        with patch.object(a,"home_verified",return_value=False):
            code,result=self.tap(p)
        self.assertEqual(code,3,result)
        self.assertEqual(result["status"],"unknown_after_submission")
        self.assertTrue(result["do_not_retry"])
        self.fake.expect_blocked(self.tap(self.probe()),"previous guest input unconfirmed")
        self.assertEqual(len(self.fake.inputs),1)

    def test_other_page_or_control_never_submits(self):
        p=self.probe()
        result=self.fake.cli("tap","--probe-proof",p["probe"],"--reviewed-frame","--navigation","--xy","72","64")
        self.fake.expect_blocked(result,"only permits its reviewed control")
        self.assertFalse(self.fake.inputs)
        im=fixture()
        ImageDraw.Draw(im).rectangle((600,370,1300,750),fill=(70,70,70))
        self.fake.image=save(im)
        self.fake.expect_blocked(self.tap(p),"Anniversary overview")
        self.assertFalse(self.fake.inputs)

    def test_fixed_entry_only_uses_scoped_profile(self):
        from types import SimpleNamespace
        fake=SimpleNamespace(root=Path("fixture"),capture=lambda:(None,b"frame"))
        with patch.object(g,"checked_png",return_value=([1920,1080],{})) as checked, patch.object(
            gf2_locked,"record_frame",return_value={"probe":"sealed"}) as record, patch.object(
            g,"gesture",return_value={"status":"anniversary_home_verified"}) as action:
            result=gf2_locked.exit_anniversary(fake)
        self.assertEqual(result["status"],"anniversary_home_verified")
        checked.assert_called_once_with(b"frame",a.RECT,a.PROFILE)
        record.assert_called_once_with(fake.root,(None,b"frame"),a.RECT,a.PROFILE)
        action.assert_called_once_with(fake.root,fake,"tap","sealed",a.POINT,reviewed=True,navigation=True,item=None)


if __name__=="__main__":
    unittest.main()
