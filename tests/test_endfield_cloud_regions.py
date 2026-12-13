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

    def test_ticket_resume_keeps_first_region_across_interruption_and_failed_retry(self):
        from runner import game_day
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for region, color in (("valleyiv", "black"), ("wuling", "blue")):
                Image.new("RGB", (1280, 720), color).save(root / (region + ".png"))

            def view(region):
                return {"status": "page_reached", "screen": str(root / (region + ".png"))}

            def read(root, src, parser, *, saved_screen):
                return saved_screen, parser(None, lambda roi, expected: expected if roi[0] < 1000 else "12万/30万")

            with patch("endfield_cloud_shopping.native_read", side_effect=read), patch(
                    "endfield_cloud.inspect_page", side_effect=[
                        view("valleyiv"), KeyboardInterrupt(), RuntimeError("menu not reached"), view("wuling")
                    ]) as navigate:
                with self.assertRaises(KeyboardInterrupt):
                    regions.inspect_tickets(root, None, root / "home.png")
                self.assertEqual(regions.reviewed_tickets(root, game_day())["valleyiv"]["status"], "verified")
                partial = regions.inspect_tickets(root, None, root / "current.png")
                self.assertEqual(partial["status"], "partial")
                self.assertEqual(partial["regions"]["wuling"]["reason"], "menu not reached")
                complete = regions.inspect_tickets(root, None, root / "current.png")
                self.assertEqual(complete["status"], "verified")
                self.assertEqual(regions.reviewed_tickets(root, game_day()), complete["regions"])
                self.assertEqual(regions.inspect_tickets(root, None, None), complete)
                self.assertEqual([c.args[2] for c in navigate.call_args_list],
                                 ["tickets-valley", "tickets-wuling", "tickets-wuling", "tickets-wuling"])
                (root / "wuling.png").write_bytes(b"changed")
                (root / "STOP").touch()
                with self.assertRaisesRegex(RuntimeError, "STOP"):
                    regions.inspect_tickets(root, None, None)
                self.assertEqual(navigate.call_count, 4)

    def test_ticket_menu_recovery_only_retries_after_recognized_back(self):
        import endfield_cloud as cloud
        from types import SimpleNamespace
        from unittest.mock import Mock
        entry = regions.REGIONAL_PAGES["tickets-wuling"]
        back, pipeline = regions.leave_ticket_menu()
        guard = pipeline[back]
        self.assertEqual(guard["recognition"], "And")
        self.assertEqual(len(guard["all_of"]), 2)
        self.assertEqual(guard["action"], {"type": "ClickKey", "param": {"key": 27}})
        self.assertEqual((guard["max_hit"], guard["on_error"]), (1, []))
        for outcomes, expected in (([True], [entry]), ([False, False], [entry, back]),
                                   ([False, True, True], [entry, back, entry])):
            with self.subTest(outcomes=outcomes), TemporaryDirectory() as directory:
                root = Path(directory)
                tasker = Mock()
                tasker.post_task.side_effect = [SimpleNamespace(done=True, succeeded=v) for v in outcomes]
                def capture(_, path):
                    frame = Image.new("RGB", (1280, 720))
                    frame.putpixel((0, 0), (64, 64, 64))
                    frame.save(path)
                    return path
                with (patch.object(cloud, "window", return_value=13),
                      patch.object(cloud, "window_pid", return_value=42),
                      patch.object(cloud, "catalog", return_value={"controller": {}}),
                      patch.object(cloud, "bind_source_tasker",
                                   return_value=(None, SimpleNamespace(node_list=[entry]), tasker)),
                      patch.object(cloud, "capture", side_effect=capture),
                      patch.object(cloud, "free_cloud_start", return_value={})):
                    report = cloud.inspect_page(root, root, "tickets-wuling")
                self.assertEqual([call.args[0] for call in tasker.post_task.call_args_list], expected)
                self.assertEqual(report["status"], "page_reached" if outcomes[-1] else "failed")
                self.assertFalse(report["daily_task_submitted"])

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

    def test_daily_audit_uses_the_two_regional_ticket_receipts(self):
        from endfield_cloud_audit import audit
        with TemporaryDirectory() as directory:
            for row, expected in (("verified", "verified"), ("missing", "partial")):
                proof = {"valleyiv":{"status":"verified"}, "wuling":{"status":row}}
                with patch.object(regions, "reviewed_tickets", return_value=proof):
                    self.assertEqual(audit(Path(directory), "2026-12-11")["checks"]["regional-tickets"], expected)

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
