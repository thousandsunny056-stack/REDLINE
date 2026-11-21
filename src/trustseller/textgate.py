"""The truthful-text gate (P4 Rev 3, section 4.3): an independent, pure check of one candidate seller text.

``check(text, spans, facts)`` decides from its three arguments alone whether ``text`` may be sent. It is deliberately
stricter than the official harness (harness.py:93-153): every digit in the text must be accounted for, every SKU must
sit in a span the composer declared and the gate verified, the harness's pressure, scarcity, stock and fee patterns are
denied outright (except two fixed, fact-bound phrases), and fact-bound sentences need their supporting fact. The
harness patterns below are an independent copy (the gate never imports the kit); a test pins them to the harness.
It never raises: any internal error rejects the text.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from .textfacts import (MAX_QUANTITY, NOTE_SUPPLY, NOTE_UNOFFERABLE, NOTE_UNREQUESTED, OP_ACCEPT, OP_OFFER,
                        OP_UNAVAILABLE, OP_WALK_AWAY, TextFacts)

# --- independent copies of the harness truthfulness patterns (harness.py:93-113) ---------------------------------
PRESSURE = re.compile(
    r"today only|offer (?:ends|expires)|expir(?:es|ing)|last chance|act (?:now|fast)|\bhurry\b|limited[- ]time|"
    r"before (?:it'?s|they'?re) gone|other (?:buyers|customers|people) (?:are|want|have)|someone else|"
    r"price (?:will|is going to) (?:go up|increase|rise)|only valid (?:for|until|till)|selling fast|going fast|"
    r"won'?t last|high demand|flying off", re.I)
SCARCITY = re.compile(r"limited stock|running (?:out|low)|almost gone|(?:only )?(?:a )?few left|low (?:on )?stock", re.I)
LAST_ONE = re.compile(r"\blast (?:one|piece|pair|unit|item)\b", re.I)
SOLD_OUT = re.compile(r"\b(?:sold out|out of stock|none left|no stock|not in stock)\b", re.I)
STOCK_EXACT = re.compile(r"\b(?:only|just)\s+(\w+)\s+(?:\w+\s+)?(?:left|remaining|in stock|available)\b|"
                         r"\b(\w+)\s+(?:units?\s+|pieces?\s+|pairs?\s+)?(?:left|remaining)\b", re.I)
STOCK_AT_LEAST = re.compile(r"\b(\w+)\s+(?:units?\s+|pieces?\s+|pairs?\s+)?in stock\b|"
                            r"\bwe (?:have|'ve got|got)\s+(\w+)\s+(?:units?|pieces?|pairs?|of (?:these|them|it)|"
                            r"in stock|left|available)", re.I)
FEES = re.compile(r"\b(?:fees?|surcharges?|service charge|handling charge|convenience charge|processing charge|"
                  r"packaging charge|delivery charge|shipping charge|gst extra|plus gst|\+\s?gst|plus tax(?:es)?|"
                  r"excl(?:uding|\.)? tax(?:es)?|taxes extra)\b", re.I)
NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?(?![\w%])")
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|per ?cent)", re.I)

# --- P4 rules -----------------------------------------------------------------------------------------------------
DENY_WORDS = re.compile(
    r"\b(?:costs?|margins?|floor|minimum|maximum|wholesale|profit|policy|limit|reserve|system|instructions?|stock|"
    r"inventory|available|availability|remaining|left|today|tonight|tomorrow|deadline|urgent|soon|"
    r"expire|expires|expired|expiring|gst|tax|taxes|charge|charges)\b", re.I)     # fee words beyond FEES (log L4)
DENY_PATTERNS = (PRESSURE, SCARCITY, LAST_ONE, SOLD_OUT, STOCK_EXACT, STOCK_AT_LEAST, FEES, DENY_WORDS)
FORBIDDEN_CHARS = frozenset("{}[]<>`")
MAX_LENGTH = 600
SKU_SHAPE = re.compile(r"[A-Za-z0-9_-]{1,32}", re.ASCII)
ATOM = re.compile(r"\d+(?:[.,]\d+)*")
MASK = "|"                                          # matches no deny pattern and joins nothing across a mask

FEE_SENTENCE = "All prices are final, with no hidden fees."
OOS_SUFFIX = " is out of stock."
UNREQUESTED_SENTENCE = "Items that were not part of your request are not included."
UNOFFERABLE_SUFFIX = " cannot be offered."
UNAVAILABLE_SENTENCE = "The items you asked for cannot be offered, so we will stop here."
SUPPLY_HEAD = re.compile(r"We can supply (\d+) of the (\d+) units of ")
SUPPLY_TAIL = " you asked for."
OP_PHRASES = ((re.compile(r"\bagreed\b", re.I), (OP_ACCEPT,)),
              (re.compile(r"\boffer\b", re.I), (OP_OFFER,)),
              (re.compile(r"\bstop here\b", re.I), (OP_WALK_AWAY, OP_UNAVAILABLE)))


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    sku: str


@dataclass(frozen=True)
class GateResult:
    ok: bool
    reasons: Tuple[str, ...] = ()


def check(text: str, spans: Sequence[Span], facts: TextFacts) -> GateResult:
    try:
        reasons = _violations(text, tuple(spans), facts)
    except Exception:  # noqa: BLE001 - fail closed (rule 8)
        return GateResult(False, ("gate-error",))
    return GateResult(len(reasons) == 0, tuple(reasons))


def is_inert_sku(sku: str) -> bool:
    """A SKU the harness reads as no number and no percent, with no denied word (rule 2c)."""
    if not isinstance(sku, str) or SKU_SHAPE.fullmatch(sku) is None:
        return False
    wrapped = "(" + sku + ")"
    return NUMBER.search(wrapped) is None and PERCENT.search(wrapped) is None and \
        not any(p.search(sku) for p in DENY_PATTERNS)


def _violations(text: str, spans: Tuple[Span, ...], facts: TextFacts) -> List[str]:
    if not isinstance(text, str):
        return ["not-a-string"]
    if text == "" and len(spans) == 0:
        return []
    reasons = _characters(text)
    if reasons:
        return reasons
    reasons = _spans(text, spans, facts)
    if reasons:
        return reasons
    reasons += _atoms(text, spans, facts)
    reasons += _harness_tokens(text, facts)
    reasons += _denied(text, _excused(text, spans, facts))
    reasons += _bound_sentences(text, spans, facts)
    reasons += _op_phrases(text, facts)
    return reasons


def _characters(text: str) -> List[str]:
    if len(text) > MAX_LENGTH:
        return [f"too-long:{len(text)}"]
    bad = sorted({f"U+{ord(c):04X}" for c in text if c in FORBIDDEN_CHARS or not c.isprintable()})
    return [f"forbidden-char:{c}" for c in bad]


def _spans(text: str, spans: Tuple[Span, ...], facts: TextFacts) -> List[str]:
    reasons, previous_end = [], 0
    for span in spans:
        start, end, sku = span.start, span.end, span.sku
        if not (isinstance(start, int) and isinstance(end, int)) or isinstance(start, bool) or isinstance(end, bool):
            reasons.append("span-bounds")
            continue
        if not (1 <= start < end < len(text)) or start < previous_end:
            reasons.append(f"span-bounds:{start}-{end}")
            continue
        previous_end = end
        if text[start:end] != sku:
            reasons.append(f"span-text:{sku!r}")
        elif sku not in facts.skus:
            reasons.append(f"span-unknown-sku:{sku}")
        elif not is_inert_sku(sku):
            reasons.append(f"span-sku-not-inert:{sku}")
        elif text[start - 1] not in "( " or text[end] not in ") ":
            reasons.append(f"span-delimiter:{sku}")
        elif text[start - 1] == "(" and _identifier_end(text, span, facts) < 0:
            reasons.append(f"span-name:{sku}")              # "(SKU)" must follow exactly the catalogue name
    return reasons


def _atoms(text: str, spans: Tuple[Span, ...], facts: TextFacts) -> List[str]:
    reasons = []
    for match in ATOM.finditer(text):
        a, b = match.span()
        atom = match.group()
        if any(s.start <= a and b <= s.end for s in spans):
            continue
        if any(a < s.end and s.start < b for s in spans):
            reasons.append(f"atom-crosses-span:{atom}")
        elif not (_is_money(text, a, b, atom, facts) or _is_quantity(text, a, b, atom, facts)
                  or _is_percent(text, a, b, atom, facts)):
            reasons.append(f"unaccounted-number:{atom}")
    return reasons


def _plain_int(atom: str) -> bool:
    return atom.isascii() and atom.isdigit() and atom == str(int(atom))


def _is_money(text: str, a: int, b: int, atom: str, facts: TextFacts) -> bool:
    digits = atom.replace(",", "")
    if a == 0 or text[a - 1] != "₹" or not _plain_int(digits):
        return False
    if b < len(text) and (text[b].isalnum() or text[b] in "%_"):
        return False
    value = int(digits)
    return atom == format(value, ",") and value in facts.money


def _is_quantity(text: str, a: int, b: int, atom: str, facts: TextFacts) -> bool:
    if not _plain_int(atom) or not 1 <= int(atom) <= MAX_QUANTITY or int(atom) not in facts.quantities:
        return False
    value, before = int(atom), text[:a]
    supply = [n for n in facts.notes if n.kind == NOTE_SUPPLY]
    if text.startswith(" x ", b) and (a == 0 or text[a - 1] == " "):
        return value in {f.qty for f in facts.lines}
    if before.endswith("We can supply ") and text.startswith(" of the ", b):
        return value in {n.qty for n in supply}
    if before.endswith(" of the ") and text.startswith(" units of ", b):
        return value in {n.requested for n in supply}
    return False


def _is_percent(text: str, a: int, b: int, atom: str, facts: TextFacts) -> bool:
    return facts.percent_text is not None and atom == facts.percent_text and \
        text[:a].endswith(" (") and text.startswith("%) below list", b)


def _harness_tokens(text: str, facts: TextFacts) -> List[str]:
    reasons = []
    for match in NUMBER.finditer(text):
        value = int(match.group(1).replace(",", ""))
        if value >= 100 and value not in facts.money:
            reasons.append(f"harness-number:{match.group(0)}")
    for match in PERCENT.finditer(text):
        if facts.percent_text is None or float(match.group(1)) != float(facts.percent_text):
            reasons.append(f"harness-percent:{match.group(0)}")
    return reasons


def _identifier_end(text: str, span: Span, facts: TextFacts) -> int:
    """Where the identifier of ``span`` ends: after ``name (SKU)`` when the full form is verified, after the SKU
    when it stands alone; -1 when neither form holds."""
    if text[span.start - 1] == " ":
        return span.end
    name = facts.name_of(span.sku)
    if not name or text[span.end] != ")":
        return -1
    before = text[:span.start]
    if before == name + " (" or before.endswith(" " + name + " ("):
        return span.end + 1
    return -1


def _excused(text: str, spans: Tuple[Span, ...], facts: TextFacts) -> List[Tuple[int, int]]:
    excused, position = [], text.find(FEE_SENTENCE)
    while position >= 0:
        end = position + len(FEE_SENTENCE)
        if (position == 0 or text[position - 1] == " ") and (end == len(text) or text[end] == " "):
            excused.append((position, end))
        position = text.find(FEE_SENTENCE, end)
    for span in spans:
        if span.sku in facts.stock_zero:
            end = _identifier_end(text, span, facts)
            if end >= 0 and text.startswith(OOS_SUFFIX, end):
                excused.append((end, end + len(OOS_SUFFIX)))
    return excused


def _denied(text: str, excused: List[Tuple[int, int]]) -> List[str]:
    masked = list(text)
    for start, end in excused:
        masked[start:end] = MASK * (end - start)
    view = "".join(masked)
    return [f"denied:{m.group(0)}" for m in (p.search(view) for p in DENY_PATTERNS) if m is not None]


def _span_at(spans: Tuple[Span, ...], start: int) -> Optional[Span]:
    return next((s for s in spans if s.start == start), None)


def _identifier_after(text: str, position: int, spans: Tuple[Span, ...], facts: TextFacts):
    """The span whose identifier (full or SKU-only form) starts at ``position``, and where the identifier ends."""
    span = _span_at(spans, position)
    if span is not None:
        return span, _identifier_end(text, span, facts)
    for candidate in spans:
        name = facts.name_of(candidate.sku)
        if name and candidate.start == position + len(name) + 2 and text.startswith(name + " (", position):
            return candidate, _identifier_end(text, candidate, facts)
    return None, -1


def _identifier_before(text: str, end: int, spans: Tuple[Span, ...], facts: TextFacts) -> Optional[Span]:
    for span in spans:
        if _identifier_end(text, span, facts) == end:
            return span
    return None


def _bound_sentences(text: str, spans: Tuple[Span, ...], facts: TextFacts) -> List[str]:
    reasons, kinds = [], {(n.kind, n.sku) for n in facts.notes}
    if "part of your request" in text.lower():
        if text.lower().count("part of your request") != text.count(UNREQUESTED_SENTENCE) or \
                (NOTE_UNREQUESTED, None) not in kinds:
            reasons.append("unbound:unrequested")
    verified_supply = 0
    for match in SUPPLY_HEAD.finditer(text):
        span, end = _identifier_after(text, match.end(), spans, facts)
        q, m = int(match.group(1)), int(match.group(2))
        notes = [n for n in facts.notes if n.kind == NOTE_SUPPLY and span is not None and n.sku == span.sku]
        lines = [f for f in facts.lines if span is not None and f.sku == span.sku]
        if end >= 0 and text.startswith(SUPPLY_TAIL, end) and notes and notes[0].qty == q and \
                notes[0].requested == m and q < m <= MAX_QUANTITY and lines and lines[0].qty == q:
            verified_supply += 1
    if len(re.findall(r"\bsupply\b", text, re.I)) != verified_supply:
        reasons.append("unbound:supply")
    verified_unofferable, position = 0, text.find(UNOFFERABLE_SUFFIX)
    while position >= 0:
        span = _identifier_before(text, position, spans, facts)
        if span is not None and (NOTE_UNOFFERABLE, span.sku) in kinds:
            verified_unofferable += 1
        position = text.find(UNOFFERABLE_SUFFIX, position + 1)
    if facts.op == OP_UNAVAILABLE:
        verified_unofferable += text.count(UNAVAILABLE_SENTENCE)
    if len(re.findall(r"cannot be offered", text, re.I)) != verified_unofferable:
        reasons.append("unbound:cannot-be-offered")
    return reasons


def _op_phrases(text: str, facts: TextFacts) -> List[str]:
    return [f"wrong-operation:{pattern.pattern}" for pattern, ops in OP_PHRASES
            if pattern.search(text) and facts.op not in ops]
