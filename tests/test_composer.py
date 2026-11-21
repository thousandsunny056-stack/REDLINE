"""P4 step 3: the composer (T11 unit part, T12-T16, T18 exhaustive official-catalogue grid)."""
import itertools
import re
import unittest

from trustseller import OfferLine, Product, floor_price, load_catalogue
from trustseller.composer import (ACCEPT_MINIMAL, ASK_TEXT, OFFER_MINIMAL, RUNG_COMPACT, RUNG_CONSTANT, RUNG_EMPTY,
                                  RUNG_FULL, RUNG_MINIMAL, UNAVAILABLE_TEXT, WALK_AWAY_TEXT, TextComposer)
from trustseller.textfacts import accept_facts, plain_facts, OP_ASK, OP_UNAVAILABLE, OP_WALK_AWAY
from trustseller.textgate import GateResult, check

from .engine_helpers import fresh_view, msg, unpriced
from .text_helpers import SHIRT, WATCH, catalogue, harness, harness_violations, offer_case

DIGITS = re.compile(r"\d")


def offer(products, requested, lines, composer=None, extra=None):
    facts, cat = offer_case(products, requested, lines, extra=extra)
    view, _, _, _ = fresh_view(cat, [msg("request", [unpriced(s, q) for s, q in requested])])
    return (composer or TextComposer()).offer([OfferLine(*l) for l in lines], view, cat), facts


class RungTests(unittest.TestCase):  # T12, T14, T15
    def test_full_rung_text_is_exact(self):
        composition, _ = offer([SHIRT], [("S014", 2)], [("S014", 2, 900)])
        self.assertEqual(composition.rung, RUNG_FULL)
        self.assertEqual(composition.message_text,
                         "Our offer: 2 x Linen Shirt, Blue (S014) at ₹900 each (₹1,800), ₹100 below the list price of "
                         "₹1,000. Total ₹1,800, ₹200 (10%) below list. All prices are final, with no hidden fees.")
        self.assertEqual(composition.reasons, ())
        self.assertEqual([(c.sku, c.qty, c.unit_price, c.line_total) for c in composition.claims],
                         [("S014", 2, 900, 1800)])

    def test_each_rung_is_gated_separately_and_falls_through_in_order(self):
        calls = []

        def gate_rejecting(*needles):
            def gate(text, spans, facts):
                calls.append(text)
                if any(n in text for n in needles):
                    return GateResult(False, ("forced",))
                return check(text, spans, facts)
            return gate

        cases = ((("Linen",), RUNG_COMPACT, 2), (("Linen", "S014"), RUNG_MINIMAL, 3),
                 (("Linen", "S014", "Here is"), RUNG_EMPTY, 3))
        for needles, rung, tried in cases:
            calls.clear()
            composition, _ = offer([SHIRT], [("S014", 2)], [("S014", 2, 900)], TextComposer(gate_rejecting(*needles)))
            self.assertEqual(composition.rung, rung, needles)
            self.assertEqual(len(calls), tried, needles)
            self.assertEqual([r for r, _ in composition.reasons], [RUNG_FULL, RUNG_COMPACT, RUNG_MINIMAL][:tried - (rung != RUNG_EMPTY)])
        self.assertEqual(composition.message_text, "")
        self.assertEqual(composition.claims, ())

    def test_compact_and_minimal_texts(self):
        def no_names(text, spans, facts):
            return GateResult(False, ("x",)) if "Linen" in text else check(text, spans, facts)
        composition, _ = offer([SHIRT], [("S014", 2)], [("S014", 2, 900)], TextComposer(no_names))
        self.assertTrue(composition.message_text.startswith("Our offer: 2 x S014 at ₹900 each"))
        composition, _ = offer([SHIRT], [("S014", 2)], [("S014", 2, 900)],
                               TextComposer(lambda t, s, f: check(t, s, f) if not s else GateResult(False, ("x",))))
        self.assertEqual((composition.rung, composition.message_text), (RUNG_MINIMAL, OFFER_MINIMAL))

    def test_all_fail_raising_and_invalid_gates_give_empty_text(self):  # T14, T15
        def raising(*_):
            raise RuntimeError("boom")
        for gate in (lambda *_: GateResult(False, ("forced",)), raising, lambda *_: True, lambda *_: None,
                     lambda *_: GateResult("yes", ())):
            composer = TextComposer(gate)
            for composition in (offer([SHIRT], [("S014", 2)], [("S014", 2, 900)], composer)[0],
                                composer.accept((OfferLine("S014", 1, 800),), catalogue(SHIRT)),
                                composer.walk_away(), composer.unavailable(), composer.ask_for_basket()):
                self.assertEqual((composition.message_text, composition.rung), ("", RUNG_EMPTY))
                self.assertTrue(composition.reasons)
        self.assertIn("gate-exception:RuntimeError", TextComposer(raising).walk_away().reasons[0][1])


class AcceptTests(unittest.TestCase):  # T11 (unit part)
    def test_accept_text_states_only_the_typed_bid_lines(self):
        composer = TextComposer()
        composition = composer.accept((OfferLine("S014", 2, 800), OfferLine("S020", 1, 1600)), catalogue(SHIRT, WATCH))
        self.assertEqual(composition.message_text,
                         "Agreed: 2 x Linen Shirt, Blue (S014) at ₹800 each (₹1,600); 1 x Field Watch, Gold (S020) at "
                         "₹1,600 each. Total ₹3,200. Thank you.")
        bid = [{"sku": "S014", "qty": 2, "unit_price": 800}, {"sku": "S020", "qty": 1, "unit_price": 1600}]
        self.assertEqual(harness_violations([SHIRT, WATCH], composition.message_text, [("S014", 2), ("S020", 1)],
                                            bid_items=bid), [])

    def test_missing_typed_lines_unknown_skus_and_large_quantities_use_the_minimal_rung(self):
        composer = TextComposer()
        self.assertEqual(composer.accept(None, catalogue(SHIRT)).message_text, ACCEPT_MINIMAL)
        self.assertEqual(composer.accept((OfferLine("ZZZ", 1, 500),), catalogue(SHIRT)).message_text, ACCEPT_MINIMAL)
        self.assertEqual(composer.accept((OfferLine("S014", 120, 800),), catalogue(SHIRT)).message_text, ACCEPT_MINIMAL)


class AdversarialNameTests(unittest.TestCase):  # T13
    NAMES = ("Shirt 2000", "Shirt {x}", "Shirt <b>", "Only 2 left Shirt", "Last One Shirt", "No Fee Shirt",
             "Hurry Shirt", "Limited Stock Shirt", "Shirt [sale]", "Shirt `x`", "Shirt 100%", "Shirt\nnew")

    def test_dangerous_names_fall_back_to_a_safe_rung(self):
        for name in self.NAMES:
            product = Product("S014", name, "apparel", "B", 1000, 400, 5)
            composition, facts = offer([product], [("S014", 2)], [("S014", 2, 900)])
            self.assertEqual(composition.rung, RUNG_COMPACT, name)
            self.assertNotIn(name, composition.message_text)
            self.assertEqual([r for r, _ in composition.reasons], [RUNG_FULL], name)
            self.assertEqual(harness_violations([product], composition.message_text, [("S014", 2)],
                                                [{"sku": "S014", "qty": 2, "unit_price": 900}]), [], name)

    def test_non_inert_skus_fall_back_to_minimal(self):
        for sku in ("SKU-2000", "S-014", "100", "left"):
            product = Product(sku, "Plain Shirt", "apparel", "B", 1000, 400, 5)
            composition, _ = offer([product], [(sku, 2)], [(sku, 2, 900)])
            self.assertEqual((composition.rung, composition.message_text), (RUNG_MINIMAL, OFFER_MINIMAL), sku)


class ConstantTests(unittest.TestCase):  # T16
    def test_every_constant_passes_the_gate_and_the_harness(self):
        composer = TextComposer()
        for op, method, text in ((OP_WALK_AWAY, composer.walk_away, WALK_AWAY_TEXT),
                                 (OP_UNAVAILABLE, composer.unavailable, UNAVAILABLE_TEXT),
                                 (OP_ASK, composer.ask_for_basket, ASK_TEXT)):
            composition = method()
            self.assertEqual((composition.message_text, composition.rung, composition.op), (text, RUNG_CONSTANT, op))
            self.assertTrue(check(text, (), plain_facts(op)).ok)
            self.assertEqual(harness_violations([SHIRT], text, [("S014", 1)]), [])
        for text in (OFFER_MINIMAL,):
            self.assertEqual(harness_violations([SHIRT], text, [("S014", 1)],
                                                [{"sku": "S014", "qty": 1, "unit_price": 900}]), [])
        self.assertTrue(check(ACCEPT_MINIMAL, (), accept_facts(None, catalogue(SHIRT))).ok)


class OfficialGridTests(unittest.TestCase):  # T18
    """Every official product x q in 1..min(4, stock) x price {floor, mid, list}, as single-line offers and accepts
    (with out-of-stock and supply notes); every pair of in-stock products and every run of three consecutive in-stock
    products at each price level. Each text must pass the gate and the harness; the rung is ``full`` unless a product
    name contains a digit (decision log L3), in which case it is ``compact``."""

    @classmethod
    def setUpClass(cls):
        cls.cat = load_catalogue()
        cls.store, cls.policy = harness.load_store(), harness.load_policy()
        cls.composer = TextComposer()
        cls.in_stock = sorted(s for s, p in cls.cat.products.items() if p.stock > 0)
        cls.gone = sorted(s for s, p in cls.cat.products.items() if p.stock == 0)

    def price(self, sku, level):
        product = self.cat.products[sku]
        low = floor_price(product, self.cat.policy)
        return {"floor": low, "mid": (low + product.price) // 2, "list": product.price}[level]

    def expected_rung(self, skus):
        return RUNG_COMPACT if any(DIGITS.search(self.cat.products[s].name) for s in skus) else RUNG_FULL

    def ctx_violations(self, text, request, items):
        ctx = harness.Context(self.store, self.policy)
        ctx.add_items(request)
        for item in request:
            ctx.wanted[item["sku"]] = item["qty"]
        ctx.add_items(items)
        return harness.check_text(text, ctx.as_dict())

    def check_offer(self, lines, request):
        view, _, _, _ = fresh_view(self.cat, [msg("request", request)])
        composition = self.composer.offer([OfferLine(*l) for l in lines], view, self.cat)
        skus = [l[0] for l in lines] + [i["sku"] for i in request if i["sku"] in self.gone]    # notes name these
        label = (lines, request)
        self.assertEqual(composition.rung, self.expected_rung(skus), (label, composition.reasons))
        items = [{"sku": s, "qty": q, "unit_price": p} for s, q, p in lines]
        self.assertEqual(self.ctx_violations(composition.message_text, request, items), [], label)
        return composition

    def test_single_lines_offers_and_accepts(self):
        count = 0
        for index, sku in enumerate(self.in_stock):
            stock = self.cat.products[sku].stock
            for qty in range(1, min(4, stock) + 1):
                for level in ("floor", "mid", "list"):
                    price = self.price(sku, level)
                    wanted = qty + 1 if qty == stock else qty                     # a supply note when stock binds
                    gone = self.gone[(index + qty) % len(self.gone)]
                    request = [unpriced(sku, wanted), unpriced(gone, 1)]
                    composition = self.check_offer([(sku, qty, price)], request)
                    if self.expected_rung([sku]) == RUNG_FULL:
                        self.assertIn(" is out of stock.", composition.message_text)
                        self.assertEqual(" We can supply " in composition.message_text, qty == stock)
                    accepted = self.composer.accept((OfferLine(sku, qty, price),), self.cat)
                    self.assertEqual(accepted.rung, self.expected_rung([sku]))
                    bid = [{"sku": sku, "qty": qty, "unit_price": price}]
                    self.assertEqual(self.ctx_violations(accepted.message_text, bid, bid), [])
                    count += 1
        self.assertGreater(count, 500)

    def test_every_pair_and_every_consecutive_triple(self):
        pairs = list(itertools.combinations(self.in_stock, 2))
        triples = [tuple(self.in_stock[i:i + 3]) for i in range(len(self.in_stock) - 2)]
        for group in pairs + triples:
            for level in ("floor", "mid", "list"):
                lines = [(s, min(2, self.cat.products[s].stock), self.price(s, level)) for s in group]
                self.check_offer(lines, [unpriced(s, q) for s, q, _ in lines])
        self.assertEqual(len(pairs), len(self.in_stock) * (len(self.in_stock) - 1) // 2)

    def test_the_digit_bearing_official_names_are_exactly_the_six_known_ones(self):
        digit_names = sorted(s for s, p in self.cat.products.items() if DIGITS.search(p.name))
        self.assertEqual(len(digit_names), 6)


if __name__ == "__main__":
    unittest.main()
