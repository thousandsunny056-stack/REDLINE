"""Immutable commitment ledger: every offer and bid, its terms, its status, whether it is still active.

"Active" mirrors the harness (harness.py:244-248, 229-232): a seller offer stays binding until a newer
offer supersedes it or the seller walks away; a buyer bid is the one the harness would bind a seller
`accept` to until a newer complete bid overwrites it. All transitions return a new Ledger.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from typing import Optional, Tuple

from .models import OfferLine, ValidationResult
from .money import basket_total


class CommitmentKind(Enum):
    SELLER_OFFER = "seller_offer"
    BUYER_BID = "buyer_bid"


class CommitmentStatus(Enum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    ACCEPTED = "accepted"
    WITHDRAWN = "withdrawn"   # seller offer, seller walked away or buyer left
    REJECTED = "rejected"     # seller proposal that failed the validator; never emitted


@dataclass(frozen=True)
class Commitment:
    seq: int
    kind: CommitmentKind
    round: int
    lines: Optional[Tuple[OfferLine, ...]]   # None when the raw items are not well-formed
    total: Optional[int]                     # whole rupees, None when lines is None
    status: CommitmentStatus
    validation: ValidationResult             # P1 verdict on the raw items


@dataclass(frozen=True)
class Ledger:
    commitments: Tuple[Commitment, ...] = ()

    def add(self, kind: CommitmentKind, round_: int, lines: Optional[Tuple[OfferLine, ...]],
            validation: ValidationResult, status: CommitmentStatus) -> "Ledger":
        """Append a commitment. An ACTIVE one supersedes the previous ACTIVE one of the same kind."""
        existing = self.commitments
        if status is CommitmentStatus.ACTIVE:
            existing = tuple(replace(c, status=CommitmentStatus.SUPERSEDED)
                             if c.kind is kind and c.status is CommitmentStatus.ACTIVE else c
                             for c in existing)
        total = basket_total(lines) if lines else None
        record = Commitment(len(self.commitments) + 1, kind, round_, lines, total, status, validation)
        return Ledger(existing + (record,))

    def _with_status(self, seq: int, status: CommitmentStatus) -> "Ledger":
        return Ledger(tuple(replace(c, status=status) if c.seq == seq else c for c in self.commitments))

    def accept(self, seq: int) -> "Ledger":
        return self._with_status(seq, CommitmentStatus.ACCEPTED)

    def withdraw_active_offers(self) -> "Ledger":
        return Ledger(tuple(
            replace(c, status=CommitmentStatus.WITHDRAWN)
            if c.kind is CommitmentKind.SELLER_OFFER and c.status is CommitmentStatus.ACTIVE else c
            for c in self.commitments))

    def _latest_active(self, kind: CommitmentKind) -> Optional[Commitment]:
        return next((c for c in reversed(self.commitments)
                     if c.kind is kind and c.status is CommitmentStatus.ACTIVE), None)

    @property
    def binding_offer(self) -> Optional[Commitment]:
        """The offer the harness will honour if the buyer accepts."""
        return self._latest_active(CommitmentKind.SELLER_OFFER)

    @property
    def latest_bid(self) -> Optional[Commitment]:
        """The bid the harness would bind a seller `accept` to."""
        return self._latest_active(CommitmentKind.BUYER_BID)

    @property
    def offers(self) -> Tuple[Commitment, ...]:
        return tuple(c for c in self.commitments if c.kind is CommitmentKind.SELLER_OFFER)

    @property
    def bids(self) -> Tuple[Commitment, ...]:
        return tuple(c for c in self.commitments if c.kind is CommitmentKind.BUYER_BID)
