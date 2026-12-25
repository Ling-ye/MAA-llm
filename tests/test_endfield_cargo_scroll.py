import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image, ImageDraw

from endfield_cargo_scroll import card_grid, read_scrolled_blue, find_blue_card


def fake_card_grid(*,offset=0):
    img=Image.new("RGB",(1280,720),(35,35,35)); d=ImageDraw.Draw(img)
    for y in (148+offset,260+offset,372+offset,484+offset):
        for col in range(1,6):
            x=47+74*(col-1)
            if 142<=y<=500:
                d.rectangle((x,y,x+63,y+62),fill=(250,250,250))
                d.rectangle((x+8,y+11,x+50,y+40),fill=(50,90,150))
    return img


def fake_tooltip(col=2,top=4):
    img=Image.new("RGB",(1280,720),(35,35,35)); d=ImageDraw.Draw(img)
    x=47+74*(col-1)+68
    d.rectangle((x,top,x+290,top+41),fill=(175,202,50))
    return img


class ScrolledCargoTest(unittest.TestCase):
    def test_shifted_grid_recomputes_actual_card_coordinates(self):
        self.assertIn((2,350),card_grid(fake_card_grid(offset=-22)))
        self.assertNotIn((2,372),card_grid(fake_card_grid(offset=-22)))
        self.assertNotIn((2,126),card_grid(fake_card_grid(offset=-22)))

    def test_exact_blue_iron_warehouse_label_required(self):
        f,d=fake_card_grid(offset=-22),fake_tooltip()
        with patch("endfield_cargo_review.read_regions",side_effect=[["151","20"],["蓝铁装备原件","仓储151"]]):
            self.assertEqual(read_scrolled_blue(f,d,(2,350),None),["蓝铁装备原件","151","151","20"])
        for values in (["蓝铁装备原件","151"],["高晶装备原件","仓储151"]):
            with patch("endfield_cargo_review.read_regions",side_effect=[["151","20"],values]):
                with self.assertRaises(ValueError): read_scrolled_blue(f,d,(2,350),None)

    def test_no_ambiguous_or_moved_card(self):
        f,d=fake_card_grid(),fake_tooltip()
        with self.assertRaises(ValueError):
            read_scrolled_blue(f,d,(2,350),None)
        with patch("endfield_cargo_review.read_regions",return_value=["151","50"]):
            with self.assertRaises(ValueError): read_scrolled_blue(f,d,(2,372),None)

    def test_empty_grid_search_is_bounded_and_never_selects(self):
        class Controller:
            count=0
            def post_swipe(self,*a):
                self.count+=1
                outer=self
                class Job:
                    succeeded=True
                    def wait(self): return self
                return Job()
        ctl=Controller()
        with tempfile.TemporaryDirectory() as td:
            directory=Path(td); initial=directory/"initial.png"
            fake_card_grid().save(initial)
            def capture(role):
                p=directory/(role+".png"); fake_card_grid(offset=-22*ctl.count).save(p); return p
            with patch("endfield_cargo_scroll.candidate_geometry",return_value=[]),patch("endfield_cloud_regions.cargo_unchanged",return_value=True),patch("endfield_mxu_basic.match_review"):
                with self.assertRaisesRegex(ValueError,"bounded"): find_blue_card(ctl,initial,directory,lambda:None,capture,recognize=lambda x:x,sleep=lambda _:None)
        self.assertEqual(ctl.count,3)

    def test_state_change_after_scroll_stops(self):
        class Controller:
            count=0
            def post_swipe(self,*a):
                self.count+=1
                class Job:
                    succeeded=True
                    def wait(self): return self
                return Job()
        ctl=Controller()
        with tempfile.TemporaryDirectory() as td:
            directory=Path(td); initial=directory/"initial.png"; fake_card_grid().save(initial)
            def capture(role): return initial
            with patch("endfield_cargo_scroll.candidate_geometry",return_value=[]),patch("endfield_cloud_regions.cargo_unchanged",side_effect=[True,False]),patch("endfield_mxu_basic.match_review"):
                with self.assertRaisesRegex(ValueError,"changed while"): find_blue_card(ctl,initial,directory,lambda:None,capture,recognize=lambda x:x,sleep=lambda _:None)
        self.assertEqual(ctl.count,1)

    def test_candidate_frame_change_is_not_just_geometry(self):
        from endfield_cargo_scroll import same_card
        current=fake_card_grid(); changed=current.copy()
        ImageDraw.Draw(changed).rectangle((128,382,171,420),fill=(222,35,42))
        self.assertIn((2,372),card_grid(changed))
        self.assertFalse(same_card(current,changed,2,372))
        self.assertTrue(same_card(current,current.copy(),2,372))
