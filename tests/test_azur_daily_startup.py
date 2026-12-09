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
