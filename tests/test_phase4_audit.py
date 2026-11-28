"""Phase 4 audit checks: metric definitions match the evaluator, pairing is intact, and the false rejection shared by
every candidate threshold is reproduced from the original scenario (tests/benchmark/phase4_audit.py)."""
import random
import unittest

from tests.benchmark import final_walk_experiment as fwe
from tests.benchmark import phase4_audit as audit
from tests.benchmark import scenarios
from tests.benchmark.run_benchmark import aggregate, metrics_row

import buyers  # noqa: E402
import evaluate  # noqa: E402
import harness  # noqa: E402
from seller import Seller  # noqa: E402


class MessageValidityTests(unittest.TestCase):
    def setUp(self):
        self.store = harness.load_store()
        self.sku = sorted(s for s, r in self.store.items() if r["stock"] >= 1)[0]

    def test_valid_bid_has_no_problems(self):
        msg = {"from": "buyer", "type": "counter", "round": 3, "text": "x",
               "items": [{"sku": self.sku, "qty": 1, "unit_price": 500}]}
        self.assertEqual(audit.message_problems(msg, self.store), [])

    def test_malformed_lines_are_reported(self):
        msg = {"from": "buyer", "type": "counter", "round": 3, "text": 5,
               "items": [{"sku": "NOPE", "qty": 0, "unit_price": -1}, "junk"]}
        problems = audit.message_problems(msg, self.store)
        for needle in ("text is not a string", "unknown sku", "bad qty", "bad unit_price", "not an object"):
            self.assertTrue(any(needle in p for p in problems), needle)


class FeasibleDealMetricTests(unittest.TestCase):
    def test_benchmark_metric_equals_the_evaluators_summarise(self):
        """aggregate()'s feasible_deal_rate is evaluate.summarise's: deals among evaluator-feasible scenarios."""
        store, policy = harness.load_store(), harness.load_policy()
        seller_cls = harness.load_class(str(audit.oracle.SELLERS["V1"]), "Seller")
        scs = buyers.make_scenarios(store, policy, 90, 3)
        results, transcripts, _ = evaluate.run(seller_cls, scs, buyers.BUYERS, store, policy)
        official = evaluate.summarise(results)
        rows = {sc["id"]: metrics_row(t, sc, r, store, 0) for sc, r, t in zip(scs, results, transcripts)}
        ours = aggregate(rows)
        self.assertEqual(ours["feasible"], official["feasible"])                  # a count of SCENARIOS
        self.assertAlmostEqual(ours["feasible_deal_rate"], official["feasible_deal_rate"])
        self.assertEqual(ours["deals"], official["deals"])
        self.assertAlmostEqual(ours["score"], official["score"])


class PairingIntegrityTests(unittest.TestCase):
    def test_all_arms_play_identical_unmutated_scenarios(self):
        rows, base, _, integrity = audit.play_audited(buyers.BUYERS, (0,))
        self.assertEqual((integrity["duplicate_keys"], integrity["scenario_mutated"], integrity["nid_mismatch"]),
                         (0, 0, 0))
        self.assertTrue(integrity["keys_identical_across_arms"])
        self.assertEqual({len(b) for b in base.values()}, {fwe.N_PER_SEED})


class SharedFalseRejectionTests(unittest.TestCase):
    """perturbed 204/neg-102 (retracting buyer): every candidate walks; V1's floor offer is accepted."""

    def test_reproduces_from_the_original_scenario(self):
        store, policy = harness.load_store(), harness.load_policy()
        classes = scenarios.family_buyers("perturbed")
        sc = next(s for s in buyers.make_scenarios(store, policy, fwe.N_PER_SEED, 204, classes)
                  if s["id"] == "neg-102")
        outcomes = {}
        for name, params in fwe.ARMS.items():
            probe = fwe.FinalTurnProbe(Seller(store, policy, params))
            row, _ = fwe._play_one(probe, classes[sc["buyer"]], sc, store, policy, "s204-neg-102")
            outcomes[name] = (row["ended"], row["final"]["ext"], row["final"]["reply"])
        self.assertEqual(outcomes["V1"], ("deal", -3114, "offer"))
        for name in ("T1500", "T2000", "T2500", "T3000"):
            self.assertEqual(outcomes[name], ("seller_walked", -3114, "walk_away"), name)
        # the buyer's accept limit at round 10 (buyers.py:37-40, 80), read test-only from the private scenario
        bot = classes[sc["buyer"]](sc, store, random.Random(0))
        self.assertAlmostEqual(bot.ratio(10), sc["reservation"])                 # deadline 10: ratio(10) = limit


if __name__ == "__main__":
    unittest.main()
