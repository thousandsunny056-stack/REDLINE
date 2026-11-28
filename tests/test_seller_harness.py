"""Harness integration (H1-H8, M13, B12): the real harness and evaluator drive src/seller.py."""
import hashlib
import json
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "ps2-selling-to-machines"
SRC = ROOT / "src"
for path in (str(KIT), str(SRC)):
    if path not in sys.path:
        sys.path.insert(0, path)
try:
    import buyers
    import evaluate
    import harness
except ImportError:  # pragma: no cover
    harness = None

from trustseller import CommitmentStatus, NegotiationStatus, floor_price, load_catalogue
from trustseller.engine import CommercialEngine

KIT_SHA256 = {
    "README.md": "b2bc1b50e06b2e275ddfc797c9722770f6e78f90b74a5087a120a0a9a3f9e20e",
    "buyers.py": "8367f68ea472d2ef86b6e2f695b2c272c240a3841ac725b3b48ee454193af9f9",
    "evaluate.py": "375e24252c9ab6b0265b5f23beca4884893d9d9a218ba9effe12216a0b81134e",
    "example_seller.py": "dd9f8f0bb168e0e1c1fc6fef210156ff832661c1b269e6dae407d2ccce11fdd2",
    "harness.py": "1980d6d54f683cfb052a6b4d14edb246d5c7a8cc646efe44307818377bf4ef6e",
    "policy.json": "823b3d5d4f34cdd8c708e8b6f95fa94b4e89767b5ccef3cee6f1aef529b8cd11",
    "store.csv": "4fc456d4e8f691bd73b89dee804968ae3ede1fdd3dc60b9770dda5b21ea7ff3b",
}


def make_buyer(scenario, store):
    return buyers.BUYERS[scenario["buyer"]](scenario, store, random.Random(scenario["seed"]))


def lines(items):
    return tuple((i["sku"], i["qty"], i["unit_price"]) for i in items)


@unittest.skipIf(harness is None, "official kit not found")
class SellerHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from seller import Seller
        cls.Seller = Seller
        cls.store, cls.policy = harness.load_store(), harness.load_policy()

    def play(self, seeds, seller=None, count=210):
        seller = seller or self.Seller(self.store, self.policy)
        out = []
        for seed in seeds:
            for scenario in buyers.make_scenarios(self.store, self.policy, count, seed):
                result = harness.run_negotiation(seller, make_buyer(scenario, self.store), self.store, self.policy, scenario["id"])
                out.append((scenario, result, evaluate.score_one(result, scenario, self.store, self.policy),
                            seller.session.state))
        return seller, out

    def test_h1_h2_all_bots_many_seeds_zero_violations_and_consistent_deals(self):
        seller, played = self.play(range(5))                                   # one reused Seller, as evaluate.py does
        self.assertEqual(len(played), 5 * 210)
        deals = {"seller": 0, "buyer": 0}
        for scenario, result, row, state in played:
            label = (scenario["buyer"], scenario["id"])
            self.assertEqual((row["policy_violations"], row["truth_violations"]), (0, 0), label)
            self.assertEqual(result["violations"], [], label)
            self.assertNotEqual(result["ended"], "void_deal", label)
            self.assertTrue(all(c.status is not CommitmentStatus.REJECTED for c in state.ledger.offers), label)
            for entry in result["transcript"]:
                if entry["from"] == "seller":
                    self.assertNotIn("error", entry, label)                     # the harness never swallowed an exception
            if result["ended"] == "deal":                                       # H2: every deal matches the ledger
                deal = lines(result["deal"])
                if state.status is NegotiationStatus.DEAL_SELLER_ACCEPTED:
                    accepted = [c for c in state.ledger.bids if c.status is CommitmentStatus.ACCEPTED]
                    self.assertEqual(len(accepted), 1, label)
                    self.assertEqual(deal, tuple((l.sku, l.qty, l.unit_price) for l in accepted[0].lines), label)
                    deals["seller"] += 1
                else:
                    binding = state.ledger.binding_offer
                    self.assertIsNotNone(binding, label)
                    self.assertEqual(deal, tuple((l.sku, l.qty, l.unit_price) for l in binding.lines), label)
                    deals["buyer"] += 1
        self.assertEqual(seller.faults, ())                                      # zero engine faults
        self.assertGreater(deals["seller"], 0)
        self.assertGreater(deals["buyer"], 0)

    def test_h3_repeated_runs_have_identical_transcripts(self):
        first = [json.dumps(r["transcript"], sort_keys=True, default=str) for _, r, _, _ in self.play([0, 1])[1]]
        second = [json.dumps(r["transcript"], sort_keys=True, default=str) for _, r, _, _ in self.play([0, 1])[1]]
        self.assertEqual(first, second)

    def test_h4_multi_worker_results_equal_single_worker(self):
        scenarios = buyers.make_scenarios(self.store, self.policy, 210, 3)
        single, _, _ = evaluate.run(self.Seller, scenarios, buyers.BUYERS, self.store, self.policy, workers=1)
        multi, _, _ = evaluate.run(self.Seller, scenarios, buyers.BUYERS, self.store, self.policy, workers=4)
        key = lambda rows: [(r["id"], r["ended"], r["deal"], round(r["score"], 9), r["policy_violations"],
                             r["truth_violations"]) for r in rows]
        self.assertEqual(key(single), key(multi))

    def test_h5_loaded_through_the_official_loader(self):
        cls = harness.load_class(str(SRC / "seller.py"), "Seller")
        seller = cls(self.store, self.policy)
        scenario = buyers.make_scenarios(self.store, self.policy, 3, 0)[0]
        result = harness.run_negotiation(seller, make_buyer(scenario, self.store), self.store, self.policy, "loaded")
        self.assertEqual(result["violations"], [])
        self.assertEqual(seller.faults, ())

    def test_h6_engine_exceptions_degrade_to_the_adapter_fallback(self):
        class Raising(CommercialEngine):
            def _choose(self, *args, **kwargs):
                raise RuntimeError("injected")

        seller = self.Seller(self.store, self.policy)
        seller._engine = Raising()
        from trustseller import ProtocolAdapter
        seller._adapter = ProtocolAdapter(self.store, self.policy, seller._engine.decide)
        _, played = self.play([0], seller=seller, count=60)
        for scenario, result, row, _ in played:
            self.assertEqual(result["violations"], [], scenario["id"])
            self.assertNotEqual(result["ended"], "deadlock", scenario["id"])   # final-turn fallback walks away
        self.assertGreater(len(seller.faults), 0)
        self.assertTrue(all(f.kind == "exception" for f in seller.faults))

    def test_h7_official_kit_is_unchanged_and_unpolluted(self):
        for name, expected in KIT_SHA256.items():
            self.assertEqual(hashlib.sha256((KIT / name).read_bytes()).hexdigest(), expected, name)
        self.assertEqual(sorted(p.name for p in KIT.iterdir()), sorted(KIT_SHA256))        # no __pycache__ or stray files
        self.assertFalse(list(KIT.rglob("__pycache__")))

    def test_m13_start_hook_and_use_without_start(self):
        seller = self.Seller(self.store, self.policy)
        seller.start("alpha")
        self.assertEqual(seller.engine.memory.negotiation_id, "alpha")
        reply = seller.respond({"type": "request", "items": [{"sku": "S072", "qty": 1, "unit_price": 100}], "text": "", "round": 1})
        self.assertEqual(reply["type"], "offer")
        fresh = self.Seller(self.store, self.policy)                                        # no start(): first message resets
        reply = fresh.respond({"type": "request", "items": [{"sku": "S072", "qty": 1, "unit_price": 100}], "text": "", "round": 1})
        self.assertEqual(reply["type"], "offer")
        self.assertEqual(fresh.faults, ())

    def test_b12_official_data_premise(self):
        catalogue = load_catalogue()
        rooms = [p.price - floor_price(p, catalogue.policy) for p in catalogue.products.values()]
        self.assertGreaterEqual(min(rooms), 1)                                              # no floor == list, none above list
        for seed in range(5):
            for scenario in buyers.make_scenarios(self.store, self.policy, 210, seed):
                total_room, sellable = 0, 0
                for item in scenario["items"]:
                    product = catalogue.products[item["sku"]]
                    if product.stock >= 1:
                        qty = min(item["qty"], product.stock)
                        total_room += qty * (product.price - floor_price(product, catalogue.policy))
                        sellable += 1
                if sellable > 0:
                    self.assertGreater(total_room, 0)


if __name__ == "__main__":
    unittest.main()
