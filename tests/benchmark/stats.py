"""Paired statistics (spec 8): bootstrap CI, exact sign test, sample size, adoption and non-inferiority rules.
Standard library only. The bootstrap uses a fixed RNG seed so reports are reproducible (tooling, not the engine)."""
from __future__ import annotations

import math
import random
import statistics
from typing import Dict, List, Sequence, Tuple

Z_ALPHA_2 = 1.959964      # two-sided alpha = 0.05
Z_BETA = 0.841621         # power = 0.80
BOOTSTRAP_RESAMPLES = 10000
BOOTSTRAP_SEED = 12345
ADOPT_MIN_GAIN = 1.0      # score points
NON_INFERIORITY_MARGIN = -0.5


def mean_sd(values: Sequence[float]) -> Tuple[float, float]:
    if len(values) == 0:
        return 0.0, 0.0
    return statistics.fmean(values), (statistics.pstdev(values) if len(values) > 1 else 0.0)


def paired_bootstrap_ci(diffs: Sequence[float], resamples: int = BOOTSTRAP_RESAMPLES, seed: int = BOOTSTRAP_SEED,
                        alpha: float = 0.05) -> Tuple[float, float]:
    """Percentile bootstrap CI of the mean paired difference."""
    n = len(diffs)
    if n == 0:
        return 0.0, 0.0
    rng = random.Random(seed)
    data = list(diffs)
    means = sorted(sum(rng.choices(data, k=n)) / n for _ in range(resamples))
    lower = means[int(alpha / 2 * resamples)]
    upper = means[min(resamples - 1, int((1 - alpha / 2) * resamples))]
    return lower, upper


def sign_test_p(diffs: Sequence[float]) -> float:
    """Exact two-sided sign test; ties are dropped."""
    wins = sum(1 for d in diffs if d > 0)
    losses = sum(1 for d in diffs if d < 0)
    n = wins + losses
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(0, min(wins, losses) + 1))
    return min(1.0, 2 * tail / (2 ** n))


def sample_size(sd_diff: float, delta: float) -> int:
    """Paired negotiations needed to detect a mean difference ``delta`` (80% power, two-sided alpha 0.05)."""
    if delta <= 0:
        raise ValueError("delta must be positive")
    return math.ceil(((Z_ALPHA_2 + Z_BETA) * sd_diff / delta) ** 2)


def summarize_pair(diffs: Sequence[float], alpha: float = 0.05) -> Dict[str, float]:
    mean, sd = mean_sd(diffs)
    lower, upper = paired_bootstrap_ci(diffs, alpha=alpha)
    n = len(diffs)
    return {"n": n, "mean": mean, "sd": sd, "se": sd / math.sqrt(n) if n > 0 else 0.0, "ci_low": lower,
            "ci_high": upper, "sign_p": sign_test_p(diffs), "wins": sum(1 for d in diffs if d > 0),
            "losses": sum(1 for d in diffs if d < 0)}


def non_inferior(ci_low: float, margin: float = NON_INFERIORITY_MARGIN) -> bool:
    """P3 acceptance: the lower CI bound of the paired difference vs the reference is at least ``margin``."""
    return ci_low >= margin


def adopt(summaries: Dict[str, Dict[str, float]], archetype_means: Dict[str, float], arms_tested: int = 1) -> Dict[str, object]:
    """Pre-stated adoption criterion: on EVERY listed set (dev, hold-out, perturbed) the CI excludes zero and the mean
    gain is at least +1.0 point, and no single archetype loses. A Bonferroni-style correction widens the CI by testing at
    alpha / arms_tested (the caller passes CIs computed at that alpha)."""
    reasons: List[str] = []
    for name, summary in summaries.items():
        if not (summary["ci_low"] > 0):
            reasons.append(f"{name}: CI does not exclude zero")
        if not (summary["mean"] >= ADOPT_MIN_GAIN):
            reasons.append(f"{name}: mean gain {summary['mean']:.2f} < {ADOPT_MIN_GAIN}")
    losing = sorted(a for a, m in archetype_means.items() if m < 0)
    if losing:
        reasons.append(f"loses on archetype(s): {', '.join(losing)}")
    return {"adopt": len(reasons) == 0, "reasons": reasons, "arms_tested": arms_tested}
