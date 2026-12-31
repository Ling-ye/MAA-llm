import sys
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from gf2_sport_cues import (bench_next_side, bench_recovery_side, bench_state, broadcast_side, new_boxing_turn,
                            paired_controls, running_controls)


def scoreboard():
    pic = Image.new("RGB", (800,450))
    draw = ImageDraw.Draw(pic)
    for x in (252,306,510,551):
        draw.rectangle((x-5,25,x+5,40), "#9bdb00")
    draw.rectangle((384,17,442,51), "white")
    return pic


class SportCues(unittest.TestCase):
    def test_running_requires_both_feet_and_the_live_scoreboard(self):
        ref=scoreboard()
        draw=ImageDraw.Draw(ref)
        for x in (94,705):
            draw.ellipse((x-40,320,x+40,400), "#ee8e0c")
            draw.ellipse((x-9,341,x+9,379), "white")
        self.assertTrue(running_controls(ref.copy(),ref))
        for roi in [(76,342,112,380),(667,332,749,410),(383,15,439,50),(311,24,367,57)]:
            bad=ref.copy()
            ImageDraw.Draw(bad).rectangle(roi,"#9bdb00")
            self.assertFalse(running_controls(bad,ref))
        self.assertFalse(running_controls(ref.convert("L"),ref))
        self.assertFalse(running_controls(ref,scoreboard()))

    def test_both_controls_and_same_event_required(self):
        ref = scoreboard()
        draw = ImageDraw.Draw(ref)
        for x in (94,705):
            draw.ellipse((x-40,320,x+40,400), "#9bdb00")
        self.assertTrue(paired_controls(ref.copy(),ref))
        self.assertFalse(paired_controls(ref.convert("L"),ref))
        self.assertFalse(paired_controls(ref.resize((400,225)),ref))
        for roi in [(310,24,359,56), (380,16,445,52), (50,310,140,410), (660,310,755,410)]:
            changed = ref.copy()
            ImageDraw.Draw(changed).rectangle(roi, "red")
            self.assertFalse(paired_controls(changed,ref))

    def test_bench_requires_recovery_icon_and_both_inactive_controls(self):
        ready = scoreboard()
        tired = scoreboard()
        for x in (94,705):
            box = (x-40,320,x+40,400)
            ImageDraw.Draw(ready).ellipse(box, "#9bdb00")
            ImageDraw.Draw(tired).ellipse(box, "#666666")
        paused = tired.copy()
        self.assertIsNone(bench_next_side(paused,ready))
        self.assertEqual(bench_next_side(ready,ready,"left"),"right")
        ahead=ready.copy()
        ImageDraw.Draw(ahead).rectangle((690,273,720,298),"#9bdb00")
        self.assertEqual(bench_next_side(ahead,ready,"left"),"left")
        self.assertIsNone(bench_next_side(ahead,ready,"unknown"))
        ImageDraw.Draw(tired).ellipse((160,202,240,282), "#2661f0")
        for pic, expected in [(ready,"ready"),(tired,"exhausted"),(paused,None),
                              (ready,"ready"),(tired,"exhausted")]:
            self.assertEqual(bench_state(pic,ready,tired), expected)
        for roi in [(50,310,140,410),(659,310,755,410),(310,24,359,56),(380,16,445,52)]:
            mixed = tired.copy()
            ImageDraw.Draw(mixed).rectangle(roi, "#9bdb00")
            self.assertIsNone(bench_state(mixed,ready,tired))
        mixed = ready.copy()
        mixed.paste(tired.crop((160,202,240,282)), (160,202))
        self.assertIsNone(bench_state(mixed,ready,tired))
        self.assertIsNone(bench_state(paused,ready,paused))
        self.assertIsNone(bench_state(tired,ready,tired.resize((400,225))))
        other=paused.copy()
        ImageDraw.Draw(other).ellipse((560,202,640,282), "#2661f0")
        self.assertEqual(bench_recovery_side(tired,ready,other),"left")
        self.assertEqual(bench_recovery_side(other,ready,tired),"right")
        self.assertIsNone(bench_recovery_side(paused,ready,other))
        self.assertIsNone(bench_recovery_side(mixed,ready,other))
        ImageDraw.Draw(other).ellipse((160,202,240,282), "#2661f0")
        self.assertIsNone(bench_recovery_side(other,ready,tired))

    def test_broadcast_rejects_a_changed_icon_or_ambiguous_turn(self):
        left, right = scoreboard(), scoreboard()
        for ref,x,color in ((left,210,"orange"),(right,605,"green")):
            draw = ImageDraw.Draw(ref)
            draw.rectangle((x-36,64,x+36,78), "#9bdb00")
            draw.rectangle((676,337,735,382), color)
        self.assertEqual(broadcast_side(left,left,right),"left")
        self.assertEqual(broadcast_side(right,left,right),"right")
        self.assertEqual(new_boxing_turn(right,left,right,["left"]), "right")
        for history in (["right"], ["left","left"], ["unknown"], ["left","right"]*3, None):
            self.assertIsNone(new_boxing_turn(right,left,right,history))
        self.assertIsNone(new_boxing_turn(left,left,right,["left","right"]*2 + ["left"]))
        self.assertIsNone(broadcast_side(left,left,left))
        bad = left.copy()
        ImageDraw.Draw(bad).rectangle((676,337,735,382), "green")
        self.assertIsNone(broadcast_side(bad,left,right))
