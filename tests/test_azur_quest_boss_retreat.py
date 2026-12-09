import unittest

from PIL import Image, ImageDraw
from azur.quests.boss_retreat import _clear, avoiding_route, incidental_boss


class BossRetreatTests(unittest.TestCase):
    def test_retreat_requires_large_boss_bar_and_confirmed_noncombat_goal(self):
        frame = Image.new("RGB", (1280, 720))
        lines = [("蓝羽西格尼", (660, 42)), ("Lv.58", (405, 66))]
        hud = dict(in_combat=True, confirm_dialog=False, loading=False)
        self.assertIsNone(incidental_boss(frame, lines, hud, "尝试亲近松野鹿"))
        ImageDraw.Draw(frame).rectangle((437, 63, 780, 68), fill="#dc4953")
        self.assertEqual(incidental_boss(frame, lines, hud, "尝试亲近松野鹿"), "蓝羽西格尼")
        for protected in ("前往与蓝羽西格尼战斗", "护送来客", "击败蓝羽西格尼", "", "前往蓝羽西格尼处"):
            self.assertIsNone(incidental_boss(frame, lines, hud, protected))
        self.assertIsNone(incidental_boss(frame, lines, dict(hud, loading=True), "尝试亲近松野鹿"))
        self.assertIsNone(incidental_boss(frame, lines, hud, "尝试亲近松野鹿", protected=True))

    def test_detour_never_crosses_logged_area_and_does_not_guess_if_goal_is_inside(self):
        hazards = [(0, 0, 2)]
        start, goal = (-8, 0), (8, 0)
        route = avoiding_route(start, goal, hazards)
        self.assertTrue(route)
        self.assertTrue(all(_clear(a, b, hazards) for a, b in zip([start, *route], [*route, goal])))
        self.assertEqual(avoiding_route((-8, 4), (8, 4), hazards), [])
        self.assertIsNone(avoiding_route(start, (0, 0), hazards))
