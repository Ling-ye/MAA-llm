import json
from contextlib import ExitStack, nullcontext
from pathlib import Path
import sys
import tempfile
import unittest
from importlib.util import find_spec
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from azur.quests.clock import requested_window, target_hour, tick_matches
from azur.quests.completion import achieved, observe_goal
from azur_quests import main
from azur_session_stages import hud_confirms_quest, journal_entries, quest_interaction
from azur_cloud import InputPaused


class QuestTests(unittest.TestCase):
    def test_pending_visual_review_will_not_open_game_without_review(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            state = {"pending_visual_review": {"token": "one", "quest": "种子"}}
            (path / "state.json").write_text(json.dumps(state), encoding="utf8")
            report = main(["--directory", folder, "--execute"])
            self.assertEqual(report["status"], "needs_visual_review")
            self.assertEqual(report["token"], "one")

    def test_visual_review_requires_bound_frame_and_does_not_replay_unknown_input(self):
        from azur_quests import resolve_visual_review
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            frame = d / "review.png"
            frame.touch()
            state = {"pending_visual_review": {
                "token": "one", "screenshot": str(frame), "quest": "种子",
                "reason": "pending input", "safe_to_defer": True,
            }}
            with self.assertRaises(ValueError):
                resolve_visual_review(d, state, "old", "defer")
            with self.assertRaises(ValueError):
                resolve_visual_review(d, state, "one", "retry")
            self.assertNotIn("deferred_this_pass", state)
            resolve_visual_review(d, state, "one", "defer")
            self.assertNotIn("pending_visual_review", state)
            self.assertEqual(state["deferred_this_pass"]["种子"]["visual_review"], str(frame))

    def test_seed_objective_accepts_actual_investigate_prompt_only_at_pin(self):
        for goal in ("帮艾妮丝找到种子", "帮艾尼斯找到种子"):
            self.assertTrue(quest_interaction(goal, "调查", at_pin=True))
            self.assertFalse(quest_interaction(goal, "调查", at_pin=False))
            self.assertFalse(quest_interaction(goal, "采集灌木", at_pin=True))

    def test_navigation_retry_keeps_progress_but_does_not_reset_on_jitter(self):
        from azur.quests.panel import note_navigation_progress, same_quest_recovery_due
        state = {}
        note_navigation_progress(state, "支线", "终点", 44, now=10)
        note_navigation_progress(state, "支线", "终点", 43, now=500)
        self.assertFalse(same_quest_recovery_due(state, "支线", now=610))
        note_navigation_progress(state, "支线", "终点", 39, now=611)
        self.assertTrue(same_quest_recovery_due(state, "支线", now=1200))
        note_navigation_progress(state, "支线", "新目标", now=1200)
        self.assertTrue(same_quest_recovery_due(state, "支线", now=1799))

    def test_flight_icon_heading_has_a_center_deadband(self):
        from azur.quests.panel import quest_marker_turn
        self.assertEqual(quest_marker_turn(670), 0)
        self.assertLess(quest_marker_turn(550), 0)
        self.assertGreater(quest_marker_turn(730), 0)

    def test_flight_recovery_raises_only_after_two_stalls_and_is_bounded(self):
        from azur.quests.navigation import flight_climb_seconds

        self.assertEqual(
            [flight_climb_seconds(n) for n in range(6)],
            [None, None, 2.0, 3.0, 4.0, None],
        )

    def test_quest_can_attempt_takeoff_on_safe_grounded_mount(self):
        from azur.quests.navigation import try_quest_takeoff

        client = Mock()
        with patch("azur.takeoff.mount_mode", side_effect=["grounded_mount", "unsafe", "flying"]):
            self.assertTrue(try_quest_takeoff(client, "ground"))
            self.assertFalse(try_quest_takeoff(client, "modal"))
            self.assertFalse(try_quest_takeoff(client, "airborne"))
        client.check.assert_called_once_with()
        client.backend.hold_keys.assert_called_once_with(["space"], 0.8, gw=client.window)

    def test_quest_arrival_descends_before_dismounting(self):
        from azur.quests.navigation import descend_at_quest

        client = Mock()
        attempts = {}
        step = ("支线", "到达")
        for _ in range(3):
            self.assertEqual(descend_at_quest(client, attempts, step), "descended")
        self.assertEqual(
            [call.args for call in client.backend.hold_keys.call_args_list],
            [(["ctrl"], 0.7), (["ctrl"], 1.0), (["ctrl"], 1.3)],
        )
        client.key.assert_not_called()
        self.assertEqual(descend_at_quest(client, attempts, step), "dismounted")
        client.key.assert_called_once_with("t")
        self.assertIsNone(descend_at_quest(client, attempts, step))

    def test_long_quest_teleport_threshold_uses_metres_and_filters_fallbacks(self):
        from azur.quests.navigation import closer_quest_waypoints

        def node(name, x, region="A"):
            return {"Name": name, "LandingX": x, "LandingY": 0, "ArrivalMapId": region}

        good = node("near", 40)
        nodes = [good, node("farther", 399), node("wrong map", 0, "B")]
        self.assertEqual(closer_quest_waypoints(nodes, "A", (0, 0), 200, 2), [])
        self.assertEqual(closer_quest_waypoints(nodes, "A", (0, 0), 201, 2), [good])
        self.assertEqual(
            closer_quest_waypoints(nodes, "A", (0, 0), 201, 2, excluded="near"), []
        )

    def test_dimmed_quest_pin_requires_a_compact_centered_component(self):
        import numpy as np
        from azur.quests.navigation import centered_quest_pin

        hsv = np.zeros((77, 77, 3), dtype=np.uint8)
        hsv[26:50, 26:50] = (107, 130, 58)
        self.assertFalse(centered_quest_pin(hsv))
        self.assertTrue(centered_quest_pin(hsv, dimmed=True))
        hsv[10:65, 10:65] = (107, 130, 58)
        self.assertFalse(centered_quest_pin(hsv, dimmed=True))

    def test_journal_duplicate_glyph_and_punctuation_keep_one_account_title(self):
        rows = [
            ("驮龙大调查", (230, 98)),
            ("弗利斯城邦", (230, 115)),
            ("修补雅尔哈弯顶」", (230, 148)),
            ("新芽山谷", (230, 165)),
        ]
        names = ["驮驮龙大调查", "修补「雅尔哈穹顶」"]
        self.assertEqual([name for name, _ in journal_entries(rows, names)], names)

    def test_share_quest_interacts_only_with_matching_prompt(self):
        goal = "与河狸仔分享烤鱼"
        self.assertTrue(quest_interaction(goal, "河狸仔"))
        self.assertTrue(quest_interaction(goal, "分享烤鱼"))
        self.assertTrue(quest_interaction(goal, "品尝烤鱼"))
        self.assertFalse(quest_interaction(goal, "灌木"))
        self.assertTrue(quest_interaction("找拉尼打听", "拉尼"))
        self.assertFalse(quest_interaction("找拉尼打听", "河狸仔"))

    def test_live_loop_defers_one_quest_and_saves_takeover_on_the_next(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            path = Path(folder)
            manifest = (
                path / "AzurAssistant/AzurAssistant/assets/realtime/manifest.json"
            )
            manifest.parent.mkdir(parents=True)
            manifest.write_text("{}", encoding="utf8")
            client = Mock()
            watcher = Mock()
            watcher.poll.return_value = None
            stack.enter_context(
                patch("azur.quests.resources.source_root", return_value=path)
            )
            stack.enter_context(
                patch("azur.session.connect", return_value=nullcontext(client))
            )
            stack.enter_context(
                patch("azur_quests.subprocess.Popen", return_value=watcher)
            )
            stack.enter_context(patch("azur_cloud.map_title", return_value=False))
            stack.enter_context(patch("azur_cloud.world", return_value=False))
            stack.enter_context(
                patch("azur.quests.panel.journal_open", return_value=True)
            )

            def panel(_, directory, state):
                self.assertEqual(directory, path.resolve())
                if "甲" not in state["deferred_this_pass"]:
                    state.update(selected_side_quest="甲", quest_tracker="等待")
                    raise RuntimeError("NPC unavailable")
                state["selected_side_quest"] = "乙"
                raise InputPaused("operator_takeover")

            stack.enter_context(
                patch("azur.quests.panel.quest_panel", side_effect=panel)
            )
            result = main(["--execute", "--directory", folder])
            state = json.loads((path / "state.json").read_text("utf8"))
            self.assertEqual((result["status"], result["selected"]), ("paused", "乙"))
            self.assertEqual(state["last_interruption"]["reason"], "operator_takeover")
            self.assertEqual(state["deferred_this_pass"]["甲"]["goal"], "等待")
            self.assertNotIn("乙", state["deferred_this_pass"])
            watcher.terminate.assert_called_once()
            watcher.wait.assert_called_once()

    @unittest.skipUnless(
        find_spec("cv2") and find_spec("numpy"), "OpenCV recognition dependencies"
    )
    def test_world_marker_uses_same_frame_blue_glyph_and_requires_unique_hit(self):
        from PIL import Image, ImageDraw
        from azur.quests.vision import world_quest_marker

        frame = Image.new("RGB", (1280, 720), "#364638")
        glyph = Image.new("RGB", (23, 21), "#364638")
        draw = ImageDraw.Draw(glyph)
        draw.polygon([(11, 1), (21, 14), (11, 19), (1, 14)], fill="#56bfea")
        draw.line([(11, 5), (7, 14), (16, 14), (11, 5)], fill="white", width=2)
        frame.paste(glyph, (22, 220))
        enlarged = glyph.resize((28, 28))
        frame.paste(enlarged, (766, 271))
        rows = [("森林奇缘", (78, 230))]
        ranges = [(4, 780, 310), (35, 520, 310)]
        self.assertEqual(world_quest_marker(frame, rows, "森林奇缘", ranges), (4, 780))
        self.assertIsNone(world_quest_marker(frame, rows, "其他任务", ranges))
        frame.paste(enlarged, (506, 271))
        self.assertIsNone(world_quest_marker(frame, rows, "森林奇缘", ranges))
        spectators = [("斩尽妖影",(78,230)),("招揽观众-0/2",(100,250))]
        self.assertEqual(world_quest_marker(frame,spectators,"斩尽妖影",ranges),(4,780))
        self.assertIsNone(world_quest_marker(frame,spectators,"斩尽妖影",[(4,780,310),(4,520,310)]))

    def test_clipped_hud_title_requires_unique_journal_and_exact_goal(self):
        rows = [("驮驮龙大调", (74, 230)), ("找到波丽", (92, 247))]
        title = "驮驮龙大调查"
        self.assertTrue(hud_confirms_quest(rows, title, "找到波丽", [title]))
        self.assertFalse(hud_confirms_quest(rows, title, "另一目标", [title]))
        self.assertFalse(
            hud_confirms_quest(rows, title, "找到波丽", [title, "驮驮龙大调"])
        )

    def test_quest_title_lost_punctuation_on_flight(self):
        rows = [("拜托了请微笑", (95, 230)), ("·找到秋日守望者", (108, 249))]
        title = "拜托了，请微笑"
        self.assertTrue(hud_confirms_quest(rows, title, "找到秋日守望者", [title]))
        self.assertFalse(
            hud_confirms_quest(rows, title, "找到秋日守望者", [title, "拜托了请微笑"])
        )

    def test_following_day_uses_center_day_and_hour(self):
        goal = "等待第二天清晨（在8点到18点继续）"
        window = requested_window(goal)
        self.assertTrue(tick_matches(goal, window, (11, 640, 420, "次日11:00")))
        for tick in (
            (11, 640, 420, "11:00"),
            (11, 730, 420, "次日11:00"),
            (19, 640, 420, "次日19:00"),
            (18, 640, 420, "次日18:00"),
        ):
            with self.subTest(tick=tick):
                self.assertFalse(tick_matches(goal, window, tick))

    def test_narrow_and_overnight_windows(self):
        goal = "与缇缇交谈（在13点到14点继续）"
        self.assertEqual(target_hour(requested_window(goal)), 13)
        self.assertTrue(
            tick_matches(goal, requested_window(goal), (13, 640, 420, "13:00"))
        )
        self.assertFalse(
            tick_matches(goal, requested_window(goal), (15, 640, 420, "15:00"))
        )
        overnight = requested_window("在22点到2点继续")
        self.assertEqual(target_hour(overnight), 0)
        self.assertTrue(tick_matches("", overnight, (1, 640, 420, "次日1:00")))
        self.assertFalse(tick_matches("", overnight, (12, 640, 420, "12:00")))
        self.assertIsNone(requested_window("与守卫交谈"))

    def test_switching_and_resuming_quests_preserves_attribution(self):
        state = {"quest_run_id": "one"}

        def seen(title, goal, evidence):
            return observe_goal(
                state, {"title": title, "step": None, "goal": goal}, evidence
            )

        self.assertIsNone(seen("甲", "出发", "a"))
        self.assertIsNone(seen("乙", "抵达", "b"))
        self.assertIsNone(seen("甲", "出发", "c"))
        change = seen("甲", "对话", "d")
        self.assertEqual(
            (change["before_evidence"], change["after_evidence"]), ("a", "d")
        )
        state["quest_run_id"] = "two"
        self.assertIsNone(seen("甲", "返回", "e"))
        self.assertEqual(len(state["quest_transitions"]), 1)

    def test_completion_needs_paired_title_and_banner(self):
        record = {"quest": "乙", "quest_id": "2"}
        with patch("azur.quests.completion.achievements", return_value={"章": record}):
            self.assertFalse(achieved([("章", (550, 350))]))
            self.assertFalse(achieved([("获得成就", (190, 330)), ("章", (550, 350))]))
            hits = achieved([("获得成就", (560, 330)), ("章", (550, 350))])
            self.assertEqual([hit["quest"] for hit in hits], ["乙"])

    def test_preview_preserves_account_state(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "state.json")
            contents = json.dumps(
                {"selected_side_quest": "甲", "verified_side_quests": {"乙": "proof"}}
            )
            path.write_text(contents, encoding="utf8")
            report = main(["--directory", folder])
            self.assertEqual(
                (report["selected"], report["verified"], report["input_sent"]),
                ("甲", ["乙"], False),
            )
            self.assertEqual(path.read_text("utf8"), contents)
