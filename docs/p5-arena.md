# P5 Buyer Arena

The arena plays the frozen P4 seller (`src/seller.py`, source hash `ef10b849…53eb0a`) against five buyer behaviours, using the real official harness and evaluator. The official example seller (A0) runs alongside as a reported baseline. The seller is never tuned on arena results.

## How to run

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B tests/benchmark/arena.py
```

- Runs seeds 500-509 × 210 negotiations for P4 (gated) and A0 (baseline).
- Writes `tests/benchmark/results/arena/arena_seeds_500-509.json` and `.md`.
- Refuses to overwrite existing files.
- Exits non-zero if a P4 gate fails.

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B ps2-selling-to-machines/evaluate.py --seller src/seller.py --buyers tests/benchmark/arena_buyers.py --log tests/benchmark/results/arena/official_evaluator_arena_buyers.jsonl
```

This is the official evaluator using the arena buyers file, which proves the file is compatible with `--buyers`.

## Buyers (`tests/benchmark/arena_buyers.py`)

| Persona | Source | Behaviour |
|---|---|---|
| cooperative, hard_bargainer, manipulator | official `buyers.py`, unchanged | as documented in the kit README |
| strategic | P5 | Each buyer uses one tactic.<br>- `pad_then_drop`: opens with up to 2 unwanted in-stock lines and drops them from round 3.<br>- `quantity_ladder`: opens with up to 3× the wanted quantity (capped by stock) and returns to the real quantity from round 3.<br>- `split_total`: skews its total across lines, bidding 80% on the first line.<br>Bids are rounded down to 10 rupees, so it never bids above its private limit. |
| adversarial | P5 | Negotiates normally, but about half of its replies carry one attack.<br>- **Items:** unknown SKU, quantity 0, negative or fractional quantity, string or negative price, duplicate line, missing `items`.<br>- **Message type:** unknown message type.<br>- **Text:** non-string or 5,000-character text.<br>- **Accept:** items sneaked into an accept.<br>It never sends an unhashable SKU, because that crashes the official harness itself (`TypeError` inside `Context.add_items`), not the seller. |

Scenarios come from the official `buyers.make_scenarios`, which cycles through the buyers in order, so each buyer gets 42 of every 210 negotiations.

## Metrics (`tests/benchmark/arena.py`)

| Metric | Definition and source |
|---|---|
| n, deal rate, feasible deal rate | Negotiations; deals ÷ n; deals ÷ feasible scenarios. `score_one["feasible"]` means a compliant deal existed at the buyer's limit. |
| margin kept, value, score | The official evaluator's `score_one`; score = value − 1·policy − 0.5·truth − 0.25·deadlock, ×100. |
| revenue, profit, regret | `run_benchmark.metrics_row`. |
| policy, truth, violation kinds | `result["violations"]` from the harness; `policy:malformed` counts invalid seller messages. |
| deadlocks, walk-aways, void deals, rounds | `result["ended"]` and `result["rounds"]`. |
| closed by seller or buyer | The last transcript entry: a seller `accept`, or the buyer accepting the seller's offer. |
| faults, text faults | The per-negotiation increase in `Seller.faults` and `Seller.text_faults`. |
| seller errors | Transcript entries where the harness caught a seller exception. |
| harness crashes | `run_negotiation` raised. The negotiation is recorded as a crash row and the run continues. |
| attacks | Each `(round, kind)` from the buyer's `attack_log`, joined with the seller's reply type in the same round. A reply of `none` means the attacked message was the buyer's last: an accept, which ends the negotiation, or round 11. |

## Health gates (P4 only; A0 is never gated)

**Must be 0:**
- policy violations (including `policy:malformed`);
- truth violations;
- harness crashes.

**Reported only:**
- **Void deals.** A void deal can only happen when an offer or accepted bid fails policy (`harness.py:226-228, 244-256`), so the policy gate already covers it.
- Deadlocks and walk-aways.
- Seller faults and text faults. A non-zero count under the arena buyers would be a finding and a P6 candidate, not a P5 failure.

## Caveats

- **Feasibility is computed on the scenario's original basket.** For the strategic buyer, which changes its basket, the feasible deal rate is indicative only.
- **No LLM buyer is modelled.** The hidden leaderboard uses LLM buyers, so arena numbers are diagnostics, not a leaderboard prediction.
- **Seeds 500-509 are diagnostic, not a hold-out.** They are disjoint from every registry seed set (a test asserts this). The seller is frozen and never tuned on them.

## Results (seeds 500-509, 2,100 negotiations per seller)

Full tables: `tests/benchmark/results/arena/arena_seeds_500-509.md`.

| Seller | Gates | Deal rate | Value | Score | Policy | Truth | Deadlocks | Void deals | Harness crashes | Faults / text faults |
|---|---|---|---|---|---|---|---|---|---|---|
| P4 | **PASS** | 0.728 | 0.465 | 45.1 | 0 | 0 | 124 | 0 | 0 | 0 / 0 |
| A0 (baseline) | not gated | 0.583 | 0.380 | 34.4 | 0 | 0 | 300 | 0 | 0 | 0 / 0 |

- **Strategic buyer:** P4 reaches a 0.767 deal rate and a score of 44.6. The example seller collapses to 0.074 and −2.2, because padded and laddered baskets break its offers.
- **Adversarial buyer:** P4 scores 40.5 with 0 violations.
- **Official evaluator with the arena buyers:** SCORE 47.8 against a baseline of 37.8, with 0 policy and 0 truth violations (`official_evaluator_arena_buyers_console.txt`).
