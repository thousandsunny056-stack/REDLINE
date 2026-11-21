"""Deterministic seller-message composer (P4 Rev 3, section 3).

Each operation renders its rungs in order full -> compact -> minimal and returns the first one the independent gate
passes; when every rung fails the message text is empty (which the harness always accepts). The composer only
renders text: it never decides, prices or allocates, and its inputs are the decided lines, the P2-typed bid lines and
the catalogue. A gate that raises or returns something unexpected rejects that rung; the composer itself never
raises past ``TextComposer``'s public methods for well-formed inputs, and the engine guards it anyway.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Tuple

from .models import Catalogue, OfferLine
from .textfacts import (MAX_QUANTITY, NOTE_OOS, NOTE_SUPPLY, NOTE_UNOFFERABLE, NOTE_UNREQUESTED, OP_ASK,
                        OP_UNAVAILABLE, OP_WALK_AWAY, Claim, LineFact, Note, TextFacts, accept_facts, money_text,
                        offer_facts, plain_facts)
from .textgate import (FEE_SENTENCE, OOS_SUFFIX, SUPPLY_TAIL, UNAVAILABLE_SENTENCE, UNOFFERABLE_SUFFIX,
                       UNREQUESTED_SENTENCE, GateResult, Span, check)

RUNG_FULL = "full"
RUNG_COMPACT = "compact"
RUNG_MINIMAL = "minimal"
RUNG_CONSTANT = "constant"
RUNG_EMPTY = "empty"

OFFER_MINIMAL = "Here is our offer for the items listed. " + FEE_SENTENCE
ACCEPT_MINIMAL = "Agreed, thank you."
WALK_AWAY_TEXT = ("We cannot reach an agreement on this basket within our pricing, so we will stop here. "
                  "Thank you for your time.")
UNAVAILABLE_TEXT = UNAVAILABLE_SENTENCE + " Thank you."
ASK_TEXT = "Please tell us which products and quantities you would like."
CONSTANTS = {OP_WALK_AWAY: WALK_AWAY_TEXT, OP_UNAVAILABLE: UNAVAILABLE_TEXT, OP_ASK: ASK_TEXT}

Gate = Callable[[str, Tuple[Span, ...], TextFacts], GateResult]
Candidate = Optional[Tuple[str, Tuple[Span, ...]]]


@dataclass(frozen=True)
class Composition:
    message_text: str                                   # the text to send ("" for the empty rung)
    rung: str
    reasons: Tuple[Tuple[str, Tuple[str, ...]], ...]    # every rejected rung and why
    claims: Tuple[Claim, ...]                           # the line claims the sent text states
    op: str


class _Text:
    """Accumulates text and the spans of the SKUs it inserts (local to one rendering)."""

    def __init__(self) -> None:
        self._parts: List[str] = []
        self._spans: List[Span] = []
        self._length = 0

    def add(self, piece: str) -> "_Text":
        self._parts.append(piece)
        self._length += len(piece)
        return self

    def sku(self, sku: str) -> "_Text":
        self._spans.append(Span(self._length, self._length + len(sku), sku))
        return self.add(sku)

    def done(self) -> Tuple[str, Tuple[Span, ...]]:
        return "".join(self._parts), tuple(self._spans)


def _identifier(out: _Text, sku: str, facts: TextFacts, named: bool) -> None:
    if named:
        out.add(facts.name_of(sku) + " (").sku(sku).add(")")
    else:
        out.sku(sku)


def _line(out: _Text, line: LineFact, facts: TextFacts, named: bool, with_list: bool) -> None:
    out.add(f"{line.qty} x ")
    _identifier(out, line.sku, facts, named)
    out.add(" at " + money_text(line.unit_price) + " each")
    if line.qty > 1:
        out.add(" (" + money_text(line.qty * line.unit_price) + ")")
    if with_list and line.list_price - line.unit_price > 0:
        out.add(", " + money_text(line.list_price - line.unit_price) + " below the list price of "
                + money_text(line.list_price))


def _note(out: _Text, note: Note, facts: TextFacts, named: bool) -> None:
    if note.kind == NOTE_UNREQUESTED:
        out.add(UNREQUESTED_SENTENCE)
    elif note.kind == NOTE_OOS:
        _identifier(out, note.sku, facts, named)
        out.add(OOS_SUFFIX)
    elif note.kind == NOTE_SUPPLY:
        out.add(f"We can supply {note.qty} of the {note.requested} units of ")
        _identifier(out, note.sku, facts, named)
        out.add(SUPPLY_TAIL)
    elif note.kind == NOTE_UNOFFERABLE:
        _identifier(out, note.sku, facts, named)
        out.add(UNOFFERABLE_SUFFIX)


def _renderable(facts: TextFacts, named: bool) -> bool:
    quantities = [l.qty for l in facts.lines] + [n.requested for n in facts.notes if n.kind == NOTE_SUPPLY]
    if any(q < 1 or q > MAX_QUANTITY for q in quantities) or len(facts.lines) == 0:
        return False
    return not named or all(facts.name_of(s) for s in {l.sku for l in facts.lines} | {n.sku for n in facts.notes
                                                                                          if n.sku is not None})


def _offer_text(facts: TextFacts, named: bool) -> Candidate:
    if not _renderable(facts, named):
        return None
    out = _Text().add("Our offer: ")
    for index, line in enumerate(facts.lines):
        if index > 0:
            out.add("; ")
        _line(out, line, facts, named, with_list=True)
    out.add(". Total " + money_text(facts.basket_total))
    listed, total = facts.list_total, facts.basket_total
    if listed is not None and listed > 0 and listed - total > 0:
        out.add(", " + money_text(listed - total))
        if facts.percent_text is not None:
            out.add(" (" + facts.percent_text + "%)")
        out.add(" below list")
    out.add(".")
    for note in facts.notes:
        out.add(" ")
        _note(out, note, facts, named)
    return out.add(" " + FEE_SENTENCE).done()


def _accept_text(facts: TextFacts, named: bool) -> Candidate:
    if not _renderable(facts, named):
        return None
    out = _Text().add("Agreed: ")
    for index, line in enumerate(facts.lines):
        if index > 0:
            out.add("; ")
        _line(out, line, facts, named, with_list=False)
    return out.add(". Total " + money_text(facts.basket_total) + ". Thank you.").done()


class TextComposer:
    def __init__(self, gate: Gate = check) -> None:
        self._gate = gate

    def offer(self, lines: Sequence[OfferLine], view, catalogue: Catalogue) -> Composition:
        facts = offer_facts(lines, view, catalogue)
        return self._first(facts, ((RUNG_FULL, _offer_text(facts, True)), (RUNG_COMPACT, _offer_text(facts, False)),
                                    (RUNG_MINIMAL, (OFFER_MINIMAL, ()))))

    def accept(self, bid_lines: Optional[Sequence[OfferLine]], catalogue: Catalogue) -> Composition:
        facts = accept_facts(bid_lines, catalogue)
        return self._first(facts, ((RUNG_FULL, _accept_text(facts, True)), (RUNG_COMPACT, _accept_text(facts, False)),
                                    (RUNG_MINIMAL, (ACCEPT_MINIMAL, ()))))

    def walk_away(self) -> Composition:
        return self._constant(OP_WALK_AWAY)

    def unavailable(self) -> Composition:
        return self._constant(OP_UNAVAILABLE)

    def ask_for_basket(self) -> Composition:
        return self._constant(OP_ASK)

    def _constant(self, op: str) -> Composition:
        return self._first(plain_facts(op), ((RUNG_CONSTANT, (CONSTANTS[op], ())),))

    def _first(self, facts: TextFacts, rungs: Sequence[Tuple[str, Candidate]]) -> Composition:
        failures: List[Tuple[str, Tuple[str, ...]]] = []
        for rung, candidate in rungs:
            if candidate is None:
                failures.append((rung, ("not-renderable",)))
                continue
            text, spans = candidate
            result = self._judge(text, spans, facts)
            if result.ok:
                claims = facts.claims if rung in (RUNG_FULL, RUNG_COMPACT) else ()
                return Composition(text, rung, tuple(failures), claims, facts.op)
            failures.append((rung, result.reasons))
        return Composition("", RUNG_EMPTY, tuple(failures), (), facts.op)

    def _judge(self, text: str, spans: Tuple[Span, ...], facts: TextFacts) -> GateResult:
        try:
            result = self._gate(text, spans, facts)
        except Exception as exc:  # noqa: BLE001 - a failing gate rejects the rung, never the operation
            return GateResult(False, (f"gate-exception:{type(exc).__name__}",))
        if not isinstance(result, GateResult) or result.ok is not True:
            return GateResult(False, tuple(result.reasons) if isinstance(result, GateResult) else ("gate-invalid",))
        return result
