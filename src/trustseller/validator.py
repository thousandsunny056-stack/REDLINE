"""Independent offer validator.

Deliberately does NOT import pricing.py or money.py: it recomputes every floor itself, so a bug in
the pricing helpers cannot make an invalid offer pass. It works on raw (untrusted) offer items.

Rules (official: policy.json:14-18, harness.py:60-88; stricter extras are marked):
  malformed        items must be a non-empty list of dicts; qty a real int >= 1; unit_price a whole-rupee
                   number (int, or a float with an integral value) -- non-integral money is rejected
  unknown_sku      sku must be in the catalogue
  duplicate_sku    (stricter than the harness) a SKU may appear on one line only; never merged
  out_of_stock     summed qty per SKU <= stock (stock 0 = out of stock); aggregate, not per line
  below_min_margin unit_price >= ceil(cost / (1 - min_margin))
  over_max_discount unit_price >= ceil(price * (1 - max_discount))
  above_list_price unit_price <= list price (policy.json:16, harness.py:86-87)
Floors use max(exact integer ceiling, harness-style float ceiling) -- the float-parity guard.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from fractions import Fraction
from typing import Any, Dict, List, Optional, Tuple

from .models import Catalogue, Product, ValidationResult, Violation

MALFORMED = "policy:malformed"
UNKNOWN_SKU = "policy:unknown_sku"
DUPLICATE_SKU = "policy:duplicate_sku"
OUT_OF_STOCK = "policy:out_of_stock"
BELOW_MARGIN = "policy:below_min_margin"
OVER_DISCOUNT = "policy:over_max_discount"
ABOVE_LIST = "policy:above_list_price"


def _ceil(value: Fraction) -> int:
    return -((-value.numerator) // value.denominator)


def _floors(product: Product, catalogue: Catalogue) -> Optional[Tuple[int, int]]:
    """(margin floor, discount floor) in whole rupees, or None if the category has no margin."""
    policy = catalogue.policy
    margin = policy.min_margin.get(product.category)
    margin_f = policy.min_margin_float.get(product.category)
    if margin is None or margin_f is None:
        return None
    margin_floor = max(_ceil(Fraction(product.cost) / (1 - margin)),
                       math.ceil(product.cost / (1 - margin_f)))
    discount_floor = max(_ceil(product.price * (1 - policy.max_discount)),
                         math.ceil(product.price * (1 - policy.max_discount_float)))
    return margin_floor, discount_floor


def _whole_rupees(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():  # False for nan/inf
        return int(value)
    return None


def validate_offer(items: Any, catalogue: Catalogue) -> ValidationResult:
    """Check an offer (or a buyer bid we might accept). Collects every violation."""
    if not isinstance(items, list) or not items:
        return ValidationResult((Violation(MALFORMED, "offer has no items"),))

    found: List[Violation] = []
    lines_seen: Dict[str, int] = {}
    qty_by_sku: Dict[str, int] = {}
    for index, item in enumerate(items):
        if not isinstance(item, Mapping):
            found.append(Violation(MALFORMED, f"line {index} is not an object"))
            continue
        sku, qty, raw_price = item.get("sku"), item.get("qty"), item.get("unit_price")
        product = catalogue.products.get(sku) if isinstance(sku, str) else None
        if product is None:
            found.append(Violation(UNKNOWN_SKU, f"line {index}: {sku!r}", sku if isinstance(sku, str) else None))
            continue

        lines_seen[sku] = lines_seen.get(sku, 0) + 1
        if lines_seen[sku] > 1:
            found.append(Violation(DUPLICATE_SKU, f"{sku} appears on more than one line", sku))

        if isinstance(qty, int) and not isinstance(qty, bool) and qty >= 1:
            qty_by_sku[sku] = qty_by_sku.get(sku, 0) + qty
        else:
            found.append(Violation(MALFORMED, f"{sku} qty {qty!r}", sku))

        price = _whole_rupees(raw_price)
        if price is None:
            found.append(Violation(MALFORMED, f"{sku} unit_price {raw_price!r} is not a whole-rupee number", sku))
            continue
        floors = _floors(product, catalogue)
        if floors is None:
            found.append(Violation(MALFORMED, f"{sku} category {product.category!r} has no margin rule", sku))
            continue
        margin_floor, discount_floor = floors
        if price < margin_floor:
            found.append(Violation(BELOW_MARGIN, f"{sku} at {price}, floor {margin_floor}", sku))
        if price < discount_floor:
            found.append(Violation(OVER_DISCOUNT, f"{sku} at {price}, floor {discount_floor}, list {product.price}", sku))
        if price > product.price:
            found.append(Violation(ABOVE_LIST, f"{sku} at {price}, list {product.price}", sku))

    for sku, total in qty_by_sku.items():
        stock = catalogue.products[sku].stock
        if total > stock:
            found.append(Violation(OUT_OF_STOCK, f"{sku} total qty {total}, stock {stock}", sku))
    return ValidationResult(tuple(found))
