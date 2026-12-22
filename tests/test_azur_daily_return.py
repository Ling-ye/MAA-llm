"""Offline checks for the last daily stage and its verified close handoff."""

from contextlib import ExitStack, nullcontext
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur import daily_return as step, map_difficulty as levels
from azur.state import Journal
from azur_cloud import ScreenTimeout
import azur_navigation as navigation
import azur_workflow as workflow


class DailyReturnTests(unittest.TestCase):
    def test_tier_four_ocr_variant_is_limited_to_selector(self):
        with patch.object(levels, "words", return_value=[{"text":"莹之星洄","score":.95}]):
            self.assertEqual(levels.level_name("im",(840,290,1090,410)),"莹之星河")
            self.assertEqual(levels.level_name("im",levels.BADGE),"莹之星洄")

    def test_pin_is_the_boss_not_a_same_name_habitat(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(step, "MARKERS", Path(tmp)),
        ):
            rows = [
                {"n": step.BOSS, "t": 5, "sub": 3, "x": 1, "y": 2},
                {"n": step.BOSS, "t": 6, "sub": 2, "x": 10, "y": 20},
            ]
            path = Path(tmp) / "markers_100.json"
            path.write_text(json.dumps(rows))
            node = step.boss_node()
            self.assertEqual((node["X"], node["Y"]), (10, 20))
            path.write_text(json.dumps(rows[:1]))
            with self.assertRaises(ValueError):
                step.boss_node()

    def test_other_drawer_cannot_submit_boss_teleport(self):
        client = Mock()

        def wait(predicate, **kwargs):
            if predicate("wrong"):
                return "wrong"
            raise ScreenTimeout("wrong drawer")

        client.wait.side_effect = wait

        def wrong(frame, box):
            if box[0] == 1260:
                return [
                    {"text": "浮蝶", "center": (1660, 150)},
                    {"text": step.BOSS, "center": (1670, 600)},
                    {"text": "传送", "center": (1760, 960)},
                ]
            return []

        submit = Mock()
        with (
            patch.object(navigation, "words", side_effect=wrong),
            patch.object(navigation, "map_title", return_value=True),
            self.assertRaises(ScreenTimeout),
        ):
            navigation.finish_node_selection(
                client,
                Mock(),
                {"Name": step.BOSS},
                exact_title=True,
                before_submit=submit,
            )
        client.click.assert_not_called()
        submit.assert_not_called()

    def test_applied_map_badge_and_static_selector_agree_on_first_tier(self):
        for text in ("I初之星潮", "初之星溯"):
            with (
                self.subTest(text=text),
                patch.object(levels, "map_title", return_value=True),
                patch.object(
                    levels, "words", return_value=[{"text": text, "score": 0.94}]
                ),
            ):
                self.assertEqual(levels.map_level("map"), "初之星溯")

    def test_highest_unlocked_uses_next_lock_and_reads_map_back(self):
        for current, tiers, blocked, expected in (
            ("初之星溯", ["初之星溯", "启之星泉", "跃之星涌"], True, "跃之星涌"),
            ("跃之星涌", ["跃之星涌"], True, "跃之星涌"),
            ("恒之星渊", ["恒之星渊"], False, "恒之星渊"),
        ):
            with self.subTest(current=current), ExitStack() as stack:
                client = Mock()
                journal = Mock()
                stack.enter_context(patch.object(levels, "text_rows", return_value=[]))
                screens = iter([*tiers, "map-after"])

                def wait(pred, **_):
                    f = next(screens)
                    self.assertTrue(pred(f))
                    return f

                client.wait.side_effect = wait
                stack.enter_context(
                    patch.object(levels, "open_map", return_value="map-before")
                )
                stack.enter_context(
                    patch.object(levels, "map_fit", return_value=object())
                )
                stack.enter_context(
                    patch.object(
                        levels,
                        "map_level",
                        side_effect=lambda f: (
                            current if f == "map-before" else expected
                        ),
                    )
                )
                stack.enter_context(
                    patch.object(
                        levels,
                        "selector",
                        side_effect=lambda f: (
                            f,
                            "当前地图等级" if f == current else "启用该难度",
                            (10, 20),
                        ),
                    )
                )
                stack.enter_context(
                    patch.object(
                        levels,
                        "next_badge",
                        side_effect=lambda f: (
                            ("preview", (5, 6))
                            if f != expected
                            else ("locked", (5, 6))
                            if blocked
                            else None
                        ),
                    )
                )
                self.assertEqual(
                    levels.highest_level(client, Mock(), journal.save),
                    (current, expected),
                )
                self.assertEqual(journal.save.call_count, int(current != expected))
                self.assertEqual(client.key.call_count, int(current == expected))
                self.assertEqual(
                    client.click.call_count,
                    len(tiers) + int(current != expected),
                )

    def test_unreadable_next_badge_is_not_the_highest(self):
        client = Mock()
        client.wait.return_value = "tier"
        journal = Mock()
        with (
            patch.object(levels, "open_map"),
            patch.object(levels, "map_fit"),
            patch.object(levels, "map_level", return_value="初之星溯"),
            patch.object(
                levels, "selector", return_value=("初之星溯", "当前地图等级", None)
            ),
            patch.object(levels, "next_badge", return_value=None),
            self.assertRaisesRegex(RuntimeError, "unreadable"),
        ):
            levels.highest_level(client, Mock(), journal.save)
        journal.save.assert_not_called()

    def test_failed_landing_or_application_stays_pending(self):
        for phase in ("teleport", "apply_difficulty"):
            with (
                self.subTest(phase=phase),
                tempfile.TemporaryDirectory() as tmp,
                ExitStack() as stack,
            ):
                journal = Journal("daily", Path(tmp))
                client = Mock()

                def travel(c, a, n, *, named_pin, before_submit):
                    self.assertTrue(named_pin)
                    before_submit()
                    if phase == "teleport":
                        raise ScreenTimeout("missing landing")
                    return {"node": step.BOSS, "position": [20, 30]}

                stack.enter_context(
                    patch.object(
                        step,
                        "boss_node",
                        return_value={"X": 20, "Y": 30, "ArrivalRadius": 20},
                    )
                )
                stack.enter_context(patch.object(step, "Atlas"))
                stack.enter_context(patch.object(step, "world", return_value=True))
                stack.enter_context(
                    patch.object(step, "travel_to_node", side_effect=travel)
                )
                stack.enter_context(
                    patch.object(levels, "map_fit", return_value=object())
                )
                stack.enter_context(
                    patch.object(levels, "open_map", return_value="map")
                )
                stack.enter_context(
                    patch.object(levels, "map_level", return_value="初之星溯")
                )
                stack.enter_context(
                    patch.object(
                        levels,
                        "selector",
                        side_effect=lambda f: (
                            f,
                            "当前地图等级" if f == "初之星溯" else "启用该难度",
                            (5, 5),
                        ),
                    )
                )
                stack.enter_context(
                    patch.object(
                        levels,
                        "next_badge",
                        side_effect=[("preview", (4, 4)), ("locked", (4, 4))],
                    )
                )
                stack.enter_context(patch.object(levels, "text_rows", return_value=[]))
                client.wait.side_effect = [
                    "初之星溯",
                    "启之星泉",
                    ScreenTimeout("missing proof"),
                ]
                with self.assertRaises(ScreenTimeout):
                    step.finish(client, journal)
                self.assertEqual(
                    (
                        journal.rows[step.STAGE]["status"],
                        journal.rows[step.STAGE]["phase"],
                    ),
                    ("pending", phase),
                )
                with self.assertRaisesRegex(RuntimeError, "Unresolved"):
                    step.finish(client, journal)

    def test_finish_rechecks_both_difficulty_and_player_before_returning_verified(self):
        for x, expected in ((11, "verified"), (200, "outside")):
            with (
                self.subTest(x=x),
                tempfile.TemporaryDirectory() as tmp,
                ExitStack() as stack,
            ):
                journal = Journal("daily", Path(tmp))
                client = Mock()
                stack.enter_context(patch.object(step, "Atlas"))
                stack.enter_context(patch.object(step, "world", return_value=True))
                stack.enter_context(
                    patch.object(
                        step,
                        "boss_node",
                        return_value={"X": 10, "Y": 10, "ArrivalRadius": 20},
                    )
                )
                stack.enter_context(
                    patch.object(
                        step,
                        "travel_to_node",
                        return_value={"node": step.BOSS, "position": [12, 9]},
                    )
                )

                def apply(c, a, before_apply):
                    before_apply("跃之星涌")
                    return "初之星溯", "跃之星涌"

                stack.enter_context(
                    patch.object(step, "highest_level", side_effect=apply)
                )
                stack.enter_context(
                    patch.object(step, "position", return_value=([x, 10], 20))
                )
                stack.enter_context(patch.object(step, "field"))
                settled = stack.enter_context(patch.object(step, "stable_field"))
                if expected == "outside":
                    with self.assertRaisesRegex(RuntimeError, "no longer at"):
                        step.finish(client, journal)
                    self.assertNotEqual(journal.rows[step.STAGE]["status"], "verified")
                    settled.assert_not_called()
                else:
                    result = step.finish(client, journal)
                    self.assertEqual(
                        (
                            result["status"],
                            result["highest_unlocked"],
                            result["position"],
                        ),
                        ("verified", "跃之星涌", [11, 10]),
                    )
                    settled.assert_called_once()

    def test_scheduled_close_respects_return_failure_and_window_identity(self):
        import scheduled_cleanup
        from PIL import Image

        for outcome in ("verified", "unreadable"):
            with (
                self.subTest(outcome=outcome),
                tempfile.TemporaryDirectory() as tmp,
                ExitStack() as stack,
            ):
                root = Path(tmp)
                proof = root / "idle.png"
                frame = Image.new("RGB", (16, 16))
                frame.save(proof)
                # This test needs an already-reviewed frame of known age on Windows.
                stack.enter_context(patch("scheduled_cleanup.time.time", return_value=proof.stat().st_mtime + 1))
                client = Mock()
                client.window.pid = 45
                client.frame.return_value = frame
                stack.enter_context(
                    patch("azur.session.connect", return_value=nullcontext(client))
                )
                stack.enter_context(
                    patch(
                        "azur.handoff.window_identity",
                        return_value={"hwnd": 7, "pid": 45, "created": "session"},
                    )
                )
                prepare = stack.enter_context(
                    patch.object(step, "finish", return_value={"status": "verified"})
                )
                close = stack.enter_context(
                    patch("azur.handoff._close", return_value={"status": "closed"})
                )
                if outcome == "unreadable":
                    prepare.side_effect = ScreenTimeout("unreadable")
                    with self.assertRaises(ScreenTimeout):
                        scheduled_cleanup.close_reviewed(
                            root, "azur", proof, [{"name": "azp-cloud", "pid": 45}]
                        )
                    close.assert_not_called()
                else:
                    result = scheduled_cleanup.close_reviewed(
                        root, "azur", proof, [{"name": "azp-cloud", "pid": 45}]
                    )
                    self.assertEqual(result["status"], "closed")
                    self.assertEqual(close.call_args.args[0]["pid"], 45)
                    self.assertEqual(
                        close.call_args.args[2]["daily_return"], {"status": "verified"}
                    )

    def test_old_receipt_requires_current_position_at_the_actual_landing(self):
        for x, expect_trip in ((19, False), (170, True)):
            with (
                self.subTest(x=x),
                tempfile.TemporaryDirectory() as tmp,
                ExitStack() as stack,
            ):
                journal = Journal("daily", Path(tmp))
                landing = {"node": step.BOSS, "position": [15, 10]}
                journal.save(step.STAGE, status="verified", landing=landing)
                stack.enter_context(
                    patch.object(
                        step,
                        "boss_node",
                        return_value={"X": 10, "Y": 10, "ArrivalRadius": 312},
                    )
                )
                stack.enter_context(patch.object(step, "Atlas"))
                stack.enter_context(patch.object(step, "world", return_value=True))
                stack.enter_context(
                    patch.object(
                        step, "minimap_position", return_value=([x, 10], 25, None)
                    )
                )
                trip = stack.enter_context(
                    patch.object(step, "travel_to_node", return_value=landing)
                )
                stack.enter_context(
                    patch.object(
                        step, "highest_level", return_value=("跃之星涌", "跃之星涌")
                    )
                )
                stack.enter_context(
                    patch.object(step, "position", return_value=([15, 10], 25))
                )
                stack.enter_context(patch.object(step, "field"))
                stack.enter_context(patch.object(step, "stable_field"))
                self.assertEqual(step.finish(Mock(), journal)["status"], "verified")
                self.assertEqual(trip.called, expect_trip)

    def test_daily_close_only_after_verified_return(self):
        stages = ["daily", "--stage", step.STAGE, "--close-on-finish"]
        with patch("azur.session.connect", side_effect=AssertionError):
            preview, _ = workflow.main(stages)
        self.assertTrue(preview["close_on_finish"])
        self.assertFalse(preview["input_sent"])
        self.assertEqual(preview["stage_plans"][step.STAGE]["destination"], step.BOSS)
        for status in ("verified", "blocked", "skipped"):
            with (
                self.subTest(status=status),
                patch("azur.session.connect", return_value=nullcontext(Mock())),
                patch.object(
                    workflow, "run_daily", return_value={step.STAGE: {"status": status}}
                ),
                patch(
                    "azur.handoff.close_bound_window", return_value={"status": "closed"}
                ) as close,
            ):
                report, code = workflow.main(stages + ["--execute"])
                self.assertEqual(close.call_count, int(status == "verified"))
                self.assertEqual(code, 0 if status == "verified" else 2)
                self.assertEqual(
                    report["window_close"]["status"],
                    "closed" if status == "verified" else "kept_open",
                )
