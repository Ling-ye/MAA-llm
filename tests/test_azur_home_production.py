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


class MillRotationTests(unittest.TestCase):
    plan = hp.Production(hp.MILL,"磨坊",hp.MILL_RECIPES,400,True)

    def test_high_grade_mill_title_binds_only_to_the_exact_recipe(self):
        with patch.object(hp,"rows",return_value=[("卓越派派粉",(1334,224))]):
            matches=[name for name in self.plan.priority if hp.label(
                "frame",hp.DETAIL_TITLE,*hp.ALIASES[name])]
            self.assertEqual(matches,["派派粉"])
        for title in ("卓越盐","卓越派派粉末"):
            with patch.object(hp,"rows",return_value=[(title,(1334,224))]):
                self.assertFalse(any(hp.label("frame",hp.DETAIL_TITLE,*hp.ALIASES[name])
                                     for name in self.plan.priority))

    def test_hidden_mill_needs_two_consecutive_stable_positions(self):
        for ys,ok in (([754,687,687],True),([754,687,None],False),([754,720,687,650,630],False)):
            client=Mock()
            with (patch.object(hp,"confirmed_building",return_value=False),
                  patch.object(hp,"open_buildings",return_value="page"),
                  patch.object(hp,"visible_cards",return_value=[]),
                  patch.object(hp,"building_management",return_value=True),
                  patch.object(hp,"hidden_mill_tile",side_effect=[(318,y) if y else None for y in ys]),
                  patch.object(hp.time,"sleep")):
                if ok:
                    hp.open_producer(client,self.plan)
                    client.click.assert_called_once_with((318,687))
                else:
                    with self.assertRaises(ScreenTimeout):
                        hp.open_producer(client,self.plan)
                    client.click.assert_not_called()

    def test_hidden_mill_requires_three_aligned_neighbours_and_status(self):
        labels=[("待收取",(332,830))]
        for n,text in ((14,"孵化桩"),(15,"锻造铺"),(16,"孵化桩")):
            x=606+348*(n-14)
            labels.extend([(f"NO.{n}",(x,654)),(text,(x,680))])
        with patch.object(hp,"rows",return_value=labels):
            self.assertEqual(hp.hidden_mill_tile("ready",self.plan),(318,754))
            labels.pop()
            self.assertIsNone(hp.hidden_mill_tile("wrong",self.plan))

    def test_finished_mill_output_is_a_separate_single_submission(self):
        client=Mock()
        idle=dict.fromkeys(range(4))
        def layout(im):
            return idle if im=="after" else {i:(150,150) for i in range(4)}
        client.frame.side_effect=["ready","after"]
        client.wait.side_effect=lambda test,**kw:"after" if test("after") else self.fail()
        with (tempfile.TemporaryDirectory() as tmp,patch.object(hp,"confirmed_building",return_value=True),
              patch.object(hp,"queue_layout",side_effect=layout),patch("azur.state.frame_file"),
              patch.object(hp,"rows",return_value=[("制作完成!",(338,615+i*99)) for i in range(4)])):
            j=Journal("daily",Path(tmp))
            self.assertEqual(hp.collect_finished_mill(client,j,self.plan,"ready"),"after")
            hp.collect_finished_mill(client,j,self.plan,"ready")
            client.click.assert_called_once_with((436,565))
            self.assertFalse(j.rows["mill-output-before-new-jobs"]["inventory_delta_verified"])

    def test_caret_needs_clean_right_margin_and_two_numeric_reads(self):
        from PIL import Image, ImageDraw
        image=Image.new("L",(1280,720),255)
        draw=ImageDraw.Draw(image)
        draw.line((31,13,31,26),fill=0)
        def read(im,box):
            return [("100" if box[2]<50 else "1od",(36,30))]
        with patch.object(hp,"rows",side_effect=read),patch.object(hp,"top_amount_editor",return_value=(1758,31)):
            self.assertTrue(hp.entered_amount(image,100))
            self.assertFalse(hp.entered_amount(image,10))
            draw.point((41,18),fill=0)
            self.assertFalse(hp.entered_amount(image,100))

    def test_rotation_covers_six_recipes_and_rejects_salt(self):
        from datetime import date, timedelta
        first = set()
        for i in range(6):
            day = (date(2026,12,30)+timedelta(days=i)).isoformat()
            order = hp.mill_order(self.plan.priority,day,[])
            first.add(order[0])
            self.assertEqual(hp.mill_order(self.plan.priority,day,[{"recipe":order[0]}]),order[1:]+order[:1])
        self.assertEqual(first,{"面粉","新月薯泥","狼椒粉","红茄酱","玉米粉","派派粉"})
        self.assertIn("优质派派粉",hp.ALIASES["派派粉"])
        with self.assertRaises(ValueError):
            hp.validate_station(hp.replace(self.plan,priority=(*self.plan.priority,"盐")))

    def test_depleted_and_unreadable_recipes_do_not_prevent_other_verified_recipes(self):
        day="2027-01-02"
        first,second,third,*_=hp.mill_order(self.plan.priority,day,[])
        client=Mock()
        selected=Mock(native=True,batches=1,recipe=third)
        skipped={}
        with (patch.object(hp,"pick_recipe",side_effect=[
                hp.RecipeUnreadable("unreadable"),("second",None),("third",selected)]),
              patch.object(hp,"confirmed_building",return_value=True),patch.object(hp,"rows",return_value=[])):
            self.assertEqual(hp.next_mill_recipe(client,"first",self.plan,day,[],skipped),("third",selected))
        self.assertEqual(skipped,{first:"recipe_unreadable",second:"material_limit"})
        client.click.assert_not_called()

    def test_fill_free_slots_only_and_preserve_short_batches(self):
        from runner import game_day
        day=game_day()
        client=Mock()
        slots={0:(2,99),1:None,2:None,3:None}
        stock={k:500 for k in self.plan.priority}
        order=hp.mill_order(self.plan.priority,day,[])
        stock[order[0]]=14
        def quote(im,plan,recipe,**kw):
            n=1 if im=="unit" else pending[1]
            return hp.Quote(recipe,n,stock[recipe],1,(100,100),None,(1,1),None,None,((stock[recipe],1),),True)
        pending=[]
        def quantity(client,frame,plan,recipe,batch):
            pending[:]=[recipe,batch]
            return "ready"
        def click(point):
            recipe,amount=pending
            stock[recipe]-=amount
            slots[next(i for i in slots if slots[i] is None)]=(0,amount)
        def wait(check,**kw):
            self.assertTrue(check("after"))
            return "after"
        client.frame.return_value="ready"
        client.click.side_effect=click
        client.wait.side_effect=wait
        with (tempfile.TemporaryDirectory() as tmp,patch("azur.state.frame_file"),patch.object(hp,"frame_file"),
              patch.object(hp,"queue_layout",side_effect=lambda f:dict(slots)),
              patch.object(hp,"pick_recipe",side_effect=lambda c,f,p,previous,still_needed:(f,quote("unit",p,previous))),
              patch.object(hp,"stock_one",return_value="unit"),patch.object(hp,"native_quote",side_effect=quote),
              patch.object(hp,"native_quantity",side_effect=quantity),patch.object(hp,"close_producer")):
            j=Journal("daily-"+day,Path(tmp))
            result=hp.native_jobs(client,j,hp.MILL,self.plan,"ready",None)
            self.assertEqual(result["by_recipe"],dict(zip(order,[14,100,100])))
            self.assertEqual(result["reason"],"queue_full")
            self.assertEqual(slots[0],(2,99))
            self.assertEqual(result["produced"],0)
            hp.native_jobs(client,j,hp.MILL,self.plan,"ready",None)
            self.assertEqual(client.click.call_count,3)
            j.save("home-mill/job-3",status="pending")
            with self.assertRaises(RuntimeError):
                hp.native_jobs(client,j,hp.MILL,self.plan,"ready",None)
            self.assertEqual(client.click.call_count,3)


class CropBagTests(unittest.TestCase):
    def test_crop_empty_caption_needs_both_phrases(self):
        from azur import home_crops as crops
        for message,expected in (("收获箱空空如也，暂时还没有产物哦", True),
                                 ("收获箱空空如也,暂时还没有产物哦", True),
                                 ("收获箱空空如也", False), ("暂时还没有产物哦", False)):
            with patch.object(crops,"text",return_value={message:[(890,984)]}):
                self.assertEqual(crops.empty_crop_box("panel"),expected)

    def test_crop_waits_for_two_consecutive_positions(self):
        from azur import home_crops as crops
        client, journal = Mock(), Mock(rows={})
        client.wait.side_effect = lambda check, **kw: next(f for f in ("moving","first","last") if check(f))
        targets = [None, (1395,980), (1395,975), (1395,974)]
        with patch.object(crops,"open_crop_panel",return_value="opening"), \
             patch.object(crops,"crop_collect_target",side_effect=targets), patch.object(crops,"end_panel"):
            crops.crop_harvest(client,journal)
        self.assertEqual(journal.submit.call_args.args[:2],("home-crop-harvest","last"))
        client.click.assert_not_called()

    def test_unreadable_crop_is_neither_empty_nor_claimed(self):
        from azur import home_crops as crops
        client, journal = Mock(), Mock(rows={})
        client.wait.side_effect = ScreenTimeout("no stable bag")
        with patch.object(crops,"open_crop_panel",return_value="opening"), \
             patch.object(crops,"panel",return_value=True), patch.object(crops,"text",return_value={}), \
             patch.object(crops,"end_panel"):
            crops.crop_harvest(client,journal)
        self.assertEqual(journal.observe.call_args.kwargs["status"],"partial")
        journal.submit.assert_not_called()
        client.click.assert_not_called()

    def test_ranch_pin_fades_or_keeps_flickering(self):
        from azur import daily_tasks as daily
        pin = {"ranch":(1664,874)}
        for samples, expected in (([pin,{},{}],(None,True)),
                                  ([{},pin,pin],((1664,874),True)),
                                  ([pin,{},pin,{},pin],(None,False))):
            client = Mock()
            with patch.object(daily,"home_yield_targets",side_effect=samples), \
                 patch.object(daily,"home_actions",return_value={"奇波牧场":(1666,1008)}), \
                 patch.object(daily.time,"sleep"):
                self.assertEqual(daily.stable_ranch_target(client,"hub")[1:],expected)
            client.click.assert_not_called()

    def test_crop_bag_tolerates_only_ocr_jitter(self):
        from azur.home_crops import same_crop_bag
        at = (1395,975)
        self.assertTrue(same_crop_bag(at,(1395,976.5)))
        for changed in (None, (1398,975), (1395,972), (1300,880)):
            self.assertFalse(same_crop_bag(at,changed))
        self.assertFalse(same_crop_bag((50,50),(50,51)))


class HomeProductionTests(unittest.TestCase):
    def test_only_explicit_partial_particle_collection_is_allowed(self):
        from azur.daily_tasks import particle_capacity_prompt
        labels = ["上限已满", "部分元素微粒存储上限已满，是否仍要领取？",
                  "只能领取未达到存储上限的元素微粒", "取消", "确认"]
        rows = [{"text":x,"score":.98,"center":(1259,662)} for x in labels]
        with patch("azur.daily_tasks.words",return_value=rows):
            self.assertEqual(particle_capacity_prompt(None),(1259,662))
            rows[-1]["center"]=(960,662)
            self.assertIsNone(particle_capacity_prompt(None))
            rows[-1]["center"]=(1259,662)
            rows[2]["text"]="使用家园硬币扩容"
            self.assertIsNone(particle_capacity_prompt(None))
            rows.pop(2)
            self.assertIsNone(particle_capacity_prompt(None))

    def test_mill_red_zero_requires_closed_shape_slash_and_consistent_reads(self):
        try:
            import cv2
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("requires Pillow and OpenCV")
        def make_frame(color="red", slash=True, hollow=True):
            frame=Image.new("RGB",(1280,720),"white")
            draw=ImageDraw.Draw(frame)
            draw.rectangle((854,263,861,273),outline=color,width=2,fill=None if hollow else color)
            if slash:
                for y in range(11):
                    draw.point((867-round(4*y/10),263+y),fill="black")
            draw.rectangle((870,263,876,273),fill="black")
            return frame
        def read(frame):
            return hp.split_material(frame,mill_shortage=True)
        good=[("073",(1299,402))]
        with patch.object(hp,"rows",return_value=good):
            self.assertEqual(read(make_frame()),((0,3),))
            for bad in (make_frame("black"),make_frame(slash=False),make_frame(hollow=False)):
                self.assertEqual(read(bad),())
        with patch.object(hp,"rows",side_effect=[good,good,[("173",(1299,402))]]):
            self.assertEqual(read(make_frame()),())

    def test_mill_shortage_does_not_verify_debit_or_apply_to_other_recipes(self):
        with patch.object(hp,"confirmed_building",return_value=True), \
             patch.object(hp,"label",return_value=(100,100)),patch.object(hp,"rows",return_value=[]), \
             patch.object(hp,"value_pairs",return_value=()),patch.object(hp,"qty_value",return_value=(1,(5,5))), \
             patch.object(hp,"split_material",return_value=((0,3),)) as split:
            self.assertEqual(hp.native_quote(None,self.mill,"派派粉").limit,0)
            self.assertIsNone(hp.native_quote(None,self.mill,"派派粉",expected_material=((73,3),)))
            self.assertIsNone(hp.native_quote(None,self.mill,"派派粉",require_start=False))
            self.assertIsNone(hp.native_quote(None,self.mill,"红茄酱"))
            split.assert_called_once_with(None,mill_shortage=True)

    def test_ingredient_recheck_does_not_guess_separators(self):
        wide=(1200,300,1680,512)
        with patch.object(hp,"rows",side_effect=lambda f,r:[("664/500" if r==wide else "6647500",(1298,402))]):
            self.assertEqual(hp.value_pairs("frame"),((664,500),))
        with patch.object(hp,"rows",return_value=[("6647500",(1298,402))]):
            self.assertEqual(hp.value_pairs("frame"),())
            self.assertEqual(hp.workshop_material("frame"),())

    def setUp(self):
        self.mill=hp.policies()[hp.MILL]
        self.workshop=hp.policies()[hp.WORKSHOP]

    def test_editor_ignores_caret_artifacts_and_ambiguous_numbers(self):
        for labels in (["1od"], ["10d"], ["101"], ["100","1"], ["100"]):
            with patch.object(hp,"rows",return_value=[(s,(37,30)) for s in labels]), \
                 patch.object(hp,"top_amount_editor",return_value=(1758,30)):
                self.assertEqual(bool(hp.entered_amount("frame",100)),labels==["100"])
        with patch.object(hp,"rows",return_value=[("100",(37,30))]), \
             patch.object(hp,"top_amount_editor",return_value=None):
            self.assertFalse(hp.entered_amount("other page",100))

    def test_third_batch_timeout_preserves_jobs_without_third_submission(self):
        client=Mock()
        quote=hp.Quote("玉米粉",1,1000,1,(80,90),None,(1,1),None,None,((3000,3),),True)
        with tempfile.TemporaryDirectory() as tmp, patch.object(hp,"frame_file"), \
             patch.object(hp,"queue_counts",return_value={0:(100,100),1:(100,100)}), \
             patch.object(hp,"free_slots",return_value=2),patch.object(hp,"native_quote",return_value=quote), \
             patch.object(hp,"stock_one",return_value="unit"), \
             patch.object(hp,"native_quantity",side_effect=ScreenTimeout("digits")):
            journal=Journal("daily",Path(tmp))
            for i in range(2):
                journal.save(f"home-mill/job-{i}",status="queued",quantity=100,recipe="玉米粉",slot=i)
            with self.assertRaises(ScreenTimeout):
                hp.native_jobs(client,journal,hp.MILL,self.mill,"frame",quote)
            rows=Journal("daily",Path(tmp)).rows
            self.assertNotIn("home-mill/job-2",rows)
            self.assertEqual((rows[hp.MILL]["quantity"],rows[hp.MILL]["remaining"]),(200,200))
            self.assertEqual(rows[hp.MILL]["reason"],"quantity_unreadable")
            self.assertEqual(len(hp.station_jobs(journal,self.mill)),2)
            client.click.assert_not_called()

    def test_workshop_handles_obscured_number_27_only_on_aligned_row(self):
        pair=[("NO.26",(606,435)),("NO.28",(1302,434))]
        with patch.object(hp,"rows",return_value=pair):
            self.assertEqual(hp.occupied_workshop_tile("frame",self.workshop),(318,493))
        for invalid in (pair+[pair[0]], pair+[("NO.27",(950,492))], pair[:1],
                        [pair[0],("NO.28",(1302,470))]):
            with patch.object(hp,"rows",return_value=invalid):
                self.assertIsNone(hp.occupied_workshop_tile("frame",self.workshop))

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

    def test_workshop_waits_for_goods_on_correct_station(self):
        client=Mock()
        def wait(check, **kwargs):
            self.assertFalse(check("wrong"))
            self.assertTrue(check("loaded"))
            return "loaded"
        client.wait.side_effect=wait
        with patch.object(hp,"label",side_effect=lambda f,*args:None if f=="opening" else (934,201)), \
             patch.object(hp,"confirmed_building",side_effect=lambda f,p:f=="loaded"), \
             patch.object(hp,"goods_selected",return_value=True), \
             patch.object(hp,"editor_open",side_effect=lambda f,p:f=="loaded"):
            self.assertEqual(hp.open_workshop_goods(client,"opening",self.workshop),"loaded")
        client.click.assert_not_called()

    def test_hidden_workshop_from_two_numbered_neighbours(self):
        anchors=[("NO.27",(954,835)),("NO.28",(1301,836))]
        with patch.object(hp,"rows",return_value=anchors):
            self.assertEqual(hp.occupied_workshop_tile("f",self.workshop),(320,893))
            self.assertIsNone(hp.occupied_workshop_tile("f",self.mill))
        with patch.object(hp,"rows",return_value=anchors[:1]):
            self.assertIsNone(hp.occupied_workshop_tile("f",self.workshop))

    def test_workshop_in_short_list_requires_all_three_captions_and_busy_first_card(self):
        row=[("工作中",(332,492))]
        for n,label in enumerate(("熔炼铺","纺织铺","料理铺")):
            row.extend([(f"NO.{18+n}",(606+348*n,315)),(label,(591+348*n,341))])
        with patch.object(hp,"rows",return_value=row):
            self.assertEqual(hp.occupied_workshop_tile("frame",self.workshop),(318,373))
        for k in range(len(row)):
            with patch.object(hp,"rows",return_value=row[:k]+row[k+1:]):
                self.assertIsNone(hp.occupied_workshop_tile("frame",self.workshop))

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
                patch("azur.daily_tasks.home_actions",return_value={"奇波牧场":(1666,1008)}), \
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
