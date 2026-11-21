"""Harness wire format: parse what the buyer sends, build exactly what the seller may send.

Source of truth: harness.py:3-19 (message shapes), 200-203 (allowed seller types), 229-232 (which
buyer messages become the harness's `last_bid`). Parsing never raises.
"""
from __future__ import annotations

import copy
from collections import abc
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .models import OfferLine

BUYER_TYPES = ("request", "counter", "accept", "walk_away")
BID_TYPES = ("request", "counter")
UNKNOWN = "unknown"


@dataclass(frozen=True)
class BuyerMessage:
    type: str                         # one of BUYER_TYPES, or UNKNOWN
    round: Optional[int]              # as sent; None when missing or not a real int
    text: str                         # "" when missing or not a string
    items: Optional[Tuple[Any, ...]]  # deep copy of the raw items list; None when absent or not a list
    harness_bid: bool                 # True iff the harness would store this message as `last_bid`
    anomalies: Tuple[str, ...] = ()


def _is_harness_bid(message_type: str, items: Any) -> bool:
    """harness.py:229-232: request/counter, non-empty list, every item a dict with a `unit_price` key."""
    return (message_type in BID_TYPES and isinstance(items, list) and bool(items)
            and all(isinstance(i, dict) and "unit_price" in i for i in items))


def parse_buyer_message(raw: Any) -> BuyerMessage:
    if not isinstance(raw, abc.Mapping):
        return BuyerMessage(UNKNOWN, None, "", None, False, ("message is not an object",))
    anomalies: List[str] = []

    declared = raw.get("type")
    message_type = declared if isinstance(declared, str) and declared in BUYER_TYPES else UNKNOWN
    if message_type == UNKNOWN:
        anomalies.append(f"unknown message type {declared!r}")

    rnd = raw.get("round")
    rnd = rnd if isinstance(rnd, int) and not isinstance(rnd, bool) else None

    text = raw.get("text")
    if "text" in raw and not isinstance(text, str):
        anomalies.append("text is not a string")
    text = text if isinstance(text, str) else ""

    raw_items = raw.get("items")
    items = tuple(copy.deepcopy(i) for i in raw_items) if isinstance(raw_items, list) else None
    return BuyerMessage(message_type, rnd, text, items, _is_harness_bid(message_type, raw_items), tuple(anomalies))


def parse_lines(items: Any) -> Optional[Tuple[OfferLine, ...]]:
    """Typed lines when every item is well-formed (str sku, int qty, whole-rupee price), else None."""
    if not isinstance(items, (list, tuple)) or not items:
        return None
    lines: List[OfferLine] = []
    for item in items:
        if not isinstance(item, abc.Mapping):
            return None
        sku, qty, price = item.get("sku"), item.get("qty"), item.get("unit_price")
        if not isinstance(sku, str) or isinstance(qty, bool) or not isinstance(qty, int) or isinstance(price, bool):
            return None
        if isinstance(price, float) and price.is_integer():
            price = int(price)
        if not isinstance(price, int):
            return None
        lines.append(OfferLine(sku, qty, price))
    return tuple(lines)


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def offer_message(lines: Iterable[OfferLine], text: Any = "") -> Dict[str, Any]:
    items = [{"sku": l.sku, "qty": l.qty, "unit_price": l.unit_price} for l in lines]
    return {"type": "offer", "items": items, "text": _text(text)}


def accept_message(text: Any = "") -> Dict[str, Any]:
    return {"type": "accept", "text": _text(text)}


def walk_away_message(text: Any = "") -> Dict[str, Any]:
    return {"type": "walk_away", "text": _text(text)}


def say_message(text: Any = "") -> Dict[str, Any]:
    return {"type": "message", "text": _text(text)}
