import copy
import json
import os
from datetime import datetime
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_cloud_navigation as nav
import endfield_cloud as cloud
from endfield_cloud_audit import checked_step


class DailyActivityNoInputTests(unittest.TestCase):
    def trace(self):
        start = "2026-12-27 05:48:37.374"
        end = "2026-12-27 05:48:39.489"
        task = {"entry": nav.ACTIVITY_ENTRY, "uuid": "one", "task_id": 10, "hash": "request"}
        node = {"task_id": 10, "name": nav.ACTIVITY_ENTRY, "parent_task_id": 0, "task_parent": None, "context_id": 1}
        action = {**node, "action_id": 11, "reco_id": 12, "parent": {"id": 13, "kind": "node"}}
        outcome = {"action": "DoNothing", "action_id": 11, "box": [0,0,0,0], "detail": {},
                   "name": nav.ACTIVITY_ENTRY, "success": True}
        events = [[start, 100, "Tasker.Task.Starting", task],
                  [start, 100, "Node.Action.Starting", action],
                  [start, 100, "Node.Action.Succeeded", {**action, "action_details": outcome, "reason": "completed"}],
                  [end, 100, "Node.PipelineNode.Failed", {**node, "reason": "recognition_timeout", "parent": {"id": 10, "kind": "task"}}],
                  [end, 100, "Tasker.Task.Failed", {**task, "reason": "recognition_timeout"}]]
        return events, datetime.fromisoformat(start).timestamp(), datetime.fromisoformat(end).timestamp()

    def test_only_exact_zero_input_failure(self):
        trace, before, after = self.trace()
        nav.validate_trace(trace, before, after, nav.ACTIVITY)
        variants = [trace[:-1], trace[:1]+trace[2:], trace[:3]+[trace[2]]+trace[3:]]
        for index, key, value in [(4,"reason","action_failed"),(4,"uuid","other"),(2,"task_id",11),(2,"action_id",99),(3,"name","DailyTaskClaimSingleReward")]:
            variant = copy.deepcopy(trace)
            variant[index][3][key] = value
            variants.append(variant)
        for field, value in [("action", "Click"), ("box", [0,0,1,1]), ("success", False), ("detail", {"point":[1,2]})]:
            variant=copy.deepcopy(trace); variant[2][3]["action_details"][field]=value; variants.append(variant)
        variant=copy.deepcopy(trace); variant[2][1]=101; variants.append(variant)
        for events in variants:
            with self.subTest(events=events), self.assertRaises(ValueError):
                nav.validate_trace(events, before, after, nav.ACTIVITY)

    def test_original_preserved_and_only_other_steps_unblocked(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "state").mkdir()
            run = root / "runs" / "daily"
            run.mkdir(parents=True)
            trace, before, after = self.trace()
            day = "2026-12-27"
            original = cloud.attempt_file(root, day, nav.ACTIVITY)
            fields = dict(step=nav.ACTIVITY, game_day=day, controller="CloudWeb",
                          commit=cloud.PINS["endfield"][2], entry=nav.ACTIVITY_ENTRY)
            report = dict(fields, status="failed", run=str(run))
            request = dict(fields,pipeline_override={nav.ACTIVITY_ENTRY:{"next":["DailyTaskClaimSingleReward"],"timeout":1000},
                                                     "DailyTaskClaimSingleReward":{"max_hit":1,"next":[]}})
            for key,name,stamp in [("before","before.png",before),("after","after.png",after),("request","request.json",before)]:
                path=run/name
                path.write_text(json.dumps(request) if key=="request" else key,encoding="utf8")
                os.utime(path,(stamp,stamp))
                report[key+"_sha256"]=nav.digest(path)
            original.write_text(json.dumps(report),encoding="utf8")
            self.assertEqual(cloud.prior_attempts(root,day,"claim-daily-rewards"),[original])
            proof = {"original_sha256": nav.digest(original),"scope":nav.STEPS[nav.ACTIVITY][1],"trace":trace}
            nav.proof_file(original).write_text(json.dumps(proof),encoding="utf8")
            self.assertEqual(cloud.prior_attempts(root,day,"claim-daily-rewards"),[])
            self.assertEqual(cloud.prior_attempts(root,day,"credit-review"),[])
            self.assertEqual(cloud.prior_attempts(root,day,nav.ACTIVITY),[original])
            self.assertEqual(cloud.active_attempt_file(root,day,nav.ACTIVITY),original)
            self.assertEqual(checked_step(root,day,nav.ACTIVITY),"daily_activity_zero_input_not_retried")
            self.assertEqual(nav.digest(original),proof["original_sha256"])
            other=cloud.attempt_file(root,day,"signin-mail")
            other.write_text(json.dumps({"status":"unknown"}),encoding="utf8")
            self.assertEqual(cloud.prior_attempts(root,day,"claim-daily-rewards"),[other])
            (run/"after.png").write_text("changed",encoding="utf8")
            with self.assertRaises(ValueError):
                cloud.prior_attempts(root,day,"credit-review")

if __name__ == "__main__":
    unittest.main()
