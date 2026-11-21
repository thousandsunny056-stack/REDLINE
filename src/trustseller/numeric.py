"""Every division and boundary rule of the engine, as total integer-only functions (spec 5.2).

Python ``//`` rounds toward minus infinity, including for negative numerators. Zero is a valid
value everywhere: optional numerics are tested with ``is None`` only (spec 5.1, D24).
"""
from __future__ import annotations

import math
from typing import Any, Optional

TOP_BP = 10000
_KAPPAS = (1, 2, 3)


def floor_div(a: int, b: int) -> int:
    if b <= 0:
        raise ValueError("divisor must be positive")
    return a // b


def clamp_bp(x: int) -> int:
    return max(0, min(TOP_BP, x))


def position_bp(rev: int, floor_total: int, room: int) -> int:
    """Position of revenue ``rev`` in the price range, in basis points (negative below the floor total)."""
    if room > 0:
        return floor_div((rev - floor_total) * TOP_BP, room)
    return 0 if rev >= floor_total else -TOP_BP


def target_total(a_bp: int, floor_total: int, room: int) -> int:
    """Rupee total at position ``a_bp``; equals the floor total when there is no room."""
    return floor_total + floor_div(clamp_bp(a_bp) * room, TOP_BP)


def clock_bp(t: int, n: int, kappa: int) -> int:
    """Descending ask clock: 10000 on turn 1, 0 on turn ``n``; 0 when there is only one turn."""
    if isinstance(kappa, bool) or kappa not in _KAPPAS:
        raise ValueError("kappa must be 1, 2 or 3")
    if n <= 1:
        return 0
    tt = min(max(t, 1), n)
    return TOP_BP - floor_div(TOP_BP * (tt - 1) ** kappa, (n - 1) ** kappa)


def impute_revenue(paid: int, listed: int, total_list: int, all_priced: bool) -> Optional[int]:
    """Revenue implied by a bid: exact when every line is priced, imputed at the same price ratio when
    only some are and ``listed > 0``, otherwise ``None`` (never guessed)."""
    if all_priced:
        return paid
    if listed > 0:
        return paid + floor_div((total_list - listed) * paid, listed)
    return None


def signal_price(x: Any) -> Optional[int]:
    """A whole-rupee price signal, or ``None``. Floats are floored (signal only; acceptance is P1's rule)."""
    if isinstance(x, bool):
        return None
    if isinstance(x, int):
        return x
    if isinstance(x, float) and math.isfinite(x):
        return math.floor(x)
    return None


def extrapolate_bp(ba: int, ra: int, bb: int, rb: int, n: int) -> Optional[int]:
    """The buyer's per-round movement from ``(ra, ba)`` to ``(rb, bb)`` extrapolated to round ``n + 1``."""
    if rb <= ra:
        return None
    return bb + floor_div((bb - ba) * (n + 1 - rb), rb - ra)
