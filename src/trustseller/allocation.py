"""Exact-total price allocation (spec 5.4).

``allocate_total(lines, target)`` prices a basket so that the total equals ``target`` whenever that total is
representable with every unit price in ``[floor, list]``; otherwise it returns the largest representable total
below ``target``. Stage A is an equal-room-share base; Stage B is a bounded search over adjustments found with
bitset reachability. The window ``B = min(Q - 1, q_limit - 1)`` is complete for ``Q <= q_limit`` (the proof is in
the specification, 5.4): beyond the cap only "valid, never above the target, within Q - 1 rupees" is claimed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from .models import OfferLine

DEFAULT_Q_LIMIT = 400


@dataclass(frozen=True)
class AllocLine:
    sku: str
    qty: int
    floor: int        # unit floor price (P1)
    list_price: int   # unit list price


@dataclass(frozen=True)
class AllocStats:
    window: int       # B actually used
    rem: int          # Stage A remainder, 0 <= rem <= Q - 1
    shifts: int       # shift-OR operations performed building the reachability sets
    exact: bool       # achieved total equals the (clamped) target


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _checked(lines: Sequence[AllocLine]) -> List[AllocLine]:
    ordered = sorted(lines, key=lambda line: line.sku)
    if len(ordered) == 0:
        raise ValueError("no lines to allocate")
    seen = set()
    for line in ordered:
        if not isinstance(line.sku, str) or line.sku in seen:
            raise ValueError(f"duplicate or invalid sku {line.sku!r}")
        seen.add(line.sku)
        if not _is_int(line.qty) or line.qty < 1:
            raise ValueError(f"{line.sku}: qty must be an int >= 1")
        if not _is_int(line.floor) or not _is_int(line.list_price) or line.floor < 0 or line.floor > line.list_price:
            raise ValueError(f"{line.sku}: need 0 <= floor <= list")
    return ordered


def allocate_total_stats(lines: Sequence[AllocLine], target: int, q_limit: int = DEFAULT_Q_LIMIT,
                         window: Optional[int] = None) -> Tuple[Tuple[OfferLine, ...], AllocStats]:
    """Allocate and report statistics. ``window`` overrides ``B`` (tests only)."""
    if not _is_int(target) or not _is_int(q_limit) or q_limit < 1:
        raise ValueError("target and q_limit must be ints, q_limit >= 1")
    ordered = _checked(lines)
    floor_total = sum(line.qty * line.floor for line in ordered)
    list_total = sum(line.qty * line.list_price for line in ordered)
    clamped = max(floor_total, min(list_total, target))
    need = clamped - floor_total
    span = list_total - floor_total
    rooms = [line.list_price - line.floor for line in ordered]
    add_on = [0] * len(ordered)
    rem = 0
    used_window = 0
    shifts = 0

    if span > 0 and need > 0:
        add_on = [(need * room) // span for room in rooms]                  # Stage A: equal-room-share base
        rem = need - sum(line.qty * e for line, e in zip(ordered, add_on))
        adjustable = [i for i, room in enumerate(rooms) if room > 0]
        total_q = sum(ordered[i].qty for i in adjustable)
        used_window = min(total_q - 1, q_limit - 1) if window is None else window
        if rem != 0:
            offset = total_q * used_window
            lo = {i: max(-used_window, -add_on[i]) for i in adjustable}
            hi = {i: min(used_window, rooms[i] - add_on[i]) for i in adjustable}
            reach = [0] * (len(adjustable) + 1)                             # suffix reachability bitsets
            reach[len(adjustable)] = 1 << offset
            for k in range(len(adjustable) - 1, -1, -1):
                i = adjustable[k]
                q = ordered[i].qty
                acc = 0
                nxt = reach[k + 1]
                for delta in range(lo[i], hi[i] + 1):
                    step = q * delta
                    acc |= (nxt << step) if step >= 0 else (nxt >> -step)
                    shifts += 1
                reach[k] = acc
            s = rem
            while (reach[0] >> (s + offset)) & 1 == 0:                      # s = 0 is always reachable
                s -= 1
            remaining = s
            for k, i in enumerate(adjustable):                              # greedy in SKU order, always feasible
                q = ordered[i].qty
                best: Optional[Tuple[Tuple[int, int], int]] = None
                for delta in range(lo[i], hi[i] + 1):
                    idx = remaining - q * delta + offset
                    if idx < 0 or (reach[k + 1] >> idx) & 1 == 0:
                        continue
                    key = (abs((add_on[i] + delta) * span - need * rooms[i]), delta)
                    if best is None or key < best[0]:
                        best = (key, delta)
                if best is None:
                    raise AssertionError("reconstruction failed: reachability invariant broken")
                add_on[i] += best[1]
                remaining -= q * best[1]

    result = tuple(OfferLine(line.sku, line.qty, line.floor + e) for line, e in zip(ordered, add_on))
    total = sum(line.qty * line.unit_price for line in result)
    return result, AllocStats(used_window, rem, shifts, total == clamped)


def allocate_total(lines: Sequence[AllocLine], target: int, q_limit: int = DEFAULT_Q_LIMIT) -> Tuple[OfferLine, ...]:
    return allocate_total_stats(lines, target, q_limit)[0]
