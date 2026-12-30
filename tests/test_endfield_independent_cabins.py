import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_cloud as cloud
from endfield_extra_audit import sha


class CabinIsolationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.day = "2026-01-07"
        self.path = cloud.attempt_file(self.root, self.day, "dijiang-cabins")
        self.path.parent.mkdir()
        run = self.run_dir = self.root / "runs" / "fixture"
        run.mkdir(parents=True)
        meta = dict(step="dijiang-cabins", game_day=self.day, controller="CloudWeb",
                    commit=cloud.PINS["endfield"][2], entry="DijiangRewards")
        self.req = dict(meta, pipeline_override={"DijiangRewardsFastCollectClues": {"enabled": False}})
        (run / "request.json").write_text(json.dumps(self.req))
        log = run / "quick-collect-nodes.jsonl"
        events = []
        for i, node in enumerate(["before", "ControlNexus", "ReceptionRoomMain", "after"]):
            image = run / ((str(i)+"-" if i in (1,2) else "") + node + ".png")
            Image.new("RGB", (1280,720), (30,i,20)).save(image)
            if i in (1,2):
                events.append(dict(node=node, task_id=10, reco_id=i, screen=image.name,
                                   at=image.stat().st_mtime, sha256=sha(image)))
        log.write_text("".join(json.dumps(event)+"\n" for event in events))
        self.row = dict(meta, run=str(run), status="awaiting_visual_verification",
                        before_sha256=sha(run/"before.png"), after_sha256=sha(run/"after.png"),
                        request_sha256=sha(run/"request.json"), node_traces={log.name:sha(log)})
        self.path.write_text(json.dumps(self.row))
        for name, result in (("catalog", {}), ("checkout", run), ("free_cloud_start", {}),
                             ("request", ("DijiangRewards",self.req["pipeline_override"]))):
            m = patch.object(cloud, name, return_value=result)
            m.start()
            self.addCleanup(m.stop)

    def blocked(self, step="claim-daily-rewards"):
        return cloud.prior_attempts(self.root, self.day, step)

    def test_only_unrelated_scopes_are_released(self):
        original = self.path.read_bytes()
        for step in ("claim-daily-rewards", "tail-wuling", "transfer-PowerPlateau", "elastic-buy", "recycle-wuling"):
            self.assertEqual(self.blocked(step), [])
        for step in ("dijiang-cabins", "safe-maintenance", "transfer-unknown", "other"):
            self.assertIn(self.path, self.blocked(step))
        self.assertEqual(self.path.read_bytes(), original)
        own = cloud.attempt_file(self.root, self.day, "claim-daily-rewards")
        own.write_text('{"status":"unknown"}')
        self.assertEqual(self.blocked(), [own])

    def test_bad_or_incomplete_receipts_still_block(self):
        for edits in ({"status":"unknown"}, {"status":"submitting"}, {"status":"failed"},
                      {"game_day":"2025-12-31"}, {"commit":"other"}, {"node_traces":{}},
                      {"request_sha256":"invalid"}, {"after_sha256":"invalid"}):
            with self.subTest(edits=edits):
                self.path.write_text(json.dumps(self.row | edits))
                self.assertEqual(self.blocked(), [self.path])
        self.path.write_text(json.dumps(self.row))
        (self.run_dir/"1-ControlNexus.png").write_bytes(b"bad")
        self.assertEqual(self.blocked(), [self.path])

    def test_rehashed_unexpected_request_still_blocks(self):
        request = self.run_dir/"request.json"
        request.write_text(json.dumps(dict(self.req, pipeline_override={"DailyTaskStart": {}})))
        self.path.write_text(json.dumps(dict(self.row, request_sha256=sha(request))))
        self.assertEqual(self.blocked(), [self.path])
