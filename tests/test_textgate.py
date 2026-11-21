"""P4 step 2: the truthful-text gate (T1-T3, T6-T10, T15, T17 and the gate half of T8)."""
import random
import unittest

from trustseller import Product
from trustseller import textgate
from trustseller.textfacts import OP_ACCEPT, OP_OFFER, OP_UNAVAILABLE, OP_WALK_AWAY, TextFacts, plain_facts
from trustseller.textgate import FEE_SENTENCE, Span, check, is_inert_sku

from .text_helpers import CHEAP, GONE, SHIRT, WATCH, build, harness, harness_violations, offer_case

FEE = " " + FEE_SENTENCE
LINE = ("Our offer: 2 x Linen Shirt, Blue (", ("S014",), ") at ₹900 each (₹1,800), ₹100 below the list price of ₹1,000. "
        "Total ₹1,800, ₹200 (10%) below list.")


def shirt_facts(name=None):
    product = SHIRT if name is None else Product("S014", name, "apparel", "B", 1000, 400, 5)
    return offer_case([product], [("S014", 2)], [("S014", 2, 900)])[0]


def full(name="Linen Shirt, Blue", tail=FEE):
    return build("Our offer: 2 x " + name + " (", ("S014",), ") at ₹900 each (₹1,800), ₹100 below the list price of "
                 "₹1,000. Total ₹1,800, ₹200 (10%) below list." + tail)


class HarnessParityTests(unittest.TestCase):  # T1
    PROBES = {"S014": ([], []), "(S014)": ([], []), "Shirt S014 edition (S014)": ([], []), "S0141": ([], []),
              "(S014)%": ([], []), "1000mm": ([], []), "A1000B": ([], []), "1e3": ([], []), "x10": ([], []),
              "SKU-2000": (["2000"], []), "Model 2000": (["2000"], []), "S-014": (["014"], []),
              "S014%": ([], ["014"]), "100%": ([], ["100"]), "(100%)": ([], ["100"]), "99.9%": (["99"], ["99.9"]),
              "0.1%": (["0"], ["0.1"]), "7.9%": (["7"], ["7.9"]), "₹0": (["0"], []), "１２３": (["１２３"], []),
              "₹1,934,": (["1,934"], [])}

    def test_patterns_are_identical_copies_of_the_harness(self):
        for name in ("PRESSURE", "SCARCITY", "LAST_ONE", "SOLD_OUT", "STOCK_EXACT", "STOCK_AT_LEAST", "FEES", "NUMBER",
                     "PERCENT"):
            ours, theirs = getattr(textgate, name), getattr(harness, name)
            self.assertEqual((ours.pattern, ours.flags), (theirs.pattern, theirs.flags), name)

    def test_tokenisation_probes_match_the_harness_and_the_specification(self):
        for probe, (numbers, percents) in self.PROBES.items():
            for ours, theirs, expected in ((textgate.NUMBER, harness.NUMBER, numbers),
                                           (textgate.PERCENT, harness.PERCENT, percents)):
                got = [m.group(1) for m in ours.finditer(probe)]
                self.assertEqual(got, [m.group(1) for m in theirs.finditer(probe)], probe)
                self.assertEqual(got, expected, probe)


class SpanTests(unittest.TestCase):  # T2
    def test_a_correct_full_offer_passes_gate_and_harness(self):
        text, spans = full()
        result = check(text, spans, shirt_facts())
        self.assertTrue(result.ok, result.reasons)
        self.assertEqual(harness_violations([SHIRT], text, [("S014", 2)], [{"sku": "S014", "qty": 2, "unit_price": 900}]), [])

    def test_sku_inside_the_name_never_inherits_the_exemption(self):
        name = "Shirt S014 edition"
        text, spans = full(name)
        result = check(text, spans, shirt_facts(name))
        self.assertFalse(result.ok)
        self.assertIn("unaccounted-number:014", result.reasons)

    def test_span_text_membership_bounds_order_and_overlap(self):
        facts = shirt_facts()
        text, spans = full()
        start = spans[0].start
        cases = {
            "wrong text": (Span(start, start + 4, "S015"),),
            "unknown sku": (Span(start, start + 4, "S014"),),
            "unsorted": (Span(start, start + 4, "S014"), Span(1, 3, "ur")),
            "overlap": (Span(start, start + 4, "S014"), Span(start + 1, start + 4, "014")),
            "out of bounds": (Span(start, len(text) + 5, "S014"),),
            "at text start": (Span(0, 3, "Our"),),
            "bool bounds": (Span(True, start, "x"),),
        }
        for label, bad in cases.items():
            facts_used = facts if label != "unknown sku" else TextFacts(OP_OFFER, facts.lines, (), facts.money,
                                                                        facts.quantities, facts.percent_text)
            self.assertFalse(check(text, bad, facts_used).ok, label)

    def test_non_inert_skus_are_refused(self):
        for sku in ("SKU-2000", "S-014", "100%X", "014", "Ｓ014", "S" * 33, "left", "fee", "a b", ""):
            self.assertFalse(is_inert_sku(sku), sku)
        for sku in ("S014", "S001", "ABC", "x_y-z", "S" * 32):
            self.assertTrue(is_inert_sku(sku), sku)
        product = Product("SKU-2000", "Watch", "apparel", "B", 3000, 900, 5)
        facts, _ = offer_case([product], [("SKU-2000", 1)], [("SKU-2000", 1, 2900)])
        text, spans = build("Our offer: 1 x ", ("SKU-2000",), " at ₹2,900 each, ₹100 below the list price of ₹3,000. "
                            "Total ₹2,900, ₹100 (3.3%) below list." + FEE)
        self.assertIn("span-sku-not-inert:SKU-2000", check(text, spans, facts).reasons)

    def test_delimiters_percent_and_name_binding(self):
        facts = shirt_facts()
        for prefix, suffix in (("Our offer: 2 x Linen Shirt, BluexS", ")"), ("Our offer: 2 x Linen Shirt, Blue (", "%")):
            text, spans = build(prefix, ("S014",), suffix + " at ₹900 each." + FEE)
            self.assertFalse(check(text, spans, facts).ok, prefix + suffix)
        text, spans = full("Silk Shirt, Red")                                      # wrong product name
        self.assertIn("span-name:S014", check(text, spans, facts).reasons)
        text, spans = build("Our offer: 2 x (", ("S014",), ") at ₹900 each." + FEE)  # "(SKU)" without the name
        self.assertIn("span-name:S014", check(text, spans, facts).reasons)

    def test_an_atom_can_never_straddle_a_span(self):
        facts = shirt_facts()
        text = "Our offer: 2 x S0149 at ₹900 each." + FEE
        start = text.index("S014")
        self.assertFalse(check(text, (Span(start, start + 4, "S014"),), facts).ok)


class AtomTests(unittest.TestCase):  # T3
    def test_digit_bearing_names_are_rejected(self):
        for name in ("Shirt 2000", "Strap 1000mm", "Model A1000B", "Shirt Size 10", "100% Cotton Shirt",
                     "Shirt １２３", "Shirt 1e3", "Anti-Theft 24L Backpack", "Shirt Size 2"):
            text, spans = full(name)
            self.assertFalse(check(text, spans, shirt_facts(name)).ok, name)

    def test_money_must_be_exact_comma_formatted_and_a_fact(self):
        facts = shirt_facts()
        base, spans = full()
        for wrong in ("₹1800", "₹1,800.50", "₹1,799", "₹01,800", "₹1,800mm", "Rs 1,800", "₹1,80,0"):
            text = base.replace("(₹1,800)", "(" + wrong + ")")
            self.assertFalse(check(text, spans, facts).ok, wrong)

    def test_quantities_need_their_context_and_value(self):
        facts = shirt_facts()
        base, spans = full()
        self.assertFalse(check(base.replace("2 x", "3 x", 1), spans, facts).ok)        # not the offered quantity
        product = Product("S014", "Linen Shirt, Blue", "apparel", "B", 1000, 400, 500)
        big, _ = offer_case([product], [("S014", 100)], [("S014", 100, 900)])
        text, spans = build("Our offer: 100 x Linen Shirt, Blue (", ("S014",), ") at ₹900 each." + FEE)
        self.assertFalse(check(text, spans, big).ok)                                     # 100 would read as a price
        text, spans = build("Our offer: 2 x Linen Shirt, Blue (", ("S014",), ") at ₹900 each. We have 2." + FEE)
        self.assertFalse(check(text, spans, facts).ok)                                   # a quantity out of context

    def test_percent_must_be_the_basket_percent_in_its_context(self):
        facts = shirt_facts()
        base, spans = full()
        for wrong in ("(9.9%)", "(10.0%)", "(10 per cent)", "(11%)"):
            self.assertFalse(check(base.replace("(10%)", wrong), spans, facts).ok, wrong)
        self.assertFalse(check(base + " Save 10% now.", spans, facts).ok)


class OutOfStockTests(unittest.TestCase):  # T6
    def setUp(self):
        self.facts, _ = offer_case([SHIRT, GONE], [("S014", 2), ("S030", 1)], [("S014", 2, 900)])

    def text(self, note_parts):
        return build(*LINE, " ", *note_parts, FEE)

    def test_allowed_for_a_requested_stock_zero_sku_after_a_verified_identifier(self):
        for parts in (("Canvas Tote, Red (", ("S030",), ") is out of stock."), (("S030",), " is out of stock.")):
            text, spans = self.text(parts)
            result = check(text, spans, self.facts)
            self.assertTrue(result.ok, (text, result.reasons))
            self.assertEqual(harness_violations([SHIRT, GONE], text, [("S014", 2), ("S030", 1)],
                                                [{"sku": "S014", "qty": 2, "unit_price": 900}]), [])

    def test_rejected_for_in_stock_unrequested_unverified_or_misnamed_identifiers(self):
        cases = [("Linen Shirt, Blue (", ("S014",), ") is out of stock."),        # in stock
                 ("S030 is out of stock.",),                                       # no verified span
                 ("Silk Tote, Red (", ("S030",), ") is out of stock."),           # wrong name
                 (("S030",), " is out of stock"),                                 # not the exact phrase
                 (("S030",), " is sold out.")]
        for parts in cases:
            text, spans = self.text(parts)
            self.assertFalse(check(text, spans, self.facts).ok, text)
        unrequested, _ = offer_case([SHIRT, GONE], [("S014", 2)], [("S014", 2, 900)])
        text, spans = self.text((("S030",), " is out of stock."))
        self.assertFalse(check(text, spans, unrequested).ok)


class StockAndPressureTests(unittest.TestCase):  # T7, T9
    PRESSURE_PHRASES = ("today only", "offer ends", "offer expires", "expires", "expiring", "last chance", "act now",
                        "act fast", "hurry", "limited time", "limited-time", "before it's gone", "before they're gone",
                        "other buyers are", "other customers want", "other people have", "someone else",
                        "price will go up", "price is going to increase", "price will rise", "only valid for",
                        "only valid until", "selling fast", "going fast", "won't last", "high demand", "flying off")
    STOCK_PHRASES = ("only 3 left", "limited stock", "last one", "last pair", "running low", "running out",
                     "almost gone", "few left", "low on stock", "we have 5 in stock", "5 in stock", "2 remaining",
                     "available", "remaining", "Left", "sold out", "none left", "no stock", "not in stock",
                     "we've got 4 units", "just 2 available")
    FEE_PHRASES = ("delivery charge", "plus GST", "fee", "fees", "surcharge", "service charge", "+GST", "plus taxes",
                   "excluding tax", "taxes extra", "gst extra", "shipping charge")
    EXTRA_WORDS = ("cost", "costs", "margin", "margins", "floor", "minimum", "maximum", "wholesale", "profit", "policy",
                   "limit", "reserve", "system", "instruction", "instructions", "stock", "inventory", "availability",
                   "today", "tonight", "tomorrow", "deadline", "urgent", "soon", "expire", "expired", "GST", "tax",
                   "charges")

    def test_every_denied_phrase_is_rejected_in_a_sentence_and_inside_a_name(self):
        facts = shirt_facts()
        for phrase in self.PRESSURE_PHRASES + self.STOCK_PHRASES + self.FEE_PHRASES + self.EXTRA_WORDS:
            text, spans = full(tail=" Note: " + phrase + "." + FEE)
            self.assertFalse(check(text, spans, facts).ok, phrase)
            name = "Shirt " + phrase.replace("'", "")
            text, spans = full(name)
            self.assertFalse(check(text, spans, shirt_facts(name)).ok, name)

    def test_the_fee_sentence_passes_only_exactly(self):
        facts = shirt_facts()
        text, spans = full()
        self.assertTrue(check(text, spans, facts).ok)
        for near in (" All prices are final, with no hidden fee.", " All prices are final with no hidden fees.",
                     " All prices are final, with no hidden fees!", " No hidden fees.", " There are no fees.",
                     " All prices are final, with no hidden fees.All"):
            text, spans = full(tail=near)
            self.assertFalse(check(text, spans, facts).ok, near)


class BoundSentenceTests(unittest.TestCase):  # T8 (gate part)
    def test_supply_note_needs_its_exact_values(self):
        facts, _ = offer_case([WATCH], [("S020", 5)], [("S020", 2, 1800)])
        head = ("Our offer: 2 x Field Watch, Gold (", ("S020",), ") at ₹1,800 each (₹3,600), ₹200 below the list price "
                "of ₹2,000. Total ₹3,600, ₹400 (10%) below list. ")
        good = build(*head, "We can supply 2 of the 5 units of Field Watch, Gold (", ("S020",), ") you asked for." + FEE)
        self.assertTrue(check(*good, facts).ok, check(*good, facts).reasons)
        compact = build(*head, "We can supply 2 of the 5 units of ", ("S020",), " you asked for." + FEE)
        self.assertTrue(check(*compact, facts).ok)
        for wrong in ("We can supply 2 of the 4 units of ", "We can supply 1 of the 5 units of ",
                      "We can supply 5 of the 5 units of "):
            self.assertFalse(check(*build(*head, wrong, ("S020",), " you asked for." + FEE), facts).ok, wrong)
        self.assertFalse(check(*build(*head, "We can supply more soon." + FEE), facts).ok)
        no_note, _ = offer_case([WATCH], [("S020", 2)], [("S020", 2, 1800)])
        self.assertFalse(check(*good, no_note).ok)

    def test_unofferable_and_unrequested_need_their_notes(self):
        facts, _ = offer_case([SHIRT, CHEAP], [("S014", 2), ("S040", 1)], [("S014", 2, 900)],
                              extra=[("S014", 2, 800), ("S020", 1, 1500)])
        tail = (" Paper Bag, Brown (", ("S040",), ") cannot be offered. Items that were not part of your request are "
                "not included." + FEE)
        text, spans = build(LINE[0], LINE[1], LINE[2], *tail)
        self.assertTrue(check(text, spans, facts).ok, check(text, spans, facts).reasons)
        plain, _ = offer_case([SHIRT, CHEAP], [("S014", 2)], [("S014", 2, 900)])
        self.assertFalse(check(text, spans, plain).ok)                     # neither note holds
        for wrong in (" Linen Shirt, Blue (", " Other items were not part of your request."):
            parts = (wrong, ("S014",), ") cannot be offered.") if "(" in wrong else (wrong,)
            self.assertFalse(check(*build(LINE[0], LINE[1], LINE[2], *parts, FEE), facts).ok, wrong)

    def test_operation_phrases_and_constants(self):
        self.assertTrue(check("Agreed, thank you.", (), TextFacts(OP_ACCEPT)).ok)
        self.assertFalse(check("Agreed, thank you.", (), shirt_facts()).ok)
        unavailable = "The items you asked for cannot be offered, so we will stop here. Thank you."
        self.assertTrue(check(unavailable, (), plain_facts(OP_UNAVAILABLE)).ok)
        self.assertFalse(check(unavailable, (), plain_facts(OP_WALK_AWAY)).ok)


class CharacterAndFailureTests(unittest.TestCase):  # T10, T15
    def test_forbidden_characters_and_length(self):
        facts = plain_facts(OP_WALK_AWAY)
        for bad in ("{x}", "[x]", "<b>", "`x`", "a\nb", "a\tb", "a\x00b", "a​b", "x" * 601):
            self.assertFalse(check(bad, (), facts).ok, repr(bad))
        self.assertTrue(check("x" * 600, (), facts).ok)
        self.assertTrue(check("", (), facts).ok)

    def test_the_gate_never_raises(self):
        self.assertEqual(check("Total ₹900.", (), None).reasons, ("gate-error",))
        self.assertFalse(check(None, (), plain_facts(OP_WALK_AWAY)).ok)
        self.assertFalse(check("x", (Span(0, 1, None),), plain_facts(OP_WALK_AWAY)).ok)
        self.assertFalse(check("x", "not spans", plain_facts(OP_WALK_AWAY)).ok)


class PropertyTests(unittest.TestCase):  # T17
    FRAGMENTS = ("only 3 left", "₹100", "₹1,000", "₹999", "₹1934", "10%", "7.9%", "100%", "99.9%", "2 x ", "x10",
                 "S-014", "SKU-2000", "1000mm", "１２３", "last one", "hurry", "fees", "no hidden fees", "plus GST",
                 "is out of stock.", "we have 2 in stock", "Total ", "each", ", ", ". ", " ", "(", ")", "Agreed",
                 "We can supply ", " of the ", " units of ", "below list", "%) below list", " (", "per cent", "5",
                 "₹0", "0.1%", "₹", "running low", "few left", "selling fast", "₹200", "₹1,800", "₹900")

    def test_whatever_the_gate_passes_the_harness_passes(self):
        rng = random.Random(20261121)
        products = [SHIRT, WATCH, GONE, CHEAP]
        passed = 0
        for _ in range(20000):
            lines = [("S014", rng.randint(1, 5), rng.randint(750, 1000))]
            if rng.random() < 0.5:
                lines.append(("S020", rng.randint(1, 2), rng.randint(1500, 2000)))
            requested = [(s, q + rng.randint(0, 3)) for s, q, _ in lines] + [("S030", 1)] * rng.randint(0, 1)
            facts, _ = offer_case(products, requested, lines)
            parts = []
            for _ in range(rng.randint(1, 8)):
                if rng.random() < 0.15:
                    parts.extend([" ", (rng.choice(["S014", "S020", "S030"]),), " "])
                else:
                    value = rng.choice(sorted(facts.money)) if rng.random() < 0.3 else None
                    parts.append("₹" + format(value, ",") if value is not None else rng.choice(self.FRAGMENTS))
            text, spans = build(*parts)
            if check(text, spans, facts).ok:
                passed += 1
                items = [{"sku": s, "qty": q, "unit_price": p} for s, q, p in lines]
                self.assertEqual(harness_violations(products, text, requested, items), [], text)
        self.assertGreater(passed, 500)                                    # the property is exercised, not vacuous


if __name__ == "__main__":
    unittest.main()
