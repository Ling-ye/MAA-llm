import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from endfield_cloud_shopping import DISCOUNT, TITLES, claim_state, decide, shelf_patch
from endfield_cloud_audit import validate_currency


class CloudShopping(unittest.TestCase):
    def test_stock_slider_only_after_one_valley_skip(self):
        from endfield_stockpile import skipped_valley_before_wuling
        scan="Task GotoElasticGoods SelectMarket EnaureElasticClicked GetQuota GetQuotaAddition FindMarketMark GetGoods "
        path=("Main Start ElasticValleyIV "+scan+"DecisionValleyIV ClearDecisionHitCount RelayNodeDecision Skip ElasticWuling "
              +scan+"DecisionWuling ClearDecisionHitCount RelayNodeDecision SelectedGoodsClick EnsureDetailFrameStable "
              "EnsureCashAnchor ReconcileDecision RelayNodeDecisionReady CheckBuy SwipeSpecificQuantity")
        nodes=["AutoStockpile"+n for n in path.split()]
        self.assertTrue(skipped_valley_before_wuling(nodes))
        self.assertFalse(skipped_valley_before_wuling(nodes+["AutoStockpileConfirmBuy"]))
        self.assertFalse(skipped_valley_before_wuling([n for n in nodes if n!="AutoStockpileSkip"]))

    def test_first_sale_slider_needs_complete_pretrade_trace(self):
        from endfield_cloud import slider_before_sale
        from datetime import datetime
        names=["AutoSell"+k for k in ("Main ScanValleyIVMain ExecuteValleyIVMain FriendsPricesExpectedBuy "
               "FriendsPricesExpectedBuyBackToSellGoods FriendsPricesExpectedBuyBackToSellGoodsSuccess "
               "FriendsPricesExpectedNeedSlide SellPageTicketBalance SellPagePrice SellPageStock SlideP1").split()]
        def validate(actions,omit=False):
            def event(kind,data):
                return (datetime.fromtimestamp(1700000000).isoformat(),2,kind,data)
            header=dict(entry="AutoSellMain",hash="pinned",uuid="job",task_id=1)
            events=[event("Tasker.Task.Starting",header)]
            pending=[]
            for i,name in enumerate(actions+["BetterSlidingCheckQuantity"]):
                data=dict(task_id=1,action_id=i+1,name=name)
                events.append(event("Node.Action.Starting",data))
                if name in ("AutoSellExecuteValleyIVMain","AutoSellSlideP1"):
                    pending.append(event("Node.Action.Failed",dict(data,reason="action_failed")))
                else:
                    events.append(event("Node.Action.Succeeded",data))
            events.extend([event("Node.PipelineNode.Failed",dict(name="BetterSlidingCheckQuantity",reason="recognition_timeout")),
                           pending[-1],event("Node.PipelineNode.Failed",dict(name="AutoSellSellPageStock",reason="action_failed")),
                           pending[0],event("Node.PipelineNode.Failed",dict(name="AutoSellMain",reason="action_failed")),
                           event("Tasker.Task.Failed",dict(header,reason="action_failed"))])
            if omit:
                del events[2]
            return slider_before_sale([dict(node=n,at=1700000000) for n in actions],events,1699999999,1700000001)
        self.assertTrue(validate(names))
        self.assertFalse(validate(names,True))
        for extra in ("AutoSellFinishTrade","AutoSellSlideP1","UnexpectedTransaction"):
            self.assertFalse(validate(names[:3]+[extra]+names[3:]))

    def test_first_cell_capsule_requires_a_warehouse_read_and_exact_volume(self):
        import endfield_cargo_review as cargo
        from unittest.mock import patch
        with patch.object(cargo,"read_regions",return_value=["精选荞愈胶囊","80000","仓储80000","50"]):
            result=cargo.reconcile(cargo.read_detail(None,[1,1],None),8000)
            self.assertEqual((result["status"],result["quantity"]),("consistent",160))
        with patch.object(cargo,"read_regions",return_value=["精选荞愈胶囊","80000","仓储347","50"]):
            self.assertEqual(cargo.reconcile(cargo.read_detail(None,[1,1],None),8000)["status"],"stock_conflict")
        for name,detail,volume in (("精选荞愈胶囊","携带80000","50"),("精选荞愈胶囊","仓储80000","5"),
                                  ("高容谷地电池","仓储80000","50")):
            with patch.object(cargo,"read_regions",return_value=[name,"80000",detail,volume]), self.assertRaises(ValueError):
                cargo.read_detail(None,[1,1],None)

    def test_reviewed_attachment_is_scoped_and_bound_to_originals(self):
        from tempfile import TemporaryDirectory
        from runner import game_day
        from endfield_cloud import reviewed_mail_pair
        from supervised_evidence import save, sha
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            day, action = game_day(), "每日签到邮件免费附件三张票"
            (root/"state").mkdir()
            (root/"evidence").mkdir()
            p = root/"state"/f"endfield-reviewed-{day}-{action}.json"
            q = p.with_suffix(".result")
            images = [root/"evidence"/f"ef-nav-{n:032x}.png" for n in range(4)]
            for n, image in enumerate(images):
                image.write_bytes(bytes([n]))
            save(p, dict(action=action, xy=[1134,660], status="reserved_no_replay",
                         reference=str(images[0]), live=str(images[1])))
            save(q, dict(status="input_sent_effect_unverified", image=str(images[2])))
            self.assertFalse(reviewed_mail_pair(root,day,p,"elastic-buy"))
            save(root/"evidence"/(p.stem+".review.json"),
                 dict(action=action, step="mail", game_day=day, returned=str(images[3]),
                      reward_and_checked_attachment_reviewed=True,
                      hashes=[sha(f.read_bytes()) for f in (p,q,*images)]))
            self.assertTrue(reviewed_mail_pair(root,day,q,"elastic-buy"))
            self.assertFalse(reviewed_mail_pair(root,day,q,"mail"))
            self.assertFalse(reviewed_mail_pair(root,day,q,"credit-auto"))
            images[-1].write_bytes(b"changed")
            self.assertFalse(reviewed_mail_pair(root,day,p,"elastic-buy"))

    def test_exact_titles_and_discount_bound_to_one_tile(self):
        seed = {"CreditShoppingBuyPriority1": {}, "CreditShoppingBuyConfirm": {}}
        review = {"card_roi":[82,106,149,191],"item_name_roi":[127,279,63,18],"discount_roi":[174,107,55,28]}
        for unit in ("TCreds", "Protoprism"):
            graph = shelf_patch(unit, review, seed)
            node = graph["CreditShoppingBuyPriority1"]
            self.assertEqual(node["target"], [156,169,1,1])
            self.assertEqual(node["all_of"][1]["expected"], ["^"+TITLES[unit]+"$"])
            self.assertEqual(node["all_of"][2]["expected"], [DISCOUNT])
        for badge in ("-75%","−80%","－95％","-100%"):
            self.assertIsNotNone(re.fullmatch(DISCOUNT,badge))
        for badge in ("-74%","75%","-175%","-101%","-50%","-7%"):
            self.assertIsNone(re.fullmatch(DISCOUNT,badge))
        with self.assertRaises(ValueError):
            shelf_patch("TCreds",dict(review,discount_roi=[260,107,55,28]),seed)
        with self.assertRaises(ValueError):
            shelf_patch("TCreds",dict(review,card_roi=[82,106,500,191]),seed)

    def test_exact_cn_collect_button(self):
        def word(value):
            return lambda roi, pattern: value if re.fullmatch(pattern, value) else None
        self.assertEqual(claim_state(word("收取信用")), "claimable")
        self.assertEqual(claim_state(word("无待领取信用")), "empty")
        self.assertIsNone(claim_state(word("收取信用帮助")))
        self.assertIsNone(claim_state(word("")))

    def test_exact_75_percent_prism_is_selected_before_refresh(self):
        from endfield_extras import credit_min_discount
        self.assertEqual(credit_min_discount(), 75)
        item = dict(unit="Protoprism", title="协议棱柱", price=35,
                    discount="-75%", card_roi=[82,106,149,191], sold=False)
        shelf = dict(balance=267, refresh_price=80, cards=[item])
        self.assertEqual(decide(shelf,400), {"next":"buy","offer":item})
        shelf["cards"] = [dict(item,discount="-74%")]
        self.assertEqual(decide(shelf,400), {"next":"refresh","price":80})
        shelf["cards"] = [dict(title="协议棱柱组",discount="-75%",price=35,sold=False)]
        self.assertEqual(decide(shelf,400), {"next":"refresh","price":80})

    def test_sanity_gate_never_equates_success_with_exhaustion(self):
        proof = dict(evidence_sha256="frame", tier=5, reward="T-Creds", single_reward_verified=True,
                     sanity_cost=80,sanity_remaining=79)
        validate_currency(proof,"frame")
        for override in (dict(sanity_remaining=80), dict(tier=4), dict(reward="EXP"), dict(evidence_sha256="changed")):
            with self.assertRaises(ValueError):
                validate_currency(proof|override,"frame")

    def test_decision_skips_deceptive_matches_and_prioritizes_allowed(self):
        fake = {"title":"协议棱柱组", "sold":False, "price":1,"discount":"-100%"}
        below = {"unit":"TCreds","sold":False,"price":25,"discount":"-50%","card_roi":[82]}
        sold = {"unit":"Protoprism","sold":True,"price":20,"discount":"-95%","card_roi":[243]}
        real = dict(below,discount="-80%",price=35)
        gem = {"unit":"Oroberyl","sold":False,"price":100,"discount":None,"card_roi":[404]}
        shelf = {"balance":200,"refresh_price":80,"cards":[fake,below,sold,real,gem]}
        self.assertEqual(decide(shelf,200),{"next":"buy","offer":gem})
        self.assertEqual(decide(shelf,80),{"next":"buy","offer":real})
        shelf["cards"]=[fake,below,sold]
        self.assertEqual(decide(shelf,80),{"next":"refresh","price":80})
        self.assertEqual(decide(shelf,79),{"next":"stop","reason":"refresh_budget_limit"})
        shelf["balance"]=40
        self.assertEqual(decide(shelf,200),{"next":"stop","reason":"refresh_unaffordable"})
        shelf["refresh_price"]=None
        self.assertEqual(decide(shelf,200),{"next":"stop","reason":"daily_limit_used_up"})
