"""The sanitised basket and the bid signal of the current buyer message (spec 5.3, 5.5).

Reads structured buyer data only (never the text) and never the product cost. Floors come from P1
(`floor_price`). The bid signal is computed from the CURRENT message only; older bids are never used here.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, Optional, Tuple

from .allocation import AllocLine
from .ledger import CommitmentStatus
from .messages import BID_TYPES, BuyerMessage
from .models import Catalogue
from .numeric import impute_revenue, position_bp, signal_price
from .pricing import floor_price
from .state import NegotiationState

if TYPE_CHECKING:  # pragma: no cover
    from .memory import NegotiationMemory

Signature = Tuple[Tuple[str, int], ...]
RequestedLines = Tuple[Tuple[str, int], ...]


@dataclass(frozen=True)
class BasketLine:
    sku: str
    qty: int
    floor: int                      # unit floor (P1)
    list_price: int
    bid_price: Optional[int]        # signal price from the current message, None when absent or unusable


@dataclass(frozen=True)
class BasketDiff:
    added: Tuple[str, ...] = ()     # SKUs in the message that were never requested (ignored in our offers)
    removed: Tuple[str, ...] = ()   # requested sellable SKUs absent from the current basket
    qty_up: Tuple[str, ...] = ()
    qty_down: Tuple[str, ...] = ()


@dataclass(frozen=True)
class BasketView:
    requested: RequestedLines
    no_basket: bool                 # R0: no requested line is known
    empty: bool                     # R1: requested lines known, none sellable
    lines: Tuple[BasketLine, ...]
    signature: Signature
    floor_total: int
    list_total: int
    room: int
    is_bid: bool                    # the current message is a request/counter that is the harness bid
    bid_bp: Optional[int]
    bid_total: Optional[int]        # set only when every basket line is priced (all_priced)
    all_priced: bool
    last_offer_total: Optional[int]  # most recent non-REJECTED offer with this signature
    last_offer_bp: Optional[int]
    diff: BasketDiff

    def alloc_lines(self) -> Tuple[AllocLine, ...]:
        return tuple(AllocLine(l.sku, l.qty, l.floor, l.list_price) for l in self.lines)

    @staticmethod
    def blank(requested: RequestedLines, no_basket: bool, empty: bool) -> "BasketView":
        return BasketView(requested, no_basket, empty, (), (), 0, 0, 0, False, None, None, False, None, None,
                          BasketDiff())

    @staticmethod
    def build(catalogue: Catalogue, memory: "NegotiationMemory", st: NegotiationState,
              buyer: BuyerMessage, hygiene: bool = False, tolerant: bool = False) -> "BasketView":
        """``hygiene`` (V3, default off = V1): a line whose price signal or numeric quantity is <= 0 contributes no
        price signal; the line itself, the rest of the message and the P2 ledger are unchanged.
        ``tolerant`` (V3 phase 5, default off = V1): a line whose RAW buyer qty is malformed by the official checker's
        rule (harness.py:74) contributes no price signal; basket composition, the ledger and acceptance are unchanged."""
        items = buyer.items
        requested = memory.requested if len(memory.requested) > 0 else merge_request_lines(items)
        if len(requested) == 0:
            return BasketView.blank(requested, True, False)

        sellable: Dict[str, Tuple[object, int, int]] = {}      # sku -> (product, requested qty, floor)
        for sku, qty in requested:
            product = catalogue.products.get(sku)
            if product is None or product.stock < 1:
                continue
            floor = floor_price(product, catalogue.policy)
            if floor > product.price:                           # no valid price exists (D12)
                continue
            sellable[sku] = (product, qty, floor)
        if len(sellable) == 0:
            return BasketView.blank(requested, False, True)

        message_lines: Dict[str, Tuple[int, Optional[int]]] = {}
        if items is not None:
            for item in items:
                if not isinstance(item, dict):
                    continue
                sku = item.get("sku")
                if not isinstance(sku, str) or sku not in sellable or sku in message_lines:
                    continue
                product, requested_qty, _ = sellable[sku]
                bid_qty = item.get("qty")                       # RAW buyer qty (None when missing), before fallback
                valid_qty = isinstance(bid_qty, int) and not isinstance(bid_qty, bool) and 1 <= bid_qty <= product.stock
                qty = bid_qty if valid_qty else min(requested_qty, product.stock)
                price = signal_price(item.get("unit_price")) if "unit_price" in item else None
                if hygiene and price is not None and not _valid_observation(price, bid_qty):
                    price = None
                if tolerant and price is not None and _malformed_qty(bid_qty):
                    price = None
                message_lines[sku] = (qty, price)

        if len(message_lines) > 0:
            chosen = message_lines
        else:                                                   # keep the previous basket (D13)
            chosen = {}
            for sku, qty in memory.basket:
                if sku in sellable:
                    chosen[sku] = (min(qty, sellable[sku][0].stock), None)
            if len(chosen) == 0:
                for sku, (product, requested_qty, _) in sellable.items():
                    chosen[sku] = (min(requested_qty, product.stock), None)

        lines = tuple(BasketLine(sku, chosen[sku][0], sellable[sku][2], sellable[sku][0].price, chosen[sku][1])
                      for sku in sorted(chosen))
        signature: Signature = tuple((l.sku, l.qty) for l in lines)
        floor_total = sum(l.qty * l.floor for l in lines)
        list_total = sum(l.qty * l.list_price for l in lines)
        room = list_total - floor_total

        is_bid = buyer.type in BID_TYPES and buyer.harness_bid
        bid_bp: Optional[int] = None
        bid_total: Optional[int] = None
        all_priced = False
        if is_bid:
            priced = [l for l in lines if l.bid_price is not None]
            if len(priced) > 0:
                paid = sum(l.qty * l.bid_price for l in priced)
                listed = sum(l.qty * l.list_price for l in priced)
                all_priced = len(priced) == len(lines)
                rev = impute_revenue(paid, listed, list_total, all_priced)
                if rev is not None:
                    bid_bp = position_bp(rev, floor_total, room)
                    bid_total = rev if all_priced else None

        last_offer_total: Optional[int] = None
        for commitment in reversed(st.ledger.offers):
            if commitment.status is CommitmentStatus.REJECTED or commitment.lines is None:
                continue
            if tuple(sorted((l.sku, l.qty) for l in commitment.lines)) == signature:
                last_offer_total = commitment.total
                break
        last_offer_bp = None if last_offer_total is None else position_bp(last_offer_total, floor_total, room)

        return BasketView(requested, False, False, lines, signature, floor_total, list_total, room, is_bid, bid_bp,
                          bid_total, all_priced, last_offer_total, last_offer_bp,
                          _diff(items, requested, sellable, lines))


def _valid_observation(price: int, qty: object) -> bool:
    """Input hygiene: a positive price signal on a line whose quantity, when numeric, is positive. Non-numeric
    quantities keep V1 behaviour (tolerant parsing is a separate workstream)."""
    numeric_qty = isinstance(qty, (int, float)) and not isinstance(qty, bool)
    return price > 0 and not (numeric_qty and qty <= 0)


def _malformed_qty(raw: object) -> bool:
    """The official checker's malformed-quantity rule (harness.py:74), applied to the RAW buyer value."""
    return isinstance(raw, bool) or not isinstance(raw, int) or raw < 1


def merge_request_lines(items: Optional[Tuple[object, ...]]) -> RequestedLines:
    """Requested lines from a message's items: valid str SKU and int qty >= 1 only; duplicates are summed."""
    merged: Dict[str, int] = {}
    if items is not None:
        for item in items:
            if not isinstance(item, dict):
                continue
            sku, qty = item.get("sku"), item.get("qty")
            if not isinstance(sku, str) or isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
                continue
            merged[sku] = merged.get(sku, 0) + qty
    return tuple(sorted(merged.items()))


def _diff(items, requested, sellable, lines) -> BasketDiff:
    asked = dict(requested)
    added = sorted({i.get("sku") for i in (items or ()) if isinstance(i, dict) and isinstance(i.get("sku"), str)
                    and i.get("sku") not in asked})
    present = {l.sku for l in lines}
    removed = sorted(sku for sku in sellable if sku not in present)
    up, down = [], []
    for line in lines:
        wanted = min(asked.get(line.sku, line.qty), sellable[line.sku][0].stock)
        if line.qty > wanted:
            up.append(line.sku)
        elif line.qty < wanted:
            down.append(line.sku)
    return BasketDiff(tuple(added), tuple(removed), tuple(up), tuple(down))
