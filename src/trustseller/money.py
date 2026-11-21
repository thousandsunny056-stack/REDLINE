"""Integer money helpers. Every amount is a whole number of rupees; no floats."""
from __future__ import annotations

from typing import Iterable

from .models import OfferLine


def ceil_div(numerator: int, denominator: int) -> int:
    """Ceiling of numerator / denominator using integer arithmetic only."""
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    return -((-numerator) // denominator)


def line_total(line: OfferLine) -> int:
    return line.qty * line.unit_price


def basket_total(lines: Iterable[OfferLine]) -> int:
    return sum(line_total(line) for line in lines)
