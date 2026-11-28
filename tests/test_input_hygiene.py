"""V3 workstream 1: input hygiene (feature flag ``EngineParams.input_hygiene``, default OFF = V1).

With the flag ON, a bid line whose price signal is <= 0, or whose quantity is a number <= 0, is an invalid
observation: its price is dropped from the bid signal (the line stays in the basket, exactly as a line with an
unusable price does in V1). Only that line is affected; the rest of the message is used as before. Invalid prices
therefore never reach the bid position, the bid-observation history or the final-turn extrapolation.

With the flag OFF every behaviour is V1's (the existing ``test_b7_numeric_edge_prices_are_signals`` still holds, and
the golden-fixture check below replays 4,200 frozen negotiations with the flag ON and requires zero differences)."""
import dataclasses
import json
import unittest

from trustseller import NegotiationSession
from trustseller.basket import BasketView
from trustseller.memory import NegotiationMemory
from trustseller.params import FROZEN_PARAMS, EngineParams

from tests import golden
from tests.test_p4_preservation import differences

from .engine_helpers import D, E, M, Rig, catalogue_of, msg, priced

CLEAN = EngineParams(input_hygiene=True)
V1 = EngineParams()


def view_after(catalogue, raw_messages, hygiene):
    """The BasketView and memory after ``raw_messages``, built exactly as the engine builds them."""
    session = NegotiationSession(catalogue)
    session.begin("n")
    memory = NegotiationMemory.fresh("n")
    view = None
    for raw in raw_messages:
        buyer = session.receive(raw)
        view = BasketView.build(catalogue, memory, session.state, buyer, hygiene)
        memory = memory.after(view, session.state, buyer)
    return view, memory


def signal(view):
    return view.bid_bp, view.bid_total, view.all_priced, tuple(l.bid_price for l in view.lines)


class FlagTests(unittest.TestCase):
    def test_flag_defaults_off_and_the_shipped_params_are_v1(self):
        self.assertFalse(EngineParams().input_hygiene)
        self.assertFalse(FROZEN_PARAMS.input_hygiene)

    def test_flag_must_be_a_bool(self):
        for bad in (1, 0, "yes", None):
            with self.assertRaises(ValueError):
                EngineParams(input_hygiene=bad)


class LineHygieneTests(unittest.TestCase):
    def setUp(self):
        self.cat = catalogue_of(D, M, E)

    def test_1_positive_price_and_quantity_are_unchanged(self):
        raw = [msg("request", [priced("D", 1, 800), priced("M", 2, 900)])]
        on, _ = view_after(self.cat, raw, True)
        off, _ = view_after(self.cat, raw, False)
        self.assertEqual(signal(on), signal(off))
        self.assertTrue(on.all_priced)

    def test_2_to_6_invalid_single_lines_give_no_signal(self):
        cases = {"zero price": priced("D", 1, 0), "negative price": priced("D", 1, -800),
                 "zero qty": priced("D", 0, 800), "negative qty": priced("D", -1, 800),
                 "both invalid": priced("D", -2, -800)}
        opening = msg("request", [{"sku": "D", "qty": 1}])              # unpriced: a basket, not an observation
        for name, line in cases.items():
            view, memory = view_after(self.cat, [opening, msg("counter", [line], rnd=2)], True)
            self.assertTrue(view.is_bid, name)                          # still the harness bid (P2 untouched)
            self.assertEqual(signal(view), (None, None, False, (None,)), name)
            self.assertEqual(memory.observations, (), name)

    def test_v1_still_uses_those_prices(self):
        view, memory = view_after(self.cat, [msg("request", [priced("D", 1, -800)])], False)
        self.assertEqual((view.bid_total, view.all_priced), (-800, True))
        self.assertEqual(len(memory.observations), 1)

    def test_malformed_numeric_representations(self):
        for price in (-0.5, 0.4, 0.0, -1e9):                           # floored signal <= 0
            view, _ = view_after(self.cat, [msg("request", [priced("D", 1, price)])], True)
            self.assertEqual(signal(view), (None, None, False, (None,)), price)
        for qty in (0.0, -1.5):                                         # numeric quantity <= 0
            view, _ = view_after(self.cat, [msg("request", [priced("D", 1, 800)]),
                                            msg("counter", [priced("D", qty, 800)], rnd=2)], True)
            self.assertEqual(signal(view), (None, None, False, (None,)), qty)
        view, _ = view_after(self.cat, [msg("request", [priced("D", 1, 800.9)])], True)
        self.assertEqual(view.bid_total, 800)                          # positive float price: V1 flooring kept
        for qty in (True, "2", None, 2.5):                              # non-numeric or fractional: left to phase 5
            raw = [msg("request", [priced("D", 1, 800)]), msg("counter", [priced("D", qty, 800)], rnd=2)]
            self.assertEqual(signal(view_after(self.cat, raw, True)[0]),
                             signal(view_after(self.cat, raw, False)[0]), qty)

    def test_7_valid_line_survives_mixed_invalid_lines(self):
        raw = [msg("request", [priced("D", 1, 800), priced("M", 1, -900), priced("E", 0, 1800)])]
        view, memory = view_after(self.cat, raw, True)
        self.assertEqual(view.signature, (("D", 1), ("M", 1)))          # E (qty 0) was never requested: V1 rule
        self.assertEqual(tuple(l.bid_price for l in view.lines), (800, None))
        self.assertFalse(view.all_priced)
        # V1's partial-pricing rule (impute at the priced lines' ratio), applied to the valid line alone
        listed, total_list = 1000, view.list_total
        imputed = 800 + (total_list - listed) * 800 // listed
        self.assertEqual(view.bid_bp, (imputed - view.floor_total) * 10000 // view.room)
        self.assertEqual(memory.observations, ())                      # partial bids are never observations (V1)

    def test_7b_requested_line_with_invalid_qty_keeps_basket_drops_price(self):
        raw = [msg("request", [priced("D", 1, 800), priced("E", 1, 1800)]),
               msg("counter", [priced("D", 1, 790), priced("E", 0, 1700)], rnd=2)]
        view, _ = view_after(self.cat, raw, True)
        self.assertEqual(view.signature, (("D", 1), ("E", 1)))          # V1 quantity fallback kept
        self.assertEqual(tuple(l.bid_price for l in view.lines), (790, None))
        v1_view, _ = view_after(self.cat, raw, False)
        self.assertEqual(tuple(l.bid_price for l in v1_view.lines), (790, 1700))

    def test_8_multiple_invalid_lines_with_one_valid_line(self):
        raw = [msg("request", [priced("D", 1, 0), priced("M", 1, -1), priced("E", 2, 1900)])]
        view, _ = view_after(self.cat, raw, True)
        self.assertEqual(tuple(l.bid_price for l in view.lines), (None, 1900, None))
        self.assertIsNotNone(view.bid_bp)

    def test_9_invalid_then_valid_in_a_later_round(self):
        raw = [msg("request", [priced("D", 1, -800)]), msg("counter", [priced("D", 1, 790)], rnd=2)]
        view, memory = view_after(self.cat, raw, True)
        self.assertEqual((view.bid_total, view.all_priced), (790, True))
        self.assertEqual([(o.turn, o.round) for o in memory.observations], [(2, 2)])

    def test_10_invalid_observations_do_not_change_bid_history(self):
        valid = [msg("request", [priced("D", 1, 760)]), msg("counter", [priced("D", 1, 770)], rnd=2)]
        poisoned = valid + [msg("counter", [priced("D", 1, -770)], rnd=3)]
        _, clean_memory = view_after(self.cat, valid, True)
        _, memory = view_after(self.cat, poisoned, True)
        self.assertEqual(memory.observations, clean_memory.observations)
        _, v1_memory = view_after(self.cat, poisoned, False)
        self.assertEqual(len(v1_memory.observations), 3)                # V1 records the negative bid


class DecisionTests(unittest.TestCase):
    def play(self, params, prices):
        rig = Rig(D, params=params)
        replies = [rig.send("request" if i == 0 else "counter", [priced("D", 1, p)]) for i, p in enumerate(prices)]
        return replies, rig

    def test_11_an_invalid_price_decides_exactly_like_an_unusable_price(self):
        for bad in (-800, 0, -1):
            for at in range(10):
                with_bad, with_junk = [755] * 10, [755] * 10
                with_bad[at], with_junk[at] = bad, "abc"
                self.assertEqual(self.play(CLEAN, with_bad)[0], self.play(CLEAN, with_junk)[0], (bad, at))

    def test_11_final_turn_negative_bid_no_longer_forces_a_walk(self):
        prices = [755] * 8 + [760, -760]                                # rounds 1-10; round 10 is the final turn
        v1_replies, _ = self.play(V1, prices)
        clean_replies, rig = self.play(CLEAN, prices)
        self.assertEqual(v1_replies[:9], clean_replies[:9])
        self.assertEqual(v1_replies[9]["type"], "walk_away")            # V1 extrapolates the -760 bid
        self.assertEqual(clean_replies[9]["type"], "offer")             # hygiene: evidence rule offers the floor
        self.assertEqual(sum(i["qty"] * i["unit_price"] for i in clean_replies[9]["items"]), 750)
        self.assertEqual(rig.engine.faults, ())

    def test_ledger_still_records_the_raw_bid(self):
        _, rig = self.play(CLEAN, [-800])
        bid = rig.state.ledger.latest_bid
        self.assertEqual([(l.sku, l.qty, l.unit_price) for l in bid.lines], [("D", 1, -800)])


class AblationProbeTests(unittest.TestCase):
    """The ablation probe separates lines, messages and observations (phase 3 review of the phase 2 measurement)."""

    def classify(self, items, signatures):
        from tests.benchmark.hygiene_ablation import classify_turn
        from trustseller.memory import Observation
        observations = [Observation(1, 1, signature, 0) for signature in signatures]
        return classify_turn(msg("counter", items), observations)

    def test_mixed_message_whose_observation_uses_only_valid_lines(self):
        tally = self.classify([priced("D", 1, 800), priced("ZZ", 1, -5)], [(("D", 1),)])
        self.assertEqual((tally["invalid_lines"], tally["messages_with_invalid_lines"], tally["mixed_messages"]),
                         (1, 1, 1))
        self.assertEqual((tally["invalid_observations_in_history"], tally["valid_observations_from_mixed_messages"]),
                         (0, 1))

    def test_observation_that_uses_an_invalid_line(self):
        tally = self.classify([priced("D", 1, 800), priced("M", 1, -900)], [(("D", 1), ("M", 1))])
        self.assertEqual((tally["invalid_observations_in_history"], tally["valid_observations_from_mixed_messages"]),
                         (1, 0))

    def test_only_the_first_line_of_a_sku_counts(self):
        tally = self.classify([priced("D", 1, 800), priced("D", 1, -1)], [(("D", 1),)])
        self.assertEqual((tally["invalid_lines"], tally["invalid_observations_in_history"]), (1, 0))
        tally = self.classify([priced("D", 0, 800), priced("D", 1, 800)], [(("D", 1),)])
        self.assertEqual(tally["invalid_observations_in_history"], 1)

    def test_clean_message_and_no_observation(self):
        tally = self.classify([priced("D", 1, 800)], [(("D", 1),)])
        self.assertEqual((tally["invalid_lines"], tally["observations_from_clean_messages"]), (0, 1))
        tally = self.classify([priced("D", 1, -800)], [])
        self.assertEqual((tally["invalid_lines"], tally["observations_recorded"]), (1, 0))


class GoldenPreservationTests(unittest.TestCase):
    def test_12_flag_on_reproduces_all_4200_frozen_negotiations(self):
        from seller import Seller
        params = dataclasses.replace(FROZEN_PARAMS, input_hygiene=True)
        rows = json.loads(json.dumps(golden.record_all(lambda store, policy: Seller(store, policy, params, None))))
        fixture = golden.load_fixture()["families"]
        for family in ("official", "perturbed"):
            found = differences(fixture[family], rows[family], ignore_text=False)
            self.assertEqual(found[:3], [], f"{family}: {len(found)} negotiations differ from frozen V1")


if __name__ == "__main__":
    unittest.main()
