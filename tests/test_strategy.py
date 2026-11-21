"""Strategy tests: ask clock and the zero-valued ceiling (Z1-Z3), min-step (A14, Z5), evidence (E1-E8, Z11)."""
import unittest

from trustseller.memory import NegotiationMemory, Observation
from trustseller.numeric import clock_bp
from trustseller.params import EngineParams
from trustseller.strategy import OFFER_FLOOR, WALK, ask_bp, enforce_min_step, evidence_choice

P = EngineParams()


class AskTests(unittest.TestCase):
    def test_z1_no_standing_offer_follows_the_clock(self):
        for kappa in (1, 2, 3):
            params = EngineParams(kappa=kappa)
            for t in range(1, 11):
                self.assertEqual(ask_bp(t, 10, params, None, 500), clock_bp(t, 10, kappa))
                self.assertEqual(ask_bp(t, 10, params, None, 0), 0)         # no room: nothing to concede

    def test_z2_positive_ceiling_and_clamping(self):
        for last in (4000, 1, 9999):
            for t in range(1, 11):
                self.assertEqual(ask_bp(t, 10, P, last, 500), min(clock_bp(t, 10, 1), last))
        self.assertEqual(ask_bp(1, 10, P, -5, 500), 0)                       # out-of-range input is clamped to 0
        self.assertEqual(ask_bp(1, 10, P, 10005, 500), 10000)

    def test_z3_zero_standing_offer_pins_the_ask_at_zero(self):
        """Regression for the Revision 5.0 defect: `last_offer_bp or 10000` treated 0 as 'no offer'."""
        for kappa in (1, 2, 3):
            params = EngineParams(kappa=kappa)
            for t in range(1, 11):
                self.assertEqual(ask_bp(t, 10, params, 0, 500), 0, (kappa, t))
            self.assertNotEqual(ask_bp(4, 10, params, 0, 500), clock_bp(4, 10, kappa))
            self.assertGreater(clock_bp(4, 10, kappa), 0)

    def test_the_ask_never_rises_when_the_ceiling_follows_the_previous_ask(self):
        last = None
        previous = 10001
        for t in range(1, 11):
            current = ask_bp(t, 10, P, last, 500)
            self.assertLessEqual(current, previous)
            previous, last = current, current


class MinStepTests(unittest.TestCase):
    def test_a14_and_z5_cases(self):
        self.assertEqual(enforce_min_step(900, None, 750), 900)              # no previous offer
        self.assertEqual(enforce_min_step(900, 900, 750), 899)               # would repeat: strictly lower
        self.assertEqual(enforce_min_step(800, 900, 750), 800)               # already lower
        self.assertEqual(enforce_min_step(900, 751, 750), 750)               # never below the floor
        self.assertEqual(enforce_min_step(750, 750, 750), 750)               # at the floor repeating is allowed
        self.assertEqual(enforce_min_step(750, 700, 750), 750)               # last offer below floor total: unchanged
        self.assertEqual(enforce_min_step(0, 0, 0), 0)                       # zero is a value: list-0 product, no falsy shortcut
        self.assertEqual(enforce_min_step(5, 0, 0), 5)

    def test_strictly_decreasing_until_the_floor(self):
        total, floor_total, seen = 1000, 990, []
        for _ in range(15):
            total = enforce_min_step(total, total, floor_total)
            seen.append(total)
        self.assertEqual(seen[:10], list(range(999, 989, -1)))
        self.assertEqual(seen[-1], floor_total)


class EvidenceTests(unittest.TestCase):
    def test_e1_extrapolation_values(self):
        self.assertEqual(evidence_choice([(8, -3000), (9, -2000)], 10, P), OFFER_FLOOR)      # ext = 0
        self.assertEqual(evidence_choice([(8, -9000), (9, -8500)], 10, P), WALK)             # ext = -7500
        self.assertEqual(evidence_choice([(8, -1000), (9, -4000)], 10, P), WALK)             # falling bid, ext = -10000
        self.assertEqual(evidence_choice([(5, -9500), (9, -7500)], 10, P), WALK)             # non-consecutive: 500/round
        self.assertEqual(evidence_choice([(5, -9000), (9, -5000)], 10, P), OFFER_FLOOR)      # ext = -5000 + 1000*2 = -3000

    def test_e1_boundary_is_inclusive(self):
        self.assertEqual(evidence_choice([(9, -5000), (10, -5000)], 10, P), OFFER_FLOOR)     # ext = -5000, inclusive
        self.assertEqual(evidence_choice([(9, -6000), (10, -5500)], 10, P), OFFER_FLOOR)     # ext = -5000 exactly
        self.assertEqual(evidence_choice([(9, -6000), (10, -5501)], 10, P), WALK)            # ext = -5002

    def test_z11_zero_extrapolation_is_a_value(self):
        self.assertEqual(evidence_choice([(9, -1000), (10, 1000)], 10, EngineParams(theta_bp=0)), OFFER_FLOOR)
        self.assertEqual(evidence_choice([(9, 0), (10, 0)], 10, EngineParams(theta_bp=0)), OFFER_FLOOR)   # ext == 0 >= -0
        self.assertEqual(evidence_choice([(9, -2), (10, -2)], 10, EngineParams(theta_bp=0)), WALK)        # ext == -2

    def test_e7_single_or_no_observation_uses_the_fallback(self):
        self.assertEqual(evidence_choice([], 10, P), OFFER_FLOOR)
        self.assertEqual(evidence_choice([(9, -50000)], 10, P), OFFER_FLOOR)                 # level rule is NOT used (E5 ablation)

    def test_e8_round_anomalies_are_insufficient_evidence(self):
        self.assertEqual(evidence_choice([(9, -9000), (9, -9500)], 10, P), OFFER_FLOOR)      # same round
        self.assertEqual(evidence_choice([(9, -9000), (8, -9500)], 10, P), OFFER_FLOOR)      # decreasing rounds


class SignatureIsolationTests(unittest.TestCase):
    """E2-E6 at the memory level: only observations of the CURRENT signature may be compared."""

    AB, A1, A2 = (("A", 1), ("B", 1)), (("A", 1),), (("A", 2),)

    def memory(self, observations):
        return NegotiationMemory("n", 9, None, (), (), tuple(Observation(i + 1, r, sig, bp)
                                                              for i, (r, sig, bp) in enumerate(observations)))

    def choose(self, memory, signature):
        return evidence_choice(memory.observations_for(signature), 10, P)

    def test_e2_sku_removal_ignores_the_old_signature(self):
        bad_old = self.memory([(7, self.AB, -9000), (8, self.AB, -9500), (9, self.A1, -9000)])
        self.assertEqual(self.choose(bad_old, self.AB), WALK)                # the old basket alone would walk
        self.assertEqual(self.choose(bad_old, self.A1), OFFER_FLOOR)         # new basket: one observation -> fallback
        good_old = self.memory([(7, self.AB, -3000), (8, self.AB, -2000), (9, self.A1, -9000), (10, self.A1, -9500)])
        self.assertEqual(self.choose(good_old, self.AB), OFFER_FLOOR)
        self.assertEqual(self.choose(good_old, self.A1), WALK)               # mirror: two bad observations of the new basket

    def test_e3_quantity_change_is_a_new_signature(self):
        mem = self.memory([(7, self.A1, -9000), (8, self.A1, -9500), (9, self.A2, -9000)])
        self.assertEqual((self.choose(mem, self.A1), self.choose(mem, self.A2)), (WALK, OFFER_FLOOR))

    def test_e4_change_immediately_before_the_final_turn(self):
        mem = self.memory([(8, self.AB, -9000), (9, self.AB, -9400), (10, self.A1, -9900)])
        self.assertEqual(self.choose(mem, self.A1), OFFER_FLOOR)             # never compares -9900 with the AB history

    def test_e5_returning_to_an_earlier_signature_reuses_its_observations(self):
        mem = self.memory([(6, self.AB, -9000), (7, self.A1, -1000), (8, self.A2, -1000), (9, self.AB, -9500)])
        self.assertEqual(mem.observations_for(self.AB), ((6, -9000), (9, -9500)))
        self.assertEqual(self.choose(mem, self.AB), WALK)                    # non-consecutive but comparable, falling bid

    def test_e6_unclean_observations_never_reach_the_rule(self):
        mem = self.memory([])
        self.assertEqual(mem.observations_for(self.A1), ())
        self.assertEqual(self.choose(mem, self.A1), OFFER_FLOOR)


if __name__ == "__main__":
    unittest.main()
