import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from endfield_valley_overflow import budget, read_form


class ValleyOverflowTest(unittest.TestCase):
    def test_never_spend_under_cap(self):
        cap, price = 30_000_000, 200_000
        self.assertEqual(budget(cap + 41 * price, cap, 40, price), 40)
        self.assertEqual(budget(cap + price - 1, cap, 40, price), 0)
        self.assertEqual(budget(cap - 1, cap, 40, price), 0)
        self.assertEqual(budget(cap + price, cap, 1, price, display_quantum=10_000), 0)
        with self.assertRaises(ValueError):
            budget(40,30,2,0)

    def test_leftover_after_buying_stock_cannot_fund_another_item(self):
        cap, price, stock = 1000, 20, 40
        balance = cap + stock * price + price // 2
        count = budget(balance, cap, stock, price)
        self.assertEqual(count, stock)
        self.assertEqual(budget(balance - count * price, cap, stock, price), 0)

    def test_reject_wrong_item(self):
        with self.assertRaisesRegex(ValueError, "not the current purchase dialog"):
            read_form(None, lambda roi, expected: None)
