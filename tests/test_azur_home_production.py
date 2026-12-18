from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from azur import home_production as hp
from azur.daily_tasks import harvest, harvest_receipt
from azur.state import Journal
import azur_workflow
from azur_cloud import ScreenTimeout


class CropBagTests(unittest.TestCase):
    def test_crop_bag_tolerates_only_ocr_jitter(self):
        from azur.home_crops import same_crop_bag
        at = (1395,975)
        self.assertTrue(same_crop_bag(at,(1395,976.5)))
        for changed in (None, (1398,975), (1395,972), (1300,880)):
            self.assertFalse(same_crop_bag(at,changed))
        self.assertFalse(same_crop_bag((50,50),(50,51)))


class HomeProductionTests(unittest.TestCase):
    def setUp(self):
        self.mill=hp.policies()[hp.MILL]
        self.workshop=hp.policies()[hp.WORKSHOP]

    def test_busy_needs_recognized_slot_positions(self):
        with patch.object(hp,"rows",return_value=[("7/100",(350,595)),("0/100",(350,694)),
                                                   ("空闲中",(350,793)),("空闲中",(350,892))]):
            self.assertEqual(hp.observed_busy_slots("frame"),{0:100,1:100})
        with patch.object(hp,"rows",return_value=[("7/100",(350,595)),("空闲中",(350,793))]):
            self.assertIsNone(hp.observed_busy_slots("frame"))

    def test_occupied_station_skips_without_recipe_or_submit(self):
        client=Mock()
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(hp,"open_producer",return_value="editor"), \
             patch.object(hp,"open_workshop_goods",return_value="editor"), \
             patch.object(hp,"stable_busy_slots",return_value=("editor",{0:100,1:100,2:100,3:100})), \
             patch.object(hp,"frame_file"),patch.object(hp,"close_producer"), \
             patch("project_paths.runtime_root",return_value=Path(tmp)),patch.object(hp,"pick_recipe") as pick:
            journal=Journal("daily",Path(tmp))
            result=hp.produce(client,journal,hp.WORKSHOP)
        pick.assert_not_called()
        client.click.assert_not_called()
        self.assertEqual(result["status"],"skipped_busy")
        self.assertEqual(result["quantity"],0)

    def test_hidden_workshop_from_two_numbered_neighbours(self):
        anchors=[("NO.27",(954,835)),("NO.28",(1301,836))]
        with patch.object(hp,"rows",return_value=anchors):
            self.assertEqual(hp.occupied_workshop_tile("f",self.workshop),(320,893))
            self.assertIsNone(hp.occupied_workshop_tile("f",self.mill))
        with patch.object(hp,"rows",return_value=anchors[:1]):
            self.assertIsNone(hp.occupied_workshop_tile("f",self.workshop))

    def test_hidden_workshop_from_textile_shop_and_four_aligned_badges(self):
        caption = [("NO.27", (954.5, 433.5)), ("纺织铺", (937.5, 460))]
        badges = [("待收取", (332, 611.5)), ("工作中", (680.5, 611.5)),
                  ("空闲中", (1007, 611)), ("待收取", (1374, 611))]
        with patch.object(hp, "rows", return_value=caption + badges):
            self.assertEqual(hp.occupied_workshop_tile("page", self.workshop), (332, 498))
        for unread in (caption + badges[1:], caption[:1] + badges, caption + badges + [badges[0]],
                       caption + badges[:3] + [("空闲中", (1374, 640))],
                       caption + badges[:3] + [("待收取", (1468, 611))]):
            with self.subTest(unread=unread), patch.object(hp, "rows", return_value=unread):
                self.assertIsNone(hp.occupied_workshop_tile("page", self.workshop))

    def test_hidden_workshop_must_still_be_in_place_before_click(self):
        client = Mock()
        with (patch.object(hp, "confirmed_building", return_value=False),
              patch.object(hp, "open_buildings", return_value="page"),
              patch.object(hp, "visible_cards", return_value=[]),
              patch.object(hp, "building_management", return_value=True),
              patch.object(hp, "occupied_workshop_tile", side_effect=[(332, 498), (332, 530)])):
            with self.assertRaisesRegex(RuntimeError, "position changed"):
                hp.open_producer(client, self.workshop)
        client.click.assert_not_called()

    def test_mixed_finished_workshop_queue_preserves_large_foreign_order(self):
        rows = [("94/94", (350, 595)), ("93/93", (350, 694)), ("500/500", (350, 793)),
                ("空闲中", (350, 892))]
        with patch.object(hp, "rows", return_value=rows):
            self.assertEqual(hp.queue_layout("page"), {0:(94,94), 1:(93,93), 2:(500,500), 3:None})
            self.assertIsNone(hp.observed_busy_slots("page"))
        for bad in ("501/500", "0/0"):
            with self.subTest(bad=bad), patch.object(hp, "rows", return_value=rows[:2]+[(bad,(350,793))]+rows[3:]):
                self.assertIsNone(hp.queue_layout("page"))

    def test_policy_and_preview(self):
        self.assertEqual(self.mill.priority,("派派粉","红茄酱","玉米粉","面粉"))
        self.assertEqual(self.workshop.priority,("灵角摆饰",))
        self.assertEqual((self.mill.quantity,self.workshop.quantity),(400,400))
        for step in (hp.MILL,hp.WORKSHOP):
            response,exit_code=azur_workflow.main(["daily","--stage",step])
            self.assertEqual(exit_code,0)
            self.assertFalse(response["input_sent"])

    def test_explicit_lower_priority_only_when_top_limit_insufficient(self):
        quotes={
            "starter":{"派派粉":hp.Quote("派派粉",1,199,2,(8,9),None,None,None,None)},
            "picked":{"红茄酱":hp.Quote("红茄酱",1,201,2,(8,9),None,None,None,None)}
        }
        client=Mock()
        def wait(check,**kwargs):
            self.assertTrue(check("picked"))
            return "picked"
        client.wait.side_effect=wait
        with patch.object(hp,"quote",side_effect=lambda frame,plan,name:quotes.get(frame,{}).get(name)), \
                patch.object(hp,"label",return_value=(11,14)):
            _,picked=hp.pick_recipe(client,"starter",self.mill)
        self.assertEqual(picked.recipe,"红茄酱")
        client.click.assert_called_once_with((59,14))

    def test_unknown_priority_is_not_out_of_stock(self):
        client=Mock()
        with patch.object(hp,"quote",return_value=None),patch.object(hp,"label",return_value=None):
            with self.assertRaisesRegex(RuntimeError,"派派粉"):
                hp.pick_recipe(client,"starter",self.mill)
        client.click.assert_not_called()

    def test_sale_or_acceleration_must_never_be_selected(self):
        rows=[("灵角摆饰",(1,1)),("可制作400",(1,2)),("每次产出1",(1,3)),
              ("数量400",(1,4)),("开始生产",(3,4))]
        with patch.object(hp,"confirmed_building",return_value=True),patch.object(hp,"rows",return_value=rows):
            self.assertEqual(hp.quote("frame",self.workshop,"灵角摆饰").batches,400)
        for blocked in ("立即完成", "星珀", "自动补足材料", "购买材料"):
            with patch.object(hp,"confirmed_building",return_value=True),patch.object(
                    hp,"rows",return_value=[*rows,(blocked,(1,8))]):
                self.assertIsNone(hp.quote("frame",self.workshop,"灵角摆饰"))

    def test_exact_confirmation_queue_and_delivery_are_different(self):
        for labels, state in (
            (("灵角摆饰×400","生产中"),"queued"),
            (("灵角摆饰×400","生产完成"),"produced"),
            (("灵角摆饰","总产量400","取消","确认生产"),"confirm"),
            (("灵角摆饰×399","生产完成"),None),
            (("灵角摆饰×400","生产完成","付费"),None),
            (("红茄酱×400","生产完成"),None),
        ):
            with self.subTest(labels=labels),patch.object(hp,"rows",return_value=[(n,(0,i)) for i,n in enumerate(labels)]):
                row=hp.post_state("test","灵角摆饰",400)
                self.assertEqual(row[0] if row else None,state)

    def test_exact_single_order_and_no_double_charge_after_timeout(self):
        form=hp.Quote("灵角摆饰",200,220,2,(8,9),None,None,None,None)
        for state in ("produced","queued",None):
            client=Mock()
            with self.subTest(state=state),tempfile.TemporaryDirectory() as tmp, \
                    patch("azur.state.frame_file"),patch.object(hp,"frame_file"), \
                    patch.object(hp,"open_producer",return_value="editor"), \
                    patch.object(hp,"open_workshop_goods",return_value="editor"), \
                    patch.object(hp,"pick_recipe",return_value=("editor",form)), \
                    patch.object(hp,"prepare_exact",return_value="editor"), \
                    patch.object(hp,"quote",return_value=form), \
                    patch.object(hp,"post_state",return_value=(state,None) if state else None), \
                    patch.object(hp,"confirmed_building",return_value=True), \
                    patch.object(hp,"stable_busy_slots",return_value=None), \
                    patch.object(hp,"close_producer"):
                j=Journal("daily",Path(tmp))
                client.wait.side_effect=None if state else ScreenTimeout("no result")
                if state:
                    result=hp.produce(client,j,hp.WORKSHOP)
                    self.assertEqual(result["quantity"],400)
                    self.assertEqual(result["produced"],400 if state=="produced" else 0)
                    self.assertTrue(hp.produce(client,Journal("daily",Path(tmp)),hp.WORKSHOP)["already_recorded"])
                else:
                    with self.assertRaises(ScreenTimeout):
                        hp.produce(client,j,hp.WORKSHOP)
                    with self.assertRaisesRegex(RuntimeError,"Unresolved"):
                        hp.produce(client,Journal("daily",Path(tmp)),hp.WORKSHOP)
                client.click.assert_called_once_with((8,9))

    def test_native_jobs_total_four_slots_and_do_not_repeat(self):
        frames=["ready"]
        counter=0
        client=Mock()
        def push(xy):
            nonlocal counter
            counter+=1
            frames[0]=("queued",counter)
        def index(frame):
            return frame[1] if isinstance(frame,tuple) else 0
        def q(frame, plan, recipe, **kwargs):
            unit=frame=="unit"
            count=index(frames[0] if unit else frame)
            return hp.Quote(recipe,1 if unit else 100,1000,1,(80,90),None,(1,1),None,None,
                            ((2936-count*300,3 if unit else 300),),True)
        def wait(check,**kw):
            self.assertTrue(check(frames[0]))
            return frames[0]
        client.click.side_effect=push
        client.frame.side_effect=lambda:frames[0]
        client.wait.side_effect=wait
        with tempfile.TemporaryDirectory() as tmp, \
                patch("azur.state.frame_file"),patch.object(hp,"frame_file"), \
                patch.object(hp,"native_quote",side_effect=q), \
                patch.object(hp,"native_quantity",side_effect=lambda c,f,p,r,n:frames[0]), \
                patch.object(hp,"stock_one",return_value="unit"), \
                patch.object(hp,"queue_counts",side_effect=lambda f:{i:(0,100) for i in range(index(f))}), \
                patch.object(hp,"free_slots",side_effect=lambda f:4-index(f)), \
                patch.object(hp,"close_producer"):
            j = Journal("daily",Path(tmp))
            ready=q("ready",self.mill,"派派粉")
            result=hp.native_jobs(client,j,hp.MILL,self.mill,"ready",ready)
            self.assertEqual(result["status"],"queued")
            self.assertEqual(result["quantity"],400)
            self.assertEqual(result["produced"],0)
            self.assertEqual([job["quantity"] for job in result["jobs"]],[100]*4)
            self.assertEqual([job["slot"] for job in result["jobs"]],[0,1,2,3])
            self.assertTrue(hp.produce(client,Journal("daily",Path(tmp)),hp.MILL)["already_recorded"])
            self.assertEqual(counter,4)

    def test_manual_400_proof_requires_four_slots_and_total_debit(self):
        def q(frame, plan, recipe, **kwargs):
            return hp.Quote(recipe,1 if frame=="before" else 100,978,1,(8,9),None,None,None,None,
                            ((2936,3) if frame=="before" else (1736,300),),True) if recipe=="派派粉" else None
        for slots,valid in ((4,True),(3,False)):
            with self.subTest(slots=slots), \
                    patch.object(hp,"queue_counts",side_effect=lambda f:{} if f=="before" else
                                 {i:(0,100) for i in range(slots)}), \
                    patch.object(hp,"free_slots",side_effect=lambda f:4 if f=="before" else 4-slots), \
                    patch.object(hp,"native_quote",side_effect=q):
                if valid:
                    record=hp.reconcile_queue_images(self.mill,"before","after")
                    self.assertEqual(record["quantity"],400)
                    self.assertEqual(record["status"],"queued")
                    self.assertEqual(record["material_before"],(2936,))
                    self.assertEqual(record["material_after"],(1736,))
                    self.assertEqual(record["produced"],0)
                else:
                    with self.assertRaisesRegex(ValueError,"four active"):
                        hp.reconcile_queue_images(self.mill,"before","after")

    def test_joined_ratio_only_recovers_known_post_debit(self):
        with patch.object(hp,"rows",return_value=[("17367300",(1298,403))]):
            self.assertEqual(hp.value_pairs("frame"),())
            self.assertEqual(hp.value_pairs("frame",((1736,3),(1736,300))),((1736,300),))
            self.assertEqual(hp.value_pairs("frame",((1735,300),)),())

    def test_native_debit_accepts_changed_per_item_or_total_display(self):
        def form(n,need):
            return hp.Quote("派派粉",100,10,1,(1,1),None,None,None,None,((n,need),),True)
        self.assertTrue(hp.verified_debit(form(2936,3),form(2636,300),(3,),100))
        self.assertTrue(hp.verified_debit(form(2936,300),form(2636,3),(3,),100))
        self.assertFalse(hp.verified_debit(form(2936,3),form(2636,333),(3,),100))
        self.assertFalse(hp.verified_debit(form(2936,3),form(2836,300),(3,),100))

    def test_harvest_receipt_must_identity_each_scope(self):
        for label, kind in (("生产建筑","building"),("牧场","ranch"),("耕作小屋","crop")):
            with patch("azur.daily_tasks.words",
                       return_value=[{"text":t,"score":.95} for t in ("~收获物品~",label)]):
                self.assertTrue(harvest_receipt("frame",kind))
                self.assertFalse(any(harvest_receipt("frame",x) for x in ("building","ranch","crop") if x!=kind))

    def test_one_harvest_cannot_certify_second_scope_or_crop(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch("azur.daily_tasks.open_home_hub",return_value="hub"), \
                patch("azur.home_production.open_buildings",return_value="building"), \
                patch("azur.daily_tasks.home_yield_targets",return_value={}), \
                patch("azur.daily_tasks.building_collect_target",return_value=None), \
                patch("azur.daily_tasks.home_hub_empty",return_value=False), \
                patch("azur.daily_tasks.time.sleep"), \
                patch("azur.home_production.building_management",side_effect=lambda f:f=="building"), \
                patch("azur.daily_tasks.exit_to_field"):
            j=Journal("daily",Path(tmp))
            j.save("home-output/ranch/sweep-0",status="verified",kind="ranch")
            client=Mock()
            client.frame.return_value="hub"
            r=harvest(client,j)
            self.assertEqual(r["scopes"]["ranch"]["status"],"collected")
            self.assertEqual(r["scopes"]["building"]["status"],"unverified")
            self.assertFalse(r["drained_confirmed"])
            self.assertFalse(hp.home_complete({"harvest":r}))

    def test_commission_artwork_is_not_a_safe_field(self):
        from azur import daily_tasks
        with patch.object(daily_tasks, "world", return_value=True), patch.object(daily_tasks, "words") as words:
            for title in ("委托", "入门训练", "奇波对决"):
                words.return_value = [{"text": title}]
                self.assertFalse(daily_tasks.daily_field(object()))
            words.return_value = [{"text": "Esc"}]
            self.assertTrue(daily_tasks.daily_field(object()))

    def test_cookie_display_change_requires_all_three_deltas(self):
        from azur.bobo_table import Table, receipt
        from dataclasses import replace
        before = Table(110, 235, {56: 2, 27: 1}, {55: (9, 1), 41: (3, 2)})
        after = Table(220, 235, {55: 4, 27: 1}, {55: (7, 1), 41: (3, 2)})
        self.assertEqual(receipt(before, after)["quantity"], 2)
        for wrong in (replace(after, fullness=221), replace(after, servings={55: 4}),
                      replace(after, bags={55: (7, 1)}), replace(after, bags={55: (8, 1), 41: (3, 2)})):
            self.assertIsNone(receipt(before, wrong))

    def test_queued_mill_protected_without_claiming_output(self):
        from scheduled_review import cloud_review
        from tempfile import TemporaryDirectory
        rows = {hp.MILL: {"status": "queued", "recipe": "玉米粉", "quantity": 400, "produced": 0}}
        with TemporaryDirectory() as tmp, patch("azur.state.read", return_value=rows):
            report = cloud_review(Path(tmp), "azur", "2026-12-18")
        self.assertIn(hp.MILL, report["do_not_repeat"])
        self.assertEqual(report["production"][hp.MILL]["quantity"], 400)
        self.assertFalse(report["home"]["mill"])

    def test_queue_does_not_complete_daily(self):
        rows={"harvest":{"scopes":{"building":{"status":"collected"},"ranch":{"status":"collected"}}},
              "home-crop-harvest":{"status":"verified"},
              hp.MILL:{"status":"queued","recipe":"派派粉","quantity":400},
              hp.WORKSHOP:{"status":"verified","recipe":"灵角摆饰","quantity":400}}
        self.assertIn("尚未产出",hp.home_checklist(rows)["mill"])
        self.assertFalse(hp.home_complete(rows))
        rows[hp.MILL]["status"]="verified"
        self.assertTrue(hp.home_complete(rows))
