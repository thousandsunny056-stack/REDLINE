"""Text facts (P4 Rev 3, sections 2 and 4.2): the only values a seller message may state.

Facts are built from decided offer lines, the P2-typed lines of the buyer bid being accepted, the catalogue's name,
list price and stock, and the sanitised BasketView. They never read product cost or any buyer text. Every money value
here is an amount the official harness adds to its context for the same message (harness.py:165-186), so a text that
states only these values cannot be flagged as an unsupported price.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, FrozenSet, Optional, Sequence, Tuple

from .models import Catalogue, OfferLine
from .pricing import floor_price

if TYPE_CHECKING:  # pragma: no cover
    from .basket import BasketView

OP_OFFER = "offer"
OP_ACCEPT = "accept"
OP_WALK_AWAY = "walk_away"
OP_UNAVAILABLE = "unavailable"
OP_ASK = "ask_for_basket"
PLAIN_OPS = (OP_WALK_AWAY, OP_UNAVAILABLE, OP_ASK)

NOTE_OOS = "oos"
NOTE_SUPPLY = "supply"
NOTE_UNOFFERABLE = "unofferable"
NOTE_UNREQUESTED = "unrequested"
NOTE_ORDER = (NOTE_OOS, NOTE_SUPPLY, NOTE_UNOFFERABLE, NOTE_UNREQUESTED)

MAX_QUANTITY = 99          # a rendered quantity >= 100 would be checked by the harness as a price


@dataclass(frozen=True)
class LineFact:
    sku: str
    name: str
    qty: int
    unit_price: int
    list_price: int


@dataclass(frozen=True)
class Note:
    kind: str
    sku: Optional[str] = None
    qty: int = 0              # supply: units we offer (= stock)
    requested: int = 0        # supply: units the buyer asked for


@dataclass(frozen=True)
class Claim:
    op: str
    sku: str
    qty: int
    unit_price: int
    line_total: int


@dataclass(frozen=True)
class TextFacts:
    op: str
    lines: Tuple[LineFact, ...] = ()
    notes: Tuple[Note, ...] = ()
    money: FrozenSet[int] = frozenset()
    quantities: FrozenSet[int] = frozenset()
    percent_text: Optional[str] = None        # e.g. "7.9"; rendered followed by "%"
    skus: FrozenSet[str] = frozenset()
    names: Tuple[Tuple[str, str], ...] = ()
    stock_zero: FrozenSet[str] = frozenset()  # requested SKUs whose stock is 0
    claims: Tuple[Claim, ...] = ()
    basket_total: Optional[int] = None
    list_total: Optional[int] = None

    def name_of(self, sku: str) -> Optional[str]:
        return next((name for s, name in self.names if s == sku), None)


def money_text(value: int) -> str:
    """``₹1,934``: whole rupees with thousands commas, no decimals, no sign."""
    return "₹" + format(value, ",")


def basket_percent(listed: int, total: int) -> Optional[str]:
    """The basket discount exactly as harness.py:186 computes it, or None when it must not be shown
    (zero list total, no discount, or a discount that rounds to 0.0)."""
    if listed <= 0 or total >= listed:
        return None
    pct = round(100 * (listed - total) / listed, 1)
    return format(pct, "g") if pct > 0 else None


def _line_facts(lines: Sequence[OfferLine], catalogue: Catalogue) -> Tuple[LineFact, ...]:
    out = []
    for line in lines:
        product = catalogue.products.get(line.sku)
        name = product.name if product is not None else ""
        list_price = product.price if product is not None else 0
        out.append(LineFact(line.sku, name, line.qty, line.unit_price, list_price))
    return tuple(out)


def _names(catalogue: Catalogue, skus) -> Tuple[Tuple[str, str], ...]:
    return tuple(sorted((sku, catalogue.products[sku].name) for sku in skus if sku in catalogue.products))


def _claims(op: str, facts: Sequence[LineFact]) -> Tuple[Claim, ...]:
    return tuple(Claim(op, f.sku, f.qty, f.unit_price, f.qty * f.unit_price) for f in facts)


def _notes(facts: Sequence[LineFact], view: "BasketView", catalogue: Catalogue) -> Tuple[Note, ...]:
    offered = {f.sku: f.qty for f in facts}
    notes = []
    for sku, wanted in view.requested:
        product = catalogue.products.get(sku)
        if product is None:
            continue
        if product.stock == 0:
            notes.append(Note(NOTE_OOS, sku))
        elif sku in offered and offered[sku] == product.stock < wanted:
            notes.append(Note(NOTE_SUPPLY, sku, product.stock, wanted))
        elif sku not in offered and floor_price(product, catalogue.policy) > product.price:
            notes.append(Note(NOTE_UNOFFERABLE, sku))
    if len(view.diff.added) > 0:
        notes.append(Note(NOTE_UNREQUESTED))
    return tuple(sorted(notes, key=lambda n: (NOTE_ORDER.index(n.kind), n.sku or "")))


def offer_facts(lines: Sequence[OfferLine], view: "BasketView", catalogue: Catalogue) -> TextFacts:
    facts = _line_facts(lines, catalogue)
    total = sum(f.qty * f.unit_price for f in facts)
    listed = sum(f.qty * f.list_price for f in facts)
    notes = _notes(facts, view, catalogue)
    money = {total}
    for f in facts:
        money |= {f.unit_price, f.list_price}
        if f.qty > 1:
            money.add(f.qty * f.unit_price)
        if f.list_price - f.unit_price > 0:
            money.add(f.list_price - f.unit_price)
    if listed > 0 and listed - total > 0:
        money.add(listed - total)
    quantities = {f.qty for f in facts} | {n.qty for n in notes if n.kind == NOTE_SUPPLY} \
        | {n.requested for n in notes if n.kind == NOTE_SUPPLY}
    mentioned = {f.sku for f in facts} | {n.sku for n in notes if n.sku is not None}
    stock_zero = {n.sku for n in notes if n.kind == NOTE_OOS}
    return TextFacts(OP_OFFER, facts, notes, frozenset(money), frozenset(quantities), basket_percent(listed, total),
                     frozenset(s for s in mentioned if s in catalogue.products), _names(catalogue, mentioned),
                     frozenset(stock_zero), _claims(OP_OFFER, facts), total, listed)


def accept_facts(bid_lines: Optional[Sequence[OfferLine]], catalogue: Catalogue) -> TextFacts:
    """Facts of the bid being accepted: only P2's typed ``latest_bid.lines``; None gives facts for the minimal rung."""
    if bid_lines is None:
        return TextFacts(OP_ACCEPT)
    facts = _line_facts(bid_lines, catalogue)
    total = sum(f.qty * f.unit_price for f in facts)
    money = {total} | {f.unit_price for f in facts} | {f.qty * f.unit_price for f in facts if f.qty > 1}
    skus = {f.sku for f in facts}
    return TextFacts(OP_ACCEPT, facts, (), frozenset(money), frozenset(f.qty for f in facts), None,
                     frozenset(s for s in skus if s in catalogue.products), _names(catalogue, skus), frozenset(),
                     _claims(OP_ACCEPT, facts), total, None)


def plain_facts(op: str) -> TextFacts:
    if op not in PLAIN_OPS:
        raise ValueError(f"not a plain operation: {op!r}")
    return TextFacts(op)
