import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

try:
    import numpy as np
    from PIL import Image
    from azur.quests.story import StoryAtPin, settle_quest_field
    from azur.quests.vision import story_skip_confirmation, story_skip_point
except ImportError:
    Image = None


@unittest.skipIf(Image is None, "Requires the optional Azur image dependencies")
class AzurStorySkipTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(1)
        self.data = {
            "dialogue-auto-label": (rng.integers(0, 255, (20, 56), dtype=np.uint8), (1668, 25, 100, 40), 0.85),
            "dialogue-skip-label": (rng.integers(0, 255, (22, 64), dtype=np.uint8), (1765, 20, 119, 54), 0.85),
        }
        patcher = patch("azur.quests.vision.assets", return_value=self.data)
        patcher.start()
        self.addCleanup(patcher.stop)

    def frame(self, *, auto=True, skip=True, skip_xy=(1787, 34)):
        gray = np.zeros((1080, 1920), dtype=np.uint8)
        if auto:
            gray[34:54, 1685:1741] = self.data["dialogue-auto-label"][0]
        if skip:
            x, y = skip_xy
            gray[y:y + 22, x:x + 64] = self.data["dialogue-skip-label"][0]
        return Image.fromarray(gray)

    def test_matcher_restricts_location_and_auto_companion(self):
        self.assertEqual(story_skip_point(self.frame()), (1819 / 1.5, 30.0))
        self.assertIsNone(story_skip_point(self.frame(auto=False)))
        self.assertIsNone(story_skip_point(self.frame(skip=False)))
        self.assertIsNone(story_skip_point(self.frame(skip_xy=(1787, 51))))
        self.assertIsNone(story_skip_point(self.frame(skip_xy=(1200, 34))))

    def test_skipping_never_confirms_an_unrelated_or_ambiguous_dialog(self):
        answer = ("确认", (760, 515))
        prompt = ("是否确认跳过本段剧情？", (640, 325))
        self.assertEqual(story_skip_confirmation([prompt, answer]), answer[1])
        self.assertIsNone(story_skip_confirmation([("是否离开队伍", (640, 325)), answer]))
        self.assertIsNone(story_skip_confirmation([prompt, answer, ("确定", (800, 510))]))
        self.assertIsNone(story_skip_confirmation([prompt, ("确认", (1005, 208))]))

    def test_story_interrupts_at_pin_wait_before_world_check(self):
        frame = self.frame()
        with patch("azur_cloud.observed_hud") as hud:
            with self.assertRaises(StoryAtPin) as result:
                settle_quest_field(None, frame)
        self.assertIs(result.exception.frame, frame)
        hud.assert_not_called()

    def test_story_which_appears_during_wait_breaks_it(self):
        loading, story = self.frame(auto=False, skip=False), self.frame()

        class Client:
            def wait(self, predicate, **kwargs):
                return predicate(story)

        with patch("azur_cloud.observed_hud", return_value={"in_world_hud": False}):
            with self.assertRaises(StoryAtPin) as result:
                settle_quest_field(Client(), loading)
        self.assertIs(result.exception.frame, story)
