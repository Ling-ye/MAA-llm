import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import azur_workflow
from azur.daily_tasks import companion_toggle_state, stow_companion_for_daily
from azur_cloud import ScreenTimeout


def label(text, score=0.95, y=801):
    return {"text": text, "score": score, "center": (1801, y)}


class DailyCompanionTest(unittest.TestCase):
    def test_reads_only_exact_clear_on_foot_hud(self):
        examples = (
            ({}, [label("召出奇波 Z")], "stowed"),
            ({}, [label("唤回奇波Z")], "summoned"),
            ({}, [label("唤回奇波", y=650)], None),
            ({}, [label("唤回奇波", score=0.55)], None),
            ({}, [label("唤回奇波"), label("召出奇波")], None),
            ({}, [label("唤回奇波"), label("退出骑乘", y=698)], None),
            ({"in_combat": True}, [label("唤回奇波")], None),
            ({"is_flying": True}, [label("唤回奇波")], None),
            ({"in_world_hud": False}, [label("唤回奇波")], None),
        )
        for hud, labels, expected in examples:
            with self.subTest(hud=hud, labels=labels), patch(
                "azur.daily_tasks.observed_hud", return_value={"in_world_hud": True, **hud}
            ), patch("azur.daily_tasks.words", return_value=[label("骑乘", y=652), *labels]):
                self.assertEqual(companion_toggle_state(object()), expected)
        with patch("azur.daily_tasks.observed_hud", return_value={"in_world_hud": True}), patch(
            "azur.daily_tasks.words", return_value=[label("唤回奇波")]
        ):
            self.assertIsNone(companion_toggle_state(object()))

    def test_missing_or_changing_shortcut_never_sends_z(self):
        for readings in (["stowed"], [None], ["summoned", "stowed"]):
            with self.subTest(readings=readings), patch(
                "azur.daily_tasks.companion_toggle_state", side_effect=readings
            ):
                client = Mock()
                self.assertFalse(stow_companion_for_daily(client)["input_sent"])
                client.key.assert_not_called()
                client.wait.assert_not_called()

    def test_no_replay_after_unconfirmed_submit(self):
        client = Mock()
        client.wait.side_effect = ScreenTimeout("no prompt")
        with patch("azur.daily_tasks.companion_toggle_state", return_value="summoned"):
            result = stow_companion_for_daily(client)
        self.assertEqual(result["reason"], "stow_result_not_seen")
        client.key.assert_called_once_with("z")

    def test_daily_entrypoint_stows_before_harvest_not_during_preview(self):
        events = []
        client = Mock()
        client.key.side_effect = events.append
        client.wait.side_effect = lambda check, **kwargs: self.assertTrue(check("after"))
        context = MagicMock()
        context.__enter__.return_value = client
        harvest = Mock(side_effect=lambda *_: events.append("harvest") or {"status": "verified"})
        with patch("azur.session.connect", return_value=context) as connect, patch(
            "azur_workflow.Journal", return_value=Mock(rows={})
        ), patch("azur.daily_tasks.harvest", harvest), patch(
            "azur.daily_tasks.companion_toggle_state", side_effect=["summoned", "summoned", "stowed"]
        ):
            preview, code = azur_workflow.main(["daily", "--stage", "harvest"])
            self.assertEqual(code, 0)
            self.assertFalse(preview["input_sent"])
            connect.assert_not_called()
            report, code = azur_workflow.main(["daily", "--stage", "harvest", "--execute"])
        self.assertEqual(code, 0)
        self.assertEqual(events, ["z", "harvest"])
        self.assertEqual(report["startup"]["stow_companion"]["status"], "verified")

    def test_unresolved_daily_transaction_keeps_startup_input_frozen(self):
        startup = {}
        client = Mock()
        with patch("azur_workflow.Journal", return_value=Mock(rows={"gift": {"status": "pending"}})):
            result = azur_workflow.run_daily(client, ["harvest"], startup=startup)
        self.assertEqual(startup["stow_companion"]["reason"], "earlier_transaction_unresolved")
        self.assertEqual(result["harvest"]["status"], "skipped")
        client.frame.assert_not_called()
        client.key.assert_not_called()


class DailyEntryFromHomeTest(unittest.TestCase):
    def test_home_requires_three_frames_and_never_sends_input(self):
        import types
        from azur_cloud import entrance
        client = Mock()
        cloud = types.ModuleType("azp.cloud_session")
        cloud._resume_screen = Mock(return_value=("waiting", None))
        with patch.dict("sys.modules", {"azp.cloud_session": cloud}), patch(
            "azur_cloud.world", return_value=False
        ), patch("azur.daily_tasks.activity_recovery_surface", return_value="field"), patch(
            "azur_cloud.time.sleep"
        ):
            self.assertEqual(entrance(client, allow_home=True), {"screen":"home", "actions":[]})
        self.assertEqual(client.frame.call_count, 3)
        client.click.assert_not_called()
        client.key.assert_not_called()


class ActivityLateReceiptTest(unittest.TestCase):
    def test_late_reward_is_dismissed_without_repeating_claim(self):
        from azur.daily_tasks import activity
        client = Mock()
        journal = Mock()
        journal.submit.side_effect = lambda key, frame, operation: operation()[0]
        frames = iter(["before", "transient", "popup", "settled", "settled"])

        def wait(predicate, **_):
            for frame in frames:
                if predicate(frame):
                    return frame
            raise AssertionError("expected a recognized follow-up surface")

        def view(frame, period, layout):
            return None if frame == "popup" else (
                {"row-0": (100, 50)} if frame == "before" else {}, []
            )

        client.wait.side_effect = wait
        with patch("azur.daily_tasks.enter", return_value="before"), patch(
            "azur.daily_tasks.aa_dir"
        ), patch("azur.daily_tasks.json.loads", return_value={"RowCenters": [1], "ChestCenters": list(range(5))}), patch(
            "azur.daily_tasks.point", return_value=(9, 9)
        ), patch("azur.daily_tasks.activity_view", side_effect=view), patch(
            "azur.daily_tasks.close_receipt_point", side_effect=lambda frame: (10, 20) if frame == "popup" else None
        ), patch("azur.daily_tasks.activity_chest_review", return_value=({str(i): "claimed" for i in range(5)}, {})), patch(
            "azur.daily_tasks.exit_to_field"
        ), patch("azur.daily_tasks.time.sleep"):
            result = activity(client, journal, "daily-activity")
        self.assertEqual(result["claimed"], ["row-0"])
        self.assertEqual([args.args for args in client.click.call_args_list], [((100, 50),), ((10, 20),)])
