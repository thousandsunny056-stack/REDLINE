import unittest

from trustseller import OfferLine, basket_total, ceil_div, floor_breakdown, floor_price, line_total

from .helpers import make_catalogue, make_policy, make_product


class CeilDivTests(unittest.TestCase):
    def test_rounds_up_for_positive_and_negative_numerators(self):
        self.assertEqual(ceil_div(7, 2), 4)
        self.assertEqual(ceil_div(6, 3), 2)
        self.assertEqual(ceil_div(-7, 2), -3)
        self.assertEqual(ceil_div(0, 5), 0)

    def test_rejects_non_positive_denominator(self):
        with self.assertRaises(ValueError):
            ceil_div(1, 0)


class FloorTests(unittest.TestCase):
    policy = make_policy()  # discount 0.25; apparel margin 0.30

    def test_discount_floor_binds(self):
        b = floor_breakdown(make_product(price=1000, cost=400), self.policy)  # margin 400/0.7 = 571.43
        self.assertEqual((b.margin, b.discount, b.effective), (572, 750, 750))

    def test_margin_floor_binds(self):
        b = floor_breakdown(make_product(price=1000, cost=600), self.policy)  # 600/0.7 = 857.14
        self.assertEqual((b.margin, b.discount, b.effective), (858, 750, 858))

    def test_exact_discount_floor_rounds_up(self):
        b = floor_breakdown(make_product(price=999, cost=1), self.policy)  # 999*0.75 = 749.25
        self.assertEqual(b.discount_exact, 750)

    def test_float_guard_raises_floor_when_float_sits_above_exact(self):
        # exact 21/0.7 = 30; float 21/(1-0.3) = 30.000000000000004, so the harness needs 31
        b = floor_breakdown(make_product(price=40, cost=21), self.policy)
        self.assertEqual((b.margin_exact, b.margin_float, b.margin), (30, 31, 31))
        self.assertEqual(floor_price(make_product(price=40, cost=21), self.policy), 31)

    def test_zero_discount_floor_equals_list(self):
        policy = make_policy(max_discount="0")
        self.assertEqual(floor_breakdown(make_product(price=1000, cost=1), policy).discount, 1000)

    def test_floor_uses_category_margin(self):
        policy = make_policy(max_discount="1")  # discount floor 0, so margin decides
        self.assertEqual(floor_price(make_product(category="apparel", cost=500), policy), 715)       # 500/0.70 = 714.29
        self.assertEqual(floor_price(make_product(category="electronics", cost=500), policy), 569)   # 500/0.88 = 568.18


class MoneyTests(unittest.TestCase):
    def test_line_and_basket_totals_are_integers(self):
        lines = [OfferLine("A", 2, 750), OfferLine("B", 1, 1999)]
        self.assertEqual(line_total(lines[0]), 1500)
        self.assertEqual(basket_total(lines), 3499)
        self.assertIsInstance(basket_total(lines), int)
        self.assertEqual(basket_total([]), 0)


if __name__ == "__main__":
    unittest.main()
