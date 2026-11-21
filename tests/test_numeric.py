import random
import unittest

from trustseller.numeric import (clamp_bp, clock_bp, extrapolate_bp, floor_div, impute_revenue, position_bp,
                                 signal_price, target_total)
from trustseller.params import EngineParams


class FloorDivTests(unittest.TestCase):  # N1
    def test_domain_and_floor_semantics(self):
        with self.assertRaises(ValueError):
            floor_div(1, 0)
        with self.assertRaises(ValueError):
            floor_div(1, -3)
        self.assertEqual(floor_div(7, 2), 3)
        self.assertEqual(floor_div(-1, 3), -1)        # toward minus infinity
        self.assertEqual(floor_div(-6, 3), -2)
        self.assertEqual(floor_div(0, 5), 0)


class PositionTests(unittest.TestCase):  # N2, N3
    def test_position_with_room(self):
        self.assertEqual(position_bp(1500, 1000, 1000), 5000)
        self.assertEqual(position_bp(1000, 1000, 1000), 0)
        self.assertEqual(position_bp(2000, 1000, 1000), 10000)
        self.assertEqual(position_bp(2100, 1000, 1000), 11000)     # above the list total
        self.assertEqual(position_bp(999, 1000, 1000), -10)        # one rupee below the floor total
        self.assertEqual(position_bp(999, 1000, 20000), -1)        # floors toward minus infinity

    def test_position_without_room(self):
        self.assertEqual(position_bp(1000, 1000, 0), 0)
        self.assertEqual(position_bp(1200, 1000, 0), 0)
        self.assertEqual(position_bp(999, 1000, 0), -10000)

    def test_target_total_clamps_and_handles_zero_room(self):
        self.assertEqual(target_total(5000, 1000, 1000), 1500)
        self.assertEqual(target_total(-5, 1000, 1000), 1000)
        self.assertEqual(target_total(10005, 1000, 1000), 2000)
        self.assertEqual(target_total(10000, 1000, 0), 1000)
        self.assertEqual(target_total(3333, 1000, 1000), 1333)
        self.assertEqual(clamp_bp(-1), 0)
        self.assertEqual(clamp_bp(10001), 10000)

    def test_round_trip_lemmas_z8(self):
        rng = random.Random(1)
        cases = [(rng.randint(0, 5000), rng.randint(1, 6000)) for _ in range(100000)] + [(0, 1), (5, 1), (100, 76)]
        for floor_total, room in cases:
            for x in (floor_total, floor_total + room, floor_total + rng.randint(0, room)):
                a = rng.randint(0, 10000)
                self.assertLessEqual(target_total(position_bp(x, floor_total, room), floor_total, room), x)
                if x <= target_total(a, floor_total, room):
                    self.assertLessEqual(position_bp(x, floor_total, room), a)


class ClockTests(unittest.TestCase):  # N4
    def test_exact_tables(self):
        self.assertEqual([clock_bp(t, 10, 1) for t in range(1, 11)],
                         [10000, 8889, 7778, 6667, 5556, 4445, 3334, 2223, 1112, 0])
        self.assertEqual([clock_bp(t, 10, 2) for t in (1, 2, 5, 10)], [10000, 9877, 8025, 0])
        self.assertEqual([clock_bp(t, 10, 3) for t in (1, 2, 6, 10)], [10000, 9987, 8286, 0])

    def test_short_policies_and_clamping(self):
        self.assertEqual(clock_bp(1, 1, 1), 0)
        self.assertEqual(clock_bp(1, 0, 2), 0)
        self.assertEqual([clock_bp(t, 2, 1) for t in (1, 2)], [10000, 0])
        self.assertEqual(clock_bp(0, 10, 1), 10000)
        self.assertEqual(clock_bp(99, 10, 1), 0)

    def test_monotone_and_validated_kappa(self):
        for kappa in (1, 2, 3):
            for n in (2, 3, 7, 10, 12):
                values = [clock_bp(t, n, kappa) for t in range(1, n + 1)]
                self.assertEqual((values[0], values[-1]), (10000, 0))
                self.assertEqual(values, sorted(values, reverse=True))
        for bad in (0, 4, 1.5, True):
            with self.assertRaises(ValueError):
                clock_bp(1, 10, bad)


class ImputeTests(unittest.TestCase):  # N5, Z10
    def test_all_priced_is_exact(self):
        self.assertEqual(impute_revenue(1234, 5000, 9999, True), 1234)
        self.assertEqual(impute_revenue(0, 0, 0, True), 0)

    def test_partial_imputation_matches_the_hand_value(self):
        self.assertEqual(impute_revenue(1000, 2000, 3000, False), 1500)   # same price ratio on the missing third
        self.assertEqual(impute_revenue(0, 2000, 3000, False), 0)         # zero paid is a valid value, not missing
        self.assertEqual(impute_revenue(-5, 1000, 3000, False), -5 + (2000 * -5) // 1000)

    def test_zero_listed_is_never_imputed(self):
        self.assertIsNone(impute_revenue(100, 0, 3000, False))


class SignalPriceTests(unittest.TestCase):  # N6, Z10
    def test_matrix(self):
        self.assertEqual(signal_price(750), 750)
        self.assertEqual(signal_price(0), 0)
        self.assertEqual(signal_price(-4), -4)
        self.assertEqual(signal_price(10 ** 30), 10 ** 30)
        self.assertEqual(signal_price(1949.5), 1949)
        self.assertEqual(signal_price(-0.5), -1)
        self.assertEqual(signal_price(0.0), 0)
        for junk in (True, False, None, "800", "abc", [], {}, float("nan"), float("inf"), float("-inf"), 1j):
            self.assertIsNone(signal_price(junk), junk)


class ExtrapolateTests(unittest.TestCase):  # N7, Z11
    def test_consecutive_rounds(self):
        self.assertEqual(extrapolate_bp(-3000, 8, -2000, 9, 10), 0)        # +1000 per round, two rounds ahead
        self.assertEqual(extrapolate_bp(-3000, 9, -2000, 10, 10), -1000)   # last observation on the final round: one step

    def test_non_consecutive_rounds_and_negative_velocity(self):
        self.assertEqual(extrapolate_bp(0, 5, 2000, 9, 10), 2000 + 500 * 2)
        self.assertEqual(extrapolate_bp(1000, 8, 0, 9, 10), -2000)

    def test_zero_is_a_valid_result_and_none_means_unusable_rounds(self):
        result = extrapolate_bp(-3000, 8, -2000, 9, 10)
        self.assertIsNotNone(result)
        self.assertEqual(result, 0)
        for ra, rb in ((9, 9), (9, 8)):
            self.assertIsNone(extrapolate_bp(0, ra, 0, rb, 10))


class ParamsTests(unittest.TestCase):  # N8
    def test_defaults(self):
        params = EngineParams()
        self.assertEqual((params.kappa, params.eps_bp, params.theta_bp), (1, 300, 5000))

    def test_the_shipped_configuration_is_the_dev_tuned_one_and_the_spec_default_is_unchanged(self):
        from trustseller.params import FROZEN_PARAMS
        self.assertEqual((FROZEN_PARAMS.kappa, FROZEN_PARAMS.eps_bp, FROZEN_PARAMS.theta_bp), (1, 4000, 5000))
        self.assertEqual(EngineParams().eps_bp, 300)                       # the specification default, used by the unit tests
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        from seller import Seller
        from .engine_helpers import D, policy_dict, store_dict
        self.assertEqual(Seller(store_dict(D), policy_dict()).engine.params, FROZEN_PARAMS)

    def test_validation(self):
        for bad in ({"kappa": 0}, {"kappa": 4}, {"kappa": 1.5}, {"kappa": True}, {"kappa": "1"},
                    {"eps_bp": -1}, {"eps_bp": 10001}, {"eps_bp": 1.0}, {"eps_bp": True},
                    {"theta_bp": -1}, {"theta_bp": 100001}, {"theta_bp": 2.5}):
            with self.assertRaises(ValueError, msg=bad):
                EngineParams(**bad)
        self.assertEqual(EngineParams(kappa=3, eps_bp=0, theta_bp=0).eps_bp, 0)   # zero is valid


if __name__ == "__main__":
    unittest.main()
