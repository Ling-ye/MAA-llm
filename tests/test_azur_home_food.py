import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from azur import home_food as food


class FoodPolicyTests(unittest.TestCase):
    def test_delayed_feed_keeps_original_and_rejects_changed_page(self):
        import json
        import tempfile
        from PIL import Image
        from azur.bobo_table import Table, review_dining
        from azur.state import Journal
        from runner import game_day
        with tempfile.TemporaryDirectory() as tmp:
            journal = Journal("daily-" + game_day(), Path(tmp))
            folder = Path(tmp) / "evidence/azur/original"
            folder.mkdir(parents=True)
            image = Image.new("RGB", (64, 64))
            image.save(folder / "before.png")
            row = journal.save(food.FEED_KEY, status="pending", evidence=str(folder),
                               intent={"item": "波波饼", "quantity": 2, "per_cookie": 55})
            receipt = json.dumps({"task": food.FEED_KEY, **row})
            (folder / "receipt.json").write_text(receipt, encoding="utf8")
            before = Table(890, 1000, {}, {55: (20, 404)})
            after = Table(700, 1000, {}, {55: (18, 404)})
            with patch("azur.bobo_table.read_table", side_effect=[before, after, before]):
                with self.assertRaisesRegex(ValueError, "disagree"):
                    review_dining(journal, image, image, execute=True)
            self.assertEqual(journal.rows[food.FEED_KEY], row)
            with patch("azur.bobo_table.read_table", side_effect=[before, after, after]), patch(
                    "azur.state.frame_file", side_effect=lambda im, path: path.parent.mkdir(exist_ok=True)):
                result = review_dining(journal, image, image, execute=True)
            self.assertEqual(result["status"], "partial")
            self.assertTrue(result["do_not_repeat"])
            self.assertEqual(result["original"], row)
            self.assertEqual((folder / "receipt.json").read_text(encoding="utf8"), receipt)
            with self.assertRaisesRegex(ValueError, "No current pending"):
                review_dining(journal, image, image, execute=True)

    def test_delayed_feed_exact_debit_does_not_claim_full_verification(self):
        from azur.bobo_table import Table,delayed_transfer,transfer
        before=Table(890,1000,{78:10},{55:(20,404)})
        intent={"item":"波波饼","quantity":2,"per_cookie":55}
        result=delayed_transfer(before,Table(700,1000,{78:8},{55:(18,404)}),intent)
        self.assertEqual(result["status"],"partial")
        self.assertFalse(result["plate_verified"])
        for invalid in ({},{55:(19,404)},{55:(18,404),78:(5,500)}):
            with self.assertRaises(ValueError):
                delayed_transfer(before,Table(700,1000,{},invalid),intent)
        client=Mock()
        journal=Mock(rows={food.FEED_KEY:result})
        self.assertEqual(food.fill_bobo_trough(client,journal),result)
        self.assertEqual(transfer(client,journal,None),result)
        self.assertFalse(client.mock_calls)

    def test_no_visible_cookie_is_not_zero_stock_and_does_not_block_return(self):
        from azur.bobo_table import Table
        client,journal=Mock(),Mock(rows={})
        view=Table(18000,32700,{79:238},{})
        with patch.object(food,"open_food_panel",return_value="table"), \
             patch.object(food,"food_view",return_value=view), \
             patch.object(food,"close_food_panel") as close:
            food.run_food(client,journal,"feed")
        self.assertEqual(journal.observe.call_args.kwargs["status"],"partial")
        self.assertFalse(journal.observe.call_args.kwargs["input_sent"])
        client.click.assert_not_called()
        journal.submit.assert_not_called()
        close.assert_called_once_with(client,"feed")
    def test_dining_gauge_requires_two_confident_matching_reads(self):
        from azur.bobo_table import corroborate_gauge
        readings=[("21/100",.91),("21/100",.96)]
        self.assertEqual(corroborate_gauge("21/100",readings),"21/100")
        for wrong in (readings[:1],readings+[("22/100",.1)],[("21100",.99)]*2):
            with self.assertRaises(RuntimeError):
                corroborate_gauge("21/100",wrong)

    def test_dining_timeout_keeps_inventory_failure_reason_without_transfer(self):
        from azur_cloud import ScreenTimeout
        client,journal=Mock(),Mock(rows={})
        client.wait.side_effect=ScreenTimeout("stable dining inventory")
        with patch.object(food,"open_food_panel",return_value="table"), \
             patch.object(food,"food_view",side_effect=RuntimeError("Dining header unclear")), \
             patch.object(food,"rows",return_value=[("奇波餐桌",(40,40))]), \
             patch.object(food,"close_food_panel"),self.assertRaisesRegex(ScreenTimeout,"header unclear"):
            food.run_food(client,journal,"feed")
        self.assertFalse(journal.observe.call_args.kwargs["input_sent"])
        journal.submit.assert_not_called()
        client.click.assert_not_called()

    def view(self, *, owned=24, amount=1, max_units=500, output=2, trough=(30,100),
             button=(100,200), maximum=None, plus=None, minus=None):
        return food.FoodView(owned,amount,max_units,output,trough,button,maximum,plus,minus)

    def test_limited_by_portions_materials_and_capacity(self):
        self.assertEqual(food.target_amount(self.view(),"cook"),100)
        self.assertEqual(food.target_amount(self.view(max_units=34,output=3),"cook"),34)
        self.assertEqual(food.target_amount(self.view(max_units=600,output=3),"cook"),66)
        self.assertEqual(food.target_amount(self.view(),"feed"),24)
        self.assertEqual(food.target_amount(self.view(owned=0,trough=None),"feed"),0)
        for view,phase in ((self.view(max_units=None),"cook"), (self.view(output=None),"cook"),
                           (self.view(trough=None),"feed"),(self.view(owned=72),"feed")):
            with self.assertRaises(RuntimeError):
                food.target_amount(view,phase)

    def test_exact_title_recipe_stock_and_no_paid_or_substitute(self):
        def read(_, region):
            if region == food.TITLE:
                return [("烹饪台",(1,2))]
            return [("波波饼",(4,5)),("背包数量:15",(6,7)),("烹饪数量:10",(6,7)),
                    ("可烹饪:50",(6,7)),("单次产出:2",(6,7)),("开始烹饪",(8,9))]
        with patch.object(food,"rows",side_effect=read):
            v=food.food_view(object(),"cook")
        self.assertEqual((v.owned,v.amount,v.max_units,v.output_per_unit,v.button),(15,10,50,2,(8,9)))
        for bad in ("波波饼干", "星珀", "购买"):
            with patch.object(food,"rows",side_effect=lambda f,r: (
                    read(f,r) if r==food.TITLE else [x for x in read(f,r) if x[0]!="波波饼"]
                    +[(bad,(0,0))] + ([("波波饼",(4,5))] if bad!="波波饼干" else []))):
                self.assertIsNone(food.food_view(object(),"cook"))
        with patch.object(food,"rows",side_effect=lambda f,r:read(f,r)+([("持有:15",(6,7))] if r==food.DETAIL else [])):
            self.assertIsNone(food.food_view(object(),"cook"))

    def test_quantity_confirmation_refuses_wrong_recipe_quantity_or_paid(self):
        okay=[("确认添加",(1,2)),("波波饼×24",(2,3)),("确认",(5,7))]
        with patch.object(food,"rows",return_value=okay):
            self.assertEqual(food.quantity_confirm(object(),"feed",24),(5,7))
            self.assertIsNone(food.quantity_confirm(object(),"cook",24))
            self.assertIsNone(food.quantity_confirm(object(),"feed",240))
        with patch.object(food,"rows",return_value=okay+[("自动替代",(0,1))]):
            self.assertIsNone(food.quantity_confirm(object(),"feed",24))
        with patch.object(food,"rows",return_value=[("确认投放",(1,2)),("确认",(5,7))]):
            self.assertIsNone(food.quantity_confirm(object(),"feed",24))

    def test_feed_records_zero_without_click_and_no_replay_of_verified(self):
        client,journal=Mock(),Mock(rows={})
        journal.submit.side_effect=lambda key,frame,op:op()[0]
        with patch.object(food,"open_food_panel",return_value="zero"), \
             patch.object(food,"food_view",return_value=self.view(owned=0,trough=None)), \
             patch.object(food,"close_food_panel"):
            result=food.fill_bobo_trough(client,journal)
        self.assertEqual(result["status"],"nothing_available")
        client.click.assert_not_called()
        journal.rows[food.FEED_KEY]={"status":"verified","quantity":24}
        with patch.object(food,"open_food_panel") as opener:
            self.assertEqual(food.fill_bobo_trough(client,journal)["quantity"],24)
        opener.assert_not_called()
        journal.require_resolved.side_effect=RuntimeError("pending")
        with self.assertRaisesRegex(RuntimeError,"pending"):
            food.fill_bobo_trough(client,journal)

    def test_changed_quote_after_pending_never_clicks(self):
        client, journal = Mock(), Mock(rows={})
        client.frame.return_value = "stale"
        journal.submit.side_effect = lambda key, frame, op: op()[0]
        frames = {
            "quote": self.view(owned=24, amount=24, trough=(30, 100)),
            "stale": self.view(owned=25, amount=24, trough=(30, 100)),
        }
        with patch.object(food, "food_view", side_effect=lambda f, p: frames[f]),              patch.object(food, "open_food_panel", return_value="quote"),              patch.object(food, "set_amount", return_value="quote"):
            with self.assertRaisesRegex(RuntimeError, "quote changed"):
                food.fill_bobo_trough(client, journal)
        journal.submit.assert_called_once()
        client.click.assert_not_called()

    def test_submit_only_after_journal_and_require_exact_stock_and_trough(self):
        client, journal=Mock(), Mock(rows={})
        client.frame.return_value="quote"
        frames={"quote":self.view(owned=24,amount=24,trough=(30,100)),
                "wrong":self.view(owned=0,trough=(53,100)),
                "right":self.view(owned=0,trough=(54,100))}
        def save(key,frame,op):
            self.assertEqual((key,frame),(food.FEED_KEY,"quote"))
            client.click.assert_not_called()
            return op()[0]
        journal.submit.side_effect=save
        client.wait.side_effect=lambda predicate, **kwargs: (
            self.assertFalse(predicate("wrong")) or self.assertTrue(predicate("right")) or "right")
        with patch.object(food,"food_view",side_effect=lambda f,p:frames[f]), \
             patch.object(food,"open_food_panel",return_value="quote"), \
             patch.object(food,"set_amount",return_value="quote"), \
             patch.object(food,"quantity_confirm",return_value=None), \
             patch.object(food,"close_food_panel"):
            result=food.fill_bobo_trough(client,journal)
        self.assertEqual(result["quantity"],24)
        self.assertEqual(result["owned_after"],0)
        client.click.assert_called_once_with((100,200))
