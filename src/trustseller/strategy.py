"""Pure strategy rules (spec 5.6): the ask clock with a standing-offer ceiling, the minimum step, and the
final-turn evidence rule. Zero is a valid value everywhere: optional numerics are tested with ``is None``."""
from __future__ import annotations

from typing import Optional, Sequence, Tuple

from .numeric import clamp_bp, clock_bp, extrapolate_bp
from .params import EngineParams

OFFER_FLOOR = "offer_floor"
WALK = "walk"


def ask_bp(t: int, n: int, params: EngineParams, last_offer_bp: Optional[int], room: int) -> int:
    """The ask position in basis points. A standing offer at the floor (position 0) pins the ask at 0."""
    if room == 0:
        return 0                                   # no price range: nothing to concede
    ceiling = 10000 if last_offer_bp is None else clamp_bp(last_offer_bp)
    return min(clock_bp(t, n, params.kappa), ceiling)


def enforce_min_step(target: int, last_total: Optional[int], floor_total: int) -> int:
    """Strictly below the previous offer of the same basket, never below the floor; at the floor nothing changes."""
    if last_total is None or last_total <= floor_total:
        return target
    return max(floor_total, min(target, last_total - 1))


def evidence_choice(obs: Sequence[Tuple[int, int]], n: int, params: EngineParams) -> str:
    """Final turn without an acceptable bid. ``obs`` holds ``(round, bp)`` of the CURRENT basket signature only.
    Fewer than two observations (or unusable rounds) is the documented no-evidence fallback: offer the floor."""
    if len(obs) < 2:
        return OFFER_FLOOR
    (ra, ba), (rb, bb) = obs[-2], obs[-1]
    ext = extrapolate_bp(ba, ra, bb, rb, n)
    if ext is None or ext >= -params.theta_bp:
        return OFFER_FLOOR
    return WALK
