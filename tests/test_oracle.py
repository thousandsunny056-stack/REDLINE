"""Phase 3: the test-only oracle ceiling (tests/benchmark/oracle.py) is correct, sound and isolated from the seller."""
import ast
import copy
import unittest
from pathlib import Path

from tests.benchmark import oracle

import buyers  # noqa: E402  (oracle puts the kit on sys.path)
import evaluate  # noqa: E402
import harness  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_IMPORTS = {"__future__", "itertools", "json", "math", "random", "statistics", "sys", "pathlib", "typing",
                   "buyers", "evaluate", "harness"}
PUBLIC_KEYS = {"type", "items", "text", "round"}
PRIVATE_KEYS = {"reservation", "anchor", "deadline", "exponent", "stubborn", "seed", "feasible"}


def scenario(items, reservation):
    return {"id": "t", "buyer": "cooperative", "items": items, "reservation": reservation, "anchor": reservation,
            "deadline": 6, "exponent": 0.7, "stubborn": False, "seed": 1}


class CeilingDefinitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store, cls.policy = harness.load_store(), harness.load_policy()

    def test_hand_computed_ceiling(self):
        # S001: list 2299, cost 843, stock 1, accessories (floor ceil(max(843/0.65, 2299*0.75)) = 1725)
        row = self.store["S001"]
        self.assertEqual((row["price"], row["cost"], row["stock"]), (2299, 843, 1))
        result = oracle.ceiling(scenario([{"sku": "S001", "qty": 3}], 0.9), self.store, self.policy)
        self.assertEqual(result["basket"], [{"sku": "S001", "qty": 1}])          # capped at stock
        self.assertEqual(result["profit"], 2070 - 843)                            # floor(0.9*2299 + 1) = 2070
        self.assertAlmostEqual(result["value"], 1227 / 1456)                       # potential (2299-843) x 1
        self.assertTrue(result["opportunity"])

    def test_no_opportunity_below_the_floor(self):
        result = oracle.ceiling(scenario([{"sku": "S001", "qty": 1}], 0.7), self.store, self.policy)
        self.assertEqual((result["value"], result["basket"], result["opportunity"]), (0.0, None, False))

    def test_ceiling_does_not_mutate_the_scenario(self):
        sc = buyers.make_scenarios(self.store, self.policy, 30, 4)
        before = copy.deepcopy(sc)
        for s in sc:
            oracle.ceiling(s, self.store, self.policy)
        self.assertEqual(sc, before)


class SoundnessTests(unittest.TestCase):
    def test_no_played_deal_exceeds_its_ceiling(self):
        for name in ("V1", "A0"):
            results, ceilings = oracle.play(oracle.SELLERS[name], (0, 1))
            summary = oracle.compare(results, ceilings)
            self.assertEqual(summary["bound_violations"], 0, name)
            self.assertGreaterEqual(summary["ceiling_score"], summary["achieved_score"], name)


class IsolationTests(unittest.TestCase):
    def test_oracle_imports_no_seller_code(self):
        tree = ast.parse((ROOT / "tests" / "benchmark" / "oracle.py").read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add((node.module or "").split(".")[0])
        self.assertLessEqual(names, ALLOWED_IMPORTS)

    def test_no_production_file_references_the_oracle_or_tests(self):
        for path in sorted((ROOT / "src").rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("oracle", text, path)
            self.assertNotIn("tests.", text, path)

    def test_the_seller_never_receives_private_buyer_fields(self):
        store, policy = harness.load_store(), harness.load_policy()
        seller_cls = harness.load_class(str(oracle.SELLERS["V1"]), "Seller")
        seen = []

        class Recording(seller_cls):
            def respond(self, message):
                seen.append(message)
                return super().respond(message)

        evaluate.run(Recording, buyers.make_scenarios(store, policy, 60, 0), buyers.BUYERS, store, policy)
        self.assertTrue(seen)
        for message in seen:
            self.assertLessEqual(set(message), PUBLIC_KEYS)
            self.assertFalse(set(message) & PRIVATE_KEYS)


class DecisionInvarianceTests(unittest.TestCase):
    def test_enabling_the_oracle_changes_no_seller_decision(self):
        store, policy = harness.load_store(), harness.load_policy()
        seller_cls = harness.load_class(str(oracle.SELLERS["V1"]), "Seller")
        scenarios = buyers.make_scenarios(store, policy, 210, 0)
        computed = []

        def with_oracle(cls):
            class OracleObserved(cls):
                def __init__(self, sc, st, rng):
                    computed.append(oracle.ceiling(sc, st, policy))       # oracle runs before every negotiation
                    super().__init__(sc, st, rng)
            return OracleObserved

        plain = evaluate.run(seller_cls, copy.deepcopy(scenarios), buyers.BUYERS, store, policy)
        observed = evaluate.run(seller_cls, copy.deepcopy(scenarios),
                                {k: with_oracle(v) for k, v in buyers.BUYERS.items()}, store, policy)
        self.assertEqual(len(computed), 210)
        self.assertEqual(plain[1], observed[1])                                # every transcript, turn by turn
        self.assertEqual(plain[0], observed[0])                                # every score row


if __name__ == "__main__":
    unittest.main()
