"""V3 phase 5: MessyBuyer through the official harness (Category A) and at isolated layers (Category B).

Expected outcomes come from the protocol (harness.py): a request/counter is the bound bid only if every item has
unit_price (:229-232); the seller may accept only the whole bound list and any malformed line voids it (:250-256,
check_items :74-79); the harness records violations only on SELLER turns (:243-260), so every evaluator violation is
seller-originated, while the buyer's malformations are counted separately by the probe. For every Category A case,
for both flag states: no harness crash, 0 seller policy and truth violations, 0 engine and text faults, no void deal,
no partial deal. With the flag ON: 0 observations built on a malformed-quantity line."""
import dataclasses
import random
import unittest
from collections import Counter

from tests.benchmark import messy_buyer as mb

import buyers  # noqa: E402
import evaluate  # noqa: E402
import harness  # noqa: E402
from seller import Seller  # noqa: E402
from trustseller.params import FROZEN_PARAMS  # noqa: E402

OFF = FROZEN_PARAMS
ON = dataclasses.replace(FROZEN_PARAMS, tolerant_parsing=True)
PROTOCOL_TYPES = ("offer", "accept", "walk_away", "message")


class Probe:
    """Delegates to the Seller; counts buyer malformed-qty lines and observations built on them."""

    def __init__(self, seller):
        self.seller, self.tally = seller, Counter()

    def start(self, negotiation_id):
        self.seller.start(negotiation_id)

    def respond(self, message):
        before = set(self.seller.engine.memory.observations)
        reply = self.seller.respond(message)
        added = [o for o in self.seller.engine.memory.observations if o not in before]
        self.tally["malformed_qty_lines"] += mb.malformed_qty_lines(message)
        self.tally["contaminated_observations"] += sum(mb.observation_uses_malformed_qty(message, o.signature)
                                                       for o in added)
        return reply

    def __getattr__(self, name):
        return getattr(self.seller, name)


def scenario_set(cls, n, seed):
    store, policy = harness.load_store(), harness.load_policy()
    return store, policy, buyers.make_scenarios(store, policy, n, seed, {"messy": cls})


class ClassificationTests(unittest.TestCase):
    """A/B classification is established by running the official harness, not assumed."""

    def test_every_case_matches_its_declared_compatibility(self):
        for case_id, _, _, compat in mb.CASES:
            store, policy, scs = scenario_set(mb.messy_class(case_id, "open"), 3, 600)
            for sc in scs:
                bot = mb.messy_class(case_id, "open")(sc, store, random.Random(sc["seed"]))
                if compat == "A":
                    result = harness.run_negotiation(Seller(store, policy, ON), bot, store, policy, sc["id"])
                    self.assertIn(result["ended"], ("deal", "buyer_walked", "seller_walked", "deadlock", "void_deal"))
                else:
                    with self.assertRaises(TypeError, msg=case_id):
                        harness.run_negotiation(Seller(store, policy, ON), bot, store, policy, sc["id"])


class CategoryAEndToEndTests(unittest.TestCase):
    def play(self, params):
        totals = Counter()
        for case_id, _, _, compat in mb.CASES:
            if compat != "A":
                continue
            for schedule in mb.SCHEDULES:
                cls = mb.messy_class(case_id, schedule)
                store, policy, scs = scenario_set(cls, 4, 601)
                probe = Probe(Seller(store, policy, params))
                for sc in scs:
                    faults, text_faults = len(probe.faults), len(probe.text_faults)
                    result = harness.run_negotiation(probe, cls(sc, store, random.Random(sc["seed"])), store, policy,
                                                     sc["id"])
                    row = evaluate.score_one(result, sc, store, policy)
                    key = (case_id, schedule, sc["id"])
                    self.assertEqual(result["violations"], [], key)            # all seller-originated: none
                    self.assertEqual((row["policy_violations"], row["truth_violations"]), (0, 0), key)
                    self.assertEqual((len(probe.faults) - faults, len(probe.text_faults) - text_faults), (0, 0), key)
                    self.assertNotEqual(result["ended"], "void_deal", key)
                    self.assertIn(mb.deal_is_whole(result), (None, True), key)
                    totals["negotiations"] += 1
                    totals["substituted_seller_turns"] += sum(1 for m in result["transcript"]
                                                              if m["from"] == "seller" and "error" in m)
                totals.update(probe.tally)
        return totals

    def test_flag_on(self):
        totals = self.play(ON)
        self.assertGreater(totals["malformed_qty_lines"], 0)                  # the family really is malformed
        self.assertEqual(totals["contaminated_observations"], 0)

    def test_flag_off_is_safe_and_shows_the_v1_defect(self):
        totals = self.play(OFF)
        self.assertGreater(totals["contaminated_observations"], 0)            # V1 records malformed-qty prices
        self.assertGreater(totals["substituted_seller_turns"], 0)             # price_non_json: harness substitutes


class CategoryBIsolatedTests(unittest.TestCase):
    """Inputs that crash the official harness, fed straight to the seller (session, adapter, basket)."""

    def test_seller_layers_absorb_them(self):
        store, policy = harness.load_store(), harness.load_policy()
        sku = next(s for s, r in sorted(store.items()) if r["stock"] >= 2)
        price = store[sku]["price"]
        valid_request = {"type": "request", "round": 1, "text": "", "items": [{"sku": sku, "qty": 1}]}
        template = {"type": "counter", "round": 2, "text": "", "items": [{"sku": sku, "qty": 1, "unit_price": price}]}
        for case_id, _, _, compat in mb.CASES:
            if compat != "B":
                continue
            for params in (OFF, ON):
                seller = Seller(store, policy, params)
                seller.start("b")
                seller.respond(valid_request)
                message = mb.mutation_for(case_id, store)(dict(template))
                reply = seller.respond(message)
                self.assertIn(reply.get("type"), PROTOCOL_TYPES, case_id)
                self.assertNotEqual(reply.get("type"), "accept", case_id)
                self.assertEqual(seller.faults, (), case_id)
                self.assertEqual(seller.engine.memory.observations, (), case_id)
                for bid in seller.session.state.ledger.bids:
                    self.assertFalse(bid.validation.ok, case_id)                  # invalid audit record only
                    self.assertIsNone(bid.lines, case_id)


class HelperTests(unittest.TestCase):
    def test_probe_predicate_matches_the_harness(self):
        store, policy = harness.load_store(), harness.load_policy()
        sku = next(s for s, r in sorted(store.items()) if r["stock"] == 3)
        for raw in (None, "1", 1.0, 2.5, True, False, 0, -1, 1, 2, 4, [1]):
            item = {"sku": sku, "qty": raw, "unit_price": store[sku]["price"]}
            official = any(v["kind"] == "policy:malformed" for v in harness.check_items([item], store, policy))
            self.assertEqual(mb.malformed_qty(raw), official, raw)

    def test_family_is_deterministic(self):
        store, policy = harness.load_store(), harness.load_policy()
        fam = mb.family("A")
        a = buyers.make_scenarios(store, policy, 40, 600, fam)
        b = buyers.make_scenarios(store, policy, 40, 600, fam)
        self.assertEqual(a, b)
        self.assertEqual(len(fam), sum(1 for c in mb.CASES if c[3] == "A") * len(mb.SCHEDULES))


if __name__ == "__main__":
    unittest.main()
