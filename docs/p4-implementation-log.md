# P4 Truthful Text Gate — implementation checklist and decision log

Source of truth: P4 Specification Rev 3 (Final Revision), approved for implementation on 2026-11-21.
P3 frozen hash (must stay reproducible from the golden fixture): `2184f9d62ef7c27cf52b39c118010fc748ac6318d10291b18d1afecf1ed1fc3e`.
P3 hold-out lock (never written by P4): `tests/benchmark/results/holdout_lock.json`, SHA-256 `deac4456e052ccdb5346e4aa5d6b5168bef350340806303e5e06ae49557dce03`.

## Checklist (spec section 9)

| Step | Work | Status | Evidence |
|---|---|---|---|
| 0 | Golden fixture from frozen P3 | done | `tests/fixtures/p3_golden.json.gz` (SHA-256 `4d9bfe69…72b5`), `tests/test_golden.py`: aggregates equal `dev_primary.json` / `perturbed_dev.json` A3 exactly; suite 276/276 |
| 1 | `textfacts.py` | done | `tests/test_textfacts.py` (T4, T5, T8 facts): 12 tests |
| 2 | `textgate.py` | done | `tests/test_textgate.py` (T1-T3, T6-T10, T15, T17 with 20,000 cases): 22 tests |
| 3 | `composer.py` | done | `tests/test_composer.py` (T11 unit, T12-T16, T18 exhaustive official grid): 12 tests |
| 4 | engine / seller integration, D1-D4 | done | `tests/test_p4_preservation.py` (D1-D4 on 4,200 dev negotiations + comparator self-test), `tests/test_p4_integration.py` (T11, T21, T22), `tests/test_p4_lint.py` (T20); suite 337/337 |
| 5 | P4 benchmark and hold-out tooling | done | arms `P3`/`P4`, seed sets `p4-holdout` / `p4-perturbed-holdout`, `holdout_lock_p4.json`, freeze-recorded guard; `tests/test_p4_tooling.py` (T23, T24); suite 346/346 |
| 6 | Paired dev benchmarks | done | `results/p4_dev.json`, `results/p4_perturbed_dev.json`: P4 vs P3 rows identical 2,100/2,100 per family; vs A0 +2.31 [+1.88, +2.78] and +1.30 [+0.73, +1.85]; 0 violations, 0 faults, 0 text faults. `evaluate.py` default run SCORE 50.7 (baseline 48.5), 0 violations. Independent code review: no defects. |
| 7 | Freeze, hash, ADR-0002 | done | P4 frozen hash `ef10b849bcc9f5781d7340d9818d6991b46bf4e4f7b806d4ab1620b07353eb0a`; `docs/adr/0002-p4-text-gate-freeze.md` + index row; ADR-0001 line 71 hash typo corrected |
| 8 | One-shot hold-outs, report | done | `results/holdout_lock_p4.json` (SHA-256 `b2928a95…8d3c`): official 9001-9020 P4 vs A0 +2.05 [+1.76, +2.35], perturbed 9101-9120 +1.06 [+0.66, +1.45]; P4 = P3 on 4,200/4,200 rows each; 0 violations, 0 faults, 0 text faults. Reruns refused. P3 lock unchanged. Suite 346/346. |

## Decision log (implementation-level choices; no approved decision reopened)

| ID | Decision | Reason |
|---|---|---|
| L1 | The golden fixture is gzipped JSON (`p3_golden.json.gz`) instead of `p3_golden.json`. | 4,200 negotiations with per-turn records; gzip (stdlib) keeps it at 1.35 MB. Content and role are as specified. |
| L2 | The fixture records, per turn: buyer type and items, seller type, items and text, and a 24-hex SHA-256 digest of the full P2 ledger after the turn; per negotiation: the full final ledger, status, outcome, deal, score, value and violations. | Covers every field of the D1-D4 comparison (spec section 6) at a manageable size; the per-turn digest covers the whole ledger. |
| L4 | The deny-list adds `gst`, `tax`, `taxes`, `charge`, `charges` to the spec's words. | The harness FEES pattern (and its verbatim copy) misses `+GST` after a space (`\b` before `+`); a fee claim must never pass. Stricter only. |
| L5 | The gate also binds operation phrases (`agreed` only in accept texts, `offer` only in offer texts, `stop here` only in walk-away texts), requires `Name (SKU)` to use the catalogue name, and accepts a quantity only in its template context (`q x `, `supply q of the m units`) and the percent only as `(p%) below list`. | Spec rule 3 accepts any quantity value in the facts; a name like `Size 10` with q = 10 would pass. Context binding is stricter and keeps every spec case. |
| L6 | `Composition.text` is named `message_text`. | The existing S2 lint forbids any `.text` attribute read in `engine.py` (it guards against reading buyer text); renaming keeps that lint unchanged and passing. |
| L7 | Claims are recorded for the full and compact rungs only (the texts that state line terms); minimal, constant and empty texts carry no claims. | A claim describes what the text asserts. |
| L8 | R0 on the final turn (walk away with no known basket) uses the walk-away constant. | Asking for a basket while leaving would contradict the operation. |
| L9 | P4 hold-outs are refused unless `docs/adr/0002-*.md` records the current frozen hash, and never in the P3 lock. Result rows carry a `text_faults` count; runs with both `P3` and `P4` arms report `p4_vs_p3` row identity. | Enforces freeze-before-hold-out (spec step 7 before 8) and the separation of locks. |
| L3 | **Spec correction (factual):** six official product names contain digits (`24L`, `32L`, `18L`, `25L`, `20L`). The spec's "official names are digit-free [V]" (D4, T18) is wrong. The gate is applied exactly as specified, so offers and accepts naming those products use the compact (SKU) rung. T18 asserts `full` for the 94 digit-free names and `compact` (never `empty`) for exactly these six. | No new behaviour is invented; truthfulness and decisions are unaffected; there are still 0 text faults. A digit exemption for names would be new gate behaviour and needs separate approval. |
