"""Engine parameters (P3). Defaults are the frozen v1 values (spec 3, D10)."""
from __future__ import annotations

from dataclasses import dataclass

KAPPAS = (1, 2, 3)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True)
class EngineParams:
    kappa: int = 1          # clock shape exponent, integer in {1, 2, 3}
    eps_bp: int = 300       # accept tolerance below the ask, basis points of room
    theta_bp: int = 5000    # final-turn evidence threshold, basis points of room
    input_hygiene: bool = False   # V3 experiment: drop bid lines with price <= 0 or quantity <= 0 from the signal
    tolerant_parsing: bool = False   # V3 phase 5: a line whose raw qty is harness-malformed gives no price signal

    def __post_init__(self) -> None:
        if not isinstance(self.input_hygiene, bool):
            raise ValueError(f"input_hygiene must be a bool, got {self.input_hygiene!r}")
        if not isinstance(self.tolerant_parsing, bool):
            raise ValueError(f"tolerant_parsing must be a bool, got {self.tolerant_parsing!r}")
        if not _is_int(self.kappa) or self.kappa not in KAPPAS:
            raise ValueError(f"kappa must be one of {KAPPAS}, got {self.kappa!r}")
        if not _is_int(self.eps_bp) or not 0 <= self.eps_bp <= 10000:
            raise ValueError(f"eps_bp must be an int in [0, 10000], got {self.eps_bp!r}")
        if not _is_int(self.theta_bp) or not 0 <= self.theta_bp <= 100000:
            raise ValueError(f"theta_bp must be an int in [0, 100000], got {self.theta_bp!r}")


# The configuration the Seller ships with, chosen on DEV seeds only (spec 8, step 5). The specification's default
# tolerance was 300 bp; a dev-only sweep (official seeds 0-9 and perturbed seeds 200-209) showed that value is not
# non-inferior to the example seller against early-leaving buyers, and 4000 bp is the smallest tolerance on the tested
# grid that is (see tests/benchmark/results/ and the implementation report). Hold-out seeds played no part.
FROZEN_PARAMS = EngineParams(kappa=1, eps_bp=4000, theta_bp=5000)
