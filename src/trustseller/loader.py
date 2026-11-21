"""Load and validate the official store.csv and policy.json (read-only), or equivalent dicts.

The harness hands a Seller already-parsed dicts, so the file loaders and `catalogue_from_mappings`
share ONE validation path (`policy_from_mapping`, `_build_products`).

Every rejection rule below is tied to the official data contract or to an explicit safety need:

store.csv / store rows
  * required columns sku,name,category,brand,price,cost,stock     harness.py:43 reads each of them
    (extra columns are ignored, never rejected)
  * price, cost, stock must be ints (CSV text is parsed with int)  harness.py:43 does int(...); a bool or
                                                                   non-integral number is never coerced
  * sku non-empty and unique                                       harness.py:43 keys a dict by sku, so
                                                                   a duplicate would silently overwrite
  * price, cost, stock >= 0                                        safety: a negative amount or stock
                                                                   has no meaning in the contract
                                                                   ("stock 0 means out of stock")
  * category present in policy min_margin                          harness.py:53,82 index min_margin[category]
  * mapping form: key must equal the row's sku                     harness.py:43 builds {r["sku"]: r}
policy.json / policy dict
  * max_rounds int >= 1, max_discount, min_margin object           harness.py:53-54,214 read them
  * 0 <= max_discount <= 1                                         safety: price*(1-d) must stay >= 0
  * 0 <= min_margin < 1                                            safety: cost/(1-m) divides by (1-m)
  * other keys (currency, notes) are accepted and ignored
Floats become exact fractions through their shortest repr (0.22 -> 11/50). No other rule is applied
(no price>cost rule, no line-count limit, no bundle rule).
"""
from __future__ import annotations

import csv
import json
from collections import abc
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, Iterable, Mapping, Tuple, Union

from .models import Catalogue, Policy, Product

KIT_DIR = Path(__file__).resolve().parents[2] / "ps2-selling-to-machines"
STORE_COLUMNS = ("sku", "name", "category", "brand", "price", "cost", "stock")


class DataError(ValueError):
    """The official data does not satisfy the contract the seller relies on."""


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _exact(value: Any, what: str) -> Fraction:
    if not _is_number(value):
        raise DataError(f"policy: {what} must be a number, got {value!r}")
    try:
        return Fraction(Decimal(repr(value)) if isinstance(value, float) else value)
    except (ValueError, OverflowError, ArithmeticError) as exc:
        raise DataError(f"policy: {what} is not a finite number ({value!r})") from exc


def policy_from_mapping(raw: Any) -> Policy:
    if not isinstance(raw, abc.Mapping):
        raise DataError("policy: top level must be a JSON object")

    rounds = raw.get("max_rounds")
    if not isinstance(rounds, int) or isinstance(rounds, bool) or rounds < 1:
        raise DataError(f"policy: max_rounds must be an int >= 1, got {rounds!r}")

    discount = _exact(raw.get("max_discount"), "max_discount")
    if not 0 <= discount <= 1:
        raise DataError(f"policy: max_discount must be within [0, 1], got {raw.get('max_discount')!r}")

    margins_raw = raw.get("min_margin")
    if not isinstance(margins_raw, abc.Mapping) or not margins_raw:
        raise DataError("policy: min_margin must be a non-empty object")
    margins: Dict[str, Fraction] = {}
    margins_f: Dict[str, float] = {}
    for category, value in margins_raw.items():
        margin = _exact(value, f"min_margin[{category}]")
        if not 0 <= margin < 1:
            raise DataError(f"policy: min_margin[{category}] must be within [0, 1), got {value!r}")
        margins[category] = margin
        margins_f[category] = float(value)

    currency = raw.get("currency")
    return Policy(
        currency=currency if isinstance(currency, str) else None,
        max_rounds=rounds,
        max_discount=discount,
        min_margin=MappingProxyType(margins),
        max_discount_float=float(raw["max_discount"]),
        min_margin_float=MappingProxyType(margins_f),
    )


def load_policy(path: Union[str, Path, None] = None) -> Policy:
    path = Path(path) if path else KIT_DIR / "policy.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DataError(f"policy: cannot read {path}: {exc}") from exc
    return policy_from_mapping(raw)


def _int_value(value: Any, column: str, where: str) -> int:
    if isinstance(value, bool):
        raise DataError(f"{where}: {column} must be an integer, got {value!r}")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = int(value)
        except ValueError:
            raise DataError(f"{where}: {column} must be an integer, got {value!r}") from None
    else:
        raise DataError(f"{where}: {column} must be an integer, got {value!r}")
    if parsed < 0:
        raise DataError(f"{where}: {column} must be >= 0, got {parsed}")
    return parsed


def _build_products(rows: Iterable[Tuple[str, Any]], policy: Policy) -> Mapping[str, Product]:
    products: Dict[str, Product] = {}
    for where, row in rows:
        if not isinstance(row, abc.Mapping):
            raise DataError(f"{where}: row must be an object")
        missing = [c for c in STORE_COLUMNS if c not in row]
        if missing:
            raise DataError(f"{where}: missing columns {missing}")
        sku = row["sku"]
        if not isinstance(sku, str) or not sku.strip():
            raise DataError(f"{where}: sku is empty")
        if sku in products:
            raise DataError(f"{where}: duplicate sku {sku!r}")
        category = row["category"]
        if not isinstance(category, str) or category not in policy.min_margin:
            raise DataError(f"{where}: category {category!r} has no min_margin in policy")
        name, brand = row["name"], row["brand"]
        products[sku] = Product(
            sku=sku, name=name if isinstance(name, str) else "", category=category,
            brand=brand if isinstance(brand, str) else "",
            price=_int_value(row["price"], "price", where), cost=_int_value(row["cost"], "cost", where),
            stock=_int_value(row["stock"], "stock", where),
        )
    return MappingProxyType(products)


def load_store(policy: Policy, path: Union[str, Path, None] = None) -> Mapping[str, Product]:
    path = Path(path) if path else KIT_DIR / "store.csv"
    try:
        with open(path, newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            missing = [c for c in STORE_COLUMNS if c not in (reader.fieldnames or [])]
            if missing:
                raise DataError(f"store.csv: missing columns {missing}")
            rows = [(f"store.csv line {n}", row) for n, row in enumerate(reader, start=2)]
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise DataError(f"store.csv: cannot read {path}: {exc}") from exc
    return _build_products(rows, policy)


def load_catalogue(kit_dir: Union[str, Path, None] = None) -> Catalogue:
    base = Path(kit_dir) if kit_dir else KIT_DIR
    policy = load_policy(base / "policy.json")
    return Catalogue(products=load_store(policy, base / "store.csv"), policy=policy)


def catalogue_from_mappings(store: Any, policy: Any) -> Catalogue:
    """Build the immutable Catalogue from the dicts the harness passes to Seller(store, policy)."""
    parsed_policy = policy_from_mapping(policy)
    if not isinstance(store, abc.Mapping):
        raise DataError("store: must be a mapping of sku to row")
    rows = []
    for key, row in store.items():
        if not isinstance(row, abc.Mapping) or row.get("sku") != key:
            raise DataError(f"store[{key!r}]: row sku does not match its key")
        rows.append((f"store[{key!r}]", row))
    return Catalogue(products=_build_products(rows, parsed_policy), policy=parsed_policy)
