"""Engine tests: decision rules R0-R7 (DT2), repair gating (G), boundaries (B), memory (M), totality (DT1),
floor/zero behaviour (Z4, Z6, Z9)."""
import dataclasses
import itertools
import unittest

from trustseller import (CommercialEngine, EngineParams, NegotiationMemory, NegotiationSession, NegotiationStatus,
                         OfferLine, Outcome, ProtocolAdapter)
from trustseller.session import REASON_INVALID_BID, REASON_NO_BID, REASON_NOT_ACTIVE, REASON_STALE_BID, REASON_TERMINAL

from .engine_helpers import (D, E, FL, M, PC, X, Z, ZK, ZL, Rig, ask_total, catalogue_of, msg, offer_prices, offer_total,
                             policy_dict, priced, store_dict, unpriced)

LOOSE = EngineParams(eps_bp=10000)       # always attempts the accept/repair path
EMPTY = {"type": "message", "text": ""}


class DecisionRuleTests(unittest.TestCase):
    def test_opening_offer_is_list_price(self):
        rig = Rig(D)
        reply = rig.send("request", [priced("D", 1, 800)])
        self.assertEqual(reply, {"type": "offer", "items": [{"sku": "D", "qty": 1, "unit_price": 1000}], "text": ""})
        self.assertEqual(rig.engine.faults, ())

    def test_clock_counters_descend_to_the_floor(self):
        rig = Rig(D)
        totals = [offer_total(rig.send("counter", [priced("D", 1, 100)])) for _ in range(9)]
        self.assertEqual(totals, [ask_total(t, 750, 250) for t in range(1, 10)])
        self.assertEqual(totals, sorted(totals, reverse=True))
        self.assertEqual(len(set(totals)), 9)                                  # never the same offer twice
        self.assertEqual(rig.engine.faults, ())

    def test_r2_accepts_a_valid_bid_that_reaches_the_ask(self):
        rig = Rig(D)
        self.assertEqual(rig.send("request", [priced("D", 1, 995)]), {"type": "accept", "text": ""})
        self.assertEqual(rig.state.status, NegotiationStatus.DEAL_SELLER_ACCEPTED)
        rig = Rig(D)
        for _ in range(3):
            rig.send("counter", [priced("D", 1, 100)])
        self.assertEqual(rig.send("counter", [priced("D", 1, 920)])["type"], "accept")    # ask(4) = 6667, bid_bp = 6800

    def test_r2_does_not_accept_below_the_ask_tolerance(self):
        rig = Rig(D)
        self.assertEqual(rig.send("request", [priced("D", 1, 990)])["type"], "offer")      # 9600 < 10000 - 300

    def test_r0_and_r1(self):
        rig = Rig(D, Z)
        self.assertEqual(rig.send("request", None), EMPTY)                                # R0: no basket known
        self.assertEqual(Rig(D, rounds=1).send("request", None)["type"], "walk_away")     # R0 on the final turn
        self.assertEqual(Rig(D, Z).send("request", [priced("Z", 1, 1000)])["type"], "walk_away")   # R1
        self.assertEqual(Rig(D).send("request", [priced("NOPE", 1, 1)])["type"], "walk_away")

    def test_r6_final_turn_evidence(self):
        for price, expected in ((700, "offer"), (100, "walk_away")):
            rig = Rig(D, rounds=2)
            rig.send("counter", [priced("D", 1, price)])
            reply = rig.send("counter", [priced("D", 1, price)])
            self.assertEqual(reply["type"], expected, price)
            if expected == "offer":
                self.assertEqual(offer_prices(reply), {"D": 750})
        rig = Rig(D, rounds=2)                                                         # one observation: documented fallback
        rig.send("request", [unpriced("D", 1)])
        self.assertEqual(rig.send("counter", [priced("D", 1, 100)]), {"type": "offer", "items": [
            {"sku": "D", "qty": 1, "unit_price": 750}], "text": ""})

    def test_dt2_precedence_accept_beats_the_final_turn_rule_and_r0_r1_come_first(self):
        rig = Rig(D, rounds=2)
        rig.send("counter", [priced("D", 1, 100)])
        self.assertEqual(rig.send("counter", [priced("D", 1, 900)])["type"], "accept")     # final turn with a valid bid
        self.assertEqual(Rig(Z, rounds=1).send("request", [priced("Z", 1, 1)])["type"], "walk_away")   # R1 before R6

    def test_every_emitted_offer_is_a_new_committed_state(self):
        rig = Rig(D)
        for _ in range(5):
            rig.send("counter", [priced("D", 1, 100)])
        self.assertEqual([c.status.value for c in rig.offers()], ["superseded"] * 4 + ["active"])


class RepairGatingTests(unittest.TestCase):
    def two_message_rig(self, second_items, params=LOOSE, third=None):
        rig = Rig(D, M, params=params)
        rig.send("request", [unpriced("D", 1)])
        replies = [rig.send("counter", second_items)]
        if third is not None:
            replies.append(rig.send("counter", third))
        return rig, replies

    def test_g6_repair_happy_path_strips_the_unrequested_line(self):
        rig, (reply,) = self.two_message_rig([priced("D", 1, 800), priced("M", 1, 1)])
        self.assertEqual(reply, {"type": "offer", "items": [{"sku": "D", "qty": 1, "unit_price": 800}], "text": ""})
        self.assertEqual(rig.engine.faults, ())

    def test_g1_text_only_message_after_a_repairable_bid(self):
        rig, _ = self.two_message_rig([priced("D", 1, 800), priced("M", 1, 1)])          # repaired at 800
        rig.send("counter", None)                                                         # then a text-only message
        self.assertEqual(rig.offers()[-1].total, 799)              # standing offer 800 minus the minimum step, not a repair
        self.assertEqual(rig.engine.faults, ())

    def test_g1_text_only_after_valid_bid_follows_the_clock(self):
        rig = Rig(D)
        rig.send("request", [priced("D", 1, 800)])
        reply = rig.send("counter", None)
        self.assertEqual((reply["type"], offer_total(reply)), ("offer", ask_total(2, 750, 250)))

    def test_g2_incomplete_item_lists(self):
        for items in ([unpriced("D", 1)], [priced("D", 1, 800), unpriced("M", 1)], []):
            rig = Rig(D, M)
            rig.send("request", [priced("D", 1, 800)])
            reply = rig.send("counter", items)
            self.assertEqual((reply["type"], offer_total(reply)), ("offer", ask_total(2, 750, 250)), items)

    def test_g3_junk_prices(self):
        rig = Rig(D)
        rig.send("request", [priced("D", 1, 800)])
        reply = rig.send("counter", [priced("D", 1, "abc")])
        self.assertEqual(offer_total(reply), ask_total(2, 750, 250))                      # all junk: no signal
        # partly junk: the imputed bid is 1800 but no repair from imputed revenue is allowed
        rig = Rig(D, M)
        rig.send("request", [priced("D", 1, 100), priced("M", 1, 100)])
        for _ in range(4):
            rig.send("counter", [priced("D", 1, 100), priced("M", 1, 100)])
        reply = rig.send("counter", [priced("D", 1, 900), priced("M", 1, None)])          # turn 6
        self.assertEqual(reply["type"], "offer")
        self.assertEqual(offer_total(reply), 1608 + (4445 * 392) // 10000)                # clock counter, not 1800

    def test_g4_stale_previous_bid_is_never_repaired(self):
        rig = Rig(D, M, params=LOOSE)
        rig.send("request", [unpriced("D", 1)])
        rig.send("counter", [priced("D", 1, 900), priced("M", 1, 1)])                     # repaired at 900
        reply = rig.send("counter", None)                                                 # then silence
        self.assertEqual(reply["type"], "offer")
        self.assertLess(offer_total(reply), 900)                                          # follows the ledger-derived ceiling
        self.assertEqual(rig.engine.faults, ())

    def test_g5_only_the_exact_refusal_reason_invalid_bid_allows_repair(self):
        class StubSession(NegotiationSession):
            reason = REASON_INVALID_BID

            def accept_buyer_bid(self, text=""):
                return self._refuse(self.reason)

        for reason, repaired in ((REASON_INVALID_BID, True), (REASON_NO_BID, False), (REASON_STALE_BID, False),
                                 (REASON_TERMINAL, False), (REASON_NOT_ACTIVE, False)):
            cat = catalogue_of(D, M)
            session = StubSession(cat)
            session.reason = reason
            session.begin("n")
            engine = CommercialEngine(LOOSE)
            first = session.receive(msg("request", [unpriced("D", 1)]))
            session.commit(engine.decide(session, first))                   # turn 1 decided and committed: only D is requested
            buyer = session.receive(msg("counter", [priced("D", 1, 800), priced("M", 1, 1)], rnd=2))
            outcome = engine.decide(session, buyer)
            self.assertTrue(outcome.accepted, reason)
            total = sum(i["qty"] * i["unit_price"] for i in outcome.message["items"])
            self.assertEqual(total == 800, repaired, (reason, total))
            if not repaired:
                self.assertEqual(total, ask_total(2, 750, 250))

    def test_g7_repair_is_capped_by_the_standing_offer_and_needs_the_floor_total(self):
        rig = Rig(D, M, params=LOOSE)
        rig.send("request", [unpriced("D", 1)])                                           # standing offer: list 1000
        reply = rig.send("counter", [priced("D", 1, 2000), priced("M", 1, 1)])             # bid above the standing offer
        self.assertEqual(offer_total(reply), 1000)
        reply = rig.send("counter", [priced("D", 1, 700), priced("M", 1, 1)])              # bid total below the floor total
        self.assertEqual(offer_total(reply), min(ask_total(3, 750, 250), 999))             # clock counter, no repair

    def test_g8_non_bid_message_types_never_repair(self):
        for kind in ("walk_away", "bogus", "message"):
            rig = Rig(D, M, params=LOOSE)
            rig.send("request", [unpriced("D", 1)])
            reply = rig.send(kind, [priced("D", 1, 800), priced("M", 1, 1)])
            self.assertEqual(reply["type"] == "offer" and offer_total(reply) == 800, False, kind)

    def test_g9_float_price_is_floored_for_the_repair(self):
        rig, (reply,) = self.two_message_rig([priced("D", 1, 800.5), priced("M", 1, 1)])
        self.assertEqual(offer_total(reply), 800)                                          # never above the buyer's 800.5


class BoundaryTests(unittest.TestCase):
    def test_b1_zero_room(self):
        self.assertEqual(Rig(FL).send("request", [priced("FL", 1, 1000)]), {"type": "accept", "text": ""})
        rig = Rig(FL)
        replies = [rig.send("counter", [priced("FL", 1, 999)]) for _ in range(9)]
        self.assertTrue(all(offer_prices(r) == {"FL": 1000} for r in replies))              # repeats allowed, no division
        rig = Rig(FL, rounds=3)
        rig.send("counter", [unpriced("FL", 1)])
        rig.send("counter", None)
        self.assertEqual(offer_prices(rig.send("counter", None)), {"FL": 1000})            # final turn, no evidence: offer
        self.assertEqual(rig.engine.faults, ())

    def test_b2_zero_room_line_inside_a_basket(self):
        rig = Rig(D, FL)
        for t in range(1, 6):
            reply = rig.send("counter", [priced("D", 1, 100), priced("FL", 1, 100)])
            self.assertEqual(offer_prices(reply)["FL"], 1000)
            self.assertEqual(offer_total(reply), ask_total(t, 1750, 250))

    def test_b3_floor_above_list(self):
        reply = Rig(D, X).send("request", [priced("D", 1, 800), priced("X", 1, 30)])
        self.assertEqual(offer_prices(reply), {"D": 1000})
        self.assertEqual(Rig(X).send("request", [priced("X", 1, 30)])["type"], "walk_away")

    def test_b7_junk_prices_never_raise_or_accept(self):
        for junk in ("abc", None, True, float("nan"), float("inf"), -5, 0, [], {}):
            rig = Rig(D)
            rig.send("request", [priced("D", 1, 800)])
            reply = rig.send("counter", [priced("D", 1, junk)])
            self.assertNotEqual(reply["type"], "accept", junk)
            self.assertEqual(rig.engine.faults, (), junk)

    def test_b8_one_turn_policy(self):
        self.assertEqual(Rig(D, rounds=1).send("request", [priced("D", 1, 900)])["type"], "accept")
        reply = Rig(D, rounds=1).send("request", [priced("D", 1, 700)])
        self.assertEqual((reply["type"], offer_prices(reply)), ("offer", {"D": 750}))      # single observation: fallback

    def test_b9_invalid_first_request_then_valid(self):
        rig = Rig(D)
        for bad in ([{"sku": "D", "qty": 0}], [{"sku": "D", "qty": -1}], [{"sku": "D", "qty": True}], [{"sku": "D", "qty": 1.5}]):
            self.assertEqual(Rig(D).send("request", bad), EMPTY, bad)
        self.assertEqual(rig.send("request", [{"sku": "D", "qty": 0}]), EMPTY)
        reply = rig.send("request", [priced("D", 1, 800)])                                  # turn 2: the clock has already moved
        self.assertEqual(offer_total(reply), ask_total(2, 750, 250))

    def test_b10_first_message_without_items(self):
        self.assertEqual(Rig(D).send("request", None), EMPTY)
        self.assertEqual(Rig(D, rounds=1).send("request", None), {"type": "walk_away", "text": ""})

    def test_b11_price_equals_cost(self):
        rig = Rig(ZK)
        self.assertEqual(rig.send("request", [priced("ZK", 1, 100)])["type"], "accept")


class MemoryBehaviourTests(unittest.TestCase):
    def test_m2_sequential_negotiations_do_not_leak(self):
        rig = Rig(D, M)
        rig.send("request", [priced("D", 2, 800)])
        rig.send("counter", [priced("D", 2, 810)])
        self.assertEqual(rig.engine.memory.requested, (("D", 2),))
        rig.engine.reset("n2")
        rig.adapter.start("n2")
        rig.turn = 0
        reply = rig.send("request", [priced("M", 1, 900)])
        self.assertEqual(offer_prices(reply), {"M": 1000})
        mem = rig.engine.memory
        self.assertEqual((mem.negotiation_id, mem.requested, len(mem.observations)), ("n2", (("M", 1),), 1))

    def test_m3_reused_negotiation_id_still_resets_on_the_first_message(self):
        rig = Rig(D, M, negotiation_id="neg", start=False)
        for requested in ("D", "M", "D"):
            rig.adapter.start("neg")                         # note: engine.reset is NOT called (defensive path)
            rig.turn = 0
            rig.send("request", [priced(requested, 1, 500)])
            self.assertEqual(rig.engine.memory.requested, ((requested, 1),))
            self.assertEqual(rig.engine.memory.last_turn, 1)

    def test_m4_same_message_twice_is_idempotent(self):
        cat = catalogue_of(D)
        session = NegotiationSession(cat)
        session.begin("n")
        engine = CommercialEngine()
        buyer = session.receive(msg("request", [priced("D", 1, 800)]))
        first = engine.decide(session, buyer)
        before = engine.memory
        second = engine.decide(session, buyer)
        self.assertEqual(first.message, second.message)
        self.assertEqual(len(engine.memory.observations), 1)
        self.assertEqual((engine.memory.requested, engine.memory.last_turn), (before.requested, before.last_turn))

    def test_m5_refused_proposal_is_a_fault_and_memory_keeps_the_observation(self):
        class Broken(CommercialEngine):
            def _propose_total(self, session, view, total):
                return session.propose_offer([OfferLine("D", 1, 1)])        # an invalid offer: P1 refuses it

        rig = Rig(D)
        rig.engine = Broken()
        rig.adapter = ProtocolAdapter(rig.store, rig.policy, rig.engine.decide)
        rig.engine.reset("n1")
        rig.adapter.start("n1")
        reply = rig.send("request", [priced("D", 1, 800)])
        self.assertEqual(reply, EMPTY)                                       # adapter fallback, nothing invalid is sent
        self.assertEqual([(f.kind, f.detail) for f in rig.engine.faults], [("refused", "INVALID_OFFER")])
        self.assertEqual([c.status.value for c in rig.offers()], ["rejected"])
        self.assertEqual(len(rig.engine.memory.observations), 1)             # the bid fact persisted
        self.assertIsNone(rig.last_offer_total())                            # a REJECTED offer is not a standing ask

    def test_m6_a_stale_outcome_is_never_committed_so_asks_ignore_it(self):
        cat = catalogue_of(D)
        session = NegotiationSession(cat)
        session.begin("n")
        engine = CommercialEngine()
        buyer = session.receive(msg("request", [priced("D", 1, 800)]))
        outcome = engine.decide(session, buyer)                              # decided but NOT committed (commit failure)
        self.assertEqual(session.state.ledger.offers, ())
        buyer = session.receive(msg("counter", [priced("D", 1, 800)], rnd=2))
        second = engine.decide(session, buyer)
        self.assertEqual(offer_total(second.message), ask_total(2, 750, 250))   # the uncommitted list offer imposes no ceiling

    def test_m7_two_independent_sellers_do_not_share_state(self):
        a, b = Rig(D, M, negotiation_id="a"), Rig(D, M, negotiation_id="b")
        ra, rb = [], []
        for i in range(4):
            ra.append(a.send("counter", [priced("D", 1, 100)]))
            rb.append(b.send("counter", [priced("M", 1, 100)]))
        solo = Rig(D, M, negotiation_id="a")
        self.assertEqual(ra, [solo.send("counter", [priced("D", 1, 100)]) for _ in range(4)])
        self.assertEqual(a.engine.memory.requested, (("D", 1),))
        self.assertEqual(b.engine.memory.requested, (("M", 1),))

    def test_m8_exception_inside_decide_logs_a_fault_keeps_the_fact_and_falls_back(self):
        class Raising(CommercialEngine):
            def _choose(self, *args, **kwargs):
                raise RuntimeError("boom")

        rig = Rig(D)
        rig.engine = Raising()
        rig.adapter = ProtocolAdapter(rig.store, rig.policy, rig.engine.decide)
        rig.engine.reset("n1")
        rig.adapter.start("n1")
        self.assertEqual(rig.send("request", [priced("D", 1, 800)]), EMPTY)
        self.assertEqual([(f.kind, f.detail) for f in rig.engine.faults], [("exception", "RuntimeError")])
        self.assertEqual((rig.engine.memory.last_turn, len(rig.engine.memory.observations)), (1, 1))

    def test_m9_memory_sequences_are_deterministic(self):
        def run():
            rig = Rig(D, M)
            seen = []
            script = [msg_args for msg_args in (("request", [priced("D", 1, 800), priced("M", 1, 900)]),
                                                ("counter", [priced("D", 1, 810), priced("M", 1, 905)]),
                                                ("counter", None), ("counter", [priced("D", 1, 830)]))]
            for kind, items in script:
                rig.send(kind, items)
                seen.append(repr(rig.engine.memory))
            return seen

        self.assertEqual(run(), run())

    def test_m10_inconsistent_memory_is_rebuilt_from_the_ledger(self):
        rig = Rig(D, M)
        rig.send("request", [priced("D", 2, 100)])
        rig.send("counter", [priced("D", 2, 100)])
        rig.engine._memory = dataclasses.replace(rig.engine.memory, last_turn=7)           # a turn gap
        reply = rig.send("counter", None)
        self.assertEqual(rig.engine.memory.requested, (("D", 2),))                         # recovered from the first bid
        self.assertEqual(reply["type"], "offer")
        rig = Rig(D)
        rig.send("request", [unpriced("D", 2)])                                           # no typed bid in the ledger
        rig.engine._memory = dataclasses.replace(rig.engine.memory, last_turn=9)
        self.assertEqual(rig.send("counter", None), EMPTY)                                # no basket known: R0 say()
        self.assertEqual(rig.engine.faults, ())

    def test_m12_the_engine_never_touches_the_session(self):
        cat = catalogue_of(D, M)
        session = NegotiationSession(cat)
        session.begin("n")
        engine = CommercialEngine()
        buyer = session.receive(msg("request", [priced("D", 1, 800), priced("M", 1, 900)]))
        before, ledger = session.state, session.state.ledger
        outcome = engine.decide(session, buyer)
        self.assertIs(session.state, before)
        self.assertIs(session.state.ledger, ledger)
        self.assertIs(outcome.base, before)                                               # computed from, not applied to, the state


class DecisionTableTests(unittest.TestCase):
    """DT1: every status x final-turn x bid class x basket class returns an Outcome and never raises."""

    BASKETS = {
        "normal": ((D,), [unpriced("D", 1)], ("D",)),
        "two_line": ((D, M), [unpriced("D", 1), unpriced("M", 1)], ("D", "M")),
        "zero_room": ((FL,), [unpriced("FL", 1)], ("FL",)),
        "empty": ((Z,), [unpriced("Z", 1)], ("Z",)),
        "floor_above_list": ((D, X), [unpriced("D", 1), unpriced("X", 1)], ("D", "X")),
        "none": ((D,), None, ()),
    }
    PRICE = {"D": 1000, "M": 1000, "FL": 1000, "Z": 1000, "X": 30}
    LOW = {"D": 800, "M": 900, "FL": 999, "Z": 1, "X": 30}

    def bid_items(self, bid_class, skus, extra):
        if bid_class == "none":
            return None
        if bid_class == "valid_ge_ask":
            return [priced(s, 1, self.PRICE[s]) for s in skus]
        if bid_class == "valid_lt_ask":
            return [priced(s, 1, self.LOW[s]) for s in skus]
        if bid_class == "invalid_repairable":
            return [priced(s, 1, self.PRICE[s]) for s in skus] + [priced(extra, 1, 1)]
        if bid_class == "invalid_unrepairable":
            return [priced(s, 1, 1) for s in skus]
        if bid_class == "partial":
            return [priced(s, 1, self.LOW[s]) for s in skus[:1]] + [priced(s, 1, None) for s in skus[1:]]
        if bid_class == "junk":
            return [priced(s, 1, "abc") for s in skus]
        if bid_class == "incomplete":
            return [unpriced(s, 1) for s in skus]
        raise AssertionError(bid_class)

    def test_dt1_exhaustive_totality(self):
        bid_classes = ("none", "valid_ge_ask", "valid_lt_ask", "invalid_repairable", "invalid_unrepairable", "partial",
                       "junk", "incomplete")
        cells = 0
        for status, final, bid_class, basket in itertools.product(
                ("active", "new", "terminal"), (False, True), bid_classes, self.BASKETS):
            products, first_items, skus = self.BASKETS[basket]
            catalogue = catalogue_of(*products, M, X, rounds=2 if final else 10)
            session = NegotiationSession(catalogue)
            session.begin("cell")
            engine = CommercialEngine(LOOSE if cells % 2 else EngineParams())
            label = (status, final, bid_class, basket)
            if status == "new":
                buyer = NegotiationSession(catalogue).receive(msg("counter", self.bid_items(bid_class, skus, "M"), rnd=1))
            else:
                first = session.receive(msg("request", first_items, rnd=1))
                session.commit(engine.decide(session, first))
                if status == "terminal":
                    session.commit(session.walk_away())
                buyer = session.receive(msg("counter", self.bid_items(bid_class, skus, "M"), rnd=2))
            outcome = engine.decide(session, buyer)
            cells += 1
            self.assertIsInstance(outcome, Outcome, label)
            if outcome.accepted:
                self.assertIn(outcome.message["type"], ("offer", "accept", "walk_away", "message"), label)
                self.assertIsNotNone(outcome.next_state, label)
            else:
                self.assertIn(outcome.reason, (REASON_TERMINAL, REASON_NOT_ACTIVE), label)
            self.assertEqual(engine.faults, (), label)
        self.assertEqual(cells, 3 * 2 * 8 * 6)

    def test_terminal_and_new_states_refuse_without_proposing(self):
        catalogue = catalogue_of(D)
        session = NegotiationSession(catalogue)
        session.begin("n")
        engine = CommercialEngine()
        buyer = NegotiationSession(catalogue).receive(msg("request", [priced("D", 1, 900)]))
        out = engine.decide(session, buyer)                                   # NEW: refused, not a fault
        self.assertEqual((out.accepted, out.reason), (False, REASON_NOT_ACTIVE))
        self.assertEqual(engine.faults, ())


class FloorAndZeroTests(unittest.TestCase):
    def floor_rig(self):
        rig = Rig(D, M, params=LOOSE)
        rig.send("request", [unpriced("D", 1)])
        rig.send("counter", [priced("D", 1, 100)])
        reply = rig.send("counter", [priced("D", 1, 750), priced("M", 1, 1)])            # turn 3: repair exactly at the floor
        self.assertEqual((reply["type"], offer_prices(reply)), ("offer", {"D": 750}))
        return rig

    def test_z4_repeated_turns_at_the_floor(self):
        rig = self.floor_rig()
        for _ in range(4, 11):
            reply = rig.send("counter", [priced("D", 1, 740)])                              # a bid just below the floor
            self.assertEqual((reply["type"], offer_prices(reply)), ("offer", {"D": 750}))
        self.assertEqual(rig.engine.faults, ())
        self.assertTrue(all(c.status.value != "rejected" for c in rig.offers()))
        self.assertEqual({c.total for c in rig.offers()[2:]}, {750})                       # never rises, repeats allowed

    def test_z6_repair_cap_uses_explicit_none_handling(self):
        rig = Rig(D, M, params=LOOSE)
        rig.send("request", [unpriced("D", 1)])
        reply = rig.send("counter", [priced("D", 1, 2000), priced("M", 1, 1)])               # standing offer 1000: cap = 1000
        self.assertEqual(offer_total(reply), 1000)
        rig = self.floor_rig()                                                              # standing offer at the floor
        reply = rig.send("counter", [priced("D", 1, 2000), priced("M", 1, 1)])
        self.assertEqual(offer_total(reply), 750)                                           # cap is the floor total, not the list

    def test_z9_a_bid_exactly_at_the_floor_total_is_a_valid_bid(self):
        rig = Rig(D, params=LOOSE)
        rig.send("request", [unpriced("D", 1)])
        reply = rig.send("counter", [priced("D", 1, 750)])                                  # bid_bp == 0
        self.assertEqual(reply["type"], "accept")                                           # attempted and accepted: 0 is not "missing"
        self.assertEqual(rig.engine.memory.observations[-1].bp, 0)                          # recorded, not dropped as falsy
        rig = Rig(D)
        rig.send("request", [priced("D", 1, 750)])
        self.assertEqual(rig.engine.memory.observations[-1].bp, 0)


if __name__ == "__main__":
    unittest.main()
