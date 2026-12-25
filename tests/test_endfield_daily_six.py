import datetime as dt
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_cultural as cultural
import endfield_extras as extras
import endfield_stockpile as stock
import endfield_rebuilding as rebuild


class DailyTests(unittest.TestCase):
    def setUp(self):
        self.unit = "breeze_of_kjersch"
        self.form = dict(unit=self.unit, title=extras.policy()["gifts"][self.unit][0], unit_price=30000,
                         quantity=3, stock=4, balance=91000, discount=None, total=90000)

    def test_form_and_mismatches(self):
        moment = dt.datetime.now(dt.timezone.utc)
        step, review = cultural.reviewed_order(self.form, {}, moment)
        self.assertEqual(step, "gift-regular-" + self.unit)
        self.assertEqual(review["cycle"], extras.REGULAR_GIFT)
        for bad in (dict(unit_price=29999), dict(title="other"), dict(quantity=2), dict(stock=1),
                    dict(balance=10000), dict(total=90001), dict(discount="-80%"), dict(quantity=True)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                cultural.reviewed_order(dict(self.form, **bad), {}, moment)

    def test_shelf(self):
        shelf = dict(region="valleyiv", currency="ValleyIVStockBills", balance=36000,
                     offers=[self.form, dict(self.form, discount="-80%", unit_price=6000, stock=1)])
        self.assertEqual(extras.gift_shelf(shelf)["offers"][0]["outcome"], "not_discounted")
        plan = extras.gift_shelf(dict(shelf, include_regular=True))
        self.assertEqual([row["cost"] for row in plan["offers"]], [6000,30000])
        self.assertEqual(plan["offers"][1]["unbought"], 3)
        self.assertEqual(plan["remaining_balance"], 0)

    def test_quota(self):
        self.assertEqual(stock.quota_need(10, 30, 10), 0)
        self.assertEqual(stock.quota_need(28, 30, 10), 8)
        with self.assertRaises(ValueError):
            stock.quota_need(True, 30, 10)
        record = dict(quota_before=28, quota_after=20, quantity=8, quota_capacity=30, next_replenishment=10)
        review = dict(facts={"valleyiv":record, "wuling":dict(record)}, screens={"valleyiv_quota":{}, "wuling_quota":{}})
        stock.check_quota_review(review)
        record.update(quantity=7, quota_after=21)
        with self.assertRaises(ValueError):
            stock.check_quota_review(review)

    def test_maintenance_requires_reward_or_empty(self):
        with tempfile.TemporaryDirectory() as path:
            run = Path(path)
            trace = run / "regional-nodes.jsonl"
            def check(nodes):
                rows = []
                for i, node in enumerate([rebuild.PREFIX + "InScene"] + nodes):
                    screen = f"{i}-{node}.png"
                    (run / screen).write_bytes(b"fixture")
                    rows.append(json.dumps(dict(node=node, reco_id=i, screen=screen)))
                trace.write_text("\n".join(rows), "utf8")
                return rebuild.outcome(run)["outcome"]
            self.assertEqual(check([rebuild.PREFIX+"Empty"]), "nothing_claimable")
            claim = rebuild.PREFIX+"Claim"
            self.assertEqual(check([claim, "SceneNoticeRewardsConfirmClick"]), "claimed")
            with self.assertRaises(ValueError):
                check([claim])

    def test_limited_region_preserves_full_quota_and_disables_valley(self):
        import endfield_outposts as o
        terms={area:dict(balance=10,cap=120,quota={site:30 for site in sites})
               for area,sites in o.SITES.items()}
        with self.assertRaises(ValueError):
            o.check_limits(terms,wuling_only=True)
        terms["valleyiv"]["balance"]=119
        with self.assertRaises(ValueError):
            o.check_limits(terms)
        o.check_limits(terms,wuling_only=True)
        terms["wuling"]["balance"]=14
        with self.assertRaises(ValueError):
            o.check_limits(terms,wuling_only=True)
        with self.assertRaises(ValueError):
            o.overrides(remaining=True,wuling_only=True)
        policy=o.overrides(wuling_only=True)
        self.assertEqual(policy[o.PREFIX+"Loop"]["next"],[o.PREFIX+"Wuling",o.PREFIX+"TaskEnd"])
        self.assertFalse(policy[o.PREFIX+"ValleyIV"]["enabled"])
        for site in o.SITES["valleyiv"]:
            self.assertFalse(policy[o.PREFIX+site+"Sell"]["enabled"])
            self.assertFalse(policy[o.PREFIX+site]["enabled"])
            self.assertFalse(policy[o.PREFIX+"RegisterLocation"+site]["custom_action_param"]["active"])

    def test_first_column_requires_inert_gas(self):
        import endfield_cargo_review as c
        from unittest.mock import patch
        for gas in ("惰气","空气",""):
            with patch.object(c,"read_regions",return_value=["赤铜耐压罐","1200","仓储1200","50",gas]):
                if gas=="惰气":
                    self.assertEqual(c.read_detail(None,[1,3],None),["赤铜耐压罐（惰气）","1200","1200","50"])
                else:
                    with self.assertRaises(ValueError):
                        c.read_detail(None,[1,3],None)

    def test_partial_region_never_counts_as_six_sites(self):
        from unittest.mock import patch
        import endfield_cloud_regions as regions
        spec={region:["outpost-trading"] for region in ("wuling","valleyiv")}
        with patch.object(regions,"groups",return_value=spec), patch.object(regions,"reviewed_tickets",return_value={}), \
                patch("endfield_cloud_audit.checked_step",return_value="wuling_verified_valley_headroom_insufficient"):
            result=regions.review(None,"2026-01-01")
        self.assertFalse(result["verified_complete"])
        self.assertEqual(result["checks"]["wuling"]["outpost-trading"],"verified")
        self.assertEqual(result["checks"]["valleyiv"]["outpost-trading"],"insufficient_ticket_headroom")

    def test_outposts_need_all_depots_and_headroom(self):
        import endfield_outposts as trade
        from unittest.mock import patch
        terms = {area:dict(balance=10, cap=100, quota={s:30 for s in sites})
                 for area, sites in trade.SITES.items()}
        trade.check_limits(terms)
        terms["wuling"]["balance"] += 1
        with self.assertRaises(ValueError):
            trade.check_limits(terms)
        with self.assertRaises(ValueError):
            trade.check_limits({"wuling":terms["wuling"]})
        with patch("endfield_cloud_audit.checked_step", return_value="manual_pack_reserved"):
            with self.assertRaises(ValueError):
                trade.depots(None,"2026-01-01")
        policy = trade.overrides()
        self.assertEqual(policy["OutpostTradingConfigureSelectionStrategy"]["custom_action_param"]["strategy"], "price")
        self.assertEqual(policy["OutpostTradingSell"]["action"], "Click")
        self.assertEqual(policy["OutpostTradingSellMain"]["next"], ["OutpostTradingSellLoop"])
        self.assertEqual(policy["OutpostTradingScanOperatorList"]["next"], [])
        self.assertEqual(sum("RegisterLocation" in k for k in policy), 6)

    def test_completed_outpost_is_excluded_from_every_recovery_path(self):
        import endfield_outposts as o
        graph = o.overrides(remaining=True)
        first = o.SITES["wuling"][0]
        self.assertFalse(graph[o.PREFIX+first]["enabled"])
        self.assertFalse(graph[o.PREFIX+"RegisterLocation"+first]["custom_action_param"]["active"])
        path = graph[o.PREFIX+"WulingPrepareOperatorCache"]["next"]
        self.assertNotIn("[JumpBack]"+o.PREFIX+first,path)
        self.assertEqual(path[:2],["[JumpBack]"+o.PREFIX+s for s in o.SITES["wuling"][1:]])
        proof = dict(unit_price=54,quantity=30,base_payout=1620,quota=1630,highest_available_price_reviewed=True)
        o.check_sale(proof)
        for bad in (dict(quota=1674),dict(base_payout=1619),dict(highest_available_price_reviewed=False)):
            with self.assertRaises(ValueError):
                o.check_sale(dict(proof,**bad))

    def test_stock_limited_sale_requires_another_product(self):
        import endfield_outposts as o
        first = dict(unit_price=70,stock=20,quantity=20,quota=3000,base_payout=1400,
                     highest_available_price_reviewed=True)
        second = dict(first,stock=500,quantity=23,quota=1650,base_payout=1610)
        o.verify_trades([first,second],2)
        for rows,n in (([first],1),([first],2),([dict(first,stock=21),second],2),
                       ([first,dict(second,quota=1500)],2)):
            with self.assertRaises(ValueError):
                o.verify_trades(rows,n)

    def test_quick_transfer_needs_matched_bid(self):
        from endfield_cloud_regions import quick_quote
        from supervised_evidence import Blocked
        offer = dict(deposit=125,tail=300,paid_cost=0,node="TestArea",order_reference="test",screen_sha256="test")
        frame = dict(order_reference="test", region="wuling", node="TestArea", item_name="item", quantity=1,
            capacity=10, item_volume=10, stock_quantity=10, packed_quantity=1, existing_quote=True,
            item_hover_verified=True, quantity_and_stock_same_item=True, supporting_evidence={"item_identity":{}},
            stock_basis="remaining_after_packing", order_state="quoted_unpublished", already_published=False,
            paid_resources=False, control_enabled=True, quote_bound_to_cargo=True, control_text="快速转交",
            control_color="white", yellow_start_transport_selected=False, evidence={"sha256":"test"}, quick_quote=offer)
        self.assertEqual(quick_quote(frame), offer)
        pending = dict(offer,deposit=36000,tail=None,tail_shown_after_publication=True,
                       nominal_bid=120000,bid_display="12万")
        self.assertEqual(quick_quote(dict(frame,quick_quote=pending)),pending)
        small = dict(pending, nominal_bid=79200, deposit=23760, bid_display="7.92万")
        self.assertEqual(quick_quote(dict(frame,quick_quote=small)),small)
        for bad in (dict(deposit=35000),dict(nominal_bid=100000),dict(bid_display="14万"),
                    dict(tail_shown_after_publication=False)):
            with self.assertRaises(ValueError):
                quick_quote(dict(frame,quick_quote=dict(pending,**bad)))
        other = dict(frame, evidence={"sha256":"new"},quick_quote=dict(offer,screen_sha256="new"))
        self.assertEqual(quick_quote(other,frame),other["quick_quote"])
        for change in (dict(deposit=5),dict(tail=5)):
            with self.assertRaises(ValueError):
                quick_quote(dict(other,quick_quote=dict(other["quick_quote"],**change)),frame)
        for bad in (dict(paid_cost=1),dict(deposit=None),dict(tail=-1),dict(node="WulingCity"),
                    dict(screen_sha256="wrong"),dict(order_reference="other")):
            with self.assertRaises(ValueError):
                quick_quote(dict(frame,quick_quote=dict(offer,**bad)))
        with self.assertRaises(Blocked):
            quick_quote(dict(frame, control_color="yellow"))

    def test_recovery_cannot_ignore_original_purchase(self):
        import endfield_stockpile as stock
        from maa_source import PINS
        from endfield_mxu_basic import digest
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root/"runs"/"test"
            run.mkdir(parents=True)
            (root/"state").mkdir()
            day = "2026-01-01"
            file = root/"state"/f"endfield-cloud-{day}-elastic-buy.attempt.json"
            request = dict(step="elastic-buy",game_day=day,controller="CloudWeb",commit=PINS["endfield"][2],
                           entry="AutoStockpileMain")
            (run/"request.json").write_text(json.dumps(request), "utf8")
            (run/"before.png").write_bytes(b"test")
            (run/"after.png").write_bytes(b"result")
            file.write_text(json.dumps(dict(request,run=str(run), status="failed",
                before_sha256=digest(run/"before.png"), after_sha256=digest(run/"after.png"),
                request_sha256=digest(run/"request.json"))), "utf8")
            names = ("Main Start ElasticValleyIV Task GotoElasticGoods SelectMarket EnaureElasticClicked GetQuota "
                     "GetQuotaAddition FindMarketMark GetGoods DecisionValleyIV ClearDecisionHitCount RelayNodeDecision "
                     "SelectedGoodsClick EnsureDetailFrameStable EnsureCashAnchor ReconcileDecision RelayNodeDecisionReady "
                     "CheckBuy SwipeSpecificQuantity")
            trace = run/"regional-nodes.jsonl"
            at = (run/"before.png").stat().st_mtime
            def log(seq):
                trace.write_text("\n".join(json.dumps(dict(node="AutoStockpile"+s,at=at,task_id=1))
                                           for s in seq.split()), "utf8")
            log(names)
            (run/"go-service.log").write_text(
                " ERR component=BetterSliding subtask_status=failure task=BetterSlidingCheckQuantity", "utf8")
            self.assertTrue(stock.recovery_proof(root, day))
            for seq in (names+" Buy", names.replace("EnsureCashAnchor",""), names.replace("CheckBuy","Buy")):
                log(seq)
                with self.assertRaises(ValueError):
                    stock.recovery_proof(root,day)

    def test_scope_only_by_explicit_local_selection(self):
        from unittest.mock import patch
        import endfield_cloud_regions as regions
        import workflow
        import argparse
        step, review = cultural.reviewed_order(self.form, {}, dt.datetime.now(dt.timezone.utc))
        with patch("endfield_daily_scope.enabled",return_value=False):
            self.assertNotIn("outpost-trading", regions.groups()["wuling"])
            self.assertNotIn(step, regions.groups()["gifts"])
            with self.assertRaises(ValueError):
                extras.cloud_extra_request(step, review)
        with patch("endfield_daily_scope.enabled",return_value=True):
            self.assertIn("outpost-trading", regions.groups()["wuling"])
            self.assertIn(step, regions.groups()["gifts"])
            plan, entry, nodes = extras.cloud_extra_request(step, review)
            self.assertEqual(entry, "DotReviewedGiftDialog")
            self.assertEqual(plan["cycle"], extras.REGULAR_GIFT)
            self.assertEqual(nodes["AutoStockStapleQuantityControlConfirmBuy"]["max_hit"], 1)
            args = argparse.Namespace(home_evidence="example.png", review="review.json",observation="ok")
            for mode in ("execute","verify"):
                cmd = workflow.step_command("endfield", dict(id="outpost-trading",adapter="cloud"),args,mode)
                self.assertIn("review.json",cmd)
                cmd = workflow.step_command("endfield", dict(id=step,adapter="cloud"),args,mode)
                self.assertIn(step, cmd)
                self.assertIn("cultural-buy" if mode=="execute" else "cultural-verify", cmd)

    def test_regular_affordability_and_separate_ledger(self):
        from unittest.mock import patch
        import struct
        with tempfile.TemporaryDirectory() as tmp, patch("endfield_daily_scope.enabled",return_value=True):
            root = Path(tmp)
            (root/"state").mkdir()
            img = root/"current.png"
            img.write_bytes(bytes.fromhex("89504e470d0a1a0a")+bytes(8)+struct.pack("!II",1280,720))
            step, review = cultural.reviewed_order(self.form, cultural.shot(img), dt.datetime.now(dt.timezone.utc))
            plan = extras.cloud_extra_request(step, review)[0]
            self.assertEqual(extras.preflight_budget(plan,review,root,cloud_policy=True),90000)
            with self.assertRaises(ValueError):
                extras.preflight_budget(plan,review,root,cloud_policy=False)
            with self.assertRaises(ValueError):
                extras.preflight_budget(plan,dict(review,total=30000),root,cloud_policy=True)
            self.assertNotEqual(extras.cloud_extra(step),extras.cloud_extra("gift-"+self.unit))
            with self.assertRaises(ValueError):
                extras.scope("gifts","valleyiv",self.unit,extras.REGULAR_GIFT)
            exhausted = dict(review,screen="cultural_shelf",outcome="sold_out",stock=0,quantity=0,total=0)
            self.assertEqual(extras.validate_review(plan,exhausted,root),0)
            extras.cloud_extra_request(step,exhausted)
            with self.assertRaises(ValueError):
                extras.cloud_extra_request(step,dict(exhausted,stock=5))

    def test_six_outpost_reviews_and_transaction_pairs(self):
        from unittest.mock import patch
        import endfield_outposts as trade
        from endfield_mxu_basic import digest
        with tempfile.TemporaryDirectory() as directory, patch.object(trade, "authorize",return_value={"review":{}}):
            run = Path(directory).resolve()
            request = dict(entry=trade.ENTRY, pipeline_override=trade.overrides())
            (run/"request.json").write_text(json.dumps(request), "utf8")
            trace = run/"regional-nodes.jsonl"
            results = dict(sites={}, price_and_receipts_reviewed=True, frames={})
            rows = []
            for i,site in enumerate(trade.ALL):
                nodes = [site+"Sell"] + (["Sell","SellCheck"] if i else []) + ["ZeroMoney"]
                for name in nodes:
                    node = trade.PREFIX+name
                    screen = str(len(rows))+"-"+node+".png"
                    (run/screen).write_bytes(screen.encode())
                    results["frames"][screen] = digest(run/screen)
                    rows.append(dict(node=node,reco_id=len(rows),screen=screen))
                results["sites"][site] = screen
            def verify(events):
                trace.write_text("\n".join(json.dumps(row) for row in events),"utf8")
                results["trace_sha256"] = digest(trace)
                trade.verify(run,"2026-01-01",run,{"review":{}},results)
            verify(rows)
            for invalid in [rows[:-1],rows[:4]+rows[5:],rows[:4]+rows[3:]]:
                with self.assertRaises(ValueError):
                    verify(invalid)
            (run/rows[-1]["screen"]).write_bytes(b"new")
            with self.assertRaises(ValueError):
                verify(rows)
