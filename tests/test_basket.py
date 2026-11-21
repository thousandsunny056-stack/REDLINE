"""BasketView tests: sanitisation, signature, bid signal (current message only), last offers (B-series, Z9)."""
import unittest

from trustseller import OfferLine
from trustseller.basket import BasketView, merge_request_lines

from .engine_helpers import D, E, M, X, Z, ZL, catalogue_of, fresh_view, msg, priced, unpriced


class RequestedLinesTests(unittest.TestCase):
    def test_b9_merge_and_validation(self):
        items = [priced("D", 1, 800), priced("D", 2, 800), {"sku": "M", "qty": 0}, {"sku": "M", "qty": -1},
                 {"sku": "M", "qty": True}, {"sku": "M", "qty": 1.5}, {"sku": 7, "qty": 1}, "junk", None,
                 unpriced("E", 4)]
        self.assertEqual(merge_request_lines(tuple(items)), (("D", 3), ("E", 4)))
        self.assertEqual(merge_request_lines(None), ())

    def test_quantity_rules_and_duplicates(self):
        cat = catalogue_of(D, M)
        view, *_ = fresh_view(cat, [msg("request", [priced("D", 5, 800), priced("D", 1, 800), priced("M", 2, 900)])])
        self.assertEqual(view.signature, (("D", 3), ("M", 2)))        # requested 6 capped at stock 3; first D line kept
        view, *_ = fresh_view(cat, [msg("request", [unpriced("D", 2)]),
                                    msg("counter", [priced("D", 99, 800)], rnd=2)])
        self.assertEqual(view.signature, (("D", 2),))                  # over-stock bid qty falls back to requested qty
        view, *_ = fresh_view(cat, [msg("request", [unpriced("D", 1)]),
                                    msg("counter", [priced("D", 3, 800)], rnd=2)])
        self.assertEqual(view.signature, (("D", 3),))                  # a valid increase within stock is honoured (D9)
        self.assertEqual(view.diff.qty_up, ("D",))


class BasketShapeTests(unittest.TestCase):
    def test_b10_no_basket(self):
        view, *_ = fresh_view(catalogue_of(D), [msg("request", None)])
        self.assertTrue(view.no_basket and not view.empty)
        self.assertEqual((view.lines, view.signature, view.bid_bp), ((), (), None))

    def test_empty_when_nothing_is_sellable(self):
        cat = catalogue_of(D, Z, X)
        for items in ([unpriced("Z", 1)], [unpriced("NOPE", 1)], [unpriced("X", 1)], [unpriced("Z", 1), unpriced("X", 2)]):
            view, *_ = fresh_view(cat, [msg("request", items)])
            self.assertTrue(view.empty and not view.no_basket, items)

    def test_b3_floor_above_list_line_is_dropped(self):
        cat = catalogue_of(D, X)
        view, *_ = fresh_view(cat, [msg("request", [priced("D", 1, 800), priced("X", 1, 30)])])
        self.assertEqual(view.signature, (("D", 1),))
        self.assertEqual((view.diff.removed, view.diff.added), ((), ()))   # X was never sellable, so not "removed"

    def test_b1_b2_room_zero(self):
        cat = catalogue_of(D, M, max_discount=0)                       # discount floor = list; M margin floor 858 < list
        view, *_ = fresh_view(cat, [msg("request", [priced("D", 1, 1000)])])
        self.assertEqual((view.room, view.floor_total, view.list_total), (0, 1000, 1000))
        self.assertEqual((view.bid_bp, view.bid_total, view.all_priced), (0, 1000, True))
        view, *_ = fresh_view(cat, [msg("request", [priced("D", 1, 999)])])
        self.assertEqual(view.bid_bp, -10000)
        mixed, *_ = fresh_view(cat, [msg("request", [priced("D", 1, 1000), priced("M", 1, 1000)])])
        self.assertEqual(mixed.room, 0)                                # both floors equal list with max_discount 0


class BidSignalTests(unittest.TestCase):
    def test_all_priced_position(self):
        view, *_ = fresh_view(catalogue_of(D), [msg("request", [priced("D", 1, 800)])])
        self.assertEqual((view.floor_total, view.list_total, view.room), (750, 1000, 250))
        self.assertEqual((view.is_bid, view.bid_bp, view.bid_total, view.all_priced), (True, 2000, 800, True))

    def test_z9_zero_position_bid_is_valid(self):
        view, *_ = fresh_view(catalogue_of(D), [msg("request", [priced("D", 1, 750)])])
        self.assertEqual((view.bid_bp, view.bid_total, view.all_priced), (0, 750, True))
        self.assertIsNotNone(view.bid_bp)

    def test_b6_partial_pricing_is_imputed_and_flagged(self):
        view, *_ = fresh_view(catalogue_of(D, M), [msg("request", [priced("D", 1, 800), priced("M", 1, None)])])
        self.assertEqual((view.floor_total, view.list_total), (1608, 2000))
        self.assertFalse(view.all_priced)
        self.assertEqual(view.bid_bp, (1600 - 1608) * 10000 // 392)    # imputed revenue 1600
        self.assertIsNone(view.bid_total)

    def test_b7_junk_prices_give_no_signal(self):
        cat = catalogue_of(D)
        for junk in ("abc", None, True, float("nan"), float("inf"), [], {}):
            view, *_ = fresh_view(cat, [msg("request", [priced("D", 1, junk)])])
            self.assertTrue(view.is_bid)
            self.assertEqual((view.bid_bp, view.all_priced), (None, False), junk)

    def test_b7_numeric_edge_prices_are_signals(self):
        cat = catalogue_of(D)
        for price, expected_total in ((0, 0), (-5, -5), (800.9, 800)):
            view, *_ = fresh_view(cat, [msg("request", [priced("D", 1, price)])])
            self.assertEqual((view.bid_total, view.all_priced), (expected_total, True), price)

    def test_b4_bid_only_on_unrequested_skus(self):
        cat = catalogue_of(D, M)
        view, *_ = fresh_view(cat, [msg("request", [unpriced("D", 1)]),
                                    msg("counter", [priced("M", 1, 900)], rnd=2)])
        self.assertEqual(view.signature, (("D", 1),))                  # basket kept from memory
        self.assertEqual((view.bid_bp, view.all_priced), (None, False))
        self.assertEqual(view.diff.added, ("M",))

    def test_b5_zero_list_product_priced_alone_is_not_imputed(self):
        cat = catalogue_of(ZL, D)
        view, *_ = fresh_view(cat, [msg("request", [priced("D", 1, None), priced("ZL", 1, 0)])])
        self.assertEqual(view.signature, (("D", 1), ("ZL", 1)))
        self.assertEqual((view.bid_bp, view.bid_total, view.all_priced), (None, None, False))

    def test_text_only_and_unpriced_messages_are_not_bids(self):
        cat = catalogue_of(D)
        first = msg("request", [priced("D", 1, 800)])
        for follow in (msg("counter", None, rnd=2), msg("counter", [unpriced("D", 1)], rnd=2), msg("counter", [], rnd=2)):
            view, *_ = fresh_view(cat, [first, follow])
            self.assertEqual((view.is_bid, view.bid_bp, view.bid_total), (False, None, None))
            self.assertEqual(view.signature, (("D", 1),))              # the previous basket is kept

    def test_extra_lines_are_ignored_not_priced(self):
        cat = catalogue_of(D, M, Z)
        view, *_ = fresh_view(cat, [msg("request", [unpriced("D", 1)]),
                                    msg("counter", [priced("D", 1, 800), priced("Z", 1, 1000), priced("M", 1, 1)], rnd=2)])
        self.assertEqual((view.signature, view.bid_total), ((("D", 1),), 800))
        self.assertEqual(view.diff.added, ("M", "Z"))


class LastOfferTests(unittest.TestCase):
    def test_last_offer_is_matched_by_signature_and_skips_rejected(self):
        cat = catalogue_of(D, M)
        view, memory, session, buyer = fresh_view(cat, [msg("request", [priced("D", 1, 800)])])
        self.assertEqual((view.last_offer_total, view.last_offer_bp), (None, None))
        out = session.propose_offer([OfferLine("D", 1, 900)])
        self.assertTrue(session.commit(out))
        bad = session.propose_offer([OfferLine("D", 1, 1)])                # rejected, recorded for audit only
        self.assertTrue(session.commit(bad))
        buyer = session.receive(msg("counter", [priced("D", 1, 810)], rnd=2))
        view = BasketView.build(cat, memory, session.state, buyer)
        self.assertEqual((view.last_offer_total, view.last_offer_bp), (900, 6000))
        out = session.propose_offer([OfferLine("D", 1, 750)])              # at the floor: position 0 is a real value
        session.commit(out)
        buyer = session.receive(msg("counter", [priced("D", 1, 700)], rnd=3))
        view = BasketView.build(cat, memory, session.state, buyer)
        self.assertEqual((view.last_offer_total, view.last_offer_bp), (750, 0))
        self.assertIsNotNone(view.last_offer_bp)                           # zero is a real position, not "no offer"


class SignatureTests(unittest.TestCase):
    def test_signature_changes_with_quantities_and_skus(self):
        cat = catalogue_of(D, M, E)
        first, memory, session, _ = fresh_view(cat, [msg("request", [unpriced("D", 2), unpriced("M", 1)])])
        self.assertEqual(first.signature, (("D", 2), ("M", 1)))
        buyer = session.receive(msg("counter", [priced("D", 1, 800), priced("M", 1, 900)], rnd=2))
        self.assertEqual(BasketView.build(cat, memory, session.state, buyer).signature, (("D", 1), ("M", 1)))
        buyer = session.receive(msg("counter", [priced("D", 2, 800)], rnd=3))
        self.assertEqual(BasketView.build(cat, memory, session.state, buyer).signature, (("D", 2),))


if __name__ == "__main__":
    unittest.main()
