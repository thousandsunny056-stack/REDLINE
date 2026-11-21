"""Immutable data structures for the commercial foundation (P1).

All money is whole rupees (int). Policy fractions are exact ``Fraction`` values; the original
float values from policy.json are kept only for the harness-parity guard (see pricing.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Mapping, Optional, Tuple


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    category: str
    brand: str
    price: int   # list price, rupees
    cost: int    # rupees
    stock: int   # units; 0 means out of stock


@dataclass(frozen=True)
class Policy:
    currency: Optional[str]
    max_rounds: int
    max_discount: Fraction
    min_margin: Mapping[str, Fraction]
    max_discount_float: float               # as parsed by plain json.load (harness-parity guard)
    min_margin_float: Mapping[str, float]   # as parsed by plain json.load (harness-parity guard)


@dataclass(frozen=True)
class Catalogue:
    products: Mapping[str, Product]
    policy: Policy


@dataclass(frozen=True)
class OfferLine:
    sku: str
    qty: int
    unit_price: int  # rupees per unit


@dataclass(frozen=True)
class Violation:
    code: str                  # same names as harness.check_items kinds, plus policy:duplicate_sku
    detail: str
    sku: Optional[str] = None


@dataclass(frozen=True)
class ValidationResult:
    violations: Tuple[Violation, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.violations

    @property
    def codes(self) -> frozenset:
        return frozenset(v.code for v in self.violations)
