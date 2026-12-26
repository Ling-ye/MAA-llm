"""Offline regressions for the quest HUD, interaction guards and monitored exit."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur import handoff, home_production as production
from azur.minimap_watch import MonitoredSession
from azur.quests import finish, panel, vision
from azur.quests.navigation import finish_quest_landing
from azur_session_stages import (
    hud_confirms_quest, known_field_goal, match_journal_hud_goal, quest_handover, quest_interaction,
)


class QuestLiveRegression(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.client = Mock()

    def test_seven_metre_goal_uses_proper_names_without_matching_other_chapters(self):
        title, goal = "斩尽妖影", "和源千代交谈"
        rows = [("新尽妖影",(78,230)), ("·和源干代交谈",(98,249))]
        self.assertEqual(match_journal_hud_goal(goal, rows[1][0]), (None,goal))
        self.assertTrue(hud_confirms_quest(rows,title,goal,[title]))
        self.assertFalse(hud_confirms_quest(rows,title,goal,[title,"新尽妖影"]))
        self.assertFalse(hud_confirms_quest(rows,title,"和源千代战斗",[title]))
        self.assertTrue(quest_interaction(goal,"源干代"))
        self.assertFalse(quest_interaction(goal,"源千代小铺"))
        chapters = ["修行之道·一","修行之道·二"]
        for text in ["修行之道", chapters[1]]:
            self.assertFalse(hud_confirms_quest([(text,(78,230)),("买下书本",(98,249))],
                                                chapters[0],"买下书本",chapters))

    def test_new_goal_must_be_visible_and_unambiguous(self):
        self.assertEqual(known_field_goal("修行之道·一","把书送给源干代"),(None,"把书送给源千代"))
        self.assertIsNone(known_field_goal("修行之道·一","寻找对手 击败凶兽"))
        self.assertIsNone(known_field_goal("修行之道·二","寻找对手"))
        self.assertFalse(quest_interaction("买下书本","购买书本",True))

    def test_missed_distance_requires_both_emblem_and_local_metre_label(self):
        from PIL import Image, ImageDraw
        frame = Image.new("RGB",(1280,720),"#303330")
        icon = Image.new("RGB",(15,15),"#56bfea")
        ImageDraw.Draw(icon).line([(7,1),(1,12),(13,12),(7,1)],fill="white",width=2)
        frame.paste(icon,(26,222))
        frame.paste(icon.resize((22,22)),(811,196))
        rows=[("新尽妖影",(78,230))]
        with patch.object(vision,"labels",return_value=[("7m",(822,234))]) as crop:
            marker=vision.world_quest_marker(frame,rows,"斩尽妖影",[],ocr=Mock())
            self.assertEqual(marker[0],7)
            self.assertGreater(panel.quest_marker_turn(marker[1]),0)
            crop.return_value=[("7",(822,234))]
            self.assertIsNone(vision.world_quest_marker(frame,rows,"斩尽妖影",[],ocr=Mock()))
            crop.return_value=[("7m",(822,234))]
            frame.paste(icon.resize((22,22)),(400,196))
            self.assertIsNone(vision.world_quest_marker(frame,rows,"斩尽妖影",[],ocr=Mock()))

    def test_spectator_count_is_real_progress_and_needs_focused_prompt(self):
        first=known_field_goal("斩尽妖影","招揽观众-0/2")
        second=known_field_goal("斩尽妖影","招揽观众1/2")
        self.assertNotEqual(first,second)
        for _,goal in (first,second):
            self.assertTrue(quest_interaction(goal,"招揽顾客",True))
            self.assertFalse(quest_interaction(goal,"招揽顾客",False))
            self.assertFalse(quest_interaction(goal,"交谈",True))
        self.assertIsNone(known_field_goal("斩尽妖影","招揽观众2/2"))
        self.assertTrue(quest_interaction("回去表演","开始表演",True))
        self.assertFalse(quest_interaction("回去表演","开始表演",False))

    def test_first_row_noise_does_not_select_unfocused_shop(self):
        native={"has_interact_f": True, "primary":"雨", "raw":[
            {"text":"雨","center":(1148,526),"score":.7},
            {"text":"夏儿","center":(1225,570),"score":.99},
            {"text":"栗栗花小铺","center":(1260,624),"score":.99}]}
        with patch.dict(sys.modules,{"azp.screen_semantics":SimpleNamespace(read_interact_prompt=lambda f:native)}):
            prompt=vision.interact_prompt(None,None,"与夏儿交谈",at_pin=True)
            self.assertEqual(prompt["primary"],"夏儿")
            native["raw"][1]["center"]=(1225,623)
            self.assertNotEqual(vision.interact_prompt(None,None,"与夏儿交谈",at_pin=True)["primary"],"夏儿")

    def test_focus_adjustment_is_one_adjacent_row_only(self):
        rows=[("夏儿",(821,379)),("F",(728,416)),("栗栗花小铺",(835,415))]
        self.assertEqual(vision.focus_direction(rows,"安慰夏儿"),1)
        self.assertEqual(vision.focus_direction(rows+[("夏儿",(820,452))],"安慰夏儿"),0)
        self.assertEqual(vision.focus_direction(rows[1:],"安慰夏儿"),0)
        self.assertFalse(quest_interaction("安慰夏儿","夏儿"))
        self.assertTrue(quest_interaction("安慰夏儿","夏儿",True))
        goal="向栗栗花交付菜肴0/3"
        self.assertTrue(quest_interaction(goal,"请票栗花品尝美食",True))
        for label in ("栗栗花","栗栗花小铺","购买食材"):
            self.assertFalse(quest_interaction(goal,label,True))

    def test_non_cookie_preparation_blocked_before_reservation_and_input(self):
        state={}
        for goal, label in [("帮助夏儿制作烤鱼","夏儿"),("向料理铺交付菜肴","料理铺"),
                            ("帮助烹饪","烹饪"),("帮助夏儿做饭","夏儿"),("交付菜肴","开始生产")]:
            with self.assertRaises(RuntimeError):
                panel.send_quest_interaction(self.client,self.root,state,"任务",goal,label,"proof",at_pin=True)
        self.assertEqual(state,{})
        self.assertFalse((self.root/"state.json").exists())
        self.client.key.assert_not_called()
        plan=production.Production(production.COOK_KEY,"烹饪锅",("烤鱼",),1)
        with self.assertRaises(ValueError):
            production.native_jobs(self.client,Mock(),plan.key,plan,None,SimpleNamespace(recipe="烤鱼"))
        self.client.click.assert_not_called()

    def test_both_production_routes_require_named_station_and_recipe(self):
        for plan in [production.Production(production.MILL,"料理铺",("面粉",),1),
                     production.Production(production.WORKSHOP,"工作室",("烤鱼",),1),
                     production.Production(production.COOK_KEY,"烹饪锅",("波波饼干",),1)]:
            with self.assertRaises(ValueError):
                production.produce_order(self.client,Mock(),plan)
        self.assertFalse(self.client.mock_calls)
        production.validate_station(production.Production(production.MILL,"磨坊",("面粉",),1))
        production.validate_station(production.Production(production.COOK_KEY,"烹饪锅",("小份波波饼",),1))

    def test_send_once_cannot_replay_before_confirmation(self):
        state={}
        args=(self.client,self.root,state,"修行之道·一","把书送给源千代","赠送书本","proof")
        panel.send_quest_interaction(*args,at_pin=True)
        with self.assertRaises(RuntimeError):
            panel.send_quest_interaction(*args,at_pin=True)
        self.client.key.assert_called_once_with("f")
        self.assertEqual(json.loads((self.root/"state.json").read_bytes()),state)

    def test_feast_requires_three_distinct_full_slots(self):
        title="骑士之宴·二"
        pending=dict(quest=title,label="请栗栗花品尝美食",goal="向栗栗花交付菜肴")
        base=[(title,(1067,130)),(pending["label"],(1067,193)),("提交",(1066,608))]
        slots=[("1/1",(x,541)) for x in (996,1065,1134)]
        self.assertEqual(quest_handover(base+slots,{title},pending=pending),(1066,608))
        for wrong in (slots[1:],slots[:2]+slots[:1],slots+[("0/1",(996,541))],slots+[("消耗并购买",(999,543))]):
            self.assertIsNone(quest_handover(base+wrong,{title},pending=pending))

    def test_book_bound_to_quest_title_recipient_and_quantity(self):
        title="修行之道·一"
        pending=dict(quest=title,label="赠送书本",goal="把书送给源千代")
        base=[(title,(1067,130)),("1/1",(1065,541)),("提交",(1066,608))]
        instruction="把《剑刃与爪牙，决战祈云群山之巅！》送给源千代"
        for label, expected in [(instruction,(1066,608)),(instruction[:-3]+"别人",None),("交给源千代",None)]:
            self.assertEqual(quest_handover(base+[(label,(1066,193))],{title},pending=pending),expected)

    def test_story_summary_controls_must_match(self):
        rows=[("剧情梗概",(640,209)),("继续观看",(426,529)),("本次登录不再提示",(844,480)),("跳过剧情",(851,529))]
        self.assertEqual(vision.story_skip_confirmation(rows),(851,529))
        for bad in (rows[1:],rows[0:2]+rows[3:],rows+rows[-1:],rows+[("影响结局",(620,386))]):
            self.assertIsNone(vision.story_skip_confirmation(bad))

    def test_lag_after_dismount_does_not_remount(self):
        with patch("azur.flight.flight_mode",side_effect=["grounded_mount","grounded_mount","on_foot"]), \
                patch("azur.quests.navigation.dismount") as off, patch("azur.quests.navigation.time.sleep"):
            self.assertTrue(finish_quest_landing(self.client,{},"step"))
            off.assert_called_once_with(self.client)

    def test_stop_monitor_before_closing_and_preserve_failure(self):
        client=object.__new__(MonitoredSession)
        client.bound=SimpleNamespace(hwnd=10,pid=11)
        client.watch=SimpleNamespace(latched=False)
        client.monitor_error=None
        events=Mock()
        client.check=events.check
        client.release=events.release
        client._monitor=events.done,events.worker
        with patch.object(handoff,"window_identity",return_value={}), \
                patch.object(handoff,"_close",side_effect=lambda *a: events.closed() and {"status":"closed"}):
            handoff.close_bound_window(self.root/"close.json",client)
            client.stop_monitor()
            self.assertEqual(events.mock_calls[:6],[call.check(),call.done.set(),call.worker.join(),
                                                   call.check(),call.release(),call.closed()])
            client.monitor_error=RuntimeError("capture failed")
            with self.assertRaisesRegex(RuntimeError,"capture failed"):
                handoff.close_bound_window(self.root/"close.json",client)
            events.closed.assert_called_once()

    def test_no_close_on_changed_ledger_or_nonempty_result(self):
        report={"status":"needs_visual_review"}
        with patch.object(finish,"close_daily_idle") as close:
            finish.finish_report(self.client,self.root,{},report,True)
            with self.assertRaises(RuntimeError):
                finish.finish_report(self.client,self.root,{"changed":True},{"status":"finished"},True)
            close.assert_not_called()

    def test_recheck_never_opens_journal_with_pending_effect(self):
        for key in ["pending_quest_interaction","pending_quest_travel","completed_pending_choice"]:
            with self.assertRaises(ValueError):
                finish.verify_empty(self.client,self.root,{key:{"goal":"test"}})
        self.client.key.assert_not_called()

    def test_journal_only_never_tracks_a_new_task(self):
        empty=[("暂无该类型的任务",(640,351))]
        for second, status in [(empty,"finished"),([("任务名",(250,125))],"needs_visual_review")]:
            self.client.reset_mock()
            with patch.object(finish,"activity_recovery_surface",return_value="field"), \
                 patch.object(panel,"open_quest_journal") as opened, patch.object(finish,"quest_ocr"), \
                 patch.object(finish,"labels",side_effect=[[],[],empty,[],[],second]), \
                 patch.object(finish,"journal_tabs",return_value=("长路余音",2,[])),patch.object(finish,"frame_file"):
                result=finish.verify_empty(self.client,self.root,{})
                self.assertEqual(result["status"],status)
                self.assertEqual(opened.call_count,2)
                self.client.click.assert_not_called()
                self.assertTrue(all(k==call("esc") for k in self.client.key.call_args_list))
