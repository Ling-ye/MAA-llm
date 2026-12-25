import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))

import endfield_acceptance as cases
import endfield_cloud as cloud
import endfield_cloud_navigation as nav
import endfield_cloud_vision as vision
from endfield_extra_audit import sha


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root/"state").mkdir()
        self.day = cases.game_day()

    def test_empty_day_is_not_a_pass_and_no_side_effects(self):
        result = cases.review(self.root,self.day)
        self.assertFalse(result["verified_complete"])
        self.assertFalse(result["game_action_performed"])
        self.assertFalse(result["recovery_candidates"])
        self.assertTrue(all(r["unfinished"] and r["reason"] for r in result["checklist"]))
        self.assertEqual(list((self.root/"state").iterdir()),[])

    def test_pending_shipment_does_not_mean_credited(self):
        step = "tail-valleyiv"
        path = cloud.attempt_file(self.root,self.day,step)
        path.write_text(json.dumps({"extra":{"outcome":"pending_delivery"}}))
        audit = cases.audit(self.root,self.day)
        audit["checks"][step] = "verified"
        rows = cases.review(self.root,self.day,audited=audit)["checklist"]
        row = next(r for r in rows if r["item"]=="仓储尾款")
        self.assertFalse(row["completed"])
        self.assertEqual(row["unfinished"],"尾款到账")

    def test_ongoing_unknown_failed_and_stop_do_not_verify(self):
        for status in ("unknown","submitting","failed","visually_verified"):
            with patch("endfield_cloud_audit.checked_step",return_value=status), self.assertRaises(ValueError):
                cases.verify_saved(self.root,self.day,"visit-friends",record=True)
        (self.root/"STOP").touch()
        with self.assertRaises(ValueError):
            cases.verify_saved(self.root,self.day,"visit-friends",record=True)

    def test_no_automatic_purchase_or_transfer_review(self):
        for step in ("credit-claim","transfer-TestArea","elastic-buy","claim-daily-rewards"):
            with self.assertRaises(ValueError):
                cases.verify_saved(self.root,self.day,step,record=True)

    def test_duplicate_unchanged_or_tampered_frame(self):
        run = self.root
        for name in ("before.png","after.png","1-Claim.png"):
            (run/name).write_bytes(b"first")
        trace = run/"regional-nodes.jsonl"
        image = run/"1-Claim.png"
        row = {"node":"Claim","screen":image.name,"reco_id":1,"at":image.stat().st_mtime,
               "sha256":sha(image)}
        trace.write_text(json.dumps(row))
        report = {"node_traces":{trace.name:sha(trace)}}
        self.assertEqual(vision.node_frames(run,report,trace.name,{"Claim"})[0][1],image)
        image.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            vision.node_frames(run,report,trace.name,{"Claim"})
        image.write_bytes(b"first")
        trace.write_text("[]")
        with self.assertRaises(ValueError):
            vision.node_frames(run,report,trace.name,{"Claim"})

    def test_unrelated_picture_or_ambiguous_claim_is_not_empty(self):
        for lines in ([],[(32,30,"邮件")],[(32,30,"邮件"),(433,96,"暂无附件"),(780,635,"全部领取")]):
            with patch.object(vision,"words",return_value=lines), self.assertRaises(ValueError):
                vision.reward_page("mail",None)
        with patch.object(vision,"words",return_value=[(55,25,"通行证奖励"),(160,100,"暂无可领取奖励")]):
            self.assertEqual(vision.reward_page("pass",None),"当前页无可领提示")

    def test_friend_page_requires_both_counters_and_end_visit(self):
        anchors = [(32,20,"选择拜访好友"),(1134,651,"结束拜访")]
        with patch.object(vision,"words",return_value=anchors+[(1145,70,"0/5|0/5")]):
            self.assertEqual(vision.friend(None),{"remaining":[0,0]})
        for lines in (anchors+[(1145,70,"1/5|0/5")],anchors[:1]+[(1145,70,"0/5|0/5")]):
            with patch.object(vision,"words",return_value=lines), self.assertRaises(ValueError):
                vision.friend(None)

    def test_cistern_peach_requires_both_tracked_cards_and_no_photo(self):
        scope=[]
        rules=nav.tracked_patch(nav.CISTERN_PEACH)
        for route in nav.CISTERN_PEACH:
            steps=[route+"Job",route+"Execute","Accept"+route,"GoTo"+route+"Mission",
                   route+"TrackOrGoTo","Track"+route,route+"InQuickTeleportMap",route+"QuickTeleportSelect"]
            for event,names in (("Starting",steps),("Succeeded",steps[1:]+steps[:1])):
                scope.extend(("t",12,"Node.Action."+event,{"name":n}) for n in names+[route+"Failed"])
            scope.append(("t",12,"Node.PipelineNode.Failed",dict(name=steps[-1],reason="recognition_timeout",parent_task_id=2)))
            self.assertFalse(rules["Accept"+route]["enabled"])
            self.assertEqual(rules[route+"Execute"]["next"],["GoTo"+route+"Mission"])
            self.assertEqual(nav.monitoring_patch()["DotMonitor"+route]["max_hit"],1)
        scope.append(("t",12,"Node.PipelineNode.Failed",dict(name="EnvironmentMonitoringLoop",reason="action_failed",parent_task_id=0)))
        self.assertEqual(nav.check_tracked(scope,12,2),nav.CISTERN_PEACH)
        for bad in ("TakePhoto","CollectReward","WaterlampJob","Accept"+route):
            with self.assertRaises(ValueError):
                nav.check_tracked(scope+[("t",12,"Node.Action.Starting",{"name":bad})],12,2)

    def test_capacity_never_selects_clue_gifting(self):
        rules=nav.reception_capacity_patch()
        self.assertTrue(all(k.startswith("ReceptionRoom") for k in rules))
        self.assertEqual(rules["ReceptionRoomSendCluesClueCollectionFull"]["next"],["ReceptionRoomCollectCluesExit"])
        self.assertFalse(rules["ReceptionRoomSendCluesDirect"]["enabled"])
        self.assertFalse(rules["ReceptionRoomSendCluesEntry"]["enabled"])
        self.assertEqual(rules["ReceptionRoomCollectClues"]["max_hit"],1)

    def test_navigation_fallback_and_only_one_accepted_card(self):
        patchset = nav.tracked_patch([nav.PILLAR])
        self.assertEqual(patchset["MarkerStoneMonitoringTerminalLoop"]["next"],["EnvironmentMonitoringTerminalFinish"])
        self.assertFalse(patchset["Accept"+nav.PILLAR]["enabled"])
        self.assertEqual(patchset[nav.PILLAR+"Execute"]["next"],["GoTo"+nav.PILLAR+"Mission"])
        self.assertEqual(nav.monitoring_patch()["DotMonitor"+nav.PILLAR]["max_hit"],1)
        with self.assertRaises(ValueError):
            nav.tracked_patch([nav.PILLAR,"Waterlamp"])
        index = {"tasks":{"DijiangRewards":{"supported":True,"entry":"DijiangRewards"}}}
        _, rules = cloud.request(nav.CABINS,index)
        self.assertEqual(rules[nav.CLOUD_CONFIRM],nav.teleport_patch()[nav.CLOUD_CONFIRM])
        self.assertEqual(rules["__ScenePrivateAnyExit"]["max_hit"],6)

    def test_result_chain_must_be_complete_and_single_process(self):
        start = {"task_id":1,"action_id":21,"name":"Enter"}
        end = dict(start,action_details={"action_id":21,"success":True,"name":"Enter"})
        first = ("t",12,"Node.Action.Starting",start)
        last = ("t",12,"Node.Action.Succeeded",end)
        self.assertEqual(len(nav.paired_actions([first,last],12,1)),1)
        for bad in ([first],[last],[first,last,first,last],[first,("t",13,*last[2:])]):
            with self.assertRaises(ValueError):
                nav.paired_actions(bad,12,1)

    def test_unrelated_failed_task_still_blocks_credit(self):
        source = cloud.attempt_file(self.root,self.day,nav.MONITORING)
        source.write_text(json.dumps({"status":"failed"}))
        self.assertIn(source,cloud.prior_attempts(self.root,self.day,"credit-review"))
        source.with_suffix(".tracked").touch()
        other = cloud.attempt_file(self.root,self.day,"credit-claim")
        other.write_text(json.dumps({"status":"unknown"}))
        with patch.object(nav,"tracked_review",return_value={"routes":[nav.PILLAR]}):
            self.assertEqual(cloud.prior_attempts(self.root,self.day,"credit-review"),[other])
            self.assertIn(source,cloud.prior_attempts(self.root,self.day,nav.MONITORING))

    def test_mismatched_exit_or_changed_evidence(self):
        proof = self.root/"end.json"
        proof.write_text("{}")
        path = self.root/"state/scheduled-daily"/(self.day+".json")
        path.parent.mkdir()
        evidence = {"exit_verified":True,"progress_evidence":{"path":proof.name,"sha256":sha(proof)}}
        path.write_text(json.dumps({"game_day":self.day,"results":{"endfield":{"evidence":evidence}}}))
        self.assertTrue(cases.exit_verified(self.root,self.day))
        proof.write_text("changed")
        self.assertFalse(cases.exit_verified(self.root,self.day))

    def test_capacity_review_never_reopens_cabins_or_another_unsettled_action(self):
        original = cloud.attempt_file(self.root,self.day,nav.CABINS)
        retry = nav.retry_file(original)
        retry.write_text('{"status":"failed"}')
        other = cloud.attempt_file(self.root,self.day,"credit-claim")
        other.write_text('{"status":"unknown"}')
        self.assertIn(retry,cloud.prior_attempts(self.root,self.day,"elastic-buy"))
        retry.with_suffix(".facilities").write_text("{}")
        with patch("endfield_cloud_audit.checked_step",return_value="recorded_limited"):
            self.assertEqual(cloud.prior_attempts(self.root,self.day,"elastic-buy"),[other])
            self.assertIn(retry,cloud.prior_attempts(self.root,self.day,nav.CABINS))

    def test_direct_capacity_review_only_releases_independent_steps(self):
        original = cloud.attempt_file(self.root,self.day,nav.CABINS)
        original.write_text('{"status":"failed"}')
        original.with_suffix(".facilities").write_text("{}")
        with patch("endfield_cloud_audit.checked_step",return_value="recorded_limited") as check:
            self.assertEqual(cloud.prior_attempts(self.root,self.day,"elastic-buy"),[])
            check.assert_called_once_with(self.root,self.day,nav.CABINS,receipt=original)
            self.assertIn(original,cloud.prior_attempts(self.root,self.day,nav.CABINS))

    def test_reject_changed_previously_verified_inspection(self):
        run = self.root/"runs/endfield-cloud-view-test"
        run.mkdir(parents=True)
        screen = run/"after.png"
        screen.write_bytes(b"first")
        folder = self.root/"evidence"
        folder.mkdir()
        info = {"game_day":self.day,"commit":cases.PINS["endfield"][2],"controller":"CloudWeb",
                "page":"mail","entry":cloud.INSPECTION_ENTRIES["mail"],"path":str(screen),"sha256":sha(screen)}
        (folder/f"endfield-inspect-{self.day}-mail-{run.name}.json").write_text(json.dumps(info))
        self.assertEqual(cases.inspection(self.root,self.day,"mail"),screen)
        screen.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            cases.inspection(self.root,self.day,"mail")

    def test_only_full_match_of_gas_and_storage_is_allowed(self):
        import endfield_cargo_review as cargo
        with patch.object(cargo,"read_regions",return_value=["赤铜耐压罐","500","仓储500","50","惰气"]):
            labels=cargo.read_detail(None,[3,3],None)
            self.assertEqual(labels,["赤铜耐压罐（惰气）","500","500","50"])
        with patch.object(cargo,"read_regions",return_value=["赤铜耐压罐","500","仓储500","50","息壤气"]):
            with self.assertRaises(ValueError):
                cargo.read_detail(None,[3,3],None)
        with patch.object(cargo,"read_regions",return_value=["精选荞愈胶囊","500","仓储501","50"]):
            labels=cargo.read_detail(None,[5,1],None)
            self.assertEqual(cargo.reconcile(labels,3000)["status"],"stock_conflict")

    def test_unverified_mail_is_not_automatically_claimed(self):
        path=self.root/"state"/f"endfield-cloud-free-{self.day}-mail.json"
        path.write_text(json.dumps({"run":str(self.root/"runs/endfield-supervised-test")}))
        with self.assertRaises(FileNotFoundError):
            cases.free_result(self.root,self.day,"mail")
