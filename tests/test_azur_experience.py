import json
from pathlib import Path
import sys
import tempfile
from unittest import TestCase
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur import experience as xp
from azur.state import Journal
from azur_cloud import ScreenTimeout
import azur_workflow
from scheduled_daily import report


class ExperienceTest(TestCase):
    def test_preview_includes_opening_xp_and_sends_no_input(self):
        with patch("azur.session.connect") as connect:
            answer, code = azur_workflow.main(["daily"])
        self.assertEqual(code, 0)
        self.assertEqual(answer["stages"][0], xp.STAGE)
        self.assertFalse(answer["input_sent"])
        connect.assert_not_called()

    def test_threshold_is_strict(self):
        for value in (0, 199, 200):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(xp,"open_commission",return_value="commission"), \
                    patch.object(xp,"stamina",return_value=value), \
                    patch.object(xp,"leave_commission") as leave:
                client, j = Mock(), Journal("daily",Path(tmp))
                result=xp.run_xp(client,j)
                self.assertEqual(result["status"],"nothing_available")
                self.assertEqual(result["mutation"],"not_applicable")
                client.click.assert_not_called()
                leave.assert_called_once_with(client)

    def test_mutation_requires_positive_label_or_explicit_negative(self):
        for text, expected in (("基因突变","occurred"),("本次未发生基因突变","not_occurred"),
                               ("基因","unknown"),("星脉结晶","unknown")):
            with self.subTest(text=text), patch.object(xp,"read",return_value=[(text,(1,2))]):
                self.assertEqual(xp.mutation(object()), expected)

    def test_triple_requires_exact_cost_and_explicit_victory(self):
        rows=[("领取奖励",(1,2)),("三倍领取",(3,4)),("消耗90原初之流",(5,6))]
        with patch.object(xp,"label",return_value=(0,0)),patch.object(xp,"read",return_value=rows):
            self.assertEqual(xp.settlement(object()),(3,4))
        for data in (rows[:2], rows[:2]+[("90/300",(5,6))], rows[1:]):
            with patch.object(xp,"label",return_value=(0,0)),patch.object(xp,"read",return_value=data):
                self.assertIsNone(xp.settlement(object()))
        with patch.object(xp,"label",return_value=None),patch.object(xp,"read",return_value=rows):
            self.assertIsNone(xp.settlement(object()))

    def test_before_battle_must_confirm_manual_and_triple(self):
        variants=((["手动领取", "三倍奖励可领取"],True),
                  (["手动领取"],False),(["领取奖励需要消耗30"],False),
                  (["三倍奖励可领取", "自动领取:开启"],False),
                  (["手动领取","三倍奖励可领取","自动领取:开启"],False))
        for texts,expected in variants:
            with self.subTest(texts=texts),patch.object(xp,"read",return_value=[(t,(1,1)) for t in texts]):
                self.assertEqual(xp.manual_triple_available("frame"),expected)

    def test_triple_once_persists_and_mutation_is_reported(self):
        self.exercise("occurred",True)

    def test_no_explicit_mutation_disposition_is_not_negative(self):
        self.exercise("unknown",True)

    def test_timeout_after_submission_is_not_replayed(self):
        self.exercise("unknown",False)

    def exercise(self, mutation, settle):
        client=Mock()
        client.frame.side_effect=["lobby", "win", "result", "result"]
        conf=xp.Quote(5,201,30,(20,30))
        routes={"结晶萃取 V, rightmost lock, 30-cost challenge":"lobby",
                "XP team preparation or identified auto battle":"fight",
                "victory and explicit 90-stamina triple claim":"win",
                "triple XP reward, mutation or stamina deduction":"result"}
        def wait(check, *, description, **kw):
            if description=="explicit post-claim mutation disposition":
                raise ScreenTimeout("not seen")
            if not settle and description=="triple XP reward, mutation or stamina deduction":
                raise ScreenTimeout("no receipt")
            frame=routes[description]
            self.assertTrue(check(frame))
            return frame
        client.wait.side_effect=wait
        with tempfile.TemporaryDirectory() as tmp, \
                patch("azur.state.frame_file"),patch.object(xp,"frame_file"), \
                patch.object(xp,"open_commission",return_value="lobby"), \
                patch.object(xp,"stamina",side_effect=lambda f:201 if f=="lobby" else None), \
                patch.object(xp,"label",return_value=(1,1)), \
                patch.object(xp,"tier_control",return_value=(1710,390)), \
                patch.object(xp,"selected_five",return_value=True), \
                patch.object(xp,"stage_quote",side_effect=lambda f:conf if f=="lobby" else None), \
                patch.object(xp,"manual_triple_available",return_value=True), \
                patch.object(xp,"battle_start",return_value=None), \
                patch.object(xp,"commission",return_value=False), \
                patch.object(xp,"auto_state",side_effect=lambda f:("on",(9,9)) if f=="fight" else None), \
                patch.object(xp,"settlement",side_effect=lambda f:(40,50) if f=="win" else None), \
                patch.object(xp,"result_loot",side_effect=lambda f:f=="result"), \
                patch.object(xp,"mutation",side_effect=lambda f:mutation if f=="result" else "unknown"):
            j=Journal("daily",Path(tmp))
            if settle:
                row=xp.run_xp(client,j)
                replay=xp.run_xp(client,Journal("daily",Path(tmp)))
                self.assertEqual(row["claims"],1)
                self.assertEqual(row["mutation"],mutation)
                self.assertTrue(replay["already_recorded"])
                self.assertEqual(json.loads((Path(row["evidence"])/"receipt.json").read_text())["mutation"],mutation)
            else:
                with self.assertRaises(ScreenTimeout):
                    xp.run_xp(client,j)
                with self.assertRaisesRegex(RuntimeError,"Unresolved"):
                    xp.run_xp(client,Journal("daily",Path(tmp)))
            self.assertEqual([call.args[0] for call in client.click.call_args_list],[(20,30),(40,50)])

    def test_scheduled_report_always_distinguishes_unknown_mutation(self):
        rendered=report("蓝原", {"stamina":{"remaining":111,"max":300,"unit":"原初之流"},
                               "activity_rewards":{"status":"claimed_all","detail":"100/100"},
                               "status":"complete","actions":[],"progress":"完成","attempts":1,
                               "experience_checklist":xp.checklist(
                                   {"status":"verified","claims":1,"reward_multiplier":3,"mutation":"unknown"})})
        self.assertIn("三倍领取一次",rendered)
        self.assertIn("基因突变：未确认",rendered)
