# ADR-0001: Ship accept tolerance `eps_bp = 4000` (`FROZEN_PARAMS`); the specification default stays 300

**Date**: 2026-11-21
**Status**: accepted
**Deciders**: project owner; Claude (implementation and analysis)
**Amends**: P3 Commercial Negotiation Engine specification, Revision 5.1 → **Revision 5.2** (this ADR is the only change)

## Context

Revision 5.1 set the v1 accept tolerance to `eps_bp = 300` (3% of the price range), chosen from design spikes against the three official bots only. Its benchmark rules (section 8) allow tuning parameters on development seeds, and make P3 acceptance conditional on v1 being non-inferior to the official example seller (lower bound of the 95% paired CI at least −0.5 score points).

At `eps_bp = 300`, v1 failed that criterion on the perturbed development family (seeds 200-209): **−2.94 [−3.94, −1.96]**. The entire loss came from the `early_leaver` archetype (−28.5): a buyer that leaves after seller turn 4 never sees the descending ask reach its price, and a 3% tolerance rarely accepted its bid in time. The official development family was fine (+2.36 [+1.78, +2.94]).

## Decision

1. The specification's `EngineParams` class default **remains `eps_bp = 300`** (`src/trustseller/params.py:16`). The unit tests use this default and are unaffected.
2. The seller ships **`FROZEN_PARAMS = EngineParams(kappa=1, eps_bp=4000, theta_bp=5000)`** (`src/trustseller/params.py:32`), which `Seller` uses when no parameters are given (`src/seller.py:19`).
3. 4000 was selected on **development seeds only** (official 0-9, perturbed 200-209), **before any hold-out evaluation**, by a rule stated before the results were seen: *the smallest tolerance on the tested grid that is non-inferior to the example seller on perturbed dev (lower CI bound ≥ −0.5) and non-inferior to `eps_bp = 300` on official dev*.
4. The P3 hold-out results and the frozen source hash are **unchanged** by this ADR (it touches no source, benchmark result or lock file).

### Development-seed evidence (paired score-point difference, 95% bootstrap CI, n = 2,100 per cell)

| eps_bp | official dev vs example seller | official dev vs eps_bp=300 | perturbed dev vs example seller |
|---|---|---|---|
| 300 | +2.36 [+1.78, +2.94] | 0 | −2.94 [−3.94, −1.96] |
| 600 | +2.85 [+2.34, +3.37] | +0.49 [+0.23, +0.77] | −2.77 [−3.76, −1.80] |
| 1000 | +3.11 [+2.65, +3.60] | +0.75 [+0.40, +1.13] | −2.20 [−3.15, −1.28] |
| 1500 | +3.03 [+2.58, +3.50] | +0.66 [+0.30, +1.05] | −1.45 [−2.31, −0.58] |
| 2000 | +2.92 [+2.49, +3.39] | +0.56 [+0.19, +0.96] | −0.97 [−1.76, −0.19] |
| 3000 | +2.62 [+2.18, +3.08] | +0.25 [−0.12, +0.65] | −0.20 [−0.90, +0.49] (lower bound fails) |
| **4000** | **+2.31 [+1.88, +2.78]** | **−0.05 [−0.42, +0.35]** | **+1.30 [+0.73, +1.85]** (selected) |
| 6000 | +1.77 [+1.34, +2.23] | −0.59 [−0.97, −0.19] | +0.94 [+0.41, +1.47] |

All cells: 0 policy violations, 0 truth violations, 0 engine faults. Ablations E1-E5 were re-run at `eps_bp = 4000` on both dev families; none met the adoption criterion.

### Frozen configuration and hold-out results (unchanged)

- Frozen source and parameter hash: `2184f9d62ef7c27cf52b39c118010fc748ac6318d10291b18d1afecf1ed1fc3e` (covers `FROZEN_PARAMS`, `src/trustseller/*.py` and `src/seller.py`).
- One-shot hold-outs, recorded in `tests/benchmark/results/holdout_lock.json` (neither overridden):
  - official seeds 100-119 (n = 4,200): **+2.01 [+1.72, +2.31]** vs the example seller;
  - perturbed seeds 300-319 (n = 4,200): **+0.55 [+0.15, +0.95]** vs the example seller.
- Official `evaluate.py --seller src/seller.py` default run: SCORE 50.7 (example seller 48.5), 0 violations.

## Alternatives Considered

### Keep `eps_bp = 300` as shipped
- **Pros**: matches Revision 5.1 literally.
- **Cons**: fails the specification's own P3 acceptance criterion on the perturbed development family.
- **Why not**: shipping a configuration that fails the stated acceptance test is worse than a documented, process-compliant parameter change.

### Choose a mid-range value with the best official-dev score (e.g. 1000)
- **Pros**: highest official-dev gain (+3.11).
- **Cons**: still inferior on perturbed dev (−2.20).
- **Why not**: it fails the pre-stated rule; selecting on official dev alone would tune to the three visible bots.

### Tune on hold-out seeds
- **Why not**: prohibited by the benchmark discipline; hold-out seeds are for one-shot evaluation only.

## Consequences

### Positive
- The shipped seller meets the non-inferiority criterion on all four sets (both dev families and both hold-outs).
- The specification default and the unit tests stay stable; the shipped value is explicit and named.

### Negative
- The shipped tolerance differs from the value written in Revision 5.1, so readers must consult this ADR.
- A wider tolerance accepts some valid bids earlier, below the current ask (always at or above the P1 floor). On official dev this costs about 0.05 points against 300 (not significant).

### Risks
- The value was chosen against a synthetic perturbed family; hidden LLM buyers may behave differently. Mitigation: hold-out confirmation on both families, and re-evaluation in later phases.
- The P3 hold-outs are consumed and apply only to hash `2184f9d6…1fc3e`. Any later change to `src/` produces a new hash and needs fresh, untouched seeds under the same lock discipline.
