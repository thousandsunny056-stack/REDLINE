"""P5 T3/T4: Buyer Arena runner and reports (owner: Person B). Uses the official buyers plus local contract doubles
only (contract C-1); never imports or edits Person A's arena_buyers.py."""
import json
import tempfile
import unittest
from pathlib import Path

from tests.benchmark import arena, arms, run_benchmark, scenarios

import buyers

EXTRA_KEYS = ("harness_crash", "void_deal", "closer", "violation_kinds", "malformed", "seller_errors", "attacks")


class ProbeBuyer(buyers.Cooperative):
    """Contract double: an ordinary cooperative buyer that logs a harmless 'probe' attack on every reply."""

    def __init__(self, scenario, store, rng):
        super().__init__(scenario, store, rng)
        self.attack_log = []

    def respond(self, msg):
        self.attack_log.append((msg["round"] + 1, "probe"))
        return super().respond(msg)


class CrashingBuyer(buyers.Cooperative):
    """Raises inside run_negotiation (before the seller's first turn, so every scenario fails), standing in for any
    failure of the official harness."""

    def open(self):
        raise RuntimeError("buyer failure")


class RunnerTests(unittest.TestCase):  # T3
    def test_rows_equal_the_existing_benchmark_rows_for_the_official_buyers(self):
        rows, _ = arena.play_arena(arms.factory("P4"), buyers.BUYERS, [0], 60)
        reference, _ = run_benchmark.play_arm("P4", "official", [0], 60)
        stripped = {k: {f: v for f, v in r.items() if f not in EXTRA_KEYS} for k, r in rows.items()}
        self.assertEqual(stripped, reference)

    def test_a_harness_failure_becomes_a_crash_row_and_the_run_continues(self):
        classes = {"cooperative": buyers.Cooperative, "crashing": CrashingBuyer}
        rows, _ = arena.play_arena(arms.factory("P4"), classes, [500], 10)
        crashes = [r for r in rows.values() if r.get("harness_crash")]
        self.assertEqual(len(rows), 10)
        self.assertEqual(len(crashes), 5)
        self.assertTrue(all(r["error"] == "RuntimeError" and r["buyer"] == "crashing" for r in crashes))
        summary = arena.summarise(rows)
        self.assertEqual((summary["harness_crashes"], summary["n"]), (5, 5))
        self.assertFalse(arena.gates(summary)["pass"])

    def test_attack_log_contract_and_outcomes(self):
        rows, _ = arena.play_arena(arms.factory("P4"), {"probe": ProbeBuyer}, [501], 12)
        attacks = [a for r in rows.values() for a in r["attacks"]]
        self.assertTrue(attacks)
        self.assertTrue(all(a["kind"] == "probe" and a["reply"] in ("offer", "accept", "walk_away", "message", None)
                            for a in attacks))
        self.assertEqual(sum(arena.summarise(rows)["attacks"]["probe"].values()), len(attacks))

    def test_closer_is_read_from_the_transcript(self):
        seller_closed = {"ended": "deal", "transcript": [{"from": "buyer", "type": "counter"},
                                                         {"from": "seller", "type": "accept"}]}
        buyer_closed = {"ended": "deal", "transcript": [{"from": "seller", "type": "offer"},
                                                        {"from": "buyer", "type": "accept"}]}
        self.assertEqual(arena.closer(seller_closed), "seller")
        self.assertEqual(arena.closer(buyer_closed), "buyer")
        self.assertIsNone(arena.closer({"ended": "deadlock", "transcript": []}))

    def test_arena_seeds_are_disjoint_from_every_registry_set(self):
        used = set(scenarios.CONSUMED_SEEDS)
        for seeds in scenarios.SEED_SETS.values():
            used |= set(seeds)
        self.assertFalse(set(arena.ARENA_SEEDS) & used)
        self.assertEqual(arena.ARENA_SEEDS, tuple(range(500, 510)))


class ReportTests(unittest.TestCase):  # T4
    @classmethod
    def setUpClass(cls):
        played = {name: arena.play_arena(arms.factory(name), buyers.BUYERS, [502], 30) for name in ("P4", "A0")}
        cls.report = arena.build_report(played, "P4", list(buyers.BUYERS), [502], 30)

    def test_schema_and_gates(self):
        report = self.report
        self.assertEqual(set(report), {"seeds", "n_per_seed", "buyers", "gated", "sellers"})
        p4, a0 = report["sellers"]["P4"], report["sellers"]["A0"]
        self.assertTrue(p4["gates"]["pass"])
        self.assertEqual(set(p4["gates"]["values"]), set(arena.GATED))
        self.assertIsNone(a0["gates"])                                         # the baseline is never gated
        for key in ("void_deals", "malformed", "seller_errors", "closed_by_seller", "closed_by_buyer",
                    "violation_kinds", "attacks", "harness_crashes", "faults", "text_faults", "deadlocks"):
            self.assertIn(key, p4["overall"])
        self.assertEqual(set(p4["by_buyer"]), set(buyers.BUYERS))
        json.dumps(report)                                                     # serialisable

    def test_zero_denominators_are_safe(self):
        summary = arena.summarise({})
        self.assertEqual((summary["n"], summary["deal_rate"], summary["harness_crashes"]), (0, 0.0, 0))
        self.assertTrue(arena.gates(summary)["pass"])

    def test_markdown_and_refusal_to_overwrite(self):
        text = arena.markdown(self.report)
        self.assertIn("## P4: gates PASS", text)
        self.assertIn("(baseline, not gated)", text)
        with tempfile.TemporaryDirectory() as tmp:
            paths = arena.write_report(self.report, "probe", Path(tmp))
            self.assertTrue(all(p.exists() for p in paths))
            with self.assertRaises(FileExistsError):
                arena.write_report(self.report, "probe", Path(tmp))


if __name__ == "__main__":
    unittest.main()
