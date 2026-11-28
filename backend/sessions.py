"""Negotiation sessions. A ``Session`` is immutable; the service replaces it after each turn."""
from __future__ import annotations

import secrets
import threading
from dataclasses import dataclass, replace
from typing import Any, Dict, Optional, Tuple

from . import referee, tracing
from .config import ServerConfig
from .errors import ApiError

AWAITING_BUYER = "awaiting_buyer"
COMPLETED = "completed"


@dataclass(frozen=True)
class Session:
    session_id: str
    buyer_messages: Tuple[Dict[str, Any], ...] = ()
    transcript: Tuple[Dict[str, Any], ...] = ()
    outcome: Optional[Dict[str, Any]] = None
    events: Tuple[Dict[str, Any], ...] = ()      # empty unless tracing is enabled
    trace_write_errors: int = 0

    @property
    def status(self) -> str:
        return AWAITING_BUYER if self.outcome is None else COMPLETED

    @property
    def turns(self) -> int:
        return len(self.buyer_messages)


@dataclass(frozen=True)
class TurnResult:
    session: Session
    new_entries: Tuple[Dict[str, Any], ...]      # the referee's entries added by this turn


@dataclass(frozen=True)
class _Slot:
    session: Session
    turn_lock: Any                               # serialises turns of one session


class SessionService:
    def __init__(self, config: ServerConfig) -> None:
        self._max = config.max_sessions
        self._writer = tracing.TraceWriter(config.trace_dir) if config.trace_enabled else None
        self._lock = threading.Lock()            # guards the table only
        self._slots: Dict[str, _Slot] = {}       # insertion ordered: oldest first

    @property
    def tracing(self) -> bool:
        return self._writer is not None

    def count(self) -> int:
        with self._lock:
            return len(self._slots)

    def get(self, session_id: str) -> Session:
        return self._slot(session_id).session

    def start(self) -> Session:
        session = Session(f"s-{secrets.token_hex(8)}")
        with self._lock:                          # a refused start leaves no trace file behind
            self._make_room()
            self._slots[session.session_id] = _Slot(session, threading.Lock())
        if self._writer is not None:
            started = {"params": referee.engine_params(), "max_rounds": referee.max_rounds(),
                       "engine_source_sha256": referee.engine_source_sha256()}
            session = self._record(session, 0, ((tracing.SESSION_STARTED, started),))
            self._save(session)
        return session

    def turn(self, session_id: str, message: Dict[str, Any]) -> TurnResult:
        """Give the seller the buyer's next message. ``message`` must already be validated."""
        with self._slot(session_id).turn_lock:
            before = self.get(session_id)
            if before.status == COMPLETED:
                raise ApiError(409, "session_completed", "this negotiation has already ended")
            messages = before.buyer_messages + (message,)
            play = referee.play(session_id, messages, observe=self.tracing)
            known = len(before.transcript)
            if play.transcript[:known] != before.transcript:
                raise RuntimeError("the seller did not reproduce its earlier turns")
            new_entries = play.transcript[known:]
            outcome = None if play.pending else _outcome(play)
            after = replace(before, buyer_messages=messages, transcript=play.transcript, outcome=outcome)
            if self._writer is not None:
                after = self._record(after, after.turns, tracing.turn_events(new_entries, play, outcome))
            self._save(after)
            return TurnResult(after, new_entries)

    # ------------------------------------------------------------------ internals

    def _record(self, session: Session, turn: int, pending: Tuple[tracing.Pending, ...]) -> Session:
        events = tracing.number(session.session_id, len(session.events), turn, pending)
        failed = 0 if self._writer.append(session.session_id, events) else 1
        return replace(session, events=session.events + events,
                       trace_write_errors=session.trace_write_errors + failed)

    def _slot(self, session_id: str) -> _Slot:
        with self._lock:
            slot = self._slots.get(session_id)
        if slot is None:
            raise ApiError(404, "unknown_session", "no such session")
        return slot

    def _save(self, session: Session) -> None:
        with self._lock:
            slot = self._slots.get(session.session_id)
            if slot is not None:
                self._slots[session.session_id] = replace(slot, session=session)

    def _make_room(self) -> None:
        """Called with the table lock held: drop the oldest completed session when full."""
        if len(self._slots) < self._max:
            return
        done = next((sid for sid, slot in self._slots.items() if slot.session.status == COMPLETED), None)
        if done is None:
            raise ApiError(503, "too_many_sessions", "too many negotiations are open")
        del self._slots[done]


def _outcome(play: referee.Play) -> Dict[str, Any]:
    deal = play.deal
    total = None if not deal else sum(line["qty"] * line["unit_price"] for line in deal)
    return {"ended": play.ended, "deal": deal, "deal_total": total, "rounds": play.rounds,
            "violations": list(play.violations)}
