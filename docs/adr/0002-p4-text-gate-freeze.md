# ADR-0002: Ship the P4 Truthful Text Gate (deterministic, gated seller text) and freeze it

**Date**: 2026-11-21
**Status**: accepted
**Deciders**: project owner (approved P4 Specification Rev 3 and its implementation); Claude (implementation and analysis)
**Implements**: P4 Specification: Truthful Text Gate — Final Revision (Rev 3). Implementation log: [`docs/p4-implementation-log.md`](../p4-implementation-log.md)

## Context

The P3 seller (frozen hash `2184f9d62ef7c27cf52b39c118010fc748ac6318d10291b18d1afecf1ed1fc3e`, ADR-0001) sends every message with empty text. The hidden evaluation uses buyer agents that read text, and the harness penalises untruthful text (price, percent, stock, scarcity, pressure and fee claims). P4 adds text that states only verified facts, without changing any commercial decision.

## Decision

1. The shipped `Seller` composes text with `TextComposer` (`src/trustseller/composer.py`). Rungs are tried in order: full, then compact (SKU only), then minimal, then empty. Each rung must pass the independent gate `textgate.check`, which is stricter than the harness. Facts come only from decided lines, P2-typed bid lines and the catalogue's name, list price and stock (`textfacts.py`). They never include cost or buyer text.
2. Text is composed after the decision, from frozen inputs, and passed to the same P2 operation. Any composer or gate failure gives empty text and a `TextFault`. `Seller(..., composer=None)` is exactly the P3 seller.
3. **Frozen P4 configuration:** parameters `FROZEN_PARAMS` (unchanged, `eps_bp = 4000`).
   - Source and parameter hash: **`ef10b849bcc9f5781d7340d9818d6991b46bf4e4f7b806d4ab1620b07353eb0a`**. It covers `src/trustseller/*.py` and `src/seller.py`.
4. **P4 hold-outs:** seeds 9001-9020 (official family) and 9101-9120 (perturbed family).
   - Each is run once, under the separate lock `tests/benchmark/results/holdout_lock_p4.json`.
   - The tooling refuses them unless this ADR records the current frozen hash.
   - The P3 lock is never written.

### Evidence before the freeze (development seeds only)

- **Golden fixture** `tests/fixtures/p3_golden.json.gz` (SHA-256 `4d9bfe69f9da669677124753c911135477bd4c900b7fc91905970b63908572b5`):
  - Recorded from the frozen P3 code before any engine edit.
  - Reproduces the committed P3 aggregates exactly (official dev 48.0618, perturbed dev 45.1461, n = 2,100 each).
- **D1-D4 differential, turn by turn**, on all 4,200 dev negotiations. Compared fields: types, items, ledger after every turn, final ledger, status, outcome, deal, score.
  - D1 (no composer): identical to P3, including the empty text.
  - D2 (default composer): identical except the text.
  - D3 (a composer that always raises): identical.
  - D4 (a gate that rejects every rung): identical.
- **Paired dev benchmark** (`p4_dev.json`, `p4_perturbed_dev.json`):
  - P4 and P3 metrics rows are identical in 2,100 of 2,100 negotiations per family; the maximum score difference is 0.
  - Against the example seller: official dev +2.31 [+1.88, +2.78], perturbed dev +1.30 [+0.73, +1.85].
  - 0 policy violations, 0 truth violations, 0 engine faults, 0 text faults.
- **Official `evaluate.py --seller src/seller.py`:** SCORE 50.7 (baseline 48.5), 0 violations. This is identical to P3.
- **Tests:** 346 pass (273 pre-existing, unchanged, plus 73 for P4).
  - They include an exhaustive official-catalogue grid and a 20,000-case property test (whatever the gate passes, the harness passes).
  - They also cover ten buyer-text manipulation tactics: no leak, and no influence on decisions or text.
  - An independent code review found no defects.

## Alternatives Considered

### Keep empty text (P3)
- **Pros**: zero risk of a truth violation.
- **Cons**: buyer agents that read text receive no terms, savings or availability notes.
- **Why not**: P4 adds truthful information while decisions stay identical, so it brings no commercial risk.

### Free-form or LLM-generated text
- **Pros**: more natural language.
- **Cons**: non-deterministic, needs a network, and is hard to prove truthful.
- **Why not**: it violates the project's determinism and no-network rules and the gate-first design.

### Gate with a harness-equivalent rule set
- **Pros**: more texts would reach the full rung, for example names with digits such as "24L".
- **Cons**: it inherits harness blind spots (for example "+GST", decision log L4) and gives no margin if the hidden rules tighten.
- **Why not**: a stricter gate, falling back to an always-safe rung, is the safer default.

## Consequences

### Positive
- Every seller message carries text checked against the facts, and commercial behaviour is byte-identical to P3.
- Text faults are observable (`Seller.text_faults`), and claims are logged for audit (`engine.text_log`) without cost or buyer text.

### Negative
- Six official products have digit-bearing names (`24L` and similar). Their offers use the SKU-only rung (decision log L3).
- The new frozen hash means the P3 hold-out results describe `2184f9d6…1fc3e`, not this configuration. P4 needs its own hold-outs.

### Risks
- The hidden harness may tighten its text rules. Mitigation: a stricter gate, with empty text as the final fallback.
- The value of text to LLM buyers is unmeasured: the official bots ignore text. Mitigation: re-evaluate in the Buyer Arena.
