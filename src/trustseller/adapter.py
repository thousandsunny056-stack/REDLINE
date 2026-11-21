"""Harness-shaped adapter: `ProtocolAdapter(store, policy, decider)` with `start` and `respond`.

`decider(session, buyer_message) -> Outcome` is the seam where the commercial engine (P3) plugs in; it
must return the Outcome of exactly one session operation. The adapter commits that Outcome only if it
was computed from the current state, and otherwise (or on any exception) sends a protocol-safe fallback:
`walk_away` on the final turn (so a failure cannot become a deadlock), `message` with empty text otherwise.
"""
from __future__ import annotations

import copy
from typing import Any, Callable, Dict, Mapping

from .loader import catalogue_from_mappings
from .session import NegotiationSession, Outcome

Decider = Callable[[NegotiationSession, Any], Outcome]

_EMPTY_MESSAGE = {"type": "message", "text": ""}


class ProtocolAdapter:
    def __init__(self, store: Mapping[str, Any], policy: Mapping[str, Any], decider: Decider) -> None:
        self._decider = decider
        self._session = NegotiationSession(catalogue_from_mappings(store, policy))

    @property
    def session(self) -> NegotiationSession:
        return self._session

    def start(self, negotiation_id: Any) -> None:
        self._session.begin(negotiation_id)

    def respond(self, message: Any) -> Dict[str, Any]:
        try:
            buyer = self._session.receive(message)
            outcome = self._decider(self._session, buyer)
            if (isinstance(outcome, Outcome) and outcome.accepted and isinstance(outcome.message, dict)
                    and self._session.commit(outcome)):
                return copy.deepcopy(outcome.message)
            if isinstance(outcome, Outcome):
                self._session.commit(outcome)  # keeps a REJECTED proposal in the audit trail
        except Exception:  # noqa: BLE001 - the harness swallows exceptions and loses the turn
            pass
        return self._fallback()

    def _fallback(self) -> Dict[str, Any]:
        try:
            operation = self._session.walk_away() if self._session.state.final_turn else self._session.say()
            if operation.accepted and self._session.commit(operation):
                return copy.deepcopy(operation.message)
        except Exception:  # noqa: BLE001
            pass
        return dict(_EMPTY_MESSAGE)
