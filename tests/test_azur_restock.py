import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from azur import bobo_table as table, home_crops as crops, seeds
import azur_workflow


class RestockTests(unittest.TestCase):
    def test_merchant_menu_without_glyph_needs_both_rows_in_home(self):
        prompt = Mock(return_value={"has_interact_f":False})
        module = SimpleNamespace(read_interact_prompt=prompt)
        with patch.dict(sys.modules, {"azp.screen_semantics":module}), \
             patch.object(seeds,"texts") as labels, patch.object(seeds,"home_field") as home:
            home.return_value = True
            labels.return_value = [("栗栗花小铺",(1250,565))]
            self.assertFalse(seeds.merchant_prompt(None))
            labels.return_value.append(("栗栗花",(1250,625)))
            self.assertTrue(seeds.merchant_prompt(None))
            home.return_value = False
            self.assertFalse(seeds.merchant_prompt(None))

    def test_verified_sold_out_recheck_does_not_reopen_shop(self):
        prior = {"status":"verified", "catalog":[{"state":"sold"}]}
        with patch.object(seeds,"enter_shop") as enter:
            result = seeds.buy_seeds(Mock(), Mock(rows={"home-shop":prior}))
            self.assertTrue(result["already_recorded"])
            enter.assert_not_called()

    def test_refill_accepts_newly_filled_slots_not_replaced_icons(self):
        with patch.object(crops,"warehouse",return_value=True), \
             patch.object(crops,"warehouse_counts",return_value={(0,0):20,(0,1):45}), \
             patch.object(crops,"matching_slot_icon",return_value=False):
            self.assertEqual(crops.warehouse_increases(None,None,{(0,0):0,(0,1):5}),{"1:1":[0,20]})

    def test_pending_refill_only_allows_independent_feeding_from_safe_hud(self):
        feed = Mock(return_value={"status":"verified"})
        stage = SimpleNamespace(name="home-feed-bobo",run=feed)
        for key,surfaces,expected in (("home-refill-seeds",["field","field"],"verified"),
                                      ("home-refill-seeds",["field",None],"blocked"),
                                      ("seed/example",[],"skipped")):
            ledger = Mock(rows={key:{"status":"pending"}})
            with patch.object(azur_workflow,"Journal",return_value=ledger), \
                 patch("azur.daily_tasks.activity_recovery_surface",side_effect=surfaces):
                feed.reset_mock()
                report = azur_workflow.run_daily(Mock(),[stage.name],definitions={stage.name:stage})
                self.assertEqual(report[stage.name]["status"],expected)
                self.assertEqual(feed.called, expected=="verified")
                self.assertEqual(ledger.rows[key]["status"],"pending")


class TableTests(unittest.TestCase):
    def setUp(self):
        self.before = table.Table(78,180,{27:1,41:2},{41:(5,404)})
        self.after = table.Table(160,180,{27:1,41:4},{41:(3,404)})
        self.client = Mock()
        self.journal = Mock()
        self.journal.path.stem = "daily-test"

    def test_single_click_honors_remaining_space_and_three_deltas(self):
        self.assertEqual(self.before.order(),(41,2,404))
        self.assertIsNone(self.after.order())
        self.assertEqual(table.receipt(self.before,self.after)["quantity"],2)
        for result in (table.Table(159,180,{41:4},{41:(3,404)}),
                       table.Table(160,180,{41:2},{41:(3,404)}),
                       table.Table(160,180,{41:4},{41:(4,404)})):
            self.assertIsNone(table.receipt(self.before,result))

    def test_no_space_does_not_submit(self):
        with patch.object(table,"read_table",return_value=self.after):
            table.transfer(self.client,self.journal,"before")
        self.client.click.assert_not_called()
        self.journal.submit.assert_not_called()
        self.assertEqual(self.journal.observe.call_args.kwargs["reason"],"insufficient_space")

    def test_only_confirmed_card_is_clicked_once(self):
        self.client.frame.return_value="before"
        def wait(predicate,**kwargs):
            self.assertFalse(predicate("before"))
            self.assertTrue(predicate("after"))
            return "after"
        self.client.wait.side_effect=wait
        def submit(key,frame,operation,**kwargs):
            self.client.click.assert_not_called()
            self.assertEqual(kwargs["intent"]["quantity"],2)
            return operation()[0]
        self.journal.submit.side_effect=submit
        with patch("runner.game_day",return_value="test"), patch.object(
                table,"read_table",side_effect={"before":self.before,"after":self.after}.__getitem__):
            result=table.transfer(self.client,self.journal,"before")
        self.client.click.assert_called_once_with((404,946))
        self.assertEqual(result["quantity"],2)

    def test_reject_missing_cookie_and_changed_inventory(self):
        for views in ([table.Table(78,180,{}, {})], [self.before,self.after]):
            with patch.object(table,"read_table",side_effect=views), self.assertRaises(RuntimeError):
                table.transfer(self.client,self.journal,"before")
        self.client.click.assert_not_called()
        self.journal.submit.assert_not_called()
