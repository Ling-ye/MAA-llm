import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from azur import home_production as hp
from azur.activity_status import activity_checks
from azur.state import Journal
import azur_workflow


class WorkshopResumeTests(unittest.TestCase):
    def test_stock_and_two_free_slots_start_partial_then_resume_exact_remainder(self):
        plan = hp.Production(hp.WORKSHOP, "工作室", (hp.PRODUCT,), 400)
        slots = {0:(500,500),1:None,2:(0,60),3:None}
        stock, amount = 875, 1
        submitted = []

        def capture():
            return stock, amount, slots.copy()

        def size(n):
            nonlocal amount
            amount = n
            return capture()

        def quote(frame, *_args, **_kwargs):
            raw, batch, _ = frame
            return hp.Quote(hp.PRODUCT,batch,raw//(5*batch),1,(1,2),None,(2,3),None,None,((raw,5*batch),),True)

        def start(_xy):
            nonlocal stock
            slot = next(i for i,v in slots.items() if v is None)
            slots[slot] = (0,amount)
            submitted.append(amount)
            stock -= 5*amount

        client = Mock()
        client.frame.side_effect = capture
        client.click.side_effect = start
        def wait(check, **kwargs):
            frame = capture()
            self.assertTrue(check(frame))
            return frame
        client.wait.side_effect = wait
        with (tempfile.TemporaryDirectory() as tmp,
              patch.object(hp,"native_quote",side_effect=quote),
              patch.object(hp,"stock_one",side_effect=lambda *_:size(1)),
              patch.object(hp,"native_quantity",side_effect=lambda c,f,p,r,n:size(n)),
              patch.object(hp,"queue_layout",side_effect=lambda frame:frame[2]),
              patch.object(hp,"frame_file"),patch("azur.state.frame_file"),
              patch.object(hp,"close_producer")):
            def run():
                frame = capture()
                return hp.native_jobs(client,Journal("daily",Path(tmp)),plan.key,plan,frame,quote(frame))
            first = run()
            self.assertEqual((first["status"],first["quantity"],first["remaining"]),("partial",175,225))
            self.assertEqual(submitted,[100,75])
            self.assertEqual((slots[0], slots[2]),((500,500),(0,60)))
            self.assertEqual(run()["quantity"],175)
            slots.update(dict.fromkeys(range(4)))
            self.assertEqual(run()["reason"],"material_limit")
            self.assertEqual(submitted,[100,75])
            stock=1125
            final=run()
            self.assertEqual(submitted,[100,75,100,100,25])
            self.assertEqual((final["status"],final["quantity"],final["produced"]),("queued",400,0))
            self.assertTrue(hp.produce_order(client,Journal("daily",Path(tmp)),plan)["already_recorded"])

    def test_ambiguous_queue_or_unknown_job_prevents_any_submission(self):
        plan = hp.Production(hp.WORKSHOP,"工作室",(hp.PRODUCT,),400)
        q = hp.Quote(hp.PRODUCT,1,400,1,(1,1),None,None,None,None,((2000,5),),True)
        client = Mock()
        with tempfile.TemporaryDirectory() as tmp, patch.object(hp,"queue_layout",return_value=None), patch.object(hp,"frame_file"), patch.object(hp,"close_producer"):
            j=Journal("daily",Path(tmp))
            report=hp.native_jobs(client,j,plan.key,plan,"frame",q)
            self.assertEqual((report["status"],report["reason"]),("blocked","queue_unreadable"))
            j.save(plan.key+"/job-0",status="pending")
            with self.assertRaisesRegex(RuntimeError,"unresolved"):
                hp.produce_order(client,j,plan)
            client.click.assert_not_called()


class RewardChecksTests(unittest.TestCase):
    def test_after_shopping_old_daily_and_weekly_need_a_new_observation(self):
        day="2026-01-02T10:00:00+08:00"
        row={"status":"nothing_available","time":day,"claimable_activity_chests_cleared":True,
             "visible_claim_actions_remaining":0,"activity_chests":{f"chest-{i}":"claimed" for i in range(5)}}
        rows={"daily-activity":dict(row),"weekly-activity":dict(row),"seed/item":{"status":"verified","time":"2026-01-02T11:00:00+08:00"}}
        self.assertTrue(all(t["status"]=="needs_recheck" for t in activity_checks(rows).values()))
        rows["daily-activity"]["time"]="2026-01-02T11:05:00+08:00"
        rows["daily-activity"]["activity_chests"]={**row["activity_chests"],"chest-4":"locked"}
        self.assertEqual(activity_checks(rows)["daily-activity"]["tiers"]["100"],"locked")
        self.assertEqual(activity_checks(rows)["daily-activity"]["status"],"checked")
        rows["weekly-activity"]["status"]="pending"
        self.assertEqual(activity_checks(rows)["weekly-activity"]["status"],"unresolved")

    def test_home_supplement_previews_both_tabs_before_close(self):
        report,code=azur_workflow.main(["daily","--stage","home-workshop","--stage","daily-activity",
            "--stage","home-shop","--stage","return-morphole","--finish-activity","--close-on-finish"])
        self.assertEqual(code,0)
        self.assertEqual(report["stages"],["home-workshop","home-shop","daily-activity","weekly-activity","return-morphole"])
        self.assertFalse(report["input_sent"])

    def test_manifest_red_minus_blue_applies_to_template_and_frame_at_original_threshold(self):
        from types import ModuleType
        import numpy as np
        from PIL import Image
        from azur import assets
        engine = ModuleType("azp.ocr_engine")
        engine.match_template = Mock(return_value=[{"x":100,"y":50}])
        spec = {"File":"open.png","Channel":"RedMinusBlue","Threshold":.85,
                "Search":{"X":0,"Y":0,"Width":4,"Height":4}}
        frame = Image.new("RGB",(4,4),(200,180,150))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)/"activity"
            folder.mkdir()
            Image.new("RGB",(2,2),(160,140,100)).save(folder/"open.png")
            with (patch.dict(sys.modules,{"azp.ocr_engine":engine}),
                  patch.object(assets,"manifest",return_value={"chest-open-week":spec}),
                  patch.object(assets,"aa_dir",return_value=Path(tmp))):
                self.assertEqual(assets.point(frame,"activity","chest-open-week"),(100,50))
        im, template = engine.match_template.call_args.args
        self.assertTrue((np.asarray(im)==50).all())
        self.assertTrue((template==60).all())
        self.assertEqual(engine.match_template.call_args.kwargs["threshold"],.85)

    def test_stable_no_claim_read_never_reserves_a_click(self):
        from azur import daily_tasks as daily
        client=Mock()
        journal=Mock()
        journal.observe.side_effect=lambda key,frame,**values:values
        frames=iter(["first","second"])
        def wait(predicate,**_):
            for frame in frames:
                if predicate(frame):
                    return frame
            raise AssertionError("Expected a stable frame")
        client.wait.side_effect=wait
        chests={f"chest-{i}":"locked" for i in range(5)}
        with (patch.object(daily,"enter",return_value="first"),patch.object(daily,"aa_dir"),
              patch.object(daily.json,"loads",return_value={"RowCenters":[],"ChestCenters":list(range(5))}),
              patch.object(daily,"point",return_value=(10,10)),patch.object(daily,"activity_view",return_value=({},[])),
              patch.object(daily,"activity_chest_review",return_value=(chests,{})),patch.object(daily,"exit_to_field")):
            result=daily.activity(client,journal,"daily-activity")
        self.assertEqual(result["status"],"nothing_available")
        journal.submit.assert_not_called()
        self.assertEqual(journal.observe.call_args.args,("daily-activity","second"))
        client.click.assert_not_called()
