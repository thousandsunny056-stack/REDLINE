# Architecture note: Trustworthy Autonomous Seller

> **Status: DRAFT (21 Nov 2026).** The seller uses no external service. No Rezolve Labs capability is used or claimed (see the last section).

## Components

| Layer | Modules | Responsibility |
|---|---|---|
| **P1: commercial foundation** | `src/trustseller/models.py`, `money.py`, `loader.py`, `pricing.py`, `validator.py` | Integer-rupee money; floors identical to the official checker; an independent validator for every offer and accepted bid. |
| **P2: protocol** | `messages.py`, `ledger.py`, `state.py`, `session.py`, `adapter.py` | Parses buyer messages without raising. An immutable commitment ledger tracks every offer and bid. Session operations are pure. A stale-accept gate stops the seller accepting anything but the bid the harness would actually bind. The adapter falls back safely on any exception. |
| **P3: commercial engine** | `params.py`, `numeric.py`, `allocation.py`, `memory.py`, `basket.py`, `strategy.py`, `engine.py` | Deterministic rules: ask for a basket (R0), walk away when nothing is sellable (R1), accept or repair a bid (R2/R3), concede on a linear clock (R4), decide on the final round (R6). Exact total-to-line allocation. Bids are judged from the structured items only, never from buyer text. |
| **P4: truthful text gate** | `textfacts.py`, `textgate.py`, `composer.py` | Text is composed *after* the decision, from verified facts only. Each candidate rung (full, compact, minimal) must pass an independent gate that is stricter than the official truthfulness checker; if none passes, the text is empty. |
| **P5: Buyer Arena** (evaluation only) | `tests/benchmark/arena_buyers.py`, `tests/benchmark/arena.py` | Strategic and adversarial buyers, plus the official buyers, run through the real harness, with health gates and reports (`docs/p5-arena.md`). |

**Entry point:** `src/seller.py`, which provides `Seller(store, policy)`.
- Standard library only, Python 3.9.
- No LLM, no network calls, no randomness, no clocks in decisions.

## Data flow (one buyer turn)

1. The harness calls `Seller.respond(message)`.
2. `ProtocolAdapter.respond` runs `NegotiationSession.receive`, which parses the message and records any bid in the ledger.
3. `CommercialEngine.decide` runs:
   1. Build the `BasketView` from the requested lines, stock, floors and bid signal.
   2. Update the buyer-derived memory.
   3. Choose exactly one operation: offer, accept, walk away, or say.
4. For an offer, the lines are allocated first.
5. Text is then composed from the decided lines (or from the P2-typed bid for an accept) and passed through the gate.
6. The P2 operation runs the P1 validator. The adapter commits the outcome only if it was computed from the current state; otherwise it falls back safely.
7. The message goes back to the harness.

## Integrity evidence

| Freeze | Evidence |
|---|---|
| **P3 freeze** | Hash `2184f9d6…1fc3e`. One-shot hold-outs on official seeds 100-119 and perturbed seeds 300-319, recorded in `tests/benchmark/results/holdout_lock.json` (ADR-0001). |
| **P4 freeze** | Hash `ef10b849…53eb0a`. Decisions are identical to P3 on every development negotiation: a turn-by-turn comparison with a golden fixture recorded from the frozen P3 code, covering 4,200 negotiations. Hold-outs on seeds 9001-9020 and 9101-9120 are recorded in `holdout_lock_p4.json`; P4 matched P3 on 4,200 of 4,200 negotiations in each family (ADR-0002). |
| **Official default run** | SCORE 50.7 against a baseline of 48.5, with 0 policy and 0 truth violations (`submission/evidence/default_run_p4_console.txt`). |
| **P5 arena** | 2,100 negotiations against five buyer behaviours. Gates pass: 0 policy violations, 0 truth violations, 0 harness crashes (`docs/p5-arena.md`). |

## External services

**None.** The seller has no external dependency: standard library only, no network calls, no credentials.

The starter kit's README (`ps2-selling-to-machines/README.md`, "Rezolve Labs") asked entries to use a Rezolve Labs capability. The organisers have since removed that requirement from Challenge 2, so Rezolve Labs / TraceWare is out of scope. It is not used, and no TraceWare verification is claimed. The kit README is left unmodified as the official historical text.
