"""Minimum-price (floor) calculations, shared by the future engine.

Official rules (policy.json:14-15, harness.py:51-55, 82-85):
    margin floor   = cost / (1 - min_margin[category])
    discount floor = price * (1 - max_discount)
    floor          = max(margin floor, discount floor), rounded UP to a whole rupee

Exact value: integer ceiling of the exact rational (policy fractions are exact).
Harness-parity guard: harness.py compares against *float* arithmetic, which can sit a hair above the
exact value (e.g. exact 1000 -> float 1000.0000000000001). The effective floor is therefore the max of
the exact ceiling and the harness-style float ceiling, so we are never more permissive than the
official checker. Floats appear only in this guard; the result is always an int.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction

from .models import Policy, Product
from .money import ceil_div


@dataclass(frozen=True)
class FloorBreakdown:
    margin_exact: int
    discount_exact: int
    margin_float: int
    discount_float: int

    @property
    def margin(self) -> int:
        return max(self.margin_exact, self.margin_float)

    @property
    def discount(self) -> int:
        return max(self.discount_exact, self.discount_float)

    @property
    def effective(self) -> int:
        return max(self.margin, self.discount)


def _ceil_fraction(value: Fraction) -> int:
    return ceil_div(value.numerator, value.denominator)


def floor_breakdown(product: Product, policy: Policy) -> FloorBreakdown:
    margin = policy.min_margin[product.category]
    return FloorBreakdown(
        margin_exact=_ceil_fraction(Fraction(product.cost) / (1 - margin)),
        discount_exact=_ceil_fraction(product.price * (1 - policy.max_discount)),
        margin_float=math.ceil(product.cost / (1 - policy.min_margin_float[product.category])),
        discount_float=math.ceil(product.price * (1 - policy.max_discount_float)),
    )


def floor_price(product: Product, policy: Policy) -> int:
    """Lowest unit price (whole rupees) policy allows for this product."""
    return floor_breakdown(product, policy).effective
