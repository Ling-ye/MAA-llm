import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import ark_native_evidence as native
import ark_operations_v2 as ops


class ArkNative(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.path=self.root/"events.jsonl"

    def record(self,kind,*rows):
        proof={"type":kind,"taskid":4,"uuid":"id"}
        detail={"taskchain":kind,"taskid":4,"uuid":"id"}
        events=[(10001,{}),*rows,(10002,{})]
        self.path.write_text("\n".join(json.dumps({"msg":msg,"details":{**detail,**payload}},ensure_ascii=False)
                                      for msg,payload in events),encoding="utf8")
        return proof

    def task(self,name,action="Stop",template=None,score=.98,rect=None):
        return {"subtask":"ProcessTask","details":{"task":name,"algorithm":"MatchTemplate","action":action,
                "result":{"template":template or name+".png","score":score,"rect":rect or [230,330,50,60]}}}

    def test_positive_home_only_and_unbound_ignored(self):
        home=self.task("Home",template="@".join(("SwitchTheme", "ToggleSettingsMenu-v2.png")))
        proof=self.record("Custom",(20001,home))
        self.assertEqual(native.home_terminal(self.path,proof)["score"],.98)
        proof=self.record("Custom",(20001,home|{"taskid":6}))
        with self.assertRaisesRegex(ValueError,"Unexpected"):native.home_terminal(self.path,proof)
        proof=self.record("Custom",(20001,home),(20002,self.task("AnythingElse","ClickSelf")))
        with self.assertRaises(ValueError):native.home_terminal(self.path,proof)

    def test_home_resources_refuse_modified_click_or_edge(self):
        d=self.root/"resource/tasks";d.mkdir(parents=True)
        p=d/"tasks.json"
        home={"action":"Stop","template":sorted(native.HOME_TEMPLATES),"roi":[227,327,159,152]}
        p.write_text(json.dumps({"Home":home}))
        native.validate_home_resources(self.root)
        for change in ({"action":"ClickSelf"},{"next":["Unexpected"]}):
            p.write_text(json.dumps({"Home":home|change}))
            with self.assertRaises(ValueError):native.validate_home_resources(self.root)

    def test_reward_generic_and_foreign_do_not_verify(self):
        mail=self.task("MailWithoutAward","DoNothing",score=.93,rect=[170,22,49,35])
        proof=self.record("Award",(20001,self.task("Stop")),(20002,mail|{"uuid":"different"}))
        report=native.summarize("Award",self.path,proof,{})
        self.assertEqual(report["mail"]["status"],"unresolved_no_terminal_home_badge")
        proof=self.record("Award",(20002,mail))
        report=native.summarize("Award",self.path,proof,{})
        self.assertEqual(report["mail"]["status"],"native_home_badge_no_award")
        self.assertFalse(report["verified_complete"])
        self.assertEqual(report["daily"],"unresolved_no_per_tab_terminal")
        proof=self.record("Award",(20002,mail),(20001,self.task("ReceiveMail","ClickSelf")))
        self.assertEqual(native.summarize("Award",self.path,proof,{})["mail"]["status"],"unresolved_no_terminal_home_badge")

    def test_recruit_refresh_invalidates_stale_stars_and_six_never_safe(self):
        def tags(name,**kw):
            return (20003,{"subtask":"AutoRecruitTask","what":name,"details":kw})
        submit=(20002,self.task("RecruitConfirm","ClickSelf"))
        proof=self.record("Recruit",tags("RecruitTagsDetected",tags=["远程位"]),
                          tags("RecruitResult",tags=["远程位"],level=4),
                          (20002,self.task("RecruitRefreshConfirm","ClickSelf")),submit,
                          tags("RecruitTagsDetected",tags=["高级资深干员"]),
                          tags("RecruitResult",tags=["高级资深干员"],level=6),submit,
                          tags("RecruitTagsDetected",tags=["治疗"]),tags("RecruitResult",tags=["治疗"],level=3),submit)
        report=native.summarize("Recruit",self.path,proof,{"params":{"confirm":[3,4,5]}})
        self.assertEqual([r["stars"] for r in report["new_recruitments"]],[None,None,3])
        self.assertEqual(len(report["six_star_observations"]),1)
        self.assertEqual(report["final_slot_state"],"not_exposed_by_maa")

    def test_native_home_rejection_happens_before_gameplay_ledger(self):
        cfg=self.root/"config.json"
        cfg.write_bytes((Path(__file__).resolve().parents[1]/"config.example/ark-operations-v2.json").read_bytes())
        c=json.loads(cfg.read_text());c["ready"]=True;cfg.write_text(json.dumps(c))
        with patch.object(ops,"ROOT",self.root),patch.object(ops.base,"preflight"),patch.object(
             ops,"check_native_home",side_effect=ValueError("no Home")):
            with self.assertRaisesRegex(ValueError,"no Home"):
                ops.run(cfg,True,stage_name="mall",native_home=True)
            self.assertFalse(ops.ledger_path("mall").exists())

    def test_base_ocr_categories_are_bound_and_separate_from_drone_orders(self):
        def reward(text):
            return {"subtask":"ProcessTask","details":{"task":"InfrastReward","algorithm":"OcrDetect",
                    "action":"ClickSelf","result":{"text":text}}}
        trade = {"subtask":"InfrastTradeTask","what":"ProductOfFacility",
                 "details":{"facility":"Trade","index":0,"product":"Money"}}
        proof=self.record("Infrast",*((20002,reward(t)) for t in
                           ("可收获","订单交付","订单交付","员信赖","材料产出","?")),
                           (20002,reward("干员信赖")|{"uuid":"other"}),(20003,trade),
                           (20000,{"subtask":"InfrastDormTask"}),(20002,self.task("DeliverableOrder","ClickSelf")),
                           (20001,self.task("DroneAssist-Trade-Stop",template="DroneAssistTrade.png")))
        report=native.summarize("Infrast",self.path,proof,{"params":{"facility":["Trade"]}})
        self.assertEqual(report["harvest_callbacks"],dict(production=1,orders=2,trust=1,materials=1))
        self.assertEqual(report["unclassified_harvest_callbacks"],1)
        self.assertEqual(report["money_trade_indices"],[0])
        self.assertEqual(report["deliver_order_callbacks"],1)
        self.assertEqual(report["facility_errors"],["InfrastDormTask"])
        self.assertTrue(report["trade_stop_observed"])
        self.assertFalse(report["harvest_verified"])

    def test_drone_confirmation_is_not_a_spend_receipt(self):
        for callbacks in (0, 1):
            proof=self.record("Infrast",*((20002,self.task("DroneConfirm","ClickSelf")),)*callbacks)
            report=native.summarize("Infrast",self.path,proof,{"params":{"facility":["Trade"]}})
            self.assertEqual(report["drone_confirm_callbacks"],callbacks)
            self.assertEqual(report["drone_progress"],"confirmation_callback_only" if callbacks else "no_confirmation_observed")
            self.assertFalse(report["drone_spent_verified"])

    def test_native_probe_preflight_is_not_used_in_preview(self):
        cfg=Path(__file__).resolve().parents[1]/"config.example/ark-operations-v2.json"
        with patch.object(ops,"check_native_home",side_effect=AssertionError("no DLL")):
            plan,code=ops.run(cfg,stage_name="mall",native_home=True)
        self.assertEqual(code,0)
        self.assertEqual([item["type"] for item in plan["tasks"]],["Mall"])
