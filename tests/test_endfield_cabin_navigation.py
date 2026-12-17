import copy
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_cloud_navigation as nav


class CabinRecoveryTests(unittest.TestCase):
    def events(self):
        rows = []
        def emit(kind, **details):
            rows.append(["2026-12-17 10:00:00.123", 12, kind, details])
        task = dict(task_id=5, uuid="guest", hash="policy", entry="DijiangRewards")
        emit("Tasker.Task.Starting", **task)
        def action(i, name, kind="DoNothing", start=True, finish=True):
            fields = dict(name=name, action_id=i, task_id=5)
            if i > 3:
                fields.update(task_id=6, parent_task_id=5, task_parent=dict(id=3,kind="action"))
            if start:
                emit("Node.Action.Starting", **fields)
            if finish:
                status = "Failed" if i == 3 else "Succeeded"
                emit("Node.Action."+status, action_details=dict(action=kind,detail=dict(keycode=[27])), **fields)
        action(1,"DijiangRewards")
        action(2,"SceneEnterMenuDijiangControlNexus")
        action(3,"SceneEnterWorldDijiang",finish=False)
        action(4,"SceneAnyEnterWorld")
        action(5,"__ScenePrivateAnyExit","ClickKey")
        emit("Node.PipelineNode.Failed",name="SceneAnyEnterWorld",reason="recognition_timeout")
        action(3,"SceneEnterWorldDijiang","Custom",start=False)
        emit("Node.PipelineNode.Failed",name="SceneEnterMenuDijiangControlNexus",reason="action_failed")
        emit("Tasker.Task.Failed",reason="action_failed",**task)
        return rows

    def test_requires_complete_navigation_only(self):
        rows = self.events()
        at = dt.datetime.fromisoformat(rows[0][0]).timestamp()
        def check(seq):
            nav.validate_trace(seq, at-15, at+1, step=nav.CABINS)
        check(rows)
        for seq in (rows[1:], rows[:-1], rows[:4]+rows[6:], rows+rows, rows[:9]+rows[10:]):
            with self.assertRaises(ValueError):
                check(seq)
        for offset, fields in [(8,{"name":"ReceptionRoomMain"}), (8,{"parent_task_id":4}),
                               (9,{"action_details":{"action":"ClickKey","detail":{"keycode":[13]}}}),
                               (9,{"action_id":12}), (-1,{"hash":"different"})]:
            broken=copy.deepcopy(rows)
            broken[offset][3].update(fields)
            with self.assertRaises(ValueError):
                check(broken)
