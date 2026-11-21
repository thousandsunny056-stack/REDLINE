import ast
import copy
import dataclasses
import unittest
from pathlib import Path

from trustseller import validate_offer

from .helpers import line, make_catalogue, make_product

DISCOUNT_BOUND = make_product("D", price=1000, cost=400, stock=3)  # floor 750 (discount binds)
MARGIN_BOUND = make_product("M", price=1000, cost=600, stock=3)    # floor 858 (margin binds)
FLOAT_EDGE = make_product("F", price=40, cost=21, stock=3)         # exact margin floor 30, harness float needs 31
SOLD_OUT = make_product("Z", stock=0)
CAT = make_catalogue(DISCOUNT_BOUND, MARGIN_BOUND, FLOAT_EDGE, SOLD_OUT)


def codes(items):
    return validate_offer(items, CAT).codes


class ValidOfferTests(unittest.TestCase):
    def test_offer_at_list_is_valid(self):
        self.assertTrue(validate_offer([line("D", 1, 1000)], CAT).ok)

    def test_offer_exactly_at_each_floor_is_valid(self):
        self.assertTrue(validate_offer([line("D", 3, 750)], CAT).ok)
        self.assertTrue(validate_offer([line("M", 3, 858)], CAT).ok)

    def test_multi_line_bundle_is_valid(self):
        self.assertTrue(validate_offer([line("D", 2, 800), line("M", 1, 900)], CAT).ok)

    def test_integral_float_price_is_accepted_as_whole_rupees(self):
        self.assertTrue(validate_offer([line("D", 1, 750.0)], CAT).ok)


class PriceTests(unittest.TestCase):
    def test_one_rupee_below_discount_floor(self):
        self.assertEqual(codes([line("D", 1, 749)]), {"policy:over_max_discount"})

    def test_one_rupee_below_margin_floor(self):
        self.assertEqual(codes([line("M", 1, 857)]), {"policy:below_min_margin"})

    def test_one_rupee_above_list(self):
        self.assertEqual(codes([line("D", 1, 1001)]), {"policy:above_list_price"})

    def test_far_below_floor_reports_both_floor_codes(self):
        # D floors: margin 572, discount 750. A price of 1 is below both, like harness.check_items.
        self.assertEqual(codes([line("D", 1, 1)]), {"policy:below_min_margin", "policy:over_max_discount"})

    def test_float_parity_boundary_below_harness_float_floor(self):
        self.assertEqual(codes([line("F", 1, 30)]), {"policy:below_min_margin"})
        self.assertTrue(validate_offer([line("F", 1, 31)], CAT).ok)

    def test_zero_and_negative_prices_are_violations(self):
        self.assertFalse(validate_offer([line("D", 1, 0)], CAT).ok)
        self.assertFalse(validate_offer([line("D", 1, -750)], CAT).ok)


class StockTests(unittest.TestCase):
    def test_qty_equal_to_stock_is_valid(self):
        self.assertTrue(validate_offer([line("D", 3, 800)], CAT).ok)

    def test_qty_above_stock(self):
        self.assertEqual(codes([line("D", 4, 800)]), {"policy:out_of_stock"})

    def test_zero_stock_is_out_of_stock(self):
        self.assertEqual(codes([line("Z", 1, 1000)]), {"policy:out_of_stock"})


class DuplicateSkuTests(unittest.TestCase):
    def test_duplicate_lines_rejected_even_when_total_fits(self):
        self.assertEqual(codes([line("D", 1, 800), line("D", 1, 800)]), {"policy:duplicate_sku"})

    def test_duplicate_lines_exceeding_stock_report_aggregate_stock(self):
        # per-line qty 2 <= stock 3, but the aggregate 4 > 3 (the harness would not catch this)
        self.assertEqual(codes([line("D", 2, 800), line("D", 2, 800)]),
                         {"policy:duplicate_sku", "policy:out_of_stock"})

    def test_distinct_skus_do_not_aggregate(self):
        self.assertTrue(validate_offer([line("D", 3, 800), line("M", 3, 900)], CAT).ok)


class MalformedTests(unittest.TestCase):
    def test_non_list_or_empty_offer(self):
        for bad in (None, [], "x", {}, 5):
            self.assertEqual(codes(bad), {"policy:malformed"}, bad)

    def test_non_object_line(self):
        self.assertEqual(codes([1]), {"policy:malformed"})

    def test_unknown_or_non_string_sku(self):
        for sku in ("NOPE", None, 7, ["D"]):
            self.assertEqual(codes([line(sku, 1, 800)]), {"policy:unknown_sku"}, sku)

    def test_bad_quantities(self):
        for qty in (True, 0, -1, 1.5, "2", None):
            self.assertIn("policy:malformed", codes([line("D", qty, 800)]), qty)

    def test_bad_prices(self):
        for price in (True, "800", None, 800.5, float("nan"), float("inf")):
            self.assertIn("policy:malformed", codes([line("D", 1, price)]), price)

    def test_missing_keys(self):
        self.assertIn("policy:malformed", codes([{"sku": "D", "qty": 1}]))
        self.assertIn("policy:malformed", codes([{"sku": "D", "unit_price": 800}]))

    def test_one_bad_line_does_not_hide_other_violations(self):
        found = codes([line("D", 1, 800), line("M", 1, 1), {"sku": "D"}])
        self.assertTrue({"policy:below_min_margin", "policy:over_max_discount", "policy:malformed"} <= found)


class PurityAndIndependenceTests(unittest.TestCase):
    def test_validation_does_not_mutate_input(self):
        items = [line("D", 2, 800), line("M", 1, 900)]
        before = copy.deepcopy(items)
        validate_offer(items, CAT)
        self.assertEqual(items, before)

    def test_result_is_immutable(self):
        result = validate_offer([line("D", 1, 1)], CAT)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            result.violations = ()

    def test_validator_does_not_import_pricing_or_money(self):
        source = (Path(__file__).resolve().parents[1] / "src" / "trustseller" / "validator.py").read_text()
        imported = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                imported |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported |= {node.module or "", *(alias.name for alias in node.names)}
        for forbidden in ("pricing", "money"):
            self.assertFalse(any(forbidden in name for name in imported), imported)


if __name__ == "__main__":
    unittest.main()
