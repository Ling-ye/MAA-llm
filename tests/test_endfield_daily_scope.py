import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_cargo_review as cargo
import endfield_daily_scope as scope
import endfield_valley_overflow as overflow
import endfield_valley_transfer as depot


class DailyScopeTests(unittest.TestCase):
    def test_immediate_acceptance_needs_deposit_and_cannot_count_as_tail_income(self):
        row=dict(panel_title="我转交的委托",controller="CloudWeb",order_state="in_transit",
                 publish_text="进行中",deposit_observed=True,deposit_amount=75000,expiry_text="2天后过期",
                 tail_state="pending_delivery",tail_payment_received=False,supporting_evidence={"deposit":{}})
        depot.posted(row)
        for change in (dict(deposit_observed=False),dict(tail_payment_received=True),
                       dict(controller="pc"),dict(publish_text="已完成"),dict(tail_state="pending_acceptance")):
            with self.assertRaises(depot.e.Blocked):
                depot.posted(dict(row,**change))

    def test_integer_bid_must_match_original_unit_and_three_digit_reads(self):
        from unittest.mock import Mock
        import endfield_coverage as coverage
        from PIL import Image
        f=Mock(image=Image.linear_gradient("L").convert("RGB").resize((1280,720)))
        original=Mock(image=f.image.copy())
        for im in (f.image,original.image):
            im.paste("black",(1212,169,1220,183))
        with patch.object(coverage,"selected_bid",return_value="19万"),patch("daily_vision.engine") as ocr:
            ocr.return_value.text_rec.return_value=([("19",.99)]*3,None)
            self.assertEqual(coverage.same_integer_bid(f,original),"19万")
            ocr.return_value.text_rec.return_value=([("18",.99)]*3,None)
            with self.assertRaises(depot.e.Blocked):
                coverage.same_integer_bid(f,original)
            original.image.paste("white",(1231,169,1248,183))
            with self.assertRaises(depot.e.Blocked):
                coverage.same_integer_bid(f,original)

    def test_finished_failed_field_routes_are_never_added_to_next_group(self):
        import json
        import endfield_collect as collect
        import endfield_cloud as cloud
        with tempfile.TemporaryDirectory() as folder, patch.object(cloud,"independent_field_result") as check:
            root=Path(folder)
            run=root/"runs"/"field"
            run.mkdir(parents=True)
            original=root/"first.json"
            original.write_text("{}")
            called="AutoCollectValleyIVExample1Start"
            untouched="AutoCollectWulingExample1Start"
            names=[called,"AutoCollectFinish","__"+called[:-5]+"Failed"]
            (run/collect.TRACE).write_text("\n".join(json.dumps({"node":n}) for n in names))
            data=dict(run=str(run),pending_routes=[untouched])
            check.return_value=False
            with self.assertRaises(ValueError):
                collect.pending_after_terminal(root,"today",original,data)
            check.return_value=True
            proof=collect.pending_after_terminal(root,"today",original,data)
            self.assertEqual(proof["incomplete"],[called])
            self.assertNotIn("map_only",proof)
            for pending in ([],[untouched,untouched],[called]):
                with self.assertRaises(ValueError):
                    collect.pending_after_terminal(root,"today",original,dict(data,pending_routes=pending))

    def test_powder_refresh_never_uses_the_packing_button(self):
        from unittest.mock import Mock
        from endfield_cloud_regions import powder_type_page
        panel=Mock()
        panel.find.return_value=[]
        powder_type_page(panel)
        self.assertEqual(panel.one.call_count,5)
        panel.find.return_value=["货箱总容量"]
        with self.assertRaises(ValueError):
            powder_type_page(panel)
        panel.one.side_effect=ValueError("Missing type selector title")
        with self.assertRaises(ValueError):
            powder_type_page(panel)

    def test_powder_restock_needs_two_increasing_readings_and_one_large_debit(self):
        readings=[90000,9000,81030,81035,81035,[0,120,150]]
        self.assertTrue(depot.powder_delta(*readings))
        for i,x in ((1,12000),(2,80999),(2,81036),(3,81030),(4,90000),(5,[0,2,4])):
            bad=readings.copy()
            bad[i]=x
            self.assertFalse(depot.powder_delta(*bad))

    def test_wuling_bag_needs_exact_powder_inventory(self):
        from unittest.mock import Mock
        panel=Mock()
        panel.one.return_value.text="本地仓储70010携带0"
        panel.read.return_value="70010"
        self.assertEqual(depot.wuling_powder_stock(panel),70010)
        for invalid in ("本地仓储7万","本地仓储70011携带0"):
            panel.one.return_value.text=invalid
            with self.assertRaises(depot.e.Blocked):
                depot.wuling_powder_stock(panel)

    def test_archived_stock_does_not_authorize_stale_quote_or_changed_evidence(self):
        import datetime as dt
        import json, os
        from PIL import Image
        now=dt.datetime.fromisoformat("2027-01-02T13:00:00+08:00")
        old=now-dt.timedelta(minutes=12)
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            def picture(name,stamp):
                file=root/name
                Image.new("RGB",(1280,720)).save(file)
                os.utime(file,(stamp.timestamp(),stamp.timestamp()))
                return dict(path=name,sha256=depot.e.sha(file.read_bytes()),captured_at=stamp.isoformat())
            from maa_source import PINS
            f=dict(schema=1,game="endfield",game_day="2027-01-02",version=PINS["endfield"][1],
                   framework="v6.0.0-beta.3",controller="CloudWeb",supervised=True,node="WulingCity",
                   node_name="武陵城",region="wuling",order_reference="sample",node_order_bound=True,
                   navigation_or_acceptance=False,tail_claim_action=False,dialog_unambiguous=True,
                   order_state="quoted_unpublished",item_name=depot.POWDER,quantity=9000,capacity=9000,
                   item_volume=1,reviewed_at=now.isoformat(),supporting_evidence={"item_identity":picture("stock.png",old)},
                   evidence=picture("quote.png",now),stock_quantity=81035,production_review={"same_quote_reopened":True})
            bound=json.loads(json.dumps(f))
            depot.check_frame(root,f,f["node"],now,True,"cloud",recorded_quote=bound)
            for item in (dict(f,evidence=picture("old.png",old)),dict(f,stock_quantity=81036)):
                with self.assertRaises(depot.e.Blocked):
                    depot.check_frame(root,item,item["node"],now,True,"cloud",recorded_quote=bound)

    def test_configured_daily_growth_and_no_mixed_materials(self):
        cases = [{"pipeline_override":{"GrowthChamberSelectTarget":{"attach":{str(i):[str(i)]}}}}
                 for i in range(18)]
        with patch("maa_source.definition",return_value={"option":{"SelectToGrowItems":{"cases":cases}}}):
            settings = scope.growth_options(Path("offline"))
            self.assertEqual(len(settings["GrowthChamberSelectTarget"]["attach"]),18)
            self.assertTrue(settings["GrowthChamberGrow"]["enabled"])
            self.assertFalse(settings["GrowthChamberGrowAgain"]["enabled"])
            self.assertTrue(settings["GrowthChamberSeedExtract"]["enabled"])
            cases.pop()
            with self.assertRaises(ValueError):
                scope.growth_options(Path("offline"))

    def test_one_volume_powder_only_for_the_correct_full_box(self):
        for node,capacity in depot.BOX_VOLUMES.items():
            frame=dict(controller="CloudWeb",node=node,capacity=capacity,
                       quantity=capacity,item_volume=1,item_name=depot.POWDER)
            self.assertTrue(depot.powder_cargo(frame))
            self.assertEqual(cargo.reconcile([depot.POWDER,"20000","20000","1"],capacity)["status"],"consistent")
            for change in (dict(controller="pc"),dict(item_name="其他粉末"),dict(quantity=capacity-1),
                           dict(item_volume=50),dict(capacity=capacity-1,quantity=capacity-1)):
                self.assertFalse(depot.powder_cargo(dict(frame,**change)))
        self.assertEqual(cargo.reconcile([depot.POWDER,"1026","1026","1"],8000)["status"],"low_stock")
        self.assertEqual(cargo.reconcile([depot.POWDER,"90000","91000","1"],9000)["status"],"stock_conflict")
        self.assertEqual(cargo.reconcile(["其他粉末","90000","90000","1"],9000)["status"],"invalid_quantity")

    def test_fill_review_rejects_pack_submission_and_changed_receipt(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(scope,"enabled",return_value=True):
            root = Path(folder)
            (root/"state").mkdir()
            t=depot.path(root,"OriginiumSciencePark")
            frame=dict(item_name=depot.POWDER,order_state="low_stock",no_submission_reviewed=True)
            row=dict(node="OriginiumSciencePark",transport="cloud",status="manual_fill_reserved",
                     latest={"order_state":"empty_box"})
            row["events"]=[dict(action="reserve-fill",evidence=row["latest"])]
            depot.e.save(t,row)
            frame.update(previous_sha256=depot.e.sha(t.read_bytes()))
            for change in (dict(status="manual_pack_reserved"),dict(status="submission_unknown"),dict(events=[])):
                with self.assertRaises(depot.e.Blocked):
                    depot.verify_unsubmitted_fill(root,t,dict(row,**change),frame,depot.now())
            with self.assertRaises(depot.e.Blocked):
                depot.verify_unsubmitted_fill(root,t,row,dict(frame,previous_sha256="changed"),depot.now())
            (root/"state"/f"endfield-cloud-depot-{depot.day()}-OriginiumSciencePark-manual_pack_reserved.json").touch()
            with self.assertRaises(depot.e.Blocked):
                depot.verify_unsubmitted_fill(root,t,row,frame,depot.now())

    def test_retained_overflow_requires_verified_same_session(self):
        with (patch.object(scope,"enabled",return_value=True) as enabled,
              patch("project_paths.settings",return_value={"cloud_desktop":"verified-rdp"}),
              patch("gf2_locked.guest_host_session") as session,
              patch("scheduled_daily.check_background_cloud_launch") as check,
              patch("workflow.cloud_windows_sessions",return_value=(4,4,75)) as normal,
              patch("workflow.windows_sessions",return_value=(4,1,75))):
            for state in ("locked","disconnected"):
                session.return_value={"state":state,"id":1}
                self.assertEqual(overflow.overflow_session(),(1,1,75))
            self.assertEqual(check.call_count,2)
            session.return_value={"state":"locked","id":7}
            with self.assertRaises(ValueError):
                overflow.overflow_session()
            check.side_effect=RuntimeError("session changed")
            with self.assertRaises(RuntimeError):
                overflow.overflow_session()
            enabled.return_value=False
            self.assertEqual(overflow.overflow_session(),(4,4,75))
            normal.assert_called_once()

    def test_changed_window_is_never_accepted(self):
        with (patch("gf2_locked.guest_host_session",return_value={"state":"locked","id":1}),
              patch("workflow.observe_handoff",return_value={"status":"clear",
                    "processes":[{"name":"maaend-cloud","pid":73}]}),
              patch.object(overflow,"window",return_value=32),
              patch.object(overflow,"window_pid",return_value=65)):
            with self.assertRaises(ValueError):
                overflow.checked_window(None)
