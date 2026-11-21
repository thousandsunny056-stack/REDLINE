"""Immutable negotiation state. The session replaces it on each transition; nothing mutates it."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Tuple

from .ledger import Ledger
from .messages import BuyerMessage


class NegotiationStatus(Enum):
    NEW = "new"
    ACTIVE = "active"
    DEAL_SELLER_ACCEPTED = "deal_seller_accepted"
    DEAL_BUYER_ACCEPTED = "deal_buyer_accepted"
    BUYER_WALKED = "buyer_walked"
    SELLER_WALKED = "seller_walked"


TERMINAL_STATUSES = frozenset({
    NegotiationStatus.DEAL_SELLER_ACCEPTED, NegotiationStatus.DEAL_BUYER_ACCEPTED,
    NegotiationStatus.BUYER_WALKED, NegotiationStatus.SELLER_WALKED,
})


@dataclass(frozen=True)
class NegotiationState:
    negotiation_id: Optional[str]
    max_rounds: int
    status: NegotiationStatus = NegotiationStatus.NEW
    turns: int = 0                       # buyer messages received (= seller turns taken or due)
    round: int = 0                       # harness round of the message being answered
    current: Optional[BuyerMessage] = None
    ledger: Ledger = Ledger()
    anomalies: Tuple[str, ...] = ()

    @property
    def terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES

    @property
    def final_turn(self) -> bool:
        """The last seller turn: harness.py:233 deadlocks the negotiation if the buyer neither accepts nor leaves."""
        return self.status is NegotiationStatus.ACTIVE and self.round >= self.max_rounds
