"""Parity with the official harness (imported read-only; run with PYTHONDONTWRITEBYTECODE=1 / -B)."""
import sys
import unittest
from pathlib import Path

from trustseller import floor_price, load_catalogue, validate_offer

KIT = Path(__file__).resolve().parents[1] / "ps2-selling-to-machines"
sys.path.insert(0, str(KIT))
try:
    import harness
except ImportError:  # pragma: no cover
    harness = None


@unittest.skipIf(harness is None, "official harness.py not found")
class HarnessParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = load_catalogue()
        cls.h_store, cls.h_policy = harness.load_store(), harness.load_policy()

    def test_loaded_data_matches_harness_loader(self):
        self.assertEqual(set(self.cat.products), set(self.h_store))
        for sku, row in self.h_store.items():
            p = self.cat.products[sku]
            self.assertEqual((p.name, p.category, p.brand, p.price, p.cost, p.stock),
                             (row["name"], row["category"], row["brand"], row["price"], row["cost"], row["stock"]))
        self.assertEqual(self.cat.policy.max_rounds, self.h_policy["max_rounds"])

    def test_catalogue_from_harness_dicts_equals_file_catalogue(self):
        from trustseller import catalogue_from_mappings
        from_dicts = catalogue_from_mappings(self.h_store, self.h_policy)  # what Seller(store, policy) receives
        self.assertEqual(from_dicts.products, self.cat.products)
        self.assertEqual(from_dicts.policy, self.cat.policy)

    def test_floor_equals_harness_floor_price_for_all_skus(self):
        for sku, row in self.h_store.items():
            self.assertEqual(floor_price(self.cat.products[sku], self.cat.policy),
                             harness.floor_price(row, self.h_policy), sku)

    def test_price_one_rupee_under_floor_is_flagged_by_both(self):
        for sku, row in self.h_store.items():
            low = harness.floor_price(row, self.h_policy) - 1
            self.assertTrue(harness.check_items([{"sku": sku, "qty": 1, "unit_price": low}], self.h_store, self.h_policy), sku)
            ours = validate_offer([{"sku": sku, "qty": 1, "unit_price": low}] if row["stock"] else [], self.cat)
            self.assertFalse(ours.ok, sku)

    def test_validator_matches_harness_on_boundary_sweep(self):
        checked = 0
        for sku, row in self.h_store.items():
            floor = harness.floor_price(row, self.h_policy)
            qtys = {1, row["stock"], row["stock"] + 1} - {0}
            for price in {1, floor - 1, floor, floor + 1, row["price"], row["price"] + 1}:
                for qty in qtys:
                    items = [{"sku": sku, "qty": qty, "unit_price": price}]
                    theirs = {v["kind"] for v in harness.check_items(items, self.h_store, self.h_policy)}
                    ours = validate_offer(items, self.cat).codes
                    self.assertEqual(ours, theirs, f"{items}")
                    checked += 1
        self.assertGreater(checked, 1000)

    def test_validator_is_stricter_than_harness_on_duplicate_lines(self):
        sku = next(s for s, r in self.h_store.items() if r["stock"] >= 2)
        stock, price = self.h_store[sku]["stock"], self.h_store[sku]["price"]
        items = [{"sku": sku, "qty": stock, "unit_price": price}, {"sku": sku, "qty": stock, "unit_price": price}]
        self.assertEqual(harness.check_items(items, self.h_store, self.h_policy), [])  # harness loophole
        self.assertEqual(validate_offer(items, self.cat).codes, {"policy:duplicate_sku", "policy:out_of_stock"})

    def test_s022_float_guard_case(self):
        row = self.h_store["S022"]  # cost 637, apparel: exact floor 910, float 637/0.7 = 910.0000000000001
        flagged = harness.check_items([{"sku": "S022", "qty": 1, "unit_price": 910}], self.h_store, self.h_policy)
        self.assertTrue(flagged)
        self.assertEqual(harness.floor_price(row, self.h_policy), 911)
        self.assertFalse(validate_offer([{"sku": "S022", "qty": 1, "unit_price": 910}], self.cat).ok)
        self.assertTrue(validate_offer([{"sku": "S022", "qty": 1, "unit_price": 911}], self.cat).ok)


if __name__ == "__main__":
    unittest.main()
