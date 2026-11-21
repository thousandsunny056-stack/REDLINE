"""NegotiationMemory unit tests (M1, M11, recovery, observation hygiene)."""
import dataclasses
import unittest

from trustseller.basket import BasketView
from trustseller.memory import NegotiationMemory, Observation

from .engine_helpers import D, M, catalogue_of, fresh_view, msg, priced, unpriced


class MemoryTests(unittest.TestCase):
    def test_m1_fresh_memory_is_empty(self):
        mem = NegotiationMemory.fresh("n1")
        self.assertEqual((mem.negotiation_id, mem.last_turn, mem.last_message, mem.requested, mem.basket,
                          mem.observations), ("n1", 0, None, (), (), ()))
        self.assertEqual(NegotiationMemory.fresh(None).negotiation_id, None)

    def test_memory_is_immutable(self):
        with self.assertRaises(dataclasses.FrozenInstanceError):
            NegotiationMemory.fresh("n").last_turn = 3

    def test_after_records_message_basket_and_clean_observation(self):
        cat = catalogue_of(D)
        view, memory, session, buyer = fresh_view(cat, [msg("request", [priced("D", 1, 800)])])
        self.assertIs(memory.last_message, buyer)
        self.assertEqual((memory.last_turn, memory.requested, memory.basket), (1, (("D", 1),), (("D", 1),)))
        self.assertEqual(memory.observations, (Observation(1, 1, (("D", 1),), 2000),))

    def test_m11_observation_keyed_by_turn_is_replaced_not_duplicated(self):
        cat = catalogue_of(D)
        view, memory, session, buyer = fresh_view(cat, [msg("request", [priced("D", 1, 800)])])
        again = memory.after(view, session.state, buyer)
        again = again.after(view, session.state, buyer)
        self.assertEqual(len(again.observations), 1)
        better = fresh_view(cat, [msg("request", [priced("D", 1, 900)])])[0]
        replaced = memory.after(better, session.state, buyer)
        self.assertEqual([o.bp for o in replaced.observations], [6000])

    def test_non_clean_bids_are_never_recorded(self):
        cat = catalogue_of(D, M)
        for items in ([priced("D", 1, "abc")], [priced("D", 1, 800), priced("M", 1, None)], [unpriced("D", 1)]):
            _, memory, *_ = fresh_view(cat, [msg("request", items)])
            self.assertEqual(memory.observations, (), items)

    def test_observations_for_filters_by_signature_in_turn_order(self):
        cat = catalogue_of(D, M)
        _, memory, *_ = fresh_view(cat, [
            msg("request", [priced("D", 1, 800), priced("M", 1, 900)]),
            msg("counter", [priced("D", 1, 810), priced("M", 1, 910)], rnd=2),
            msg("counter", [priced("D", 1, 820)], rnd=3),
            msg("counter", [priced("D", 1, 830), priced("M", 1, 920)], rnd=4)])
        both = (("D", 1), ("M", 1))
        self.assertEqual([r for r, _ in memory.observations_for(both)], [1, 2, 4])
        self.assertEqual([r for r, _ in memory.observations_for((("D", 1),))], [3])
        self.assertEqual(memory.observations_for((("D", 9),)), ())

    def test_recovered_mid_negotiation_rebuilds_requested_from_the_ledger(self):
        cat = catalogue_of(D, M)
        _, _, session, _ = fresh_view(cat, [msg("request", [priced("D", 2, 800), priced("M", 1, 900)]),
                                            msg("counter", None, rnd=2)])
        recovered = NegotiationMemory.recovered(session.state)
        self.assertEqual((recovered.requested, recovered.last_turn, recovered.observations),
                         ((("D", 2), ("M", 1)), 0, ()))

    def test_recovered_at_turn_one_and_without_a_bid_stays_empty(self):
        cat = catalogue_of(D)
        _, _, session, _ = fresh_view(cat, [msg("request", [priced("D", 2, 800)])])
        self.assertEqual(NegotiationMemory.recovered(session.state).requested, ())      # turn 1 is a new negotiation
        _, _, session2, _ = fresh_view(cat, [msg("request", [unpriced("D", 2)]), msg("counter", None, rnd=2)])
        self.assertEqual(NegotiationMemory.recovered(session2.state).requested, ())      # no typed bid to recover from


if __name__ == "__main__":
    unittest.main()
