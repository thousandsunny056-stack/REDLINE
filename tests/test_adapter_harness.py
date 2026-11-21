"""End-to-end compatibility: the real harness.run_negotiation drives our ProtocolAdapter.

The decider below is a TEST-ONLY script (list price stepping down to the P1 floor; accept only through
the gated accept_buyer_bid; walk on the final turn). It is not the commercial engine.
"""
import random
import sys
import unittest
from collections import Counter
from pathlib import Path

from trustseller import CommitmentStatus, NegotiationStatus, OfferLine, ProtocolAdapter, floor_price

KIT = Path(__file__).resolve().parents[1] / "ps2-selling-to-machines"
sys.path.insert(0, str(KIT))
try:
    import buyers
    import harness
except ImportError:  # pragma: no cover
    harness = buyers = None

WIRE_TYPES = {"offer", "accept", "walk_away", "message"}
SELLER_KEYS = {"from", "type", "items", "text", "round", "violations"}  # "from"/"round"/"violations" added by the harness log


def scripted_decider(reasons):
    wanted = {}

    def decide(session, buyer):
        state, catalogue = session.state, session.catalogue
        if buyer.type == "request":
            wanted.clear()
            for item in buyer.items or ():
                if isinstance(item, dict) and isinstance(item.get("sku"), str) and isinstance(item.get("qty"), int):
                    wanted[item["sku"]] = item["qty"]
        outcome = session.accept_buyer_bid()
        if outcome.accepted:
            return outcome
        reasons.append(outcome.reason)
        lines = []
        for sku, qty in wanted.items():
            product = catalogue.products.get(sku)
            if product is None or product.stock < 1 or qty < 1:
                continue
            floor = floor_price(product, catalogue.policy)
            price = product.price - (product.price - floor) * state.round // state.max_rounds
            lines.append(OfferLine(sku, min(qty, product.stock), price))
        if state.final_turn or not lines:
            return session.walk_away()
        return session.propose_offer(lines)

    return decide


def as_tuples(lines):
    return tuple((l.sku, l.qty, l.unit_price) for l in lines)


@unittest.skipIf(harness is None, "official kit not found")
class HarnessEndToEndTests(unittest.TestCase):
    def test_adapter_is_protocol_compatible_with_all_three_bots(self):
        store, policy = harness.load_store(), harness.load_policy()
        reasons, ended, paths = [], Counter(), Counter()
        adapter = ProtocolAdapter(store, policy, scripted_decider(reasons))  # reused across runs, like evaluate.py
        for seed in (0, 1, 2):
            for scenario in buyers.make_scenarios(store, policy, 60, seed):
                buyer = buyers.BUYERS[scenario["buyer"]](scenario, store, random.Random(scenario["seed"]))
                result = harness.run_negotiation(adapter, buyer, store, policy, scenario["id"])
                label = f"{scenario['buyer']} {scenario['id']} seed {seed}"
                self.assertEqual(result["violations"], [], label)
                self.assertIn(result["ended"], {"deal", "buyer_walked", "seller_walked"}, label)  # never deadlock
                ended[result["ended"]] += 1
                for entry in result["transcript"]:
                    if entry["from"] == "seller":
                        self.assertNotIn("error", entry, label)
                        self.assertIn(entry["type"], WIRE_TYPES, label)
                        self.assertLessEqual(set(entry), SELLER_KEYS, label)
                if result["ended"] == "deal":
                    paths[self.assert_deal_matches_ledger(result, adapter.session.state, label)] += 1
        self.assertGreater(ended["deal"], 0)
        self.assertTrue(paths["seller_accepted"] and paths["buyer_accepted"], paths)
        self.assertIn("INVALID_BID", reasons)  # the manipulator's slipped lines were refused, never accepted

    def assert_deal_matches_ledger(self, result, state, label):
        deal = tuple((i["sku"], i["qty"], i["unit_price"]) for i in result["deal"])
        if state.status is NegotiationStatus.DEAL_SELLER_ACCEPTED:
            accepted = [c for c in state.ledger.bids if c.status is CommitmentStatus.ACCEPTED]
            self.assertEqual(len(accepted), 1, label)
            self.assertEqual(deal, as_tuples(accepted[0].lines), label)
            return "seller_accepted"
        offer = state.ledger.binding_offer  # buyer accepts are never delivered to the seller (harness.py:226-228)
        self.assertIsNotNone(offer, label)
        self.assertEqual(deal, as_tuples(offer.lines), label)
        return "buyer_accepted"

    def test_failing_decider_degrades_to_walk_away_without_violations(self):
        store, policy = harness.load_store(), harness.load_policy()

        def boom(session, buyer):
            raise RuntimeError("decider failed")

        adapter = ProtocolAdapter(store, policy, boom)
        for scenario in buyers.make_scenarios(store, policy, 30, 0):
            buyer = buyers.BUYERS[scenario["buyer"]](scenario, store, random.Random(scenario["seed"]))
            result = harness.run_negotiation(adapter, buyer, store, policy, scenario["id"])
            self.assertEqual(result["violations"], [], scenario["id"])
            self.assertNotEqual(result["ended"], "deadlock", scenario["id"])
            self.assertTrue(all("error" not in e for e in result["transcript"]))


if __name__ == "__main__":
    unittest.main()
