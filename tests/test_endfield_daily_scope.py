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
