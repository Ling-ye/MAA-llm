import json
from pathlib import Path
import sys
import tempfile
from unittest import TestCase
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur import weapons as wd
from azur.state import Journal
import azur_workflow
from game_report import table, weapon_rows
from datetime import date, timedelta, datetime


class WeaponDungeonTest(TestCase):
    def test_preview_includes_opening_weapon_and_sends_no_input(self):
        with patch("azur.session.connect") as connect:
            answer, code = azur_workflow.main(["daily"])
        self.assertEqual(code, 0)
        self.assertEqual(answer["stages"][0], wd.STAGE)
        self.assertFalse(answer["input_sent"])
        connect.assert_not_called()

    def test_threshold_is_strict(self):
        for value in (0, 199, 200):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp, \
                    patch("azur.state.frame_file"), patch.object(wd,"open_commission",return_value="commission"), \
                    patch.object(wd,"stamina",return_value=value), \
                    patch.object(wd,"leave_commission") as leave:
                client, j = Mock(), Journal("daily-"+wd.game_day(),Path(tmp))
                result=wd.run_weapon(client,j)
                self.assertEqual(result["status"],"nothing_available")
                self.assertEqual(json.loads((Path(result["evidence"])/"receipt.json").read_bytes()),
                                 {"task": wd.STAGE, **result})
                self.assertEqual(result["mutation"],"not_applicable")
                client.click.assert_not_called()
                leave.assert_called_once_with(client)

    def test_mutation_requires_positive_label_or_explicit_negative(self):
        for text, expected in (("奇波因子突变","occurred"), ("因子突变","occurred"),
                               ("猫猫的因子发生了突变！","occurred"), ("奇波因子发生了突变！","occurred"), ("因子未发生突变","not_occurred"),
                               ("奇波因子突变概率","unknown"), ("无可用突变次数","unknown"),
                               ("基因突变","occurred"),("本次未发生基因突变","not_occurred"),
                               ("基因","unknown"),("星脉结晶","unknown")):
            with self.subTest(text=text), patch.object(wd,"read",return_value=[(text,(1,2))]):
                self.assertEqual(wd.mutation(object()), expected)

    def test_conflicting_mutation_and_unrelated_loot_do_not_confirm_results(self):
        with patch.object(wd,"read",return_value=[("因子突变",(1,1)),("本次未发生因子突变",(2,2))]):
            self.assertEqual(wd.mutation(None),"unknown")
        for drop, valid in (("纯澈的星脉结晶",False),("星识经验×400",False),("星识经验×1200",True)):
            with patch.object(wd,"read",return_value=[("获得奖励",(1,1)),(drop,(1,2))]):
                self.assertEqual(wd.result_loot(None),valid)

    def test_triple_requires_exact_cost_and_explicit_victory(self):
        rows=[("领取奖励",(1,2)),("三倍领取",(3,4)),("消耗120原初之流",(5,6))]
        with patch.object(wd,"label",return_value=(0,0)),patch.object(wd,"read",return_value=rows):
            self.assertEqual(wd.settlement(object()),(3,4))
        for data in (rows[:2], rows[:2]+[("90/300",(5,6))], rows[1:], rows[:2]+[("消耗90原初之流",(5,6))]):
            with patch.object(wd,"label",return_value=(0,0)),patch.object(wd,"read",return_value=data):
                self.assertIsNone(wd.settlement(object()))
        with patch.object(wd,"label",return_value=None),patch.object(wd,"read",return_value=rows):
            self.assertIsNone(wd.settlement(object()))

    def test_before_battle_must_confirm_manual_and_triple(self):
        variants=((["手动领取", "三倍奖励可领取"],True),
                  (["手动领取"],False),(["领取奖励需要消耗30"],False),
                  (["三倍奖励可领取", "自动领取:开启"],False),
                  (["手动领取","三倍奖励可领取","自动领取:开启"],False))
        for texts,expected in variants:
            with self.subTest(texts=texts),patch.object(wd,"read",return_value=[(t,(1,1)) for t in texts]):
                self.assertEqual(wd.manual_triple_available("frame"),expected)

    def test_game_day_rotation_and_wrap(self):
        start = date(2026, 12, 14)
        order = ["苍雷之卫", "烈炎之佑", "长风之护", "厚岩之盾", "常青之庇",
                 "湍流之守", "严寒之屏", "日月之捍", "急炽之御", "丘薮之陲"]
        for offset, name in enumerate(order * 2):
            day = (start + timedelta(days=offset)).isoformat()
            self.assertEqual(wd.preview(day)["target"], name)
        for hour, name in ((3, order[0]), (4, order[1])):
            now = datetime.fromisoformat(f"2026-12-15T0{hour}:59:00+08:00")
            self.assertEqual(wd.preview(wd.game_day(now))["target"], name)

    def test_named_target_selection_after_list_pan(self):
        client = Mock()
        plan = wd.preview("2026-12-18")
        target = plan["target"]
        pages = iter(("first", "second", "found"))

        def wait(check, **kwargs):
            frame = next(pages)
            self.assertTrue(check(frame))
            return frame

        client.wait.side_effect = wait
        def read(frame, region):
            if region == wd.CATEGORY_TAB:
                return [("武备获取",(1330,1025))]
            if region == wd.TITLE:
                return [(target if frame == "found" else "苍雷之卫",(1600,320))]
            if region == wd.CARDS:
                return [(target if frame == "second" else "苍雷之卫",(620,700))]
            return []

        with patch.object(wd, "read", side_effect=read), patch.object(wd,"commission",return_value=True):
            self.assertEqual(wd.open_weapon(client,"other",target,plan["rotation"]), "found")
            client.backend.drag.assert_called_once()
            self.assertEqual([c.args[0] for c in client.click.call_args_list], [(1330,1025),(620,655)])

    def test_open_mutation_stops_later_stages(self):
        with patch.object(azur_workflow, "Journal", return_value=Mock(rows={})), \
                patch.object(wd, "run_weapon", return_value={"status":"verified", "mutation_open":True}), \
                patch("azur.daily_tasks.harvest") as harvest:
            results = azur_workflow.run_daily(Mock(), [wd.STAGE, "harvest"])
        harvest.assert_not_called()
        self.assertIn("奇波因子突变",results["harvest"]["reason"])

    def test_same_day_pending_notice_survives_skipped_rerun(self):
        pending = {"status":"pending", "mutation":"occurred", "claim_submitted":True}
        with patch.object(azur_workflow,"Journal",return_value=Mock(rows={wd.STAGE: pending})):
            results = azur_workflow.run_daily(Mock(), [wd.STAGE])
        self.assertEqual(results[wd.STAGE]["status"], "skipped")
        self.assertIn("已观察到奇波因子突变",table(weapon_rows(wd.checklist(results[wd.STAGE]))))

    def test_old_ledger_prevents_second_spend(self):
        with tempfile.TemporaryDirectory() as tmp:
            j = Journal("daily-"+wd.game_day(), Path(tmp))
            client = Mock()
            j.save(wd.LEGACY, status="pending")
            with self.assertRaisesRegex(RuntimeError, "Unresolved"):
                wd.run_weapon(client, j)
            j.save(wd.LEGACY, status="verified")
            self.assertEqual(wd.run_weapon(client, j)["reason"], "legacy_claim")
            self.assertEqual(client.mock_calls, [])

    def test_quote_binds_matching_name_tier_and_cost(self):
        name = "苍雷之卫"
        titles = [(name, (1600, 320))]
        rows = {wd.HEADER: [("日常委托", (1,1))], wd.TITLE: titles,
                wd.STAMINA: [("201/300", (1,1))], wd.COST: [("领取奖励需要消耗40", (1,1))],
                wd.SINGLE: [("单人挑战", (9,9))]}
        with patch.object(wd, "read", side_effect=lambda im, area: rows.get(area, [])), \
                patch.object(wd, "selected_five", return_value=True) as five:
            self.assertEqual(wd.stage_quote(None, name), wd.Quote(5, 201, 40, (9,9)))
            for wrong in ("结晶萃取", "烈炎之佑", "苍雷之卫Ⅳ"):
                rows[wd.TITLE] = [(wrong, (1,1))]
                self.assertIsNone(wd.stage_quote(None, name))
            rows[wd.TITLE] = titles
            five.return_value = False
            self.assertIsNone(wd.stage_quote(None, name))
            five.return_value = True
            rows[wd.COST] = [("领取奖励需要消耗30", (1,1))]
            self.assertIsNone(wd.stage_quote(None, name))

    def test_selected_five_needs_named_card_and_highlight(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow unavailable")
        frame = Image.new("RGB", (1280,720))
        tiers = [("Ⅳ", (1644,390)), ("Ⅴ", (1710,390))]
        rows = {wd.CARDS: [("苍雷之卫",(612,708))], wd.TIERS: tiers,
                (557,313,667,413): [("Ⅴ",(610,360))]}
        with patch.object(wd,"read",side_effect=lambda im, area: rows.get(area, [])):
            self.assertFalse(wd.selected_five(frame,"苍雷之卫"))
            for p in ((1135,247),(1145,247),(1129,251),(1151,251),(1126,259),
                      (1153,259),(1130,268),(1150,268),(1140,272)):
                frame.putpixel(p,(245,215,176))
            self.assertTrue(wd.selected_five(frame,"苍雷之卫"))
            self.assertFalse(wd.selected_five(frame,"烈炎之佑"))
            tiers.append(("Ⅵ",(1776,390)))
            self.assertFalse(wd.selected_five(frame,"苍雷之卫"))
            self.assertIsNone(wd.tier_control(frame))

    def test_locked_or_changing_fifth_tier_never_starts(self):
        for locked in (True, False):
            with self.subTest(locked=locked), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(wd, "open_commission"), patch.object(wd,"open_weapon"), \
                    patch.object(wd,"stamina", return_value=201), \
                    patch.object(wd,"selected_five",return_value=not locked), \
                    patch.object(wd,"tier_control",return_value=None), \
                    patch.object(wd,"stage_quote",side_effect=[wd.Quote(5,201,40,(1,1)),None]):
                j = Journal("daily-"+wd.game_day(), Path(tmp))
                client = Mock()
                with self.assertRaisesRegex(RuntimeError,"第五级"):
                    wd.run_weapon(client, j)
                client.click.assert_not_called()
                self.assertEqual(j.rows[wd.STAGE]["claims"],0)
                self.assertIn("第五级",wd.checklist(j.rows[wd.STAGE])["progress"])

    def test_wrong_receipt_never_infers_five(self):
        row = dict(status="verified", stage=wd.preview()["target"], tier=5, claims=1,
                   natural_stamina_cost=120, reward_multiplier=3, stamina_before=201)
        self.assertTrue(wd.checklist(row)["verified"])
        for bad in ({"tier":None},{"tier":4},{"stage":"结晶萃取"},{"natural_stamina_cost":90},
                    {"claims":2},{"stamina_before":200}):
            self.assertFalse(wd.checklist({**row,**bad})["verified"])

    def test_one_triple_claim_and_delayed_mutation(self):
        self.exercise(["reward", "mutation"], "occurred")

    def test_mutation_before_charge_proof_is_kept_even_on_timeout(self):
        self.exercise(["mutation"], "occurred", settled=False)

    def test_deduction_and_no_popup_are_not_a_negative(self):
        self.exercise(["deduction"], "unknown")

    def test_timed_out_claim_cannot_replay(self):
        self.exercise([], "unknown", settled=False)

    def test_same_day_threshold_skip_can_be_reviewed_once(self):
        self.exercise(["reward", "mutation"], "occurred", skipped_first=True)

    def exercise(self, frames, expected, settled=True, skipped_first=False):
        client = Mock()
        client.frame.side_effect = ["lobby", "win", "mutation" if expected == "occurred" else "result", "result"]
        quote = wd.Quote(5,201,40,(20,30))
        sequence = iter(["lobby","fight","win",*frames])

        def wait(check, **kwargs):
            for frame in sequence:
                if check(frame):
                    return frame
            raise wd.ScreenTimeout("no receipt")

        client.wait.side_effect = wait
        with tempfile.TemporaryDirectory() as tmp, \
                patch("azur.state.frame_file"), patch.object(wd,"frame_file"), \
                patch.object(wd,"open_commission",return_value="lobby"), \
                patch.object(wd,"stamina",side_effect=lambda f: {"lobby":201,"deduction":81}.get(f)), \
                patch.object(wd,"title_matches",return_value=True), \
                patch.object(wd,"selected_five",return_value=True), \
                patch.object(wd,"stage_quote",side_effect=lambda f,name:quote if f=="lobby" else None), \
                patch.object(wd,"manual_triple_available",return_value=True), \
                patch.object(wd,"battle_start",return_value=None), \
                patch.object(wd,"commission",side_effect=lambda f:f=="deduction"), \
                patch.object(wd,"auto_state",side_effect=lambda f:("on",(9,9)) if f=="fight" else None), \
                patch.object(wd,"settlement",side_effect=lambda f:(40,50) if f=="win" else None), \
                patch.object(wd,"result_loot",side_effect=lambda f:f=="reward"), \
                patch.object(wd,"mutation",side_effect=lambda f:"occurred" if f=="mutation" else "unknown"):
            key = "daily-"+wd.game_day()
            journal = Journal(key,Path(tmp))
            if skipped_first:
                def write_frame(frame, path):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"commission")
                with patch("azur.state.frame_file", side_effect=write_frame), \
                     patch.object(wd,"stamina",return_value=200), patch.object(wd,"leave_commission"):
                    skip = wd.run_weapon(client, journal)
                client.click.assert_not_called()
                day = wd.game_day()
                self.assertTrue(wd.recheckable_skip(Path(tmp), day, skip, {}))
                self.assertFalse(wd.recheckable_skip(Path(tmp), day, skip, {"status":"pending"}))
                self.assertFalse(wd.recheckable_skip(Path(tmp), day, dict(skip,input_sent=True), {}))
                from scheduled_review import cloud_review
                self.assertTrue(cloud_review(Path(tmp), "azur", day)["weapon_recheckable"])
                journal = Journal(key, Path(tmp))
            if settled:
                row = wd.run_weapon(client,journal)
                self.assertEqual(row["claims"],1)
                self.assertEqual(row["natural_stamina_cost"],120)
                self.assertTrue(wd.run_weapon(client,Journal(key,Path(tmp)))["already_recorded"])
                if skipped_first:
                    self.assertFalse(cloud_review(Path(tmp), "azur", day)["weapon_recheckable"])
                    self.assertEqual(json.loads((Path(skip["evidence"])/"receipt.json").read_bytes()),
                                     {"task":wd.STAGE, **skip})
            else:
                with self.assertRaises(wd.ScreenTimeout):
                    wd.run_weapon(client,journal)
                row = journal.rows[wd.STAGE]
                self.assertEqual(row["status"],"pending")
                with self.assertRaisesRegex(RuntimeError,"Unresolved"):
                    wd.run_weapon(client,Journal(key,Path(tmp)))
            self.assertEqual(row["mutation"],expected)
            saved = json.loads((Path(row["evidence"])/"receipt.json").read_text(encoding="utf-8"))
            self.assertEqual(saved, {"task":wd.STAGE, **row})
            rendered = table(weapon_rows(wd.checklist(row)))
            self.assertIn("已观察到奇波因子突变" if expected=="occurred" else "未确认",rendered)
            self.assertNotIn("明确显示未发生", rendered)
            self.assertEqual([call.args[0] for call in client.click.call_args_list],[(20,30),(40,50)])
