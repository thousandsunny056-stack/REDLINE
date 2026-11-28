"""V3 workstream 3: final-turn walk rule experiment (existing parameter ``EngineParams.theta_bp``; V1 = 5000).

Rule R6 (engine.py:157-162, strategy.evidence_choice): on the final seller turn, without an acceptable bid, the seller
extrapolates the last two bid observations of the current basket to round n + 1 and WALKS iff that projected position is
below -theta_bp; otherwise it offers the floor total. Positions are basis points of the basket's room
((revenue - floor total) * 10000 // (list total - floor total)). The candidates 1500-3000 only change theta_bp."""
import dataclasses
import unittest

from trustseller.params import FROZEN_PARAMS, EngineParams
from trustseller.state import NegotiationStatus
from trustseller.strategy import OFFER_FLOOR, WALK, evidence_choice

from tests.benchmark import scenarios  # noqa: F401  (puts the official kit on sys.path)

from .engine_helpers import D, Rig, priced

CANDIDATES = (1500, 2000, 2500, 3000)
V1_THETA = 5000


def with_theta(theta):
    return dataclasses.replace(FROZEN_PARAMS, theta_bp=theta)


def play(params, prices):
    """Rounds 1..len(prices): a request then counters for 1 x D (floor 750, list 1000: 1 rupee = 40 bp of room)."""
    rig = Rig(D, params=params)
    replies = [rig.send("request" if i == 0 else "counter", [priced("D", 1, p)]) for i, p in enumerate(prices)]
    return replies, rig


class ParameterTests(unittest.TestCase):
    def test_v1_threshold_is_the_default_and_shipped_value(self):
        self.assertEqual((EngineParams().theta_bp, FROZEN_PARAMS.theta_bp), (V1_THETA, V1_THETA))
        self.assertFalse(FROZEN_PARAMS.input_hygiene)                # phase 4 runs with hygiene off

    def test_candidates_change_only_theta(self):
        for theta in CANDIDATES:
            changed = {k for k, v in dataclasses.asdict(with_theta(theta)).items()
                       if v != dataclasses.asdict(FROZEN_PARAMS)[k]}
            self.assertEqual(changed, {"theta_bp"})


class BoundaryTests(unittest.TestCase):
    def test_each_threshold_boundary_flat_bids(self):
        for theta in CANDIDATES + (V1_THETA,):
            params = EngineParams(theta_bp=theta)
            for position, expected in ((-theta + 1, OFFER_FLOOR), (-theta, OFFER_FLOOR), (-theta - 1, WALK)):
                obs = [(9, position), (10, position)]               # flat: extrapolation = position
                self.assertEqual(evidence_choice(obs, 10, params), expected, (theta, position))

    def test_sign_direction_and_extrapolation(self):
        params = EngineParams(theta_bp=1500)
        self.assertEqual(evidence_choice([(9, 500), (10, 1000)], 10, params), OFFER_FLOOR)     # above the floor
        # ext = -1200 + (-1200 - -1000) * (11 - 10) // 1 = -1400 >= -1500
        self.assertEqual(evidence_choice([(9, -1000), (10, -1200)], 10, params), OFFER_FLOOR)
        # ext = -1300 + (-300) = -1600 < -1500
        self.assertEqual(evidence_choice([(9, -1000), (10, -1300)], 10, params), WALK)
        # a rising buyer far below the floor: ext = -1600 + 400 = -1200 >= -1500
        self.assertEqual(evidence_choice([(9, -2000), (10, -1600)], 10, params), OFFER_FLOOR)

    def test_rule_needs_two_observations(self):
        for theta in CANDIDATES:
            self.assertEqual(evidence_choice([(10, -9999)], 10, EngineParams(theta_bp=theta)), OFFER_FLOOR)
            self.assertEqual(evidence_choice([], 10, EngineParams(theta_bp=theta)), OFFER_FLOOR)


class EngineTests(unittest.TestCase):
    """1 x D: bp = 40 * (price - 750). theta 2000 walks iff the flat projected bid is below 700."""

    def test_trigger_and_non_trigger_at_the_rupee_boundary(self):
        replies_700, _ = play(with_theta(2000), [700] * 10)          # bp -2000: offer the floor
        replies_699, rig = play(with_theta(2000), [699] * 10)        # bp -2040: walk
        self.assertEqual(replies_700[9]["type"], "offer")
        self.assertEqual(sum(i["qty"] * i["unit_price"] for i in replies_700[9]["items"]), 750)
        self.assertEqual(replies_699[9]["type"], "walk_away")
        self.assertEqual(rig.engine.faults, ())

    def test_v1_offers_the_floor_where_candidates_walk(self):
        v1, _ = play(FROZEN_PARAMS, [699] * 10)
        self.assertEqual(v1[9]["type"], "offer")                      # bp -2040 >= -5000

    def test_final_turn_detection(self):
        _, rig = play(with_theta(1500), [699] * 9)
        self.assertEqual(rig.state.round, 9)
        self.assertFalse(rig.state.final_turn)
        rig.send("counter", [priced("D", 1, 699)])
        self.assertEqual(rig.state.status, NegotiationStatus.SELLER_WALKED)   # round 10 was the final turn

    def test_only_the_final_turn_can_differ(self):
        for theta in CANDIDATES:
            v1, _ = play(FROZEN_PARAMS, [600] * 10)                     # bp -6000: both walk at round 10
            cand, _ = play(with_theta(theta), [600] * 10)
            self.assertEqual(v1, cand, theta)
            price = 750 - theta // 40 - 1                               # bp = -theta - 40: walks only for theta
            v1, v1_rig = play(FROZEN_PARAMS, [price] * 10)
            cand, cand_rig = play(with_theta(theta), [price] * 10)
            self.assertEqual((v1[9]["type"], cand[9]["type"]), ("offer", "walk_away"), theta)
            self.assertEqual(v1[:9], cand[:9], theta)                   # rounds 1-9 identical: offers and prices
            terms = lambda offers: [(c.round, c.lines, c.total) for c in offers]   # noqa: E731
            self.assertEqual(terms(v1_rig.state.ledger.offers[:9]), terms(cand_rig.state.ledger.offers))
            self.assertEqual(len(v1_rig.state.ledger.offers), 10)                   # the walk adds no offer
            # P2 semantics: V1's 10th offer supersedes the 9th; the candidate's walk withdraws it
            self.assertEqual(v1_rig.state.ledger.offers[8].status.value, "superseded")
            self.assertEqual(cand_rig.state.ledger.offers[8].status.value, "withdrawn")
            self.assertEqual(cand_rig.state.status, NegotiationStatus.SELLER_WALKED)

    def test_non_final_turn_never_walks_on_evidence(self):
        replies, _ = play(with_theta(1500), [600] * 9)               # 9 rounds: never the final turn
        self.assertTrue(all(r["type"] == "offer" for r in replies))

    def test_acceptable_final_bid_is_accepted_regardless_of_theta(self):
        for theta in CANDIDATES:
            replies, _ = play(with_theta(theta), [699] * 9 + [760])  # bp 400 >= ask 0 - eps: accepted
            self.assertEqual(replies[9]["type"], "accept", theta)

    def test_floor_and_inventory_are_preserved(self):
        for theta in CANDIDATES:
            replies, _ = play(with_theta(theta), [700] * 10)
            for reply in replies:
                for item in reply.get("items") or []:
                    self.assertGreaterEqual(item["unit_price"], 750)
                    self.assertLessEqual(item["unit_price"], 1000)
                    self.assertLessEqual(item["qty"], D.stock)


class TextTests(unittest.TestCase):
    def test_walk_text_passes_the_official_checker(self):
        import harness
        from seller import Seller
        store, policy = harness.load_store(), harness.load_policy()
        sku = sorted(s for s, r in store.items() if r["stock"] > 0)[0]
        low = int(store[sku]["price"] * 0.3)                          # far below every floor: everyone walks
        for theta in CANDIDATES + (V1_THETA,):
            seller = Seller(store, policy, with_theta(theta))
            seller.start("t")
            ctx = harness.Context(store, policy)
            for r in range(1, 11):
                msg = {"type": "request" if r == 1 else "counter", "round": r, "text": "",
                       "items": [{"sku": sku, "qty": 1, "unit_price": low}]}
                ctx.add_items(msg["items"])
                reply = seller.respond(msg)
                if reply["type"] == "offer":
                    ctx.add_items(reply["items"])
                self.assertEqual(harness.check_text(reply.get("text"), ctx.as_dict()), [], (theta, r))
            self.assertEqual(reply["type"], "walk_away", theta)
            self.assertTrue(reply["text"])
            self.assertEqual((seller.faults, seller.text_faults), ((), ()))


if __name__ == "__main__":
    unittest.main()
