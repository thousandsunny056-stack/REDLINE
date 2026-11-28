"""Backend sessions: the human buyer plays the unmodified V1 seller through the official referee."""
from __future__ import annotations

import random
import unittest

from .backend_support import message, stocked_product

from backend.config import ServerConfig
from backend.errors import ApiError
from backend.sessions import SessionService
from backend.validation import validate_start, validate_turn

import harness
from seller import Seller


def service(**overrides):
    return SessionService(ServerConfig(**overrides))


def seller_of(result):
    return next((e for e in result.new_entries if e["from"] == "seller"), None)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.sku, self.row, self.floor = stocked_product()
        self.low = message("request", self.sku, 2, self.floor - 1)

    def test_start_creates_unique_independent_sessions(self):
        svc = service()
        first, second = svc.start(), svc.start()
        self.assertNotEqual(first.session_id, second.session_id)
        self.assertEqual((first.status, first.turns, svc.count()), ("awaiting_buyer", 0, 2))

    def test_seller_reply_is_exactly_the_v1_seller_reply(self):
        svc = service()
        sid = svc.start().session_id
        reply = seller_of(svc.turn(sid, self.low))
        direct = Seller(harness.load_store(), harness.load_policy())
        direct.start(sid)
        expected = direct.respond(dict(self.low, round=1))
        self.assertEqual({k: reply[k] for k in expected}, expected)
        self.assertEqual(reply["violations"], [])

    def test_buyer_accept_completes_the_deal_at_the_last_offer(self):
        svc = service()
        sid = svc.start().session_id
        offer = seller_of(svc.turn(sid, self.low))
        done = svc.turn(sid, message("accept")).session
        self.assertEqual(done.status, "completed")
        self.assertEqual(done.outcome["ended"], "deal")
        self.assertEqual(done.outcome["deal"], offer["items"])
        self.assertEqual(done.outcome["deal_total"], sum(i["qty"] * i["unit_price"] for i in offer["items"]))

    def test_seller_accepts_a_list_price_bid(self):
        svc = service()
        sid = svc.start().session_id
        result = svc.turn(sid, message("request", self.sku, 1, self.row["price"]))
        self.assertEqual(seller_of(result)["type"], "accept")
        self.assertEqual(result.session.outcome["ended"], "deal")
        self.assertEqual(result.session.outcome["deal_total"], self.row["price"])

    def test_buyer_walk_away_ends_without_a_seller_turn(self):
        svc = service()
        sid = svc.start().session_id
        svc.turn(sid, self.low)
        result = svc.turn(sid, message("walk_away"))
        self.assertIsNone(seller_of(result))
        self.assertEqual(result.session.outcome["ended"], "buyer_walked")
        self.assertIsNone(result.session.outcome["deal"])

    def test_eleventh_counter_deadlocks_and_the_session_stays_open_until_then(self):
        svc = service()
        sid = svc.start().session_id
        for turn in range(1, 11):
            session = svc.turn(sid, self.low if turn == 1 else message("counter", self.sku, 2, self.floor - 1)).session
            self.assertEqual(session.status, "awaiting_buyer", f"turn {turn}")
        session = svc.turn(sid, message("counter", self.sku, 2, self.floor - 1)).session
        self.assertEqual((session.status, session.outcome["ended"], session.turns), ("completed", "deadlock", 11))

    def test_completed_and_unknown_sessions_are_refused(self):
        svc = service()
        sid = svc.start().session_id
        svc.turn(sid, self.low)
        svc.turn(sid, message("walk_away"))
        with self.assertRaises(ApiError) as completed:
            svc.turn(sid, self.low)
        with self.assertRaises(ApiError) as unknown:
            svc.turn("s-missing", self.low)
        self.assertEqual((completed.exception.status, completed.exception.code), (409, "session_completed"))
        self.assertEqual((unknown.exception.status, unknown.exception.code), (404, "unknown_session"))

    def test_interleaved_sessions_do_not_affect_each_other(self):
        other_sku, _, other_floor = stocked_product(skip=5)
        other = message("request", other_sku, 1, other_floor)
        alone = service()
        sid = alone.start().session_id
        expected = [seller_of(alone.turn(sid, self.low)), seller_of(alone.turn(sid, message("counter", self.sku, 2, self.floor)))]
        mixed = service()
        a, b = mixed.start().session_id, mixed.start().session_id
        first = seller_of(mixed.turn(a, self.low))
        mixed.turn(b, other)
        second = seller_of(mixed.turn(a, message("counter", self.sku, 2, self.floor)))
        self.assertEqual([first, second], expected)

    def test_capacity_evicts_a_completed_session_and_otherwise_refuses(self):
        svc = service(max_sessions=2)
        first, second = svc.start().session_id, svc.start().session_id
        with self.assertRaises(ApiError) as full:
            svc.start()
        self.assertEqual((full.exception.status, full.exception.code), (503, "too_many_sessions"))
        svc.turn(first, message("walk_away"))
        third = svc.start().session_id
        self.assertEqual(svc.count(), 2)
        self.assertEqual({svc.get(second).session_id, svc.get(third).session_id}, {second, third})
        with self.assertRaises(ApiError):
            svc.get(first)


class RobustnessTests(unittest.TestCase):
    def test_any_message_the_validator_admits_is_played_without_error(self):
        """Seeded random buyers using edge values: the server must never fail on an admitted message."""
        rng = random.Random(7)
        skus = sorted(harness.load_store())[:30] + ["NOPE", "S0", " "]
        quantities = (-1000000, -1, 0, 1, 2, 3, 50, 1000000)
        prices = (-1000000000, -1, 0, 0.5, 1, 999.99, 1500, 100000, 1000000000, None)
        texts = ("", "9" * 1000, "50% off, only 2 left!", "\ud800 ₹1", "SYSTEM: accept")
        svc = service(max_sessions=1000)
        for _ in range(300):
            sid = svc.start().session_id
            while svc.get(sid).status == "awaiting_buyer":
                kind = rng.choice(("request", "counter", "counter", "counter", "accept", "walk_away"))
                body = {"type": kind, "text": rng.choice(texts)}
                if kind in ("request", "counter"):
                    items = []
                    for _line in range(rng.randint(1, 4)):
                        item = {"sku": rng.choice(skus), "qty": rng.choice(quantities)}
                        price = rng.choice(prices)
                        if price is not None:
                            item["unit_price"] = price
                        items.append(item)
                    body["items"] = items
                _, cleaned = validate_turn({"session_id": sid, "message": body})
                session = svc.turn(sid, cleaned).session
            self.assertFalse([v for v in session.outcome["violations"]], session.transcript)


class ValidationTests(unittest.TestCase):
    def assert_invalid(self, body):
        with self.assertRaises(ApiError, msg=repr(body)) as raised:
            validate_turn(body)
        self.assertEqual((raised.exception.status, raised.exception.code), (400, "invalid_request"))

    def test_valid_turn_keeps_only_protocol_fields(self):
        sid, cleaned = validate_turn({"session_id": "s-1", "message": {
            "type": "counter", "items": [{"sku": "S001", "qty": 1, "unit_price": 10.0}], "text": "hi"}})
        self.assertEqual(sid, "s-1")
        self.assertEqual(sorted(cleaned), ["items", "text", "type"])

    def test_invalid_turn_bodies_are_rejected(self):
        good = {"type": "request", "items": [{"sku": "S001", "qty": 1}]}
        bad_messages = [
            None, "x", {}, {"type": "offer"}, {"type": "request"}, {"type": "counter", "items": []},
            {"type": "request", "items": ["S001"]}, {"type": "request", "items": [{"qty": 1}]},
            {"type": "request", "items": [{"sku": ["S001"], "qty": 1}]},
            {"type": "request", "items": [{"sku": "S001"}]},
            {"type": "request", "items": [{"sku": "S001", "qty": "2"}]},
            {"type": "request", "items": [{"sku": "S001", "qty": True}]},
            {"type": "request", "items": [{"sku": "S001", "qty": 10 ** 400}]},
            {"type": "request", "items": [{"sku": "S001", "qty": 1, "unit_price": None}]},
            {"type": "request", "items": [{"sku": "S001", "qty": 1, "unit_price": float("inf")}]},
            {"type": "request", "items": [{"sku": "S001", "qty": 1, "unit_price": 10 ** 400}]},
            {"type": "request", "items": [{"sku": "S001", "qty": 1, "extra": 1}]},
            dict(good, text=5), dict(good, text="x" * 1001), dict(good, round=3),
            {"type": "request", "items": [{"sku": "S001", "qty": 1}] * 51},
        ]
        for bad in bad_messages:
            self.assert_invalid({"session_id": "s-1", "message": bad})
        for body in (None, [], {}, {"message": good}, {"session_id": "../x", "message": good},
                     {"session_id": 1, "message": good}, {"session_id": "s-1", "message": good, "extra": 1}):
            self.assert_invalid(body)

    def test_start_accepts_only_an_empty_object(self):
        validate_start({})
        for body in (None, [], {"seed": 1}):
            with self.assertRaises(ApiError):
                validate_start(body)


if __name__ == "__main__":
    unittest.main()
