import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

import endfield_cloud_regions as regions


class RegionalCloudTests(unittest.TestCase):
    def test_regional_balance_keeps_display_precision_and_real_cap(self):
        for place, text, cap, risk in (
            ("valleyiv", "2206万/3000万", 30_000_000, "not_near_cap"),
            ("wuling", "3807万/5400万", 54_000_000, "not_near_cap"),
            ("wuling", "5400万/5400万", 54_000_000, "near_cap_needs_exact_balance"),
            ("valleyiv", "3002万/3000万", 30_000_000, "over_cap"),
        ):
            with self.subTest(text=text):
                def ocr(roi, expected):
                    return text if roi[0] > 1000 else expected
                result = regions.read_tickets(place, ocr)
                self.assertEqual(result["cap"],cap)
                self.assertEqual(result["risk"],risk)
                self.assertEqual(result["balance_quantum"],10_000)

    def test_wrong_page_and_unreadable_cap_do_not_pass(self):
        with self.assertRaises(ValueError):
            regions.read_tickets("valleyiv", lambda *_:None)
        with self.assertRaises(ValueError):
            regions.read_tickets("valleyiv", lambda *_:"1234万")

    def test_no_collection_actions_in_recycle_inspection(self):
        for page in ("recycle-valley","recycle-wuling"):
            patches = regions.inspection_overrides(page)
            self.assertEqual(len(patches), 1)
            [(entry,value)] = patches.items()
            self.assertTrue(entry.startswith("ResourceRecycleClickCollectPrompt"))
            self.assertEqual(value,{"next":[]})

    def test_unverified_warehouse_or_tickets_prevent_complete(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with patch("endfield_cloud_audit.checked_step",return_value="verified"):
                report = regions.review(root, "2026-12-10")
                self.assertFalse(report["verified_complete"])
                self.assertEqual(report["checks"]["wuling"]["ticket-balance"],"missing")
            ticket_proof = {k:{"status":"verified"} for k in ("wuling","valleyiv")}
            with (patch.object(regions,"reviewed_tickets",return_value=ticket_proof),
                  patch("endfield_cloud_audit.checked_step",side_effect=lambda r,d,s:
                      "manual_pack_reserved" if s=="transfer-TestArea" else "verified")):
                self.assertFalse(regions.review(root,"2026-12-10")["verified_complete"])

    def test_animations_do_not_bypass_navigation_hud_comparison(self):
        import os
        import time
        with TemporaryDirectory() as directory:
            root=Path(directory)
            a=Image.new("RGB",(1280,720))
            b=a.copy()
            ImageDraw.Draw(b).rectangle((250,180,775,590),fill="white")
            a.save(root/"a.png")
            b.save(root/"b.png")
            # Keep the fixture fresh without relying on Windows write-time rounding.
            recent=time.time()-1
            os.utime(root/"b.png",(recent,recent))
            regions.match_regional_navigation(root/"a.png",root/"b.png")
            ImageDraw.Draw(b).rectangle((40,52,163,155),fill="white")
            b.save(root/"b.png")
            # Keep the fixture fresh without relying on Windows write-time rounding.
            recent=time.time()-1
            os.utime(root/"b.png",(recent,recent))
            with self.assertRaisesRegex(RuntimeError,"HUD changed"):
                regions.match_regional_navigation(root/"a.png",root/"b.png")


    def test_recycle_existing_verified_receipt_has_no_input(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "prior.json"
            original.touch()
            with (patch("endfield_cloud.active_attempt_file", return_value=original),
                  patch("endfield_cloud_audit.checked_step", return_value="verified"),
                  patch("endfield_cloud.inspect_page") as inspect,
                  patch("endfield_cloud.run_task") as submit):
                self.assertEqual(regions.recycle_once(root, None, "recycle-wuling", None)["status"],
                                 "already_verified")
            inspect.assert_not_called()
            submit.assert_not_called()

    def test_recycle_unknown_result_never_replays(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "prior.json"
            original.touch()
            with (patch("endfield_cloud.active_attempt_file", return_value=original),
                  patch("endfield_cloud_audit.checked_step", return_value="unknown"),
                  patch("endfield_cloud.run_task") as submit):
                with self.assertRaisesRegex(ValueError, "do not replay"):
                    regions.recycle_once(root, None, "recycle-wuling", None)
            submit.assert_not_called()

    def test_warehouse_native_actions_cannot_navigate_or_accept(self):
        pack, transfer = regions.DEPOT_SUBMIT.values()
        self.assertEqual(pack[0], "DeliveryJobsFillToMaxNextStep")
        self.assertEqual(pack[1]["DeliveryJobsInCargoRedistributionBid"]["next"], [])
        self.assertEqual(transfer[0], "DeliveryJobsQuickTransfer")
        self.assertEqual(transfer[1]["DeliveryJobsQuickTransfer"]["max_hit"], 1)
        self.assertEqual(transfer[1]["DeliveryJobsQuickTransferConfirm"]["next"], ["InNoticeRewards"])
        self.assertEqual(transfer[1]["InNoticeRewards"]["action"], "DoNothing")
        self.assertNotIn("AutoDelivery", json.dumps(regions.DEPOT_SUBMIT))
        self.assertNotIn("ClaimDeliveryJobsClaimButton", json.dumps(regions.inspection_overrides("tail-list")))

    def test_only_pinned_terminal_monitor_failure_releases_unrelated_scopes(self):
        from endfield_extra_audit import sha
        from maa_source import PINS
        with TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "runs" / "monitor"
            run.mkdir(parents=True)
            day = "2026-12-10"
            request = {"game_day":day, "step":"environment-monitoring", "controller":"CloudWeb",
                       "commit":PINS["endfield"][2], "entry":"EnvironmentMonitoringMain"}
            candidate = root / f"endfield-cloud-{day}-environment-monitoring.attempt.json"
            (run/"request.json").write_text(json.dumps(request),encoding="utf8")
            for name in ("before.png","after.png"):
                (run/name).touch()
            data = {**request,"run": str(run),"status":"failed","before_sha256":sha(run/"before.png"),
                    "after_sha256":sha(run/"after.png"),"request_sha256":sha(run/"request.json")}
            candidate.write_text(json.dumps(data),encoding="utf8")
            self.assertTrue(regions.independent_monitor_failure(root,day,candidate,"elastic-sell"))
            self.assertFalse(regions.independent_monitor_failure(root,day,candidate,"environment-monitoring"))
            candidate.write_text(json.dumps(dict(data,status="unknown")),encoding="utf8")
            self.assertFalse(regions.independent_monitor_failure(root,day,candidate,"recycle-wuling"))
            candidate.write_text(json.dumps(data),encoding="utf8")
            (run/"after.png").write_bytes(b"changed")
            self.assertFalse(regions.independent_monitor_failure(root,day,candidate,"elastic-sell"))
