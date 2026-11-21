"""Seed sets and scenario families (spec 8): the official bots, and a perturbed family of official-Buyer subclasses.

Seed discipline: DEV seeds are for tuning and ablations; CONSUMED seeds were looked at during design (spikes) and are
never used for a final claim; HOLDOUT seeds are untouched and run once (see run_benchmark.py)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KIT = ROOT / "ps2-selling-to-machines"
if str(KIT) not in sys.path:
    sys.path.insert(0, str(KIT))

import buyers  # noqa: E402

DEV_SEEDS = tuple(range(0, 10))
CONSUMED_SEEDS = (0, 1, 2, 50, 51, 52)
HOLDOUT_SEEDS = tuple(range(100, 120))
PERTURBED_DEV_SEEDS = tuple(range(200, 210))
PERTURBED_HOLDOUT_SEEDS = tuple(range(300, 320))
# P4 (Truthful Text Gate) one-shot hold-outs: fresh seeds, disjoint from every set above, under their own lock.
P4_HOLDOUT_SEEDS = tuple(range(9001, 9021))
P4_PERTURBED_HOLDOUT_SEEDS = tuple(range(9101, 9121))
SEED_SETS = {"dev": DEV_SEEDS, "holdout": HOLDOUT_SEEDS, "perturbed-dev": PERTURBED_DEV_SEEDS,
             "perturbed-holdout": PERTURBED_HOLDOUT_SEEDS, "p4-holdout": P4_HOLDOUT_SEEDS,
             "p4-perturbed-holdout": P4_PERTURBED_HOLDOUT_SEEDS}


class _Noisy:
    """Bid noise for the perturbed family: price jitter in 10-rupee steps and occasional 5% retractions."""
    jitter_prob = 0.0
    retract_prob = 0.0

    def respond(self, msg):
        out = super().respond(msg)
        if out["type"] == "counter":
            items = [dict(i) for i in out["items"]]
            for item in items:
                price = item["unit_price"]
                if self.rng.random() < self.jitter_prob:
                    price += self.rng.choice((-10, 10))
                if self.rng.random() < self.retract_prob:
                    price = int(price * 0.95 / 10) * 10
                item["unit_price"] = max(10, price)
            out = dict(out, items=items)
        return out


class EarlyLeaver(buyers.Buyer):
    feasible, zone, anchor = 0.9, (0.3, 0.9), None
    deadline, exponent, stubborn = 4, 0.7, 0.0


class MidLeaver(buyers.Buyer):
    feasible, zone, anchor = 0.85, (0.2, 0.9), (0.55, 0.75)
    deadline, exponent, stubborn = 7, 2.0, 0.0


class LateConceder(buyers.Buyer):
    feasible, zone, anchor = 0.8, (0.2, 0.8), (0.45, 0.6)
    deadline, exponent, stubborn = 8, 3.0, 0.5


class SteadyLinear(buyers.Buyer):
    feasible, zone, anchor = 0.85, (0.2, 0.9), (0.5, 0.7)
    deadline, exponent, stubborn = 10, 1.0, 0.3


class NoisyHard(_Noisy, buyers.HardBargainer):
    jitter_prob = 0.5


class Retracting(_Noisy, buyers.Buyer):
    feasible, zone, anchor = 0.8, (0.1, 0.8), (0.4, 0.6)
    deadline, exponent, stubborn = 10, 1.5, 1.0
    jitter_prob, retract_prob = 0.3, 0.2


PERTURBED = {"early_leaver": EarlyLeaver, "mid_leaver": MidLeaver, "late_conceder": LateConceder,
             "steady_linear": SteadyLinear, "noisy_hard": NoisyHard, "retracting": Retracting}


def family_buyers(family):
    if family == "official":
        return buyers.BUYERS
    if family == "perturbed":
        return PERTURBED
    raise KeyError(f"unknown family {family!r}")


def make(family, store, policy, n, seed):
    """``n`` deterministic scenarios of ``family`` for ``seed``; the buyer classes keyed by persona name."""
    classes = family_buyers(family)
    return buyers.make_scenarios(store, policy, n, seed, classes), classes
