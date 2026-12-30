import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_cloud as cloud
import endfield_collect as collect
import endfield_daily as daily
import endfield_cloud_audit as audit
import endfield_stockpile as stockpile


class FieldRoutes(unittest.TestCase):
    key = "AutoCollectWulingRareItems"
    dispatch = "__AutoCollectWulingSampleDispatch"
    start = "AutoCollectWulingSample1Start"

    def routes(self, selected):
        opts = {self.key: {"cases":[{"name":"sample", "pipeline_override":{
            self.dispatch:{"enabled":True}, self.start:{"enabled":True}}}]}}
        loop = {"AutoCollectLoop":{"next":["[JumpBack]__AutoCollectOtherDispatch",
                                           "[JumpBack]"+self.dispatch,"AutoCollectAfterStashBackpack"]}}
        with patch.object(collect,"definition",side_effect=[{"option":opts},loop]):
            return collect.request(selected)

    def test_only_explicit_routes_and_no_backpack_or_inventory(self):
        entry, overrides = self.routes({self.key:["sample"]})
        self.assertEqual(entry,"AutoCollectResetFailures")
        self.assertEqual(overrides["AutoCollectResetMidSweepStash"]["next"], ["AutoCollectLoop"])
        self.assertEqual(overrides["AutoCollectLoop"]["next"], ["[JumpBack]"+self.dispatch,"AutoCollectFinish"])
        self.assertFalse(overrides["AutoCollectMidSweepStashCheck"]["enabled"])
        self.assertEqual(overrides[self.start], {"enabled":True})
        native, fallback = overrides["__ScenePrivateMapTeleportConfirm"]["any_of"]
        self.assertEqual(native,"TeleportButton")
        self.assertEqual(fallback["all_of"][0],"__TeleportMapAny")
        self.assertEqual(fallback["all_of"][3]["expected"],["^传送$"])

    def test_leave_bag_is_a_single_guarded_toggle(self):
        import re
        rules = collect.leave_bag()
        self.assertEqual(rules["SceneAnyEnterWorld"]["next"],["DotLeaveCollectBag"])
        toggle = rules["DotLeaveCollectBag"]
        self.assertEqual((toggle["action"],toggle["key"],toggle["max_hit"]), ("ClickKey",66,1))
        pattern = toggle["all_of"][2]["expected"][0]
        self.assertTrue(re.fullmatch(pattern, "容量31/40"))
        self.assertFalse(re.fullmatch(pattern, "容量40/40"))
        self.assertEqual(toggle["next"],["__ScenePrivateAnyEnterWorldSuccess"])

    def test_no_fallback_to_default_routes(self):
        for selection in (None, {}, {self.key:[]}, {self.key:["invalid"]}, {self.key:["sample","sample"]},
                          {"AutoCollectStashBackpackSubTask":["Yes"]}):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                self.routes(selection)

    def test_only_unstarted_routes_with_confirmed_map_failures(self):
        finished = "AutoCollectValleyIVExample1"
        expected = {finished+"Start",self.start}
        header = dict(entry="AutoCollectResetFailures", task_id=10, hash="p", uuid="u")
        nodes = [dict(node=finished+"Start"),dict(node=finished+"End"),dict(node=self.start,task_id=20,reco_id=70),
                 dict(node="__"+self.start[:-5]+"Failed")]
        def event(kind, data):
            return ["unused",123,kind,data]
        route = dict(name=self.start, task_id=20, parent_task_id=10, reco_id=70, action_id=4)
        events = [event("Tasker.Task.Starting",header),event("Node.Action.Starting",route)]
        for name in ("SceneEnterWorldWulingExample", "SceneEnterMapWuling",
                     "__ScenePrivateMapAnyEnterMapWuling",collect.OVERVIEW):
            action = dict(name=name,task_id=30,parent_task_id=20,action_id=len(events))
            events.extend([event("Node.Action.Starting",action),event("Node.Action.Succeeded",action)])
        events += [event("Node.PipelineNode.Failed",dict(action,reason="recognition_timeout")),
                   event("Node.Action.Failed",route),event("Node.PipelineNode.Failed",dict(route,reason="action_failed")),
                   event("Tasker.Task.Failed",header)]
        self.assertEqual(collect.overview_stops(events,nodes,expected), [self.start])
        with self.assertRaises(ValueError):
            collect.overview_stops(events,nodes+[dict(node=self.start[:-5]+"Goto")],expected)
        with self.assertRaises(ValueError):
            collect.overview_stops(events,nodes+[dict(node=self.start[:-5]+"End")],expected)
        with self.assertRaises(ValueError):
            collect.overview_stops(events,nodes[:-1],expected)
        for index,change in ((-1,{"uuid":"other"}),(-4,{"reason":"action_failed"}),
                             (1,{"reco_id":0}),(3,{"name":"AutoCollectClick"}),(5,{"action_id":1234})):
            changed = events.copy()
            changed[index] = event(events[index][2],events[index][3] | change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                collect.overview_stops(changed,nodes,expected)

    def test_map_continuations_are_disjoint_and_ordered(self):
        routes = ["AutoCollectValleyIVSample1Start"] + [
            f"AutoCollectWulingSample{i}Start" for i in range(1,8)]
        batches = list(collect.batches(set(routes)))
        self.assertEqual([len(batch) for batch in batches],[1,5,2])
        self.assertEqual([route for batch in batches for route in batch], routes)
        self.assertEqual(collect.starts({self.start:{"enabled":False}}),set())

    def test_scheduled_batches_do_not_replay_a_verified_region(self):
        routes = ["AutoCollectValleyIVSample1Start","AutoCollectValleyIVSample2Start",self.start]
        pipeline = {route:{"enabled":True} for route in routes}
        pipeline["DotMonitorAreaOverview"] = {"max_hit":1}
        left = collect.first_batch(pipeline)
        self.assertEqual(left,[self.start])
        self.assertEqual(collect.starts(pipeline), set(routes[:2]))
        self.assertEqual(pipeline["DotMonitorAreaOverview"]["max_hit"],2)
        with self.assertRaises(ValueError):
            collect.limit_to(pipeline,left)
        with tempfile.TemporaryDirectory() as folder, patch.object(audit,"checked_step") as check:
            root = Path(folder)
            run = root/"runs"/"batch"
            run.mkdir(parents=True)
            (run/"request.json").write_text(json.dumps(dict(pending_routes=left,pipeline_override=pipeline)))
            parent = root/"field.attempt.json"
            parent.write_text(json.dumps(dict(pending_routes=left,run=str(run),status="visually_verified")))
            check.return_value = "invalid"
            with self.assertRaises(ValueError):
                collect.continuation(root,"today",parent,advance=True)
            check.return_value = "verified"
            child,link = collect.continuation(root,"today",parent,advance=True)
            self.assertEqual(collect.batch_routes(link),left)
            child.write_text(json.dumps(dict(recovery=link)))
            with self.assertRaises(ValueError):
                collect.continuation(root,"today",parent,advance=True)

    def test_advance_requires_untampered_verified_predecessor(self):
        routes = ["AutoCollectValleyIVSample1Start",self.start]
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(collect,"overview_recovery",return_value={"map_only":routes}), \
                patch.object(audit,"checked_step",return_value="awaiting_visual_verification") as check:
            root=Path(folder)
            parent=root/"field.attempt.json"
            parent.write_text("{}")
            path, proof=collect.continuation(root,"today",parent,advance=True)
            self.assertEqual(proof["map_only"],[routes[0]])
            path.write_text(json.dumps({"recovery":proof}))
            with self.assertRaises(ValueError):
                collect.continuation(root,"today",parent,advance=True)
            check.return_value="verified"
            path2, proof2=collect.continuation(root,"today",parent,advance=True)
            self.assertNotEqual(path,path2)
            self.assertEqual(proof2["map_only"],[routes[1]])
            path2.write_text(json.dumps({"recovery":proof2}))
            with self.assertRaises(ValueError):
                collect.continuation(root,"today",parent,advance=True)
            parent.write_text('{"changed":true}')
            with self.assertRaises(ValueError):
                collect.continuation(root,"today",parent)

    def test_bag_gate_needs_readable_space(self):
        with patch("endfield_cloud_vision.frame"), patch("endfield_cloud_vision.words") as words:
            words.return_value = [(793,132,"背包"),(771,181,"容量40/40")]
            with self.assertRaisesRegex(ValueError,"背包已满"):
                collect.require_space(None)
            for text in ("容量4/4", "容量"):
                words.return_value = [(793,132,"背包"),(771,181,text)]
                with self.assertRaises(RuntimeError):
                    collect.require_space(None)
            words.return_value = [(793,132,"背包"),(771,181,"容量34/40")]
            collect.require_space(None)

    def test_reject_callback_without_drop_review(self):
        with patch.object(collect,"definition",return_value={}):
            with self.assertRaises(ValueError):
                collect.validate(Path("unused"),{},None,{"sha256":"hash"})

    def test_claim_is_bounded_and_excludes_growth(self):
        index = {"tasks":{"DailyRewards":{"entry":"DailyRewards", "supported":True}}}
        entry, opts = cloud.request("claim-daily-rewards",index)
        self.assertEqual(entry,"DailyTaskStart")
        self.assertEqual(opts["DailyTaskClaimSingleReward"]["next"],[])
        self.assertGreater(opts["DailyTaskClaimSingleReward"]["max_hit"],1)
        for node in ("DailyTaskUpgradeWeapon","DailyTaskAssemble","DailyTaskCreation","DailyTaskLevelUpOperator"):
            self.assertFalse(opts[node]["enabled"])
        self.assertLess(daily.NATIVE.index("claim-daily-rewards"),daily.NATIVE.index("credit-review"))
        self.assertLess(daily.NATIVE.index("recycle-wuling"),daily.NATIVE.index("credit-review"))

    def test_existing_activity_requires_all_ticks_and_no_claim_submission(self):
        step = "claim-daily-rewards"
        day = "2026-01-07"
        with tempfile.TemporaryDirectory() as folder, patch("endfield_acceptance.inspection"), \
                patch("endfield_cloud_vision.frame"), patch("endfield_cloud_vision.recovered_activity") as read:
            root = Path(folder)
            (root/"state").mkdir()
            read.return_value = {"activity":100,"claimed_tiers":[20,40,60,80]}
            self.assertEqual(audit.missing_step_status(root,day,step),"missing")
            read.return_value["claimed_tiers"].append(100)
            self.assertEqual(audit.missing_step_status(root,day,step),"verified_supervised")
            cloud.attempt_file(root,day,"recover-activity-rewards").touch()
            self.assertEqual(audit.missing_step_status(root,day,step),"missing")
            cloud.attempt_file(root,day,step).touch()
            self.assertEqual(audit.missing_step_status(root,day,step),"missing_evidence")

    def test_quota_ocr_child_tasks_are_ordered(self):
        rows = [dict(node="AutoStockpile"+name,task_id=i)
                for name,i in [("Main",1),("GetQuota",3),("GetQuotaAddition",4),("Skip",1)]]
        self.assertTrue(stockpile.bound_task_ids(rows))
        for i in (1,4,5):
            with self.subTest(i=i):
                rows[1]["task_id"] = i
                self.assertFalse(stockpile.bound_task_ids(rows))
        rows[1]["task_id"] = 3
        rows[-1]["task_id"] = 7
        self.assertFalse(stockpile.bound_task_ids(rows))
