import json
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import azur_quests as quests
from azur import farm
from azur.quests import completion, panel
from azur.quests.navigation import ground_recovery
from azur.quests.vision import story_skip_confirmation
from azur_cloud import CloudDisconnected
from azur_quest_operator import decide
from azur_session_stages import quest_handover, quest_interaction


EMPTY = [("任务", (65, 31)), ("暂无该类型的任务", (640, 352)), ("长路余音", (698, 656))]


class QuestRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.client = Mock()

    def journal(self, state, second=EMPTY):
        # Feed entry, first list, field and reopened list through the real panel.
        pages = [EMPTY, EMPTY, EMPTY, second]
        def tabs(frame, items):
            return items[-1][0], 1, [(400, 650), (698, 656)]
        with (
            patch.dict(sys.modules, {"azp.vision": SimpleNamespace(mask_uid_image=Mock())}),
            patch("azur.quests.vision.quest_ocr"), patch("azur.quests.vision.labels", side_effect=pages),
            patch.object(panel, "journal_tabs", side_effect=tabs),
            patch.object(panel, "world", return_value=False), patch.object(panel, "map_title", return_value=False),
            patch.object(panel, "catalog", return_value=self.root / "no-index.json"),
        ):
            return panel.quest_panel(self.client, self.root, state)

    def test_reopened_empty_scope_keeps_incomplete_title_evidence(self):
        state = {"quest_run_id":"test", "listed_side_quests":{"甲":"prior", "乙":"earlier"},
                 "pending_quest_completions":{"甲":"toast"}}
        self.assertEqual(self.journal(state), "finished")
        self.assertEqual(state["quest_scope"], "current_journal_empty")
        self.assertEqual(state["verified_side_quests"], {"甲":"toast"})
        self.assertEqual(state["unverified_prior_titles"], ["乙"])
        self.assertEqual(len(set(state["quest_empty_evidence"])), 2)
        self.assertEqual(self.client.key.call_args_list, [call("esc"), call("esc")])

    def test_empty_first_ever_journal_does_not_invent_title(self):
        state = {"quest_run_id":"test"}
        self.assertEqual(self.journal(state), "finished")
        self.assertFalse(state.get("verified_side_quests"))

    def test_changed_category_or_nonempty_reopen_stops(self):
        for second in (EMPTY[:-1] + [("星之旅谣",(698,656))], [("新支线",(220,121)),*EMPTY], EMPTY[2:]):
            state = {"quest_run_id":"test", "side_quests_verified":True}
            with self.subTest(second=second), self.assertRaisesRegex(RuntimeError, "reopened"):
                self.journal(state,second)
            self.assertFalse(state["side_quests_verified"])

    def test_top_banner_requires_exact_title_and_nearby_status(self):
        for mark in ("已完成", "-已完成一", "已完成-"):
            rows = [("修补雅尔哈穹顶」", (640,69)), (mark,(643,97))]
            self.assertTrue(completion.centered_completion(rows, "修补「雅尔哈穹顶」"))
            self.assertFalse(completion.centered_completion(rows, "修补「雅尔哈弯顶」"))
            self.assertFalse(completion.centered_completion([rows[0],(mark,(120,250))],rows[0][0]))
        self.assertFalse(completion.centered_completion([("甲",(640,69)),("未完成",(640,97))],"甲"))

    def test_unassigned_review_needs_new_token_and_no_pending_effects(self):
        old = self.root / "old.png"
        old.touch()
        self.client.window = SimpleNamespace(hwnd=8, pid=10)
        state = {"pending_visual_review":dict(token="old", screenshot=str(old), quest=None,
                 reason="No other recognized available side quest in this pass")}
        with self.assertRaises(ValueError):
            quests.resolve_visual_review(self.root, state, "old", "rescan")
        hud = dict(loading=False, in_combat=False, hazard_vignette=False, confirm_dialog=False)
        with (patch("azur_cloud.world", return_value=True), patch("azur_cloud.observed_hud", return_value=hud),
              patch("azur.state.frame_file", side_effect=lambda frame, path: path.touch())):
            refreshed = quests.refresh_visual_review(self.client, self.root, state)
        self.assertTrue(refreshed["safe_journal_rescan"])
        with self.assertRaises(ValueError):
            quests.resolve_visual_review(self.root, state, "old", "rescan")
        state["quest_handovers"] = [{"status":"pending"}]
        with self.assertRaises(ValueError):
            quests.resolve_visual_review(self.root, state, refreshed["token"], "rescan")
        state["quest_handovers"][0]["status"] = "verified"
        quests.resolve_visual_review(self.root, state, refreshed["token"], "rescan")
        self.assertEqual(len(state["visual_review_history"]), 2)
        self.assertTrue(state["refresh_quest_map"])
        self.assertNotIn("pending_visual_review", state)
        self.client.key.assert_not_called()

    def test_goal_change_only_settles_same_quest_effects(self):
        entry = dict(quest="甲", goal="交付", status="pending")
        state = {"pending_quest_interaction":entry.copy(), "quest_handovers":[entry]}
        completion.reconcile_effects(state,"甲","交付","same")
        completion.reconcile_effects(state,"乙","已完成","other")
        self.assertTrue(completion.pending_effects(state))
        completion.reconcile_effects(state,"甲","返回","after")
        self.assertFalse(completion.pending_effects(state))
        self.assertEqual(entry["after_evidence"], "after")
        self.assertEqual(state["quest_interactions"][0]["after_goal"], "返回")

    def test_unfinished_teleport_blocks_restart_before_login(self):
        state = {"selected_side_quest": "甲"}
        observe = completion.waypoint_observer(self.root / "state.json", state)
        observe("入口")
        with patch("azur.session.connect") as connect:
            report = quests.main(["--execute", "--start", "--directory", str(self.root)])
        connect.assert_not_called()
        self.assertEqual(report["reason"], "unverified_landing")
        with self.assertRaises(RuntimeError):
            observe("其他节点", [350, 200])
        self.assertTrue(completion.pending_effects(state))
        observe("入口", [340, 200])
        self.assertFalse(completion.pending_effects(state))
        self.assertEqual(state["quest_landings"][0]["position"], [340, 200])

    def test_same_hud_after_disconnect_never_replays_interaction(self):
        state = {"quest_run_id":"test", "selected_side_quest":"甲", "journal_instructions":{"甲":{"goal":"交付花种"}},
                 "pending_quest_interaction":{"quest":"甲","goal":"交付花种","label":"交付花种"}}
        with (
            patch.dict(sys.modules, {"azp.vision":SimpleNamespace(mask_uid_image=Mock())}),
            patch("azur.quests.vision.quest_ocr"),
            patch("azur.quests.vision.labels",return_value=[("甲",(80,220)),("交付花种",(100,240))]),
            patch.object(panel, "world", return_value=True),
            self.assertRaisesRegex(RuntimeError, "No new goal"),
        ):
            panel.quest_panel(self.client, self.root, state)
        self.assertTrue(completion.pending_effects(state))
        self.client.key.assert_not_called()
        self.client.click.assert_not_called()

    def test_protected_choices_are_not_text_shortcuts(self):
        words = [("是否确认跳过本段剧情？",(600,330)), ("确认",(760,495))]
        self.assertEqual(story_skip_confirmation(words), (760,495))
        self.assertIsNone(story_skip_confirmation(words + [("消耗",(420,400))]))
        self.assertEqual(decide({},[dict(text=t,at=p) for t,p in words],0), {"action":"hold"})
        self.assertEqual(decide({},[dict(text="SKIP",at=(1180,40))],0), {"action":"hold"})

    def test_material_form_and_pin_interaction_are_scoped(self):
        rows = [("支线",(1060,130)), ("向村长展示木块",(1060,190)), ("1/1",(1050,540)), ("提交",(1060,610))]
        self.assertEqual(quest_handover(rows,{"支线"}), (1060,610))
        for bad in ("0/1", "1/？", "2/1", "购买"):
            self.assertIsNone(quest_handover([*rows,(bad,(1110,540))],{"支线"}))
        self.assertTrue(quest_interaction("向村长展示木块","展示木块",at_pin=True))
        self.assertFalse(quest_interaction("向村长展示木块","展示木块"))
        self.assertFalse(quest_interaction("与村长交谈","特殊兑换",at_pin=True))

    def test_recovery_rereads_safety_for_each_pulse(self):
        hud = dict(in_world_hud=True)
        with patch("azur_cloud.observed_hud",return_value=hud), patch("azur.takeoff.mount_mode",return_value="on_foot"):
            for stalls in range(1,6):
                self.assertEqual(ground_recovery(self.client,None,stalls,10), stalls in (2,3,4))
            hud["in_combat"] = True
            self.assertFalse(ground_recovery(self.client,None,3,10))
        self.assertEqual([c.args[0] for c in self.client.backend.hold_keys.call_args_list],
                         [["w","space"],["w","d","space"],["s","a"]])

    def disconnect(self, dirty, *, start=True):
        manifest = self.root / "AzurAssistant/AzurAssistant/assets/realtime/manifest.json"
        manifest.parent.mkdir(parents=True)
        manifest.touch()
        operator = Mock()
        operator.poll.return_value = None
        def step(client, directory, state):
            state["selected_side_quest"] = "甲"
            if dirty:
                state["pending_quest_interaction"] = dict(quest="甲",goal="对话")
            raise CloudDisconnected("1020")
        with (patch("azur.quests.resources.source_root",return_value=self.root),
              patch("azur.session.connect", return_value=nullcontext(self.client)),
              patch("azur_quests.subprocess.Popen", return_value=operator),
              patch("azur.quests.panel.quest_panel",side_effect=step) as worker,
              patch("azur_cloud.entrance") as login):
            result = quests.main(["--execute","--directory",str(self.root)] + (["--start"] if start else []))
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["unresolved_input"], dirty)
        self.assertEqual(login.call_count, int(start and not dirty))
        self.assertEqual(worker.call_count, 1 + login.call_count)
        operator.wait.assert_called_once()
        saved = json.loads((self.root/"state.json").read_text("utf8"))
        self.assertEqual(saved["last_interruption"]["selected"], "甲")
        self.assertFalse(saved["side_quests_verified"])

    def test_disconnect_does_not_replay_uncertain_f(self):
        self.disconnect(True)

    def test_reconnect_is_bounded(self):
        self.disconnect(False)

    def test_attach_only_does_not_relogin(self):
        self.disconnect(False, start=False)

    def test_farm_native_absence_does_not_erase_earlier_gap(self):
        state = farm.new_round()
        state["tracking"] = {"夜蝠":{"status":"game_not_found"}, "浮蝶":{"status":"marker_unstable"}}
        state["sites"] = {"a":{"status":"unresolved"}, "b":{"status":"cleared"}}
        self.assertEqual(set(farm.outstanding_targets(state)), {"浮蝶","a"})
        state["phase"] = "waiting"
        with patch.object(farm,"read",return_value=state), patch.object(farm,"open_map") as opened:
            result = farm.run(self.client,self.root,[])
        self.assertEqual(result["status"], "partial")
        opened.assert_not_called()

    def test_farm_unknown_marker_and_pending_transfer_are_not_empty(self):
        state = farm.new_round()
        state["tracking"] = {"夜蝠":{"status":"marker_unconfirmed"}, "浮蝶":{"status":"new_layout"}}
        state["cave_entry"] = {"status":"pending"}
        self.assertEqual(set(farm.outstanding_targets(state)), {"浮蝶","夜蝠","cave_entry"})
        with patch.object(farm,"read",return_value=state), patch.object(farm,"open_map") as opened:
            self.assertEqual(farm.run(self.client,self.root,[])["status"], "partial")
        opened.assert_not_called()
