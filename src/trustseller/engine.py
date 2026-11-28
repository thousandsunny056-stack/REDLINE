"""The commercial negotiation engine (spec 5.6, 6). A deterministic function of the P2 session state.

For every buyer message ``decide`` returns exactly one P2 session-operation ``Outcome``; the ProtocolAdapter commits
it. The engine reads structured buyer data only, never constructs an Outcome, never writes to the session, ledger or
catalogue, and sends every price through P1 via P2. Memory holds only buyer-derived facts; our own asks come from the
ledger of committed offers.

P4 (Truthful Text Gate): when a composer is given, the text of each operation is composed only AFTER the decision is
made (the operation and its lines are fixed), from those frozen inputs, and passed to the same P2 operation. P2 state
does not depend on text, so decisions are identical to P3. Any composer failure yields empty text and a text fault;
it never prevents or alters the operation. With ``composer=None`` the engine is exactly P3.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional, Sequence, Tuple

from . import strategy
from .allocation import allocate_total
from .basket import BasketView
from .composer import RUNG_EMPTY
from .memory import NegotiationMemory
from .messages import BID_TYPES, BuyerMessage
from .numeric import target_total
from .params import EngineParams
from .session import NegotiationSession, Outcome, REASON_INVALID_BID, REASON_NOT_ACTIVE, REASON_TERMINAL
from .state import NegotiationState
from .textfacts import OP_ACCEPT, OP_ASK, OP_OFFER, OP_UNAVAILABLE, OP_WALK_AWAY, Claim

_NO_OP_REASONS = (REASON_TERMINAL, REASON_NOT_ACTIVE)


@dataclass(frozen=True)
class Fault:
    negotiation_id: Optional[str]
    turn: int
    kind: str       # "exception" or "refused"
    detail: str     # exception class name, or the P2 refusal reason


@dataclass(frozen=True)
class TextRecord:
    """Audit record of one sent text: which rung was used and the line claims it states (no cost, no buyer text)."""
    negotiation_id: Optional[str]
    turn: int
    op: str
    rung: str
    claims: Tuple[Claim, ...]


@dataclass(frozen=True)
class TextFault:
    """A sent message whose every rung failed (empty text) or whose composition raised."""
    negotiation_id: Optional[str]
    turn: int
    op: str
    reasons_by_rung: Tuple[Tuple[str, Tuple[str, ...]], ...]


@dataclass(frozen=True)
class _Said:
    words: str
    record: Optional[TextRecord] = None
    fault: Optional[TextFault] = None


_SILENT = _Said("")


class CommercialEngine:
    def __init__(self, params: EngineParams = EngineParams(), composer: Any = None) -> None:
        self._params = params
        self._composer = composer
        self._memory = NegotiationMemory.fresh(None)
        self._faults: Tuple[Fault, ...] = ()
        self._text_log: Tuple[TextRecord, ...] = ()
        self._text_faults: Tuple[TextFault, ...] = ()

    @property
    def params(self) -> EngineParams:
        return self._params

    @property
    def memory(self) -> NegotiationMemory:
        return self._memory

    @property
    def faults(self) -> Tuple[Fault, ...]:
        return self._faults

    @property
    def text_log(self) -> Tuple[TextRecord, ...]:
        return self._text_log

    @property
    def text_faults(self) -> Tuple[TextFault, ...]:
        return self._text_faults

    def reset(self, negotiation_id: Any) -> None:
        """A new negotiation begins (called by ``Seller.start``): fresh memory, faults are kept for reporting."""
        self._memory = NegotiationMemory.fresh(None if negotiation_id is None else str(negotiation_id))

    # ------------------------------------------------------------------ decision

    def decide(self, session: NegotiationSession, buyer: BuyerMessage) -> Outcome:
        try:
            st = session.state
            memory = self._load(st, buyer)
            view = BasketView.build(session.catalogue, memory, st, buyer, self._params.input_hygiene,
                                    self._params.tolerant_parsing)
            memory = memory.after(view, st, buyer)       # facts about the received message, whatever we do next
            self._memory = memory                        # the only assignment of memory inside decide
            outcome = self._choose(session, view, memory, st, buyer)
            if not outcome.accepted and outcome.reason not in _NO_OP_REASONS:
                self._log_fault(st, "refused", outcome.reason)
            return outcome
        except Exception as exc:                          # the adapter swallows it; we make the fault observable
            self._log_fault(session.state, "exception", type(exc).__name__)
            raise

    def _load(self, st: NegotiationState, buyer: BuyerMessage) -> NegotiationMemory:
        held = self._memory
        if buyer is held.last_message:                    # the same message again: idempotent, no reset
            return held
        if st.turns == 1 or held.negotiation_id != st.negotiation_id or st.turns != held.last_turn + 1:
            return NegotiationMemory.recovered(st)        # new negotiation, or inconsistent memory
        return held

    def _choose(self, session: NegotiationSession, view: BasketView, memory: NegotiationMemory,
                st: NegotiationState, buyer: BuyerMessage) -> Outcome:
        params = self._params
        if view.no_basket:                                # R0
            if st.final_turn:
                said = self._text(st, OP_WALK_AWAY)
                return self._spoken(session.walk_away(said.words), said)
            said = self._text(st, OP_ASK)
            return self._spoken(session.say(said.words), said)
        if view.empty:                                    # R1
            said = self._text(st, OP_UNAVAILABLE)
            return self._spoken(session.walk_away(said.words), said)

        rounds = st.max_rounds
        ask_bp = strategy.ask_bp(st.round, rounds, params, view.last_offer_bp, view.room)
        bid = view.bid_bp                                 # None unless the CURRENT message is a harness bid with a signal

        if bid is not None and bid >= ask_bp - params.eps_bp:          # R2 / R3
            current_bid = st.ledger.latest_bid             # the exact typed bid accept_buyer_bid binds (spec 5)
            said = self._text(st, OP_ACCEPT, None if current_bid is None else current_bid.lines, session.catalogue)
            attempt = session.accept_buyer_bid(said.words)  # pure: discarded (with its text) unless it is accepted
            if attempt.accepted:
                return self._spoken(attempt, said)
            if (attempt.reason == REASON_INVALID_BID      # never after STALE_BID / NO_BID / TERMINAL / NOT_ACTIVE
                    and buyer.type in BID_TYPES and buyer.harness_bid
                    and view.all_priced and view.bid_total >= view.floor_total):
                cap = view.last_offer_total if view.last_offer_total is not None else view.list_total
                return self._propose_total(session, view, min(view.bid_total, cap))

        if st.final_turn:                                 # R6
            choice = strategy.evidence_choice(memory.observations_for(view.signature), rounds, params)
            if choice == strategy.OFFER_FLOOR:
                return self._propose_total(session, view, view.floor_total)
            said = self._text(st, OP_WALK_AWAY)
            return self._spoken(session.walk_away(said.words), said)

        target = strategy.enforce_min_step(target_total(ask_bp, view.floor_total, view.room),
                                           view.last_offer_total, view.floor_total)     # R4
        return self._propose_total(session, view, target)

    def _propose_total(self, session: NegotiationSession, view: BasketView, total: int) -> Outcome:
        lines = allocate_total(view.alloc_lines(), total)                               # the decision, fixed first
        said = self._text(session.state, OP_OFFER, lines, view, session.catalogue)
        return self._spoken(session.propose_offer(lines, said.words), said)             # P1 validates inside

    # ------------------------------------------------------------------ text (P4): after the decision, never before

    def _text(self, st: NegotiationState, op: str, *inputs: Any) -> _Said:
        """Compose the text of an already-decided operation. Never raises; never influences the operation."""
        if self._composer is None:
            return _SILENT
        try:
            composition = self._compose(op, inputs)
            words = composition.message_text
            if not isinstance(words, str):
                raise TypeError("composer returned non-string text")
            record = TextRecord(st.negotiation_id, st.turns, op, composition.rung, tuple(composition.claims))
            fault = None if composition.rung != RUNG_EMPTY else \
                TextFault(st.negotiation_id, st.turns, op, tuple(composition.reasons))
            return _Said(words, record, fault)
        except Exception as exc:  # noqa: BLE001 - text must never prevent or alter the operation
            return _Said("", None, TextFault(st.negotiation_id, st.turns, op, (("exception", (type(exc).__name__,)),)))

    def _compose(self, op: str, inputs: Sequence[Any]) -> Any:
        composer = self._composer
        if op == OP_OFFER:
            return composer.offer(*inputs)
        if op == OP_ACCEPT:
            return composer.accept(*inputs)
        if op == OP_WALK_AWAY:
            return composer.walk_away()
        if op == OP_UNAVAILABLE:
            return composer.unavailable()
        return composer.ask_for_basket()

    def _spoken(self, outcome: Outcome, said: _Said) -> Outcome:
        """Log the text of an operation that will be sent; a refused operation's text is discarded."""
        if outcome.accepted:
            if said.record is not None:
                self._text_log = self._text_log + (said.record,)
            if said.fault is not None:
                self._text_faults = self._text_faults + (said.fault,)
        return outcome

    def _log_fault(self, st: NegotiationState, kind: str, detail: str) -> None:
        self._faults = self._faults + (Fault(st.negotiation_id, st.turns, kind, detail),)
