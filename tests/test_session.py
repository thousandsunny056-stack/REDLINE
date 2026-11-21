import unittest

from trustseller import (CommitmentStatus, NegotiationSession, NegotiationStatus, OfferLine)

from .helpers import line, make_catalogue, make_policy, make_product

D = make_product("D", price=1000, cost=400, stock=3)   # floor 750
M = make_product("M", price=1000, cost=600, stock=3)   # floor 858
Z = make_product("Z", stock=0)
CAT = make_catalogue(D, M, Z)


def bid(items, rnd, kind="counter", text="t"):
    return {"type": kind, "items": items, "text": text, "round": rnd}


def started(*messages, catalogue=CAT):
    session = NegotiationSession(catalogue)
    session.begin("n1")
    for message in messages:
        session.receive(message)
    return session


def apply(session, outcome):
    assert session.commit(outcome)
    return outcome


class ReceiveTests(unittest.TestCase):
    def test_first_message_activates_and_records_the_bid(self):
        session = started(bid([line("D", 1, 800)], 1, "request"))
        state = session.state
        self.assertEqual((state.status, state.turns, state.round), (NegotiationStatus.ACTIVE, 1, 1))
        self.assertTrue(state.ledger.latest_bid.validation.ok)
        self.assertEqual(state.ledger.latest_bid.total, 800)

    def test_round_mismatch_and_missing_round_are_anomalies_not_errors(self):
        session = started({"type": "counter", "items": [line("D", 1, 800)], "round": 5})
        self.assertEqual(session.state.round, 5)
        self.assertTrue(any("differs from turn" in a for a in session.state.anomalies))
        session = started({"type": "counter", "items": [line("D", 1, 800)]})
        self.assertEqual(session.state.round, 1)
        self.assertTrue(any("unusable" in a for a in session.state.anomalies))

    def test_unpriced_counter_is_not_recorded_as_a_bid(self):
        session = started(bid([{"sku": "D", "qty": 1}], 1, "request"))
        self.assertEqual(session.state.ledger.bids, ())
        self.assertTrue(any("complete unit_price" in a for a in session.state.anomalies))

    def test_buyer_walk_away_ends_and_withdraws_the_offer(self):
        session = started(bid([line("D", 1, 800)], 1))
        apply(session, session.propose_offer([OfferLine("D", 1, 900)]))
        session.receive({"type": "walk_away", "text": "bye", "round": 2})
        self.assertEqual(session.state.status, NegotiationStatus.BUYER_WALKED)
        self.assertEqual(session.state.ledger.offers[0].status, CommitmentStatus.WITHDRAWN)

    def test_buyer_accept_with_an_offer_is_a_buyer_deal(self):
        session = started(bid([line("D", 1, 800)], 1))
        apply(session, session.propose_offer([OfferLine("D", 1, 900)]))
        session.receive({"type": "accept", "text": "ok", "round": 2})
        self.assertEqual(session.state.status, NegotiationStatus.DEAL_BUYER_ACCEPTED)
        self.assertEqual(session.state.ledger.offers[0].status, CommitmentStatus.ACCEPTED)

    def test_buyer_accept_without_an_offer_is_only_an_anomaly(self):
        session = started({"type": "accept", "text": "ok", "round": 1})
        self.assertEqual(session.state.status, NegotiationStatus.ACTIVE)
        self.assertTrue(any("without an active offer" in a for a in session.state.anomalies))

    def test_message_after_end_is_flagged_and_status_kept(self):
        session = started({"type": "walk_away", "round": 1})
        session.receive(bid([line("D", 1, 800)], 2))
        self.assertEqual(session.state.status, NegotiationStatus.BUYER_WALKED)
        self.assertTrue(any("after the negotiation ended" in a for a in session.state.anomalies))

    def test_final_turn_flag(self):
        cat = make_catalogue(D, policy=make_policy(rounds=3))
        self.assertFalse(started(bid([line("D", 1, 800)], 2), catalogue=cat).state.final_turn)
        self.assertTrue(started(bid([line("D", 1, 800)], 3), catalogue=cat).state.final_turn)
        self.assertFalse(started(catalogue=cat).state.final_turn)

    def test_begin_resets_everything(self):
        session = started(bid([line("D", 1, 800)], 1))
        apply(session, session.propose_offer([OfferLine("D", 1, 900)]))
        session.begin("n2")
        state = session.state
        self.assertEqual((state.negotiation_id, state.status, state.turns, state.ledger.commitments),
                         ("n2", NegotiationStatus.NEW, 0, ()))


class ProposeTests(unittest.TestCase):
    def test_valid_offer_is_pure_until_committed(self):
        session = started(bid([line("D", 1, 800)], 1))
        outcome = session.propose_offer([OfferLine("D", 2, 800)], "hello")
        self.assertTrue(outcome.accepted)
        self.assertEqual(outcome.message, {"type": "offer", "items": [{"sku": "D", "qty": 2, "unit_price": 800}],
                                           "text": "hello"})
        self.assertEqual(session.state.ledger.offers, ())          # nothing recorded yet
        self.assertTrue(session.commit(outcome))
        self.assertEqual(session.state.ledger.binding_offer.total, 1600)

    def test_invalid_offer_is_refused_and_kept_only_as_rejected(self):
        session = started(bid([line("D", 1, 800)], 1))
        outcome = session.propose_offer([OfferLine("D", 1, 749)])
        self.assertEqual((outcome.accepted, outcome.message, outcome.reason), (False, None, "INVALID_OFFER"))
        self.assertEqual({v.code for v in outcome.violations}, {"policy:over_max_discount"})
        session.commit(outcome)
        self.assertIsNone(session.state.ledger.binding_offer)
        self.assertEqual(session.state.ledger.offers[0].status, CommitmentStatus.REJECTED)

    def test_every_p1_violation_class_blocks_release(self):
        session = started(bid([line("D", 1, 800)], 1))
        bad_offers = [
            [OfferLine("D", 1, 1001)],                       # above list
            [OfferLine("M", 1, 857)],                        # below margin
            [OfferLine("D", 4, 900)],                        # over stock
            [OfferLine("Z", 1, 1000)],                       # out of stock
            [OfferLine("D", 1, 900), OfferLine("D", 1, 900)],  # duplicate SKU
            [OfferLine("NOPE", 1, 900)],                     # unknown SKU
            [], None, "x", [{"sku": "D"}], [{"sku": "D", "qty": 1, "unit_price": 800.5}],
        ]
        for offer in bad_offers:
            outcome = session.propose_offer(offer)
            self.assertFalse(outcome.accepted, offer)
            self.assertIsNone(outcome.message, offer)

    def test_new_offer_supersedes_and_rejected_offer_does_not(self):
        session = started(bid([line("D", 1, 800)], 1))
        apply(session, session.propose_offer([OfferLine("D", 1, 900)]))
        apply(session, session.propose_offer([OfferLine("D", 1, 850)]))
        apply(session, session.propose_offer([OfferLine("D", 1, 1)]))
        statuses = [c.status for c in session.state.ledger.offers]
        self.assertEqual(statuses, [CommitmentStatus.SUPERSEDED, CommitmentStatus.ACTIVE, CommitmentStatus.REJECTED])
        self.assertEqual(session.state.ledger.binding_offer.total, 850)

    def test_say_leaves_the_offer_binding(self):
        session = started(bid([line("D", 1, 800)], 1))
        apply(session, session.propose_offer([OfferLine("D", 1, 900)]))
        outcome = apply(session, session.say("thinking"))
        self.assertEqual(outcome.message, {"type": "message", "text": "thinking"})
        self.assertEqual(session.state.ledger.binding_offer.total, 900)

    def test_outcome_from_an_older_state_cannot_be_committed(self):
        session = started(bid([line("D", 1, 800)], 1))
        first, second = session.propose_offer([OfferLine("D", 1, 900)]), session.propose_offer([OfferLine("D", 1, 850)])
        self.assertTrue(session.commit(first))
        self.assertFalse(session.commit(second))
        self.assertEqual(session.state.ledger.binding_offer.total, 900)

    def test_walk_away_ends_and_withdraws(self):
        session = started(bid([line("D", 1, 800)], 1))
        apply(session, session.propose_offer([OfferLine("D", 1, 900)]))
        outcome = apply(session, session.walk_away("no deal"))
        self.assertEqual(outcome.message, {"type": "walk_away", "text": "no deal"})
        self.assertEqual(session.state.status, NegotiationStatus.SELLER_WALKED)
        self.assertIsNone(session.state.ledger.binding_offer)

    def test_operations_before_any_buyer_message_are_refused(self):
        session = NegotiationSession(CAT)
        session.begin("n")
        for outcome in (session.propose_offer([OfferLine("D", 1, 900)]), session.accept_buyer_bid(),
                        session.walk_away(), session.say()):
            self.assertEqual((outcome.accepted, outcome.reason), (False, "NOT_ACTIVE"))


class AcceptStaleProtectionTests(unittest.TestCase):
    def assert_refused(self, session, reason):
        outcome = session.accept_buyer_bid()
        self.assertEqual((outcome.accepted, outcome.message, outcome.reason), (False, None, reason))
        return outcome

    def test_current_valid_bid_can_be_accepted(self):
        session = started(bid([line("D", 2, 800)], 1))
        outcome = session.accept_buyer_bid("thanks")
        self.assertEqual(outcome.message, {"type": "accept", "text": "thanks"})
        apply(session, outcome)
        self.assertEqual(session.state.status, NegotiationStatus.DEAL_SELLER_ACCEPTED)
        self.assertEqual(session.state.ledger.bids[0].status, CommitmentStatus.ACCEPTED)

    def test_no_bid_at_all(self):
        self.assert_refused(started(bid([{"sku": "D", "qty": 1}], 1, "request")), "NO_BID")

    def test_older_valid_bid_is_stale_after_an_unpriced_counter(self):
        session = started(bid([line("D", 1, 800)], 1), bid([{"sku": "D", "qty": 1}], 2))
        self.assertTrue(session.state.ledger.latest_bid.validation.ok)   # the harness would still bind to it
        self.assertFalse(session.state.current.harness_bid)
        self.assert_refused(session, "STALE_BID")

    def test_older_valid_bid_is_stale_after_a_text_only_counter(self):
        session = started(bid([line("D", 1, 800)], 1), {"type": "counter", "text": "can you do better?", "round": 2})
        self.assert_refused(session, "STALE_BID")

    def test_newer_invalid_bid_blocks_even_though_an_older_one_was_valid(self):
        session = started(bid([line("D", 1, 800)], 1), bid([line("D", 1, 100)], 2))
        outcome = self.assert_refused(session, "INVALID_BID")
        self.assertIn("policy:over_max_discount", {v.code for v in outcome.violations})
        self.assertEqual(session.state.ledger.bids[0].status, CommitmentStatus.SUPERSEDED)

    def test_slipped_lines_are_blocked(self):
        for slipped in (line("Z", 1, 1000), line("M", 1, 1), line("D", 9, 900)):
            session = started(bid([line("D", 1, 800), slipped], 1))
            self.assert_refused(session, "INVALID_BID")

    def test_junk_prices_are_blocked(self):
        for price in ("abc", None, 800.5, True):
            session = started(bid([line("D", 1, price)], 1))
            self.assertTrue(session.state.current.harness_bid)
            self.assert_refused(session, "INVALID_BID")

    def test_no_acceptance_after_the_negotiation_ended(self):
        session = started(bid([line("D", 1, 800)], 1))
        apply(session, session.accept_buyer_bid())
        for outcome in (session.accept_buyer_bid(), session.say(), session.walk_away(),
                        session.propose_offer([OfferLine("D", 1, 900)])):
            self.assertEqual((outcome.accepted, outcome.reason), (False, "TERMINAL"))


if __name__ == "__main__":
    unittest.main()
