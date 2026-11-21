"""Benchmark arms (spec 8): A0 official example seller, A1 simple baseline, A2 +repair, A3 = the shipped Seller,
E1-E5 ablations; P3 = the shipped Seller without text (composer=None), P4 = the shipped Seller with the text gate."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KIT, SRC = ROOT / "ps2-selling-to-machines", ROOT / "src"
for path in (str(KIT), str(SRC), str(ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

import harness  # noqa: E402
from seller import Seller  # noqa: E402
from trustseller import ProtocolAdapter  # noqa: E402
from trustseller.params import FROZEN_PARAMS  # noqa: E402

from tests.benchmark.variants import VariantEngine  # noqa: E402

ARM_FLAGS = {
    "A1": dict(repair=False, evidence=False),             # clock only
    "A2": dict(repair=True, evidence=False),              # + repair
    "A3V": dict(),                                        # v1 through the variant engine (equivalence check)
    "E1": dict(stonewall=True),
    "E2": dict(two_regime=True),
    "E3": dict(dither=True),
    "E4": dict(anchor=True),
    "E5": dict(single_observation_rule=True),
}
ARM_NAMES = ("A0", "A1", "A2", "A3") + tuple(k for k in ARM_FLAGS if k not in ("A1", "A2", "A3V")) + ("P3", "P4")


class VariantSeller(Seller):
    def __init__(self, store, policy, params=None, **flags):
        self._engine = VariantEngine(FROZEN_PARAMS if params is None else params, **flags)
        self._adapter = ProtocolAdapter(store, policy, self._engine.decide)


def factory(arm, params=None):
    """A callable ``(store, policy) -> seller`` for ``arm``."""
    if arm == "A0":
        return harness.load_class(str(KIT / "example_seller.py"), "Seller")
    if arm in ("A3", "P4"):
        return lambda store, policy: Seller(store, policy, params)
    if arm == "P3":
        return lambda store, policy: Seller(store, policy, params, None)
    if arm in ARM_FLAGS:
        flags = ARM_FLAGS[arm]
        return lambda store, policy: VariantSeller(store, policy, params, **flags)
    raise KeyError(f"unknown arm {arm!r}")
