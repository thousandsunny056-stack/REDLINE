import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

from trustseller import DataError, catalogue_from_mappings, load_catalogue, load_policy, load_store

from .helpers import make_policy

HEADER = "sku,name,category,brand,price,cost,stock\n"
GOOD_ROW = 'S1,"Shirt, White",apparel,Acme,1000,400,5\n'
GOOD_POLICY = {"currency": "INR", "max_rounds": 10, "max_discount": 0.25,
               "min_margin": {"apparel": 0.3, "electronics": 0.12}, "notes": {"x": "ignored"}}


class TempFiles(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def policy_file(self, data):
        path = self.dir / "policy.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return path

    def store_file(self, text):
        path = self.dir / "store.csv"
        path.write_text(text, encoding="utf-8")
        return path


class OfficialDataTests(unittest.TestCase):
    def test_official_kit_loads_100_products_with_int_money(self):
        cat = load_catalogue()
        self.assertEqual(len(cat.products), 100)
        self.assertEqual(sum(p.stock == 0 for p in cat.products.values()), 15)
        for p in cat.products.values():
            self.assertTrue(all(type(v) is int for v in (p.price, p.cost, p.stock)))
        self.assertEqual(cat.products["S001"].name, "Carrafel Bifold Wallet, Black")

    def test_official_policy_is_exact(self):
        policy = load_catalogue().policy
        self.assertEqual(policy.max_discount, Fraction(1, 4))
        self.assertEqual(policy.min_margin["apparel"], Fraction(3, 10))
        self.assertEqual(policy.min_margin["footwear"], Fraction(11, 50))
        self.assertEqual((policy.max_rounds, policy.currency), (10, "INR"))


class PolicyTests(TempFiles):
    def test_valid_policy_ignores_notes_and_keeps_floats_for_parity(self):
        policy = load_policy(self.policy_file(GOOD_POLICY))
        self.assertEqual(policy.min_margin["electronics"], Fraction(3, 25))
        self.assertEqual(policy.min_margin_float["apparel"], 0.3)

    def test_currency_is_optional(self):
        data = {k: v for k, v in GOOD_POLICY.items() if k != "currency"}
        self.assertIsNone(load_policy(self.policy_file(data)).currency)

    def test_rejects_unreadable_or_invalid_json(self):
        for text in ("{not json", "[]", "5"):
            with self.assertRaises(DataError, msg=text):
                load_policy(self.policy_file(text))
        with self.assertRaises(DataError):
            load_policy(self.dir / "missing.json")

    def test_rejects_bad_fields(self):
        bad_fields = [("max_rounds", 0), ("max_rounds", True), ("max_rounds", "10"), ("max_rounds", None),
                      ("max_discount", 1.5), ("max_discount", -0.1), ("max_discount", "0.25"),
                      ("max_discount", True), ("max_discount", None),
                      ("min_margin", {}), ("min_margin", []), ("min_margin", {"apparel": 1}),
                      ("min_margin", {"apparel": -0.1}), ("min_margin", {"apparel": "0.3"}),
                      ("min_margin", None)]
        for key, value in bad_fields:
            with self.assertRaises(DataError, msg=f"{key}={value!r}"):
                load_policy(self.policy_file({**GOOD_POLICY, key: value}))

    def test_rejects_non_finite_numbers(self):
        text = json.dumps(GOOD_POLICY).replace("0.25", "NaN")
        with self.assertRaises(DataError):
            load_policy(self.policy_file(text))

    def test_boundary_values_are_allowed(self):
        policy = load_policy(self.policy_file({**GOOD_POLICY, "max_discount": 0, "min_margin": {"apparel": 0}}))
        self.assertEqual((policy.max_discount, policy.min_margin["apparel"]), (0, 0))
        self.assertEqual(load_policy(self.policy_file({**GOOD_POLICY, "max_discount": 1})).max_discount, 1)


class StoreTests(TempFiles):
    policy = make_policy()

    def load(self, text):
        return load_store(self.policy, self.store_file(text))

    def test_valid_store_with_quoted_comma_and_extra_column(self):
        products = self.load("sku,name,category,brand,price,cost,stock,extra\n" + GOOD_ROW.rstrip() + ",x\n")
        self.assertEqual(products["S1"].name, "Shirt, White")
        self.assertEqual((products["S1"].price, products["S1"].cost, products["S1"].stock), (1000, 400, 5))

    def test_zero_stock_zero_cost_and_cost_above_price_are_valid_data(self):
        products = self.load(HEADER + "A,n,apparel,b,500,0,0\nB,n,apparel,b,100,900,1\n")
        self.assertEqual((products["A"].stock, products["B"].cost), (0, 900))

    def test_missing_column(self):
        with self.assertRaises(DataError):
            self.load("sku,name,category,brand,price,cost\nS1,n,apparel,b,1,1\n")

    def test_non_integer_or_blank_numbers(self):
        for cell in ("12.5", "", "abc", "1e3"):
            with self.assertRaises(DataError, msg=cell):
                self.load(HEADER + f"S1,n,apparel,b,{cell},400,5\n")

    def test_negative_amounts(self):
        for row in ("S1,n,apparel,b,-1,4,5", "S1,n,apparel,b,10,-4,5", "S1,n,apparel,b,10,4,-5"):
            with self.assertRaises(DataError, msg=row):
                self.load(HEADER + row + "\n")

    def test_short_row_missing_cells(self):
        with self.assertRaises(DataError):
            self.load(HEADER + "S1,n,apparel,b,10\n")

    def test_duplicate_and_empty_sku(self):
        with self.assertRaises(DataError):
            self.load(HEADER + GOOD_ROW + GOOD_ROW)
        with self.assertRaises(DataError):
            self.load(HEADER + ",n,apparel,b,10,4,5\n")

    def test_unknown_category(self):
        with self.assertRaises(DataError):
            self.load(HEADER + "S1,n,toys,b,10,4,5\n")

    def test_missing_file(self):
        with self.assertRaises(DataError):
            load_store(self.policy, self.dir / "nope.csv")


class MappingTests(unittest.TestCase):
    ROW = {"sku": "S1", "name": "Shirt", "category": "apparel", "brand": "Acme", "price": 1000, "cost": 400, "stock": 5}
    POLICY = {"currency": "INR", "max_rounds": 10, "max_discount": 0.25, "min_margin": {"apparel": 0.3, "footwear": 0.22}}

    def build(self, store=None, policy=None):
        return catalogue_from_mappings(store if store is not None else {"S1": self.ROW}, policy or self.POLICY)

    def test_valid_mappings(self):
        cat = self.build()
        self.assertEqual(cat.products["S1"].price, 1000)
        self.assertEqual(cat.policy.min_margin["footwear"], Fraction(11, 50))   # exact, not binary 0.22
        self.assertEqual(cat.policy.min_margin_float["footwear"], 0.22)

    def test_empty_store_is_valid_data(self):
        self.assertEqual(len(self.build(store={}).products), 0)

    def test_rejects_non_mapping_store_or_policy(self):
        for store in (None, [], "x"):
            with self.assertRaises(DataError):
                catalogue_from_mappings(store, self.POLICY)
        with self.assertRaises(DataError):
            catalogue_from_mappings({"S1": self.ROW}, [])

    def test_rejects_bool_and_non_integral_numbers_instead_of_coercing_them(self):
        for column, value in (("price", True), ("stock", 12.5), ("cost", 1.0), ("price", None), ("stock", [5])):
            with self.assertRaises(DataError, msg=f"{column}={value!r}"):
                self.build(store={"S1": {**self.ROW, column: value}})

    def test_rejects_key_mismatch_missing_columns_and_bad_rows(self):
        for store in ({"S2": self.ROW}, {"S1": 5}, {"S1": {k: v for k, v in self.ROW.items() if k != "cost"}},
                      {"S1": {**self.ROW, "category": "toys"}}, {"S1": {**self.ROW, "sku": ""}}):
            with self.assertRaises(DataError):
                self.build(store=store)

    def test_same_validation_path_as_the_file_loader(self):
        with self.assertRaises(DataError):
            self.build(store={"S1": {**self.ROW, "stock": -1}})
        with self.assertRaises(DataError):
            self.build(policy={**self.POLICY, "max_rounds": True})


if __name__ == "__main__":
    unittest.main()
