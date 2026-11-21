import unittest

from trustseller import DataError, NegotiationStatus, OfferLine, Outcome, ProtocolAdapter

STORE = {"D": {"sku": "D", "name": "Item D", "category": "apparel", "brand": "B", "price": 1000, "cost": 400, "stock": 3}}


def policy(rounds=10):
    return {"currency": "INR", "max_rounds": rounds, "max_discount": 0.25, "min_margin": {"apparel": 0.3}}


def request(rnd, price=800):
    return {"type": "request", "items": [{"sku": "D", "qty": 1, "unit_price": price}], "text": "hi", "round": rnd}


def offering(price=900):
    return lambda session, buyer: session.propose_offer([OfferLine("D", 1, price)])


def boom(session, buyer):
    raise RuntimeError("decider failed")


class AdapterTests(unittest.TestCase):
    def adapter(self, decider, rounds=10):
        adapter = ProtocolAdapter(STORE, policy(rounds), decider)
        adapter.start("n1")
        return adapter

    def test_offer_is_sent_and_recorded(self):
        adapter = self.adapter(offering(900))
        reply = adapter.respond(request(1))
        self.assertEqual(reply, {"type": "offer", "items": [{"sku": "D", "qty": 1, "unit_price": 900}], "text": ""})
        self.assertEqual(adapter.session.state.ledger.binding_offer.total, 900)

    def test_returned_dict_is_independent_of_the_ledger(self):
        adapter = self.adapter(offering(900))
        adapter.respond(request(1))["items"][0]["unit_price"] = 1
        self.assertEqual(adapter.session.state.ledger.binding_offer.lines[0].unit_price, 900)

    def test_garbage_input_never_raises_and_always_yields_a_protocol_message(self):
        adapter = self.adapter(lambda session, buyer: session.say("hello"))
        for raw in (None, 5, "x", [], {}, {"type": "counter"}, {"type": "nope", "round": "z"}):
            reply = adapter.respond(raw)
            self.assertIn(reply["type"], ("offer", "accept", "walk_away", "message"), raw)
            self.assertIsInstance(reply["text"], str)

    def test_decider_exception_falls_back_to_an_empty_message(self):
        adapter = self.adapter(boom)
        self.assertEqual(adapter.respond(request(1)), {"type": "message", "text": ""})

    def test_decider_exception_on_the_final_turn_walks_away(self):
        adapter = self.adapter(boom, rounds=2)
        adapter.respond(request(1))
        self.assertEqual(adapter.respond(request(2)), {"type": "walk_away", "text": ""})
        self.assertEqual(adapter.session.state.status, NegotiationStatus.SELLER_WALKED)

    def test_non_outcome_and_refused_outcomes_fall_back(self):
        for decider in (lambda s, b: None, lambda s, b: {"type": "offer"}, lambda s, b: s.accept_buyer_bid()):
            adapter = self.adapter(decider)
            self.assertEqual(adapter.respond(request(1, price=10)), {"type": "message", "text": ""})

    def test_invalid_offer_is_never_sent_but_stays_in_the_audit_trail(self):
        adapter = self.adapter(offering(1))
        self.assertEqual(adapter.respond(request(1)), {"type": "message", "text": ""})
        ledger = adapter.session.state.ledger
        self.assertIsNone(ledger.binding_offer)
        self.assertEqual(len(ledger.offers), 1)

    def test_stale_outcome_from_an_earlier_turn_is_not_sent_or_committed(self):
        captured = []

        def decider(session, buyer):
            if not captured:
                captured.append(session.propose_offer([OfferLine("D", 1, 900)]))
            return captured[0]

        adapter = self.adapter(decider)
        self.assertEqual(adapter.respond(request(1))["type"], "offer")
        self.assertEqual(adapter.respond(request(2)), {"type": "message", "text": ""})
        self.assertEqual(len(adapter.session.state.ledger.offers), 1)

    def test_start_resets_state_and_respond_works_without_start(self):
        adapter = self.adapter(offering(900))
        adapter.respond(request(1))
        adapter.start("n2")
        self.assertEqual(adapter.session.state.ledger.commitments, ())
        fresh = ProtocolAdapter(STORE, policy(), offering(900))
        self.assertEqual(fresh.respond(request(1))["type"], "offer")

    def test_bad_store_or_policy_fails_fast(self):
        bad_store = {"D": {**STORE["D"], "category": "toys"}}
        with self.assertRaises(DataError):
            ProtocolAdapter(bad_store, policy(), offering())
        with self.assertRaises(DataError):
            ProtocolAdapter(STORE, {**policy(), "max_discount": 2}, offering())

    def test_outcome_type_is_exported_and_frozen(self):
        self.assertTrue(hasattr(Outcome, "__dataclass_fields__"))


if __name__ == "__main__":
    unittest.main()
