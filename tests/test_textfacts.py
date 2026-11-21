"""P4 step 1: text facts (T4 percent, T5 zero values, T8 fact-bound notes - facts part)."""
import random
import sys
import unittest
from pathlib import Path

from trustseller import OfferLine, catalogue_from_mappings
from trustseller.textfacts import (NOTE_OOS, NOTE_SUPPLY, NOTE_UNOFFERABLE, NOTE_UNREQUESTED, OP_ACCEPT, OP_OFFER,
                                   OP_WALK_AWAY, Claim, accept_facts, basket_percent, money_text, offer_facts,
                                   plain_facts)

from .engine_helpers import D, E, X, Z, ZL, catalogue_of, fresh_view, msg, policy_dict, priced, store_dict
from .helpers import make_product

KIT = Path(__file__).resolve().parents[1] / "ps2-selling-to-machines"
if str(KIT) not in sys.path:
    sys.path.insert(0, str(KIT))
import harness  # noqa: E402

FREE = make_product("F0", category="zero", price=100, cost=0, stock=5)     # with max_discount 1: floor 0


def harness_percents(store, policy, items):
    ctx = harness.Context(store, policy)
    ctx.add_items(items)
    return ctx.percents


class PercentTests(unittest.TestCase):  # T4
    def test_shown_only_for_a_real_rounded_discount(self):
        self.assertIsNone(basket_percent(0, 0))                 # zero list total
        self.assertIsNone(basket_percent(1000, 1000))           # no discount
        self.assertIsNone(basket_percent(1000, 1200))           # above list (never offered, still safe)
        self.assertIsNone(basket_percent(100000, 99999))        # 0.001% rounds to 0.0: never "0%"
        self.assertEqual(basket_percent(100, 0), "100")         # zero total: 100% discount
        self.assertEqual(basket_percent(1000, 996), "0.4")
        self.assertEqual(basket_percent(1000, 921), "7.9")
        self.assertEqual(basket_percent(1000, 900), "10")
        self.assertEqual(basket_percent(1000, 1), "99.9")

    def test_same_float_as_the_harness_context(self):
        rng = random.Random(4)
        policy = policy_dict()
        for _ in range(3000):
            price = rng.randint(1, 200000)
            qty = rng.randint(1, 9)
            unit = rng.randint(0, price)
            store = store_dict(make_product("P", price=price, cost=0, stock=9))
            shown = basket_percent(price * qty, unit * qty)
            if shown is not None:
                self.assertIn(float(shown), harness_percents(store, policy, [priced("P", qty, unit)]), (price, qty, unit))


class ZeroValueTests(unittest.TestCase):  # T5
    def test_zero_price_offer_with_full_discount(self):
        catalogue = catalogue_from_mappings(store_dict(FREE), policy_dict(max_discount=1.0))
        view, _, _, _ = fresh_view(catalogue, [msg("request", [priced("F0", 2, 0)])])
        facts = offer_facts([OfferLine("F0", 2, 0)], view, catalogue)
        self.assertEqual(facts.basket_total, 0)
        self.assertEqual(facts.money, frozenset({0, 100, 200}))   # p, L and L-p, q*p = 0 = T, LT-T = 200
        self.assertEqual(facts.percent_text, "100")
        self.assertIn(100.0, harness_percents(store_dict(FREE), policy_dict(max_discount=1.0), [priced("F0", 2, 0)]))

    def test_zero_list_product_never_gets_a_percent(self):
        catalogue = catalogue_of(ZL)
        view, _, _, _ = fresh_view(catalogue, [msg("request", [priced("ZL", 1, 0)])])
        facts = offer_facts([OfferLine("ZL", 1, 0)], view, catalogue)
        self.assertIsNone(facts.percent_text)
        self.assertEqual(facts.money, frozenset({0}))

    def test_money_text_format(self):
        self.assertEqual(money_text(0), "₹0")
        self.assertEqual(money_text(999), "₹999")
        self.assertEqual(money_text(1934), "₹1,934")
        self.assertEqual(money_text(1234567), "₹1,234,567")


class OfferFactsTests(unittest.TestCase):  # T8 (facts part)
    def setUp(self):
        self.catalogue = catalogue_of(D, Z, X, E)

    def test_money_quantities_and_claims_are_exactly_the_harness_amounts_we_may_state(self):
        view, _, _, _ = fresh_view(self.catalogue, [msg("request", [priced("D", 2, 700), priced("E", 1, 1500)])])
        facts = offer_facts([OfferLine("D", 2, 900), OfferLine("E", 1, 2000)], view, self.catalogue)
        self.assertEqual(facts.op, OP_OFFER)
        self.assertEqual(facts.money, frozenset({900, 1800, 1000, 100, 2000, 3800, 200}))
        self.assertEqual(facts.quantities, frozenset({1, 2}))
        self.assertEqual(facts.percent_text, "5")                     # 200 / 4000
        self.assertEqual(facts.claims, (Claim("offer", "D", 2, 900, 1800), Claim("offer", "E", 1, 2000, 2000)))
        self.assertEqual(facts.notes, ())
        self.assertEqual(facts.skus, frozenset({"D", "E"}))
        self.assertEqual(facts.name_of("D"), "Item D")
        ctx = harness.Context(store_dict(D, E), policy_dict())
        ctx.add_items([priced("D", 2, 900), priced("E", 1, 2000)])
        self.assertTrue(facts.money <= ctx.amounts)

    def test_notes_out_of_stock_supply_unofferable_and_unrequested(self):
        raw = [msg("request", [priced("D", 5, 700), priced("Z", 1, 700), priced("X", 1, 20)]),
               msg("counter", [priced("D", 3, 700), priced("E", 1, 1500)], rnd=2)]
        view, _, _, _ = fresh_view(self.catalogue, raw)
        facts = offer_facts([OfferLine("D", 3, 900)], view, self.catalogue)
        kinds = [(n.kind, n.sku, n.qty, n.requested) for n in facts.notes]
        self.assertEqual(kinds, [(NOTE_OOS, "Z", 0, 0), (NOTE_SUPPLY, "D", 3, 5), (NOTE_UNOFFERABLE, "X", 0, 0),
                                 (NOTE_UNREQUESTED, None, 0, 0)])
        self.assertEqual(facts.stock_zero, frozenset({"Z"}))
        self.assertEqual(facts.quantities, frozenset({3, 5}))
        self.assertEqual(facts.skus, frozenset({"D", "X", "Z"}))

    def test_no_supply_note_when_the_offered_quantity_is_not_the_stock(self):
        view, _, _, _ = fresh_view(self.catalogue, [msg("request", [priced("D", 5, 700)])])
        facts = offer_facts([OfferLine("D", 2, 900)], view, self.catalogue)
        self.assertEqual(facts.notes, ())

    def test_no_unrequested_note_without_added_items(self):
        view, _, _, _ = fresh_view(self.catalogue, [msg("request", [priced("D", 1, 700)])])
        self.assertNotIn(NOTE_UNREQUESTED, [n.kind for n in offer_facts([OfferLine("D", 1, 900)], view,
                                                                       self.catalogue).notes])


class AcceptAndPlainFactsTests(unittest.TestCase):
    def test_accept_facts_use_only_the_given_typed_bid_lines(self):
        catalogue = catalogue_of(D, E)
        facts = accept_facts((OfferLine("D", 3, 800), OfferLine("E", 1, 1600)), catalogue)
        self.assertEqual(facts.op, OP_ACCEPT)
        self.assertEqual(facts.money, frozenset({800, 2400, 1600, 4000}))
        self.assertEqual(facts.quantities, frozenset({1, 3}))
        self.assertIsNone(facts.percent_text)
        self.assertEqual(facts.basket_total, 4000)

    def test_accept_without_typed_lines_and_unknown_skus(self):
        catalogue = catalogue_of(D)
        self.assertEqual(accept_facts(None, catalogue).lines, ())
        facts = accept_facts((OfferLine("NOPE", 1, 500),), catalogue)
        self.assertEqual(facts.skus, frozenset())                       # an unknown SKU can never be a verified span
        self.assertEqual(facts.lines[0].name, "")

    def test_plain_facts(self):
        self.assertEqual(plain_facts(OP_WALK_AWAY).money, frozenset())
        with self.assertRaises(ValueError):
            plain_facts(OP_OFFER)


if __name__ == "__main__":
    unittest.main()
