import copy
import unittest

from trustseller import (OfferLine, accept_message, offer_message, parse_buyer_message, parse_lines,
                         say_message, walk_away_message)


def counter(items, **extra):
    return {"type": "counter", "items": items, "text": "t", "round": 2, **extra}


class ParseTests(unittest.TestCase):
    def test_request_fields(self):
        msg = parse_buyer_message({"type": "request", "items": [{"sku": "A", "qty": 1, "unit_price": 900}],
                                   "text": "hi", "round": 1})
        self.assertEqual((msg.type, msg.round, msg.text, msg.harness_bid, msg.anomalies), ("request", 1, "hi", True, ()))
        self.assertEqual(msg.items, ({"sku": "A", "qty": 1, "unit_price": 900},))

    def test_accept_and_walk_away(self):
        for kind in ("accept", "walk_away"):
            msg = parse_buyer_message({"type": kind, "text": "x", "round": 3, "items": [{"sku": "A", "unit_price": 1}]})
            self.assertEqual(msg.type, kind)
            self.assertFalse(msg.harness_bid)  # items on an accept are ignored (harness.py:17-19)

    def test_harness_bid_mirror_rule(self):
        full = {"sku": "A", "qty": 1, "unit_price": 900}
        cases = [
            ([full], True),
            ([full, {"sku": "B", "qty": 1, "unit_price": 5}], True),
            ([full, {"sku": "B", "qty": 1}], False),              # one item without the key
            ([{"sku": "A", "qty": 1, "unit_price": "abc"}], True),  # key present, value junk: still the harness bid
            ([{"sku": "A", "qty": 1, "unit_price": None}], True),
            ([], False), (None, False), ("x", False), ({}, False), ([1], False), ([full, 3], False),
        ]
        for items, expected in cases:
            self.assertEqual(parse_buyer_message(counter(items)).harness_bid, expected, items)

    def test_malformed_messages_never_raise(self):
        for raw in (None, 5, "x", [], [1], 1.5):
            msg = parse_buyer_message(raw)
            self.assertEqual((msg.type, msg.harness_bid), ("unknown", False))
            self.assertTrue(msg.anomalies)

    def test_unknown_or_missing_type(self):
        for raw in ({}, {"type": "offer"}, {"type": 7}, {"type": ["request"]}):
            self.assertEqual(parse_buyer_message(raw).type, "unknown")

    def test_round_must_be_a_real_int(self):
        for bad in (True, "3", 2.0, None):
            self.assertIsNone(parse_buyer_message({"type": "accept", "round": bad}).round)
        self.assertEqual(parse_buyer_message({"type": "accept", "round": 4}).round, 4)

    def test_non_string_text_becomes_empty_with_anomaly(self):
        msg = parse_buyer_message({"type": "accept", "text": 5})
        self.assertEqual(msg.text, "")
        self.assertIn("text is not a string", msg.anomalies)

    def test_items_are_deep_copied(self):
        raw = counter([{"sku": "A", "qty": 1, "unit_price": 900}])
        before = copy.deepcopy(raw)
        msg = parse_buyer_message(raw)
        raw["items"][0]["unit_price"] = 1
        self.assertEqual(msg.items[0]["unit_price"], 900)
        self.assertEqual(before["items"][0]["unit_price"], 900)


class ParseLinesTests(unittest.TestCase):
    def test_valid_lines_and_integral_float(self):
        lines = parse_lines([{"sku": "A", "qty": 2, "unit_price": 750.0}])
        self.assertEqual(lines, (OfferLine("A", 2, 750),))
        self.assertIs(type(lines[0].unit_price), int)

    def test_ill_formed_lines_are_none(self):
        bad = [None, [], "x", [1], [{"sku": 1, "qty": 1, "unit_price": 5}], [{"sku": "A", "qty": True, "unit_price": 5}],
               [{"sku": "A", "qty": 1.5, "unit_price": 5}], [{"sku": "A", "qty": 1, "unit_price": True}],
               [{"sku": "A", "qty": 1, "unit_price": 5.5}], [{"sku": "A", "qty": 1, "unit_price": "5"}],
               [{"sku": "A", "qty": 1}]]
        for items in bad:
            self.assertIsNone(parse_lines(items), items)


class BuilderTests(unittest.TestCase):
    def test_exact_wire_shapes(self):
        self.assertEqual(offer_message([OfferLine("A", 2, 750)], "hello"),
                         {"type": "offer", "items": [{"sku": "A", "qty": 2, "unit_price": 750}], "text": "hello"})
        self.assertEqual(accept_message(), {"type": "accept", "text": ""})
        self.assertEqual(walk_away_message("bye"), {"type": "walk_away", "text": "bye"})
        self.assertEqual(say_message(), {"type": "message", "text": ""})

    def test_non_string_text_is_dropped(self):
        for build in (accept_message, walk_away_message, say_message):
            self.assertEqual(build(123)["text"], "")
        self.assertEqual(offer_message([OfferLine("A", 1, 5)], None)["text"], "")

    def test_never_includes_round(self):
        for msg in (offer_message([OfferLine("A", 1, 5)]), accept_message(), walk_away_message(), say_message()):
            self.assertNotIn("round", msg)


if __name__ == "__main__":
    unittest.main()
