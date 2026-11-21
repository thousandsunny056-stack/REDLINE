"""Negotiation memory (spec 6): immutable, buyer-derived facts only.

It stores what was learned from received buyer messages (requested lines, the current basket signature and
per-turn bid observations). It never stores anything about our own actions: our asks and offers are read from the
P2 ledger, which only holds committed offers. Updates are pure and idempotent per message.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, Optional, Tuple

from .messages import BuyerMessage
from .state import NegotiationState

if TYPE_CHECKING:  # pragma: no cover
    from .basket import BasketView

Signature = Tuple[Tuple[str, int], ...]   # sorted (sku, qty) over the sanitised basket lines


@dataclass(frozen=True)
class Observation:
    turn: int
    round: int
    signature: Signature
    bp: int


@dataclass(frozen=True)
class NegotiationMemory:
    negotiation_id: Optional[str]
    last_turn: int                              # st.turns of the last observed message (0 = none yet)
    last_message: Optional[BuyerMessage]        # identity token of the last observed message
    requested: Tuple[Tuple[str, int], ...]      # merged requested lines, SKU order
    basket: Signature                           # last usable sanitised basket
    observations: Tuple[Observation, ...]       # clean bid observations, ordered by turn

    @staticmethod
    def fresh(negotiation_id: Optional[str]) -> "NegotiationMemory":
        return NegotiationMemory(negotiation_id, 0, None, (), (), ())

    @staticmethod
    def recovered(st: NegotiationState) -> "NegotiationMemory":
        """A new memory for ``st``. Mid-negotiation (turn > 1) the requested lines are rebuilt from the ledger's
        first typed buyer bid; if there is none the memory stays empty and rule R0 applies."""
        requested: Tuple[Tuple[str, int], ...] = ()
        if st.turns > 1:
            first = next((c for c in st.ledger.bids if c.lines is not None), None)
            if first is not None:
                merged: Dict[str, int] = {}
                for line in first.lines:
                    if line.qty >= 1:
                        merged[line.sku] = merged.get(line.sku, 0) + line.qty
                requested = tuple(sorted(merged.items()))
        return NegotiationMemory(st.negotiation_id, 0, None, requested, (), ())

    def after(self, view: "BasketView", st: NegotiationState, buyer: BuyerMessage) -> "NegotiationMemory":
        """The memory after observing ``buyer`` at turn ``st.turns``. Idempotent: the observation of a turn is
        replaced, never duplicated."""
        observations = self.observations
        if view.bid_bp is not None and view.all_priced:
            fresh = Observation(st.turns, st.round, view.signature, view.bid_bp)
            kept = tuple(o for o in observations if o.turn != st.turns)
            observations = tuple(sorted(kept + (fresh,), key=lambda o: o.turn))
        return NegotiationMemory(st.negotiation_id, st.turns, buyer, view.requested, view.signature, observations)

    def observations_for(self, signature: Signature) -> Tuple[Tuple[int, int], ...]:
        """``(round, bp)`` of the observations that share ``signature``, ordered by turn."""
        return tuple((o.round, o.bp) for o in self.observations if o.signature == signature)
