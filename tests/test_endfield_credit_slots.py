import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from endfield_cloud_shopping import checked_card_step, decide
from endfield_extras import cloud_extra


class CreditSlotTests(unittest.TestCase):
    def test_second_card_same_price_new_slot_only(self):
        first = [82,106,149,191]
        second = [243,106,149,191]
        history = [dict(phase="credit-buy", unit="TCreds", cycle=0,
                        outcome="purchased", review={"card_roi":first})]
        self.assertEqual(checked_card_step("TCreds",0,first,[]),"credit-TCreds-0")
        step = checked_card_step("TCreds",0,second,history)
        self.assertEqual(step,"credit-TCreds-0-slot2")
        self.assertEqual(cloud_extra(step), ("credit-buy",None,"TCreds",0))
        for unit in ("TCreds","Oroberyl"):
            with self.assertRaises(ValueError):
                checked_card_step(unit,0,first,history)
        self.assertEqual(checked_card_step("TCreds",1,first,history),"credit-TCreds-1")
        history.append(dict(history[0],review={"card_roi":second}))
        with self.assertRaises(ValueError):
            checked_card_step("TCreds",0,second,history)

    def test_only_unique_stably_reordered_unsold_card(self):
        from endfield_cloud_shopping import original_card
        a = dict(unit="TCreds", title="ticket", sold=True, price=35, card_roi=[82,106,149,191])
        b = dict(a,sold=False,card_roi=[243,106,149,191])
        source = dict(balance=100,remaining=4,refresh_price=80,cards=[a,b])
        offer = dict(b,card_roi=a["card_roi"])
        after = dict(source,cards=[offer,dict(a,card_roi=b["card_roi"])])
        self.assertEqual(original_card(source, after, offer), b["card_roi"])
        for case in [dict(after,balance=90), dict(after,remaining=3), dict(after,cards=[a,b])]:
            with self.assertRaises(ValueError):
                original_card(source,case,offer)
        with self.assertRaises(ValueError):
            original_card(dict(source,cards=[a,b,b]),dict(after,cards=[offer,b,a]),offer)

    def test_invalid_slot_and_ambiguous_history(self):
        for slot in (None,[83,106,149,191],[242,106,149,191]):
            with self.assertRaises(ValueError):
                checked_card_step("TCreds",0,slot,[])
        for step in ("credit-TCreds-0-slot15","credit-TCreds-5-slot2","credit-refresh-0-slot1"):
            with self.assertRaises(ValueError):
                cloud_extra(step)

    def test_duplicate_still_obeys_price_budget_and_discount(self):
        card = dict(unit="TCreds",sold=False,discount="-75%",price=35,card_roi=[243,106,149,191])
        shelf = dict(cards=[dict(card,sold=True,card_roi=[82,106,149,191]),card],balance=100,refresh_price=80)
        self.assertEqual(decide(shelf,35)["offer"],card)
        self.assertEqual(decide(shelf,34)["next"],"stop")
        card["discount"]="-50%"
        self.assertEqual(decide(shelf,100)["next"],"refresh")
