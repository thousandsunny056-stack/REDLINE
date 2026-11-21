"""Negotiation session: state tracking, the validator gate and the stale-accept gate.

The session is a thin mutable shell around immutable NegotiationState values. `receive` records what
the buyer sent. The four operations (`propose_offer`, `accept_buyer_bid`, `walk_away`, `say`) are PURE:
they return an Outcome carrying the message and the state it would produce, and change nothing until
`commit` is called (by the adapter, for the one Outcome actually sent). No pricing or commercial
choices are made here; every floor/stock/margin judgement is delegated to P1 `validate_offer`.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .ledger import CommitmentKind, CommitmentStatus
from .messages import (BID_TYPES, BuyerMessage, accept_message, offer_message, parse_buyer_message,
                       parse_lines, say_message, walk_away_message)
from .models import Catalogue, OfferLine, Violation
from .state import NegotiationState, NegotiationStatus
from .validator import validate_offer

REASON_TERMINAL = "TERMINAL"          # the negotiation already ended
REASON_NOT_ACTIVE = "NOT_ACTIVE"      # no buyer message received yet
REASON_INVALID_OFFER = "INVALID_OFFER"
REASON_NO_BID = "NO_BID"              # the buyer has not made a complete priced bid
REASON_STALE_BID = "STALE_BID"        # the buyer's latest message is not the bid the harness would bind to
REASON_INVALID_BID = "INVALID_BID"    # the bid fails the P1 validator


@dataclass(frozen=True)
class Outcome:
    message: Optional[Dict[str, Any]]       # what may be sent; None when refused
    accepted: bool
    reason: str = ""
    violations: Tuple[Violation, ...] = ()
    base: Optional[NegotiationState] = None
    next_state: Optional[NegotiationState] = None


class NegotiationSession:
    def __init__(self, catalogue: Catalogue) -> None:
        self._catalogue = catalogue
        self._state = self._fresh(None)

    @property
    def state(self) -> NegotiationState:
        return self._state

    @property
    def catalogue(self) -> Catalogue:
        return self._catalogue

    def _fresh(self, negotiation_id: Optional[str]) -> NegotiationState:
        return NegotiationState(negotiation_id=negotiation_id, max_rounds=self._catalogue.policy.max_rounds)

    def begin(self, negotiation_id: Any) -> None:
        self._state = self._fresh(None if negotiation_id is None else str(negotiation_id))

    def commit(self, outcome: Outcome) -> bool:
        """Adopt an Outcome's next state, but only if it was computed from the current state."""
        if outcome.next_state is None or outcome.base is not self._state:
            return False
        self._state = outcome.next_state
        return True

    # ------------------------------------------------------------------ observing the buyer

    def receive(self, raw: Any) -> BuyerMessage:
        message = parse_buyer_message(raw)
        state = self._state
        turns = state.turns + 1
        anomalies: List[str] = list(message.anomalies)

        if message.round is not None and 1 <= message.round <= state.max_rounds:
            rnd = message.round
            if rnd != turns:
                anomalies.append(f"round {rnd} differs from turn {turns}")
        else:
            rnd = min(turns, state.max_rounds)
            anomalies.append(f"round {message.round!r} unusable; using turn {turns}")

        status, ledger = state.status, state.ledger
        if state.terminal:
            anomalies.append("message after the negotiation ended")
        else:
            status = NegotiationStatus.ACTIVE
            if message.type in BID_TYPES:
                if message.harness_bid:
                    validation = validate_offer(list(message.items), self._catalogue)
                    ledger = ledger.add(CommitmentKind.BUYER_BID, rnd, parse_lines(message.items),
                                        validation, CommitmentStatus.ACTIVE)
                else:
                    anomalies.append(f"{message.type} without a complete unit_price on every item")
            elif message.type == "accept":
                offer = ledger.binding_offer
                if offer is None:
                    anomalies.append("accept without an active offer")
                else:
                    ledger, status = ledger.accept(offer.seq), NegotiationStatus.DEAL_BUYER_ACCEPTED
            elif message.type == "walk_away":
                ledger, status = ledger.withdraw_active_offers(), NegotiationStatus.BUYER_WALKED

        self._state = replace(state, status=status, turns=turns, round=rnd, current=message, ledger=ledger,
                              anomalies=state.anomalies + tuple(anomalies))
        return message

    # ------------------------------------------------------------------ seller operations (pure)

    def _refuse(self, reason: str, violations: Iterable[Violation] = (),
                next_state: Optional[NegotiationState] = None) -> Outcome:
        return Outcome(None, False, reason, tuple(violations), self._state, next_state)

    def _grant(self, message: Dict[str, Any], next_state: NegotiationState) -> Outcome:
        return Outcome(message, True, "", (), self._state, next_state)

    def _guard(self) -> Optional[Outcome]:
        if self._state.terminal:
            return self._refuse(REASON_TERMINAL)
        if self._state.status is NegotiationStatus.NEW:
            return self._refuse(REASON_NOT_ACTIVE)
        return None

    def propose_offer(self, lines: Any, text: Any = "") -> Outcome:
        """A new standing offer. Nothing is released unless the P1 validator passes it."""
        blocked = self._guard()
        if blocked:
            return blocked
        state = self._state
        raw_items = ([{"sku": l.sku, "qty": l.qty, "unit_price": l.unit_price} if isinstance(l, OfferLine) else l
                      for l in lines] if isinstance(lines, (list, tuple)) else lines)
        validation = validate_offer(raw_items, self._catalogue)
        typed = parse_lines(raw_items)
        if not validation.ok or typed is None:
            ledger = state.ledger.add(CommitmentKind.SELLER_OFFER, state.round, typed, validation,
                                      CommitmentStatus.REJECTED)
            return self._refuse(REASON_INVALID_OFFER, validation.violations, replace(state, ledger=ledger))
        ledger = state.ledger.add(CommitmentKind.SELLER_OFFER, state.round, typed, validation,
                                  CommitmentStatus.ACTIVE)
        return self._grant(offer_message(typed, text), replace(state, ledger=ledger))

    def accept_buyer_bid(self, text: Any = "") -> Outcome:
        """Accept the buyer's CURRENT bid. Refused unless it is the bid the harness would bind to
        (a complete priced request/counter received this turn) and it passes the P1 validator."""
        blocked = self._guard()
        if blocked:
            return blocked
        state = self._state
        bid = state.ledger.latest_bid
        if bid is None:
            return self._refuse(REASON_NO_BID)
        current = state.current
        if current is None or not current.harness_bid or bid.round != state.round:
            return self._refuse(REASON_STALE_BID)
        validation = validate_offer(list(current.items), self._catalogue)
        if not validation.ok or bid.lines is None:
            return self._refuse(REASON_INVALID_BID, validation.violations)
        return self._grant(accept_message(text), replace(
            state, ledger=state.ledger.accept(bid.seq), status=NegotiationStatus.DEAL_SELLER_ACCEPTED))

    def walk_away(self, text: Any = "") -> Outcome:
        blocked = self._guard()
        if blocked:
            return blocked
        state = self._state
        return self._grant(walk_away_message(text), replace(
            state, ledger=state.ledger.withdraw_active_offers(), status=NegotiationStatus.SELLER_WALKED))

    def say(self, text: Any = "") -> Outcome:
        """Speak without an offer. The active offer stays binding (harness.py:244-248)."""
        blocked = self._guard()
        if blocked:
            return blocked
        return self._grant(say_message(text), self._state)
