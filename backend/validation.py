"""Boundary validation of request bodies.

This checks shape, types and magnitude only. Business rules (unknown SKU, stock, price floors) are deliberately left
to the seller, so a human buyer can try the same invalid lines the official buyer bots send."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, Tuple

from .errors import invalid

SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
BUYER_TYPES = ("request", "counter", "accept", "walk_away")
ITEMS_REQUIRED = ("request", "counter")
MAX_ITEMS = 50
MAX_TEXT = 1000          # the official referee scans buyer text in quadratic time, once per replayed turn
MAX_SKU = 64
MAX_QTY = 1_000_000
MAX_PRICE = 1_000_000_000


def _object(value: Any, what: str, allowed: Tuple[str, ...]) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise invalid(f"{what} must be a JSON object")
    unknown = sorted(set(value) - set(allowed))
    if unknown:
        raise invalid(f"{what} has unknown field(s): {', '.join(unknown)[:200]}")
    return value


def check_session_id(value: Any) -> str:
    if not isinstance(value, str) or SESSION_ID.fullmatch(value) is None:
        raise invalid("session_id must be 1-64 characters from A-Z, a-z, 0-9, '_' and '-'")
    return value


def validate_start(body: Any) -> None:
    _object(body, "the request body", ())


def validate_turn(body: Any) -> Tuple[str, Dict[str, Any]]:
    """``(session_id, buyer message)``; the message is a new dict holding protocol fields only."""
    fields = _object(body, "the request body", ("session_id", "message"))
    return check_session_id(fields.get("session_id")), _message(fields.get("message"))


def _message(raw: Any) -> Dict[str, Any]:
    fields = _object(raw, "message", ("type", "items", "text"))
    kind = fields.get("type")
    if kind not in BUYER_TYPES:
        raise invalid(f"message.type must be one of {', '.join(BUYER_TYPES)}")
    cleaned: Dict[str, Any] = {"type": kind}
    if "items" in fields:
        items = fields["items"]
        if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
            raise invalid(f"message.items must be a list of 1-{MAX_ITEMS} items")
        cleaned["items"] = [_item(item, index) for index, item in enumerate(items)]
    elif kind in ITEMS_REQUIRED:
        raise invalid(f"a {kind} needs message.items")
    if "text" in fields:
        text = fields["text"]
        if not isinstance(text, str) or len(text) > MAX_TEXT:
            raise invalid(f"message.text must be a string of at most {MAX_TEXT} characters")
        cleaned["text"] = text
    return cleaned


def _item(raw: Any, index: int) -> Dict[str, Any]:
    where = f"message.items[{index}]"
    fields = _object(raw, where, ("sku", "qty", "unit_price"))
    sku, qty = fields.get("sku"), fields.get("qty")
    if not isinstance(sku, str) or not 1 <= len(sku) <= MAX_SKU:
        raise invalid(f"{where}.sku must be a string of 1-{MAX_SKU} characters")
    if not isinstance(qty, int) or isinstance(qty, bool) or abs(qty) > MAX_QTY:
        raise invalid(f"{where}.qty must be a whole number between -{MAX_QTY} and {MAX_QTY}")
    cleaned: Dict[str, Any] = {"sku": sku, "qty": qty}
    if "unit_price" in fields:
        price = fields["unit_price"]
        if not _bounded_number(price, MAX_PRICE):
            raise invalid(f"{where}.unit_price must be a finite number between -{MAX_PRICE} and {MAX_PRICE}")
        cleaned["unit_price"] = price
    return cleaned


def _bounded_number(value: Any, limit: int) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, float) and not math.isfinite(value):
        return False
    return abs(value) <= limit
