"""Scoped storefront navigation regression: synthetic public UI masks only."""
import io
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import gf2_home_navigation as h
import mumu_guest as g
import gf2_locked
from gf2_anniversary import unpack


def png(im):
    buf=io.BytesIO()
    im.save(buf,format="PNG")
    return buf.getvalue()


def fixture(bg=(45,55,72)):
    im=Image.new("RGB",(1920,1080),bg)
    for (x,y,x2,y2),pattern in h.HOME_LABELS:
        mask=unpack(pattern); cols=(x2-x+3)//4
        for i in range(mask.bit_length()):
            if mask>>i&1:
                xx=x+4*(i%cols); yy=y+4*(i//cols)
                for dx,dy in ((0,0),(1,0),(0,1)):
                    if xx+dx<x2 and yy+dy<y2:
                        im.putpixel((xx+dx,yy+dy),(255,255,255))
    mask=unpack(h.SHOP_MASK)
    for i in range(mask.bit_length()):
        if mask>>i&1:
            im.putpixel((h.RECT[0]+i%100,h.RECT[1]+i//100),(255,255,255))
    return im


class HomeShopTests(unittest.TestCase):
    def test_page_identity_and_bright_shape_survive_background_motion(self):
        a=h.home_shop_shape(png(fixture()))
        b=h.home_shop_shape(png(fixture((75,40,60))))
        self.assertTrue(g.same_control(h.PROFILE,a,b))

    def test_wrong_page_dimmed_modal_shifted_label_rejected(self):
        for case in ("shop-only","dimmed","hidden-footer","shifted-shop"):
            with self.subTest(case=case):
                im=fixture()
                if case=="shop-only":
                    label=im.crop(h.RECT)
                    im=Image.new("RGB",im.size,(45,55,72))
                    im.paste(label,h.RECT[:2])
                elif case=="dimmed":
                    im=im.point(lambda v:int(v*.7))
                elif case=="hidden-footer":
                    ImageDraw.Draw(im).rectangle(h.HOME_LABELS[3][0],fill=(45,55,72))
                else:
                    label=im.crop(h.RECT)
                    ImageDraw.Draw(im).rectangle(h.RECT,fill=(45,55,72))
                    im.paste(label,(h.RECT[0]+3,h.RECT[1]))
                with self.assertRaises(g.Blocked):
                    h.home_shop_shape(png(im))

    def test_fixed_entry_only_calls_scoped_navigation(self):
        from types import SimpleNamespace
        fake=SimpleNamespace(root=Path("fixture"),capture=lambda:(None,b"frame"))
        with patch.object(g,"checked_png",return_value=([1920,1080],{})) as checked, patch.object(
            gf2_locked,"record_frame",return_value={"probe":"sealed"}) as record, patch.object(
            g,"gesture",return_value={"status":"input_sent_effect_unverified"}) as tap:
            self.assertEqual(gf2_locked.enter_shop(fake)["status"],"input_sent_effect_unverified")
        checked.assert_called_once_with(b"frame",h.RECT,h.PROFILE)
        record.assert_called_once_with(fake.root,(None,b"frame"),h.RECT,h.PROFILE)
        tap.assert_called_once_with(fake.root,fake,"tap","sealed",h.POINT,reviewed=True,navigation=True,item=None)


class HomeShopCommandTests(unittest.TestCase):
    def setUp(self):
        from test_mumu_guest import GuestCliTests
        self.fake=GuestCliTests(methodName="runTest")
        self.fake.setUp()
        self.addCleanup(self.fake.doCleanups)
        self.fake.image=png(fixture())

    def probe(self):
        code,result=self.fake.cli("probe","--anchor",*map(str,h.RECT),"--anchor-profile",h.PROFILE)
        self.assertEqual(code,0,result)
        return result

    def tap(self,probe,point=h.POINT):
        return self.fake.cli("tap","--probe-proof",probe["probe"],"--reviewed-frame","--navigation","--xy",*map(str,point))

    def test_dynamic_two_frames_single_navigation_then_inspect(self):
        p=self.probe()
        frames=iter((png(fixture((42,22,60))),png(fixture((72,44,80))),png(fixture())))
        self.fake.on_capture=lambda:setattr(self.fake,"image",next(frames))
        code,result=self.tap(p)
        self.assertEqual(code,0,result)
        self.assertEqual(result["status"],"input_sent_effect_unverified")
        self.assertEqual(len(self.fake.inputs),1)
        self.fake.on_capture=None

    def test_second_frame_modal_or_wrong_coordinate_fail_before_input(self):
        p=self.probe()
        self.fake.expect_blocked(self.tap(p,(1775,726)),"only permits its reviewed control")
        im=fixture().point(lambda v:int(v*.6))
        frames=iter((png(fixture()),png(im)))
        self.fake.on_capture=lambda:setattr(self.fake,"image",next(frames))
        self.fake.expect_blocked(self.tap(p),"Full GF2 home identity")
        self.assertFalse(self.fake.inputs)


if __name__=="__main__":
    unittest.main()
