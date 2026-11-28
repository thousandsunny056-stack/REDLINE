"""T1 JSONL trace logging (off by default) and replay from the saved files."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from .backend_support import message, stocked_product

from backend.config import ServerConfig
from backend.errors import ApiError
from backend.replay import load_replay
from backend.sessions import SessionService


def keys_in(value):
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys_in(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys_in(v)}
    return set()


class TracingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.trace_dir = Path(temp.name) / "traces"
        self.sku, _, self.floor = stocked_product()

    def service(self, enabled=True, directory=None):
        return SessionService(ServerConfig(trace_enabled=enabled, trace_dir=directory or self.trace_dir))

    def play(self, svc):
        sid = svc.start().session_id
        svc.turn(sid, message("request", self.sku, 2, self.floor - 1, "first"))
        svc.turn(sid, message("counter", self.sku, 2, self.floor, "second"))
        return svc.turn(sid, message("accept", text="deal")).session

    def lines(self, sid):
        text = (self.trace_dir / f"{sid}.jsonl").read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines()]

    def test_tracing_is_off_by_default_and_writes_nothing(self):
        self.assertFalse(ServerConfig().trace_enabled)
        svc = SessionService(ServerConfig(trace_dir=self.trace_dir))
        session = self.play(svc)
        self.assertEqual(session.events, ())
        self.assertFalse(self.trace_dir.exists())

    def test_events_are_ordered_contiguous_and_saved_as_jsonl(self):
        session = self.play(self.service())
        names = [e["event"] for e in session.events]
        self.assertEqual(names, ["session_started",
                                 "buyer_message", "seller_message", "engine_state",
                                 "buyer_message", "seller_message", "engine_state",
                                 "buyer_message", "session_completed"])
        self.assertEqual([e["seq"] for e in session.events], list(range(1, 10)))
        self.assertEqual([e["turn"] for e in session.events], [0, 1, 1, 1, 2, 2, 2, 3, 3])
        self.assertEqual(self.lines(session.session_id), list(session.events))
        self.assertEqual({e["session_id"] for e in session.events}, {session.session_id})

    def test_events_record_observed_engine_facts_only(self):
        session = self.play(self.service())
        by_name = {}
        for event in session.events:
            by_name.setdefault(event["event"], []).append(event["data"])
        self.assertEqual(by_name["buyer_message"][0]["text"], "first")
        self.assertEqual(by_name["seller_message"][0]["type"], "offer")
        self.assertGreaterEqual(by_name["seller_message"][0]["latency_ms"], 0)
        state = by_name["engine_state"][1]
        self.assertEqual([c["kind"] for c in state["ledger"]],
                         ["buyer_bid", "seller_offer", "buyer_bid", "seller_offer"])
        self.assertEqual([o["turn"] for o in state["observations"]], [1, 2])
        self.assertEqual(by_name["session_completed"][0]["ended"], "deal")
        self.assertEqual(by_name["session_started"][0]["params"]["eps_bp"], 4000)
        self.assertFalse(keys_in(list(session.events)) & {"cost", "floor", "floor_total", "reasoning", "why"})

    def test_a_write_failure_never_changes_the_negotiation(self):
        blocker = self.trace_dir.parent / "not-a-directory"
        blocker.write_text("x", encoding="utf-8")
        with self.assertLogs("backend.tracing", level="ERROR"):
            broken = self.play(self.service(directory=blocker))
        plain = self.play(self.service(enabled=False))
        self.assertEqual(broken.transcript, plain.transcript)
        self.assertEqual(broken.outcome, plain.outcome)
        self.assertGreater(broken.trace_write_errors, 0)

    def test_the_trace_directory_ignores_itself_in_git(self):
        self.play(self.service())
        self.assertEqual((self.trace_dir / ".gitignore").read_text(encoding="utf-8"), "*\n")

    def test_replay_returns_the_saved_events_in_order_after_a_restart(self):
        session = self.play(self.service())
        fresh = self.service(enabled=False)
        replay = load_replay(self.trace_dir, session.session_id)
        self.assertEqual(replay["events"], list(session.events))
        self.assertEqual(replay["summary"], {"status": "completed", "turns": 3, "outcome": session.outcome})
        self.assertEqual(fresh.count(), 0)

    def test_replay_of_an_unfinished_negotiation_is_marked_incomplete(self):
        svc = self.service()
        sid = svc.start().session_id
        svc.turn(sid, message("request", self.sku, 1, self.floor - 1))
        summary = load_replay(self.trace_dir, sid)["summary"]
        self.assertEqual(summary, {"status": "incomplete", "turns": 1, "outcome": None})

    def assert_replay_error(self, sid, status, code):
        with self.assertRaises(ApiError) as raised:
            load_replay(self.trace_dir, sid)
        self.assertEqual((raised.exception.status, raised.exception.code), (status, code))

    def test_replay_rejects_missing_unsafe_and_malformed_files(self):
        self.assert_replay_error("s-none", 404, "replay_not_found")
        self.assert_replay_error("../secret", 400, "invalid_request")
        session = self.play(self.service())
        good = (self.trace_dir / f"{session.session_id}.jsonl").read_text(encoding="utf-8").splitlines()
        first = json.loads(good[0])
        broken = {
            "empty": "",
            "not-json": good[0] + "\n{oops\n",
            "not-object": "[1]\n",
            "missing-key": json.dumps({k: v for k, v in first.items() if k != "data"}),
            "wrong-schema": json.dumps(dict(first, schema="other/1", session_id="wrong-schema")),
            "wrong-event": json.dumps(dict(first, event="thought", session_id="wrong-event")),
            "other-session": good[0],
            "bad-order": "\n".join([json.dumps(dict(first, session_id="bad-order", seq=2))]),
            "not-utf8": None,
        }
        for name, body in broken.items():
            path = self.trace_dir / f"{name}.jsonl"
            path.write_bytes(b"\xff\xfe\x00" if body is None else body.encode("utf-8"))
            self.assert_replay_error(name, 422, "malformed_trace")

    def test_replay_refuses_a_symlink_that_leaves_the_trace_directory(self):
        self.play(self.service())
        outside = self.trace_dir.parent / "outside.jsonl"
        outside.write_text("{}", encoding="utf-8")
        (self.trace_dir / "linked.jsonl").symlink_to(outside)
        self.assert_replay_error("linked", 404, "replay_not_found")


if __name__ == "__main__":
    unittest.main()
