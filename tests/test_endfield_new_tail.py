import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import endfield_cloud as cloud
import endfield_extras as extra
import endfield_valley_transfer as transfers


class PostedOrders(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.screen = self.root/"example.png"
        self.screen.write_bytes(b"mock image")
        self.names = list(transfers.NODES | transfers.WULING)
        self.day = "2026-01-01"

    def test_actual_rows_and_expiry_required(self):
        labels = [{"state":"已完成"} for _ in self.names]
        frame = Mock()
        frame.one.return_value = SimpleNamespace(text="50万/5600万",center=(658,205))
        expiries = [SimpleNamespace(text=f"{n}天后奖励过期") for n in range(1,6)]
        def recognize(pattern, *args):
            if "过期" in pattern:
                return expiries.pop(0)
            return SimpleNamespace(text="50万/5600万",center=(658,205))
        frame.one.side_effect = recognize
        with patch("daily_vision.Frame",return_value=frame),patch("endfield_coverage.transfers") as read:
            read.return_value = {"orders":dict(zip(self.names,labels))}
            rows = extra.completed_depots(self.screen)
            self.assertEqual([r["expiry_text"] for r in rows],[f"{n}天后奖励过期" for n in range(1,6)])
            self.assertEqual([r["order_reference"] for r in rows],self.names)
            frame.read.assert_called_once()
            labels[0]["state"]="已发布"
            with self.assertRaises(ValueError):
                extra.completed_depots(self.screen)
            del read.return_value["orders"][self.names[-1]]
            with self.assertRaises(ValueError):
                extra.completed_depots(self.screen)

    def test_prior_claim_or_other_pending_operation_blocks_new_claim(self):
        review = dict(screen="transferred_orders",region="wuling",
                      orders=[dict(state="claimable",order_reference=n) for n in self.names])
        first = cloud.attempt_file(self.root,self.day,"tail-wuling")
        other = self.root/"pending.json"
        with patch.object(cloud,"definition") as read,patch("endfield_cloud_audit.checked_step",return_value="verified"):
            read.return_value = {"status":"visually_verified","extra":{"outcome":"claimed"}}
            with self.assertRaises(ValueError):
                extra.posted_tail_proof(self.root,self.day,[first],review,self.screen)
            empty = dict(status="observed",extra=dict(outcome="nothing_claimable",review=dict(orders=[])))
            read.side_effect=lambda p: {"status":"unknown"} if p==other else empty
            with self.assertRaises(ValueError):
                extra.posted_tail_proof(self.root,self.day,[first,other],review,self.screen)

    def test_posted_receipt_keeps_early_observation(self):
        original=cloud.attempt_file(self.root,self.day,"tail-wuling")
        original.parent.mkdir()
        original.write_bytes(b"old")
        posted=cloud.attempt_file(self.root,self.day,"tail-wuling-posted")
        self.assertEqual(cloud.active_attempt_file(self.root,self.day,"tail-wuling"),original)
        posted.write_bytes(b"unknown")
        self.assertEqual(cloud.active_attempt_file(self.root,self.day,"tail-wuling"),posted)
        self.assertEqual(original.read_bytes(), b"old")
