"""Tests of the benchmark tooling itself (not performance evidence): statistics on synthetic data, the hold-out lock,
variant equivalence, perturbed buyers."""
import json
import random
import tempfile
import unittest
from pathlib import Path

from tests.benchmark import arms, run_benchmark, scenarios, stats
from tests.benchmark.run_benchmark import check_holdout_allowed, frozen_hash, record_holdout
from trustseller.params import EngineParams

import harness


class StatsTests(unittest.TestCase):
    def test_bootstrap_is_deterministic_and_brackets_the_mean(self):
        rng = random.Random(1)
        diffs = [rng.gauss(2.0, 5.0) for _ in range(400)]
        first, second = stats.paired_bootstrap_ci(diffs), stats.paired_bootstrap_ci(diffs)
        self.assertEqual(first, second)
        mean = sum(diffs) / len(diffs)
        self.assertLess(first[0], mean)
        self.assertGreater(first[1], mean)
        self.assertLess(first[1] - first[0], 3.0)                      # about 2 * 1.96 * 5 / 20 = 0.98

    def test_bootstrap_excludes_zero_for_a_real_effect_and_not_for_noise(self):
        rng = random.Random(2)
        signal = [rng.gauss(3.0, 4.0) for _ in range(500)]
        noise = [rng.gauss(0.0, 4.0) for _ in range(500)]
        self.assertGreater(stats.paired_bootstrap_ci(signal)[0], 0)
        low, high = stats.paired_bootstrap_ci(noise)
        self.assertTrue(low < 0 < high)

    def test_sign_test_exact_values(self):
        self.assertAlmostEqual(stats.sign_test_p([1] * 10), 2 / 1024)
        self.assertAlmostEqual(stats.sign_test_p([1, -1] * 5), 1.0)
        self.assertEqual(stats.sign_test_p([0, 0, 0]), 1.0)
        self.assertAlmostEqual(stats.sign_test_p([1] * 8 + [-1] * 2), 2 * (1 + 10 + 45) / 1024)

    def test_sample_size_matches_the_specification_numbers(self):
        self.assertEqual(stats.sample_size(0.11 * 100, 2.0), 238)      # sd 0.11 score units = 11 points
        self.assertEqual(stats.sample_size(0.11 * 100, 1.0), 950)
        with self.assertRaises(ValueError):
            stats.sample_size(1.0, 0)

    def test_non_inferiority_and_adoption_criteria(self):
        self.assertTrue(stats.non_inferior(-0.4))
        self.assertTrue(stats.non_inferior(-0.5))
        self.assertFalse(stats.non_inferior(-0.6))
        good = {"ci_low": 0.4, "mean": 1.5}
        self.assertTrue(stats.adopt({"dev": good, "holdout": good, "perturbed": good}, {"a": 0.5})["adopt"])
        self.assertFalse(stats.adopt({"dev": good, "holdout": {"ci_low": -0.1, "mean": 1.2}}, {"a": 0.5})["adopt"])
        self.assertFalse(stats.adopt({"dev": {"ci_low": 0.1, "mean": 0.8}}, {"a": 0.5})["adopt"])
        self.assertFalse(stats.adopt({"dev": good}, {"a": 0.5, "b": -0.1})["adopt"])


class LockTests(unittest.TestCase):
    def test_holdout_requires_the_frozen_hash_and_runs_only_once(self):
        params = EngineParams()
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "lock.json"
            self.assertIn("frozen-hash", check_holdout_allowed("holdout", None, lock, False, params))
            self.assertIn("frozen-hash", check_holdout_allowed("holdout", "bad", lock, False, params))
            self.assertIsNone(check_holdout_allowed("holdout", frozen_hash(params), lock, False, params))
            record_holdout("holdout", {"seeds": [100], "arms": {"A3": {}}}, lock, False, params)
            error = check_holdout_allowed("holdout", frozen_hash(params), lock, False, params)
            self.assertIn("already run", error)
            self.assertIsNone(check_holdout_allowed("perturbed-holdout", frozen_hash(params), lock, False, params))
            self.assertIsNone(check_holdout_allowed("holdout", frozen_hash(params), lock, True, params))   # explicit override
            record_holdout("holdout", {"seeds": [100], "arms": {"A3": {}}}, lock, True, params)
            runs = json.loads(lock.read_text())["runs"]
            self.assertTrue(runs["holdout#override"]["overridden"])                                      # stamped, never silent
            self.assertFalse(runs["holdout"]["overridden"])                                              # original preserved

    def test_the_frozen_hash_depends_on_the_parameters(self):
        self.assertNotEqual(frozen_hash(EngineParams()), frozen_hash(EngineParams(kappa=2)))
        self.assertEqual(frozen_hash(EngineParams()), frozen_hash(EngineParams()))

    def test_seed_sets_are_disjoint_where_required(self):
        sets = scenarios.SEED_SETS
        self.assertFalse(set(sets["holdout"]) & set(scenarios.CONSUMED_SEEDS))
        self.assertFalse(set(sets["holdout"]) & set(sets["dev"]))
        self.assertFalse(set(sets["perturbed-holdout"]) & set(sets["perturbed-dev"]))
        self.assertEqual(len(sets["holdout"]), 20)


class ArmTests(unittest.TestCase):
    def test_variant_engine_with_default_switches_equals_the_real_seller(self):
        rows_real, _ = run_benchmark.play_arm("A3", "official", [0, 1], 90)
        rows_variant, _ = run_benchmark.play_arm("A3V", "official", [0, 1], 90)
        self.assertEqual(rows_real, rows_variant)

    def test_every_arm_builds_and_plays_without_violations_or_faults(self):
        for arm in arms.ARM_NAMES:
            rows, _ = run_benchmark.play_arm(arm, "official", [3], 60)
            agg = run_benchmark.aggregate(rows)
            self.assertEqual((agg["policy"], agg["truth"], agg["faults"]), (0, 0, 0), arm)
            self.assertEqual(agg["n"], 60)

    def test_arms_are_deterministic(self):
        first, _ = run_benchmark.play_arm("E3", "official", [4], 60)
        second, _ = run_benchmark.play_arm("E3", "official", [4], 60)
        self.assertEqual(first, second)

    def test_paired_comparison_is_over_identical_scenarios(self):
        ref, _ = run_benchmark.play_arm("A0", "official", [5], 60)
        test, _ = run_benchmark.play_arm("A3", "official", [5], 60)
        self.assertEqual(set(ref), set(test))
        compared = run_benchmark.paired(ref, test)
        self.assertEqual(compared["overall"]["n"], 60)

    def test_aggregate_guards_zero_denominators(self):
        self.assertEqual(run_benchmark.aggregate({})["deal_rate"], 0.0)
        self.assertEqual(run_benchmark.aggregate({})["false_rejection_rate"], 0.0)


class PerturbedFamilyTests(unittest.TestCase):
    def test_perturbed_scenarios_are_deterministic_and_play_cleanly(self):
        store, policy = harness.load_store(), harness.load_policy()
        a, classes = scenarios.make("perturbed", store, policy, 60, 200)
        b, _ = scenarios.make("perturbed", store, policy, 60, 200)
        self.assertEqual(a, b)
        self.assertEqual(sorted(classes), sorted(scenarios.PERTURBED))
        rows, _ = run_benchmark.play_arm("A3", "perturbed", [200], 60)
        agg = run_benchmark.aggregate(rows)
        self.assertEqual((agg["policy"], agg["truth"], agg["faults"]), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
