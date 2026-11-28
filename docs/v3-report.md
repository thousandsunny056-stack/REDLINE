# V3 report

V3 is an experimental iteration on top of V1 (the existing seller). V1 stays the default and the fallback submission. Each V3 change sits behind an `EngineParams` flag that defaults to OFF. A change ships only if every gate in the V3 directive passes.

Approved workstreams, in order:
1. Input hygiene: **done, flag OFF by default**.
2. Scoring and evaluation analysis: next.
3. Final-turn walk rule.
4. Tolerant parsing.

## Phase 0: V1 baseline (21 Nov 2026)

**Repository and source**

| Item | Value |
|---|---|
| Repository | `main` at `21d2f2db86305329265bd4fec54595c115e7c465` (= `origin/main` locally; remote not fetched) |
| Working tree | 0 tracked files modified; untracked P5 work only (arena, docs, `submission/`) |
| V1 seller | `src/seller.py` + `src/trustseller/*.py`, all committed at `21d2f2d` |
| V1 source hash | `ef10b849bcc9f5781d7340d9818d6991b46bf4e4f7b806d4ab1620b07353eb0a` (`run_benchmark.frozen_hash()`) |

**Baseline results**

| Check | Result |
|---|---|
| Test suite | `python3 -B -m unittest discover -s tests -t .`: **363 tests, OK**. 0 failures, 0 errors, 0 skipped. |
| Golden fixture | Part of the suite: `test_golden`, and `test_p4_preservation` D1/D2 replaying 4,200 negotiations. Passed. |
| Official evaluator | `python3 ps2-selling-to-machines/evaluate.py --seller src/seller.py --log …` (defaults: `--n 210 --seed 0 --workers 1`). **SCORE 50.7 vs baseline 48.5**; deal rate 0.771 (1.000 where a deal was possible); 0 policy, 0 truth violations; 9 deadlocks (baseline 21); latency 0.29 ms/turn, p95 0.50 ms. |
| Transcript match | Byte-identical to the stored evidence `submission/evidence/default_run_p4.jsonl` (SHA-256 `e0de4aa1…0692`). |

**How V1 is preserved**
- The V1 source is recoverable exactly from commit `21d2f2d`.
- Every V3 behaviour is an `EngineParams` field that defaults to OFF, and `FROZEN_PARAMS` keeps them OFF. No competing version mechanism exists, and none was added.
- With all flags OFF, the seller's output is byte-identical to V1 (rechecked after phase 2, below).
- The source hash necessarily changes with any source edit. The hash of the current tree with V1 parameters is `251f80bf92ffb231047e5c79e2204b4de8b9d0b5bd962b34652db89d6168cab0`.

## Phase 1: Rezolve Labs / TraceWare retired

The seller never depended on Rezolve:
- The seller imports only the standard library (no `urllib`, `http`, `socket`, SDK or network module in `src/`).
- No credential is read, and nothing in `src/` or `tests/` mentions Rezolve.

How each reference was classified and handled:

| File | Classification | Action |
|---|---|---|
| `ps2-selling-to-machines/README.md` ("Rezolve Labs" section) | Official kit text, frozen | Unchanged. It is superseded by the organisers' clarification. |
| `docs/p5-status.md` | Active plan and history | Tasks A-I and gates G1/G2a/G2b marked **retired**. The 21 Nov unauthenticated reachability check is kept, labelled as a network check only, with no integration and no compliance claimed. |
| `docs/architecture.md` | Active dependency section | Replaced with "External services: none". |
| `docs/agent-card.md` | Active limitation line | Now states that no external service is used and Rezolve is out of scope. |
| `submission/abstract.md` | Submission placeholder | Rezolve placeholder sentence removed. |
| Rev 7 plan (`~/.claude/plans/…kind-rose.md`, outside the repo) | Superseded plan | "SUPERSEDED" banner added; content kept as history. |

No Rezolve request was made in this phase.

## Phase 2: input hygiene

**Behaviour** (`EngineParams.input_hygiene`, default `False`)

With the flag ON, a bid line is an invalid observation if either:
- its price signal is ≤ 0 (`signal_price` floors floats, so a price of 0.4 counts as 0), or
- its quantity is a number ≤ 0.

Only that line's price is dropped from the bid signal. Its effect is exactly that of a line with an unusable price in V1:
- The line stays in the basket, using V1's quantity fallback.
- Valid lines in the same message are still used, through V1's partial-pricing imputation.
- A partially priced message is never recorded as an observation, which is V1's existing rule.

As a result, invalid prices never reach the bid position, the bid-observation history, or the final-turn extrapolation.

What is unchanged:
- the P2 parser and transaction ledger (the raw bid is still recorded);
- acceptance and the stale-bid gate;
- the P1 floor validator;
- the wire schema.

The engine keeps no running maxima, minima or averages. Its only bid history is `NegotiationMemory.observations`, which feeds the final-turn rule.

Non-numeric or fractional quantities (`"2"`, `True`, `2.5`) keep V1 behaviour and are left to the tolerant-parsing workstream.

**Files changed**
- `src/trustseller/params.py`: the new flag and its validation (+3 lines).
- `src/trustseller/basket.py`: the `hygiene` argument and the `_valid_observation` line filter (+12).
- `src/trustseller/engine.py`: one call site passes the flag.

**Tests:** `tests/test_input_hygiene.py`, 15 tests.
- They cover the directive's cases 1-12, plus malformed numeric representations, flag validation, and a check that the ledger still records the raw bid.
- Case 12 replays all 4,200 golden-fixture negotiations with the flag ON and finds **0 differences** from frozen V1.
- Full suite: **378 tests, OK** (363 existing + 15 new).

**Ablation:** `python3 -B -m tests.benchmark.hygiene_ablation`. Results are in `tests/benchmark/results/v3/hygiene_ablation.{json,md}`. Both arms are the shipped seller with text, played on the same scenarios with paired seeds.

> **Corrected in Phase 3.** This table's first count came from a message-level counter. The Phase 3 rerun uses a line-level probe (`hygiene_ablation_r2`). It confirms 391 → 0 at observation level, and adds one qualification: under hygiene, the 103 mixed messages record no observation at all. See `docs/scoring-and-evaluation.md` section 7.

| Family (2,100 negotiations each) | Invalid observations into history (V1 → hygiene) | Score V1 → hygiene | Paired diff, 95% CI | Changed negotiations |
|---|---|---|---|---|
| Arena, seeds 500-509 (incl. adversarial) | 391 → **0** | 45.066 → 45.225 | +0.159 [+0.049, +0.296] | 23 (18 better, 3 worse) |
| Official dev, seeds 0-9 | 0 → 0 | 48.062 → 48.062 | 0 | 0 |
| Perturbed dev, seeds 200-209 | 0 → 0 | 45.146 → 45.146 | 0 | 0 |

Arena details:
- **Deals with feasible ones:** 1,529 → 1,533 of 1,533.
- **Deadlocks:** 124 → 123.
- **Seller walk-aways:** 363 → 358.
- **Valid observations:** 14,034 in both arms.
- **Policy, truth, engine faults, text faults, harness crashes:** 0 in both arms.
- **Per archetype:** adversarial 40.52 → 41.31; the other four archetypes are identical.

What changed in the 23 arena negotiations:

| V1 outcome → hygiene outcome | Count | Note |
|---|---|---|
| seller walk-away → deal | 4 | |
| deadlock → seller walk-away | 1 | |
| seller walk-away → buyer walk-away | 2 | |
| deal → deal | 16 | 3 at a lower price, scoring −1.7 to −2.2 points each |

No deal was lost.

After the change, the default seller still reproduces V1 exactly: the evaluator transcripts are byte-identical (`e0de4aa1…`).

**Assessment and open points**
- Hygiene removes the invalid-data effect without changing any valid negotiation.
- Its benefit appears only against malformed input (the adversarial buyer), and it is small: +0.16 points per arena negotiation.
- **Judgement call:** the directive classes a price of exactly 0 as invalid. V1 treated 0 as a valid signal (`test_b7_numeric_edge_prices_are_signals`, which still passes with the flag OFF).
- The shipping decision is deferred to the combined validation and the one-shot hold-out, as the directive requires.

## Phase 3: scoring and evaluation analysis

Full analysis, with source line references: `docs/scoring-and-evaluation.md`. No evaluator or seller logic was changed.

**Score formula**
- Per negotiation: `score = value − 1.0·policy − 0.5·truth − 0.25·deadlock` (`evaluate.py:44-64`).
- `value = deal profit ÷ (list-price profit of the requested basket, capped at stock)`.
- The reported SCORE is 100 × the mean over all negotiations, with no clipping.
- A walk-away scores 0. A deadlock scores −0.25.
- A void deal scores 0, with its policy penalties counted when the offer or bid was checked.
- Feasibility is judged on the full basket, is reported only, and does not enter the score.

**Oracle (test-only)**
- Buyer limits live in the scenario, which the evaluator never passes to the seller.
- `tests/benchmark/oracle.py` computes an upper bound per scenario for the official buyers.
- `tests/test_oracle.py` (8 tests) checks:
  - correctness against a hand-computed case;
  - the upper-bound property (0 of 4,200 played negotiations exceed their bound);
  - import isolation;
  - that the seller never receives private fields;
  - identical transcripts and score rows with the oracle enabled.

**Results**

| Run | Ceiling | V1 | Share | V1 gap: price on deals / missed deals / penalties |
|---|---|---|---|---|
| Default run | 59.96 | 50.70 | 84.6% | 8.18 / 0.00 / 1.07 |
| Dev seeds 0-9 | 57.73 | 48.06 | 83.2% | 8.21 / 0.19 / 1.27 |

**Phase 2 measurement corrected** with a line-level probe (above, and section 7 of the scoring document).

**Tests run**
- `tests.test_oracle`: 8 tests, OK.
- `tests.test_input_hygiene`: 19 tests, OK (15 earlier + 4 probe tests).
- Full suite: see the Phase 3 summary in the final report.

## Phase 4: final-turn walk rule (result: no candidate passes; V1 is retained)

### The existing rule (source)

**Where it applies.** Rule R6 in `CommercialEngine._choose` (`src/trustseller/engine.py:157-162`) runs only when:
- `st.final_turn` is true, meaning the negotiation is active and round ≥ max_rounds (round 10; `state.py:43-45`); and
- the accept/repair path (`engine.py:145-155`) has not returned.

**What it decides.** `strategy.evidence_choice` (`strategy.py:29-38`) works as follows:
1. It takes the last two bid observations `(round, bp)` for the current basket (`memory.observations_for(view.signature)`).
2. If there are fewer than two, it offers the floor.
3. Otherwise it extrapolates linearly to round n + 1 = 11 (`numeric.extrapolate_bp`, `numeric.py:68-72`).
4. It **walks iff ext < −theta_bp**. Otherwise it offers the basket's floor total (`engine.py:160`).

**Units and sign.**
- Positions are **basis points of the basket's room**: `position_bp` = (revenue − floor total) · 10000 // (list total − floor total) (`numeric.py:26-30`).
- 0 is the floor total, 10000 is the list total, and negative means below the floor.
- V1 uses `theta_bp = 5000` (`params.py:17`, `FROZEN_PARAMS` at `:35`).

**Evaluator consequences** (see `docs/scoring-and-evaluation.md`):
- A seller walk scores 0.
- V1's floor offer either:
  - is accepted in the buyer's 11th message (a deal), or
  - ends in a deadlock (−0.25), or
  - ends in a buyer walk-away (0).

### What the candidates mean

- `theta_bp` = 1500 / 2000 / 2500 / 3000: walk when the projected round-11 bid is more than 15 / 20 / 25 / 30% of the basket's room below the floor total.
- Because every candidate is below 5000, a candidate can differ from V1 only by **walking where V1 offers the floor**, at round 10.

### Implementation

**No production source changed.**
- `theta_bp` is the existing parameter for this rule, so no competing flag was added.
- Its default, 5000, is V1.
- Each candidate is `FROZEN_PARAMS` with only `theta_bp` replaced.
- Input hygiene stays OFF.

### Tests

**`tests/test_final_turn_walk.py`: 13 tests.** They cover:
- final-turn detection;
- each threshold at −θ+1, −θ and −θ−1;
- sign and extrapolation;
- no trigger with fewer than two observations, or before the final turn;
- acceptance unchanged;
- floors and stock unchanged;
- ledger terms identical through round 9 (P2 marks the 9th offer *withdrawn* after a walk and *superseded* in V1, as designed);
- walk text passes `check_text`, with no faults;
- the defaults equal V1.

**Experiment runner:** `tests/benchmark/final_walk_experiment.py`. Results are in `tests/benchmark/results/v3/final_walk_experiment.{json,md}`.

### Results (paired, 2,100 negotiations per family; mean score points per negotiation, 95% bootstrap CI)

| Family | T1500 | T2000 | T2500 | T3000 |
|---|---|---|---|---|
| Official 0-9 | +1.055 [0.812, 1.305] | +0.988 [0.786, 1.202] | +0.845 [0.655, 1.036] | +0.643 [0.476, 0.821] |
| Perturbed 200-209 | +0.480 [0.204, 0.748] | +0.502 [0.257, 0.737] | +0.456 [0.242, 0.667] | +0.474 [0.306, 0.643] |
| Arena 500-509 (diagnostic) | +1.286 [1.060, 1.524] | +1.095 [0.881, 1.321] | +0.893 [0.702, 1.095] | +0.750 [0.571, 0.941] |
| **False rejections (official / perturbed)** | 2 / 11 | 0 / 8 | 0 / 5 | 0 / 2 |
| Deadlocks, official (V1: 107) | 12 | 24 | 36 | 53 |
| Deadlocks, perturbed (V1: 78) | 11 | 17 | 27 | 34 |
| Feasible-deal rate, perturbed (V1: 0.9746) | 0.9675 | 0.9694 | 0.9714 | 0.9733 |

- **Causation:** every changed negotiation, in every family and arm, is caused by the rule. The first transcript difference is the seller's round-10 message (V1 offers the floor, the candidate walks), with −5000 ≤ ext < −θ.
- **Outcome changes:** only deadlock → seller walk (+0.25), buyer walk → seller walk (0), and deal → seller walk (a false rejection).
- **Deals gained:** 0.
- **Safety:** policy, truth, engine faults, text faults and harness crashes are 0 in every arm and family.

### False rejections

In every case V1's final floor offer was **accepted** by the buyer, and the scenario was evaluator-feasible.

| Scenario | Buyer | V1 deal (floor total) | Last two observations (round, bp) | Extrapolation (ext) | Reservation | Loss (points) | Candidates that lose it |
|---|---|---|---|---|---|---|---|
| official 1/neg-137 | hard_bargainer | 1,023 | (9, −17500), (10, −9606) | −1712 | 0.9373 | −80.2 | T1500 |
| official 2/neg-158 | hard_bargainer | 10,935 | (9, −35050), (10, −18383) | −1716 | 0.9551 | −79.7 | T1500 |
| perturbed 200/neg-030 | retracting | 2,024 | (9, −1247), (10, −1840) | −2433 | 0.7896 | −30.5 | T1500, T2000 |
| perturbed 200/neg-174 | retracting | 21,201 | (9, −7329), (10, −5119) | −2909 | 0.9464 | −73.0 | T1500-T2500 |
| perturbed 201/neg-083 | noisy_hard | 1,023 | (9, −14869), (10, −8290) | −1711 | 0.9497 | −80.2 | T1500 |
| perturbed 201/neg-168 | retracting | 3,000 | (9, −1403), (10, −1804) | −2205 | 0.7929 | −56.2 | T1500, T2000 |
| perturbed 202/neg-011 | noisy_hard | 3,645 | (9, −35050), (10, −18873) | −2696 | 0.9512 | −79.7 | T1500-T2500 |
| perturbed 204/neg-102 | retracting | 1,186 | (9, −3114), (10, −3114) | −3114 | 0.8849 | −66.2 | **all four** |
| perturbed 206/neg-030 | retracting | 3,212 | (9, −3215), (10, −2842) | −2469 | 0.9000 | −66.0 | T1500, T2000 |
| perturbed 206/neg-108 | retracting | 4,772 | (9, −2691), (10, −2207) | −1723 | 0.9152 | −63.5 | T1500 |
| perturbed 207/neg-072 | retracting | 1,875 | (9, −2484), (10, −2004) | −1524 | 0.7914 | −52.2 | T1500 |
| perturbed 207/neg-180 | retracting | 976 | (9, −4305), (10, −3409) | −2513 | 0.8534 | −60.5 | T1500-T2500 |
| perturbed 209/neg-126 | retracting | 1,511 | (9, −5244), (10, −4549) | −3854 | 0.8845 | −38.7 | **all four** |

**Cause** [I, from the transcripts]: buyers whose bids sit far below the floor while their private limit is above it:
- bids that are noisy or retracted (`retracting`, `noisy_hard`), or
- bids that open very low and rise steeply (`hard_bargainer`).

The two-point extrapolation reads them as hopeless, but the buyer accepts the floor at round 11.

**Other missed opportunities** (not false rejections: V1 had no deal either):
- The candidate walks in some scenarios the evaluator calls infeasible, but where the test-only oracle shows a smaller compliant basket the buyer would accept.
- Official: T1500 7, T2000 5, T2500 5, T3000 2. Arena: 4 / 2 / 2 / 2. Perturbed: 0.
- V1 deadlocked or the buyer walked in all of them, so the candidate's score there is equal or better.

### Gates (development families: official 0-9 and perturbed 200-209)

| Gate | T1500 | T2000 | T2500 | T3000 |
|---|---|---|---|---|
| 1 Pooled CI above zero (4,200 pairs) | PASS (low 0.585) | PASS (0.588) | PASS (0.508) | PASS (0.443) |
| 2 Zero false rejections | **FAIL** (13) | **FAIL** (8) | **FAIL** (5) | **FAIL** (2) |
| 3 Feasible-deal rate ≥ V1 | **FAIL** | **FAIL** | **FAIL** | **FAIL** |
| 4 No archetype mean below −0.5 points | PASS | PASS | PASS | PASS |
| 5-9 Policy, truth, engine faults, text faults, harness crashes = 0 | PASS | PASS | PASS | PASS |
| 10 Flag-OFF default run byte-identical | PASS | PASS | PASS | PASS |

Gate 10 detail: SHA-256 `e0de4aa1…0692` for both the replay and the evidence file.

**Gate 4 needs a caveat.** It passes on archetype *means* only because deadlock gains offset the large per-deal losses. Some perturbed archetypes' CIs include zero:
- `noisy_hard` under T1500 and T2500;
- `retracting` under T1500, T2000 and T2500.

The losses themselves are exposed by gate 2.

### Decision

**No candidate passes every gate, so V1's final-turn logic (`theta_bp = 5000`) is retained.** No candidate goes forward to combined validation. On the official family alone T2000-T3000 have zero false rejections. That is not grounds for selection: the gates cover both development families, and no gate was relaxed.

## Phase 4 follow-up: investigation, audit and decision (21 Nov 2026)

**Verdict: Outcome B. The rule is inherently unsafe, so V1's final-turn logic is retained.**
- There is no implementation or measurement defect.
- All 13 lost deals come from valid buyer input and the walk decision itself, so Phase 5 (tolerant parsing) cannot fix them.
- No candidate is eligible. No production code changed in Phase 4, and the default seller is still V1.

### Starting state (recorded before any change)

| Item | Value |
|---|---|
| Branch / commit | `main` at `21d2f2d` |
| Tracked modifications | `src/trustseller/{basket,engine,params}.py`, all from the phase 2 hygiene flag |
| Everything else | Untracked V3/P5 files |
| `theta_bp` | 5000 (V1) |
| `input_hygiene` | False |
| Golden fixture | `4d9bfe69…` |
| Kit files, `store.csv`, `policy.json`, results and evidence | Hashes recorded and rechecked at the end |
| Python | 3.9.6 |

### Audit method

Runner: `python3 -B -m tests.benchmark.phase4_audit`. Output: `tests/benchmark/results/v3/phase4_audit.{json,md}`. It is new; the original `final_walk_experiment.*` files are unchanged.

It replays the original experiment (same arms, seeds, scenarios and negotiation ids) and checks:
- **Pairing integrity**, for 2,100 negotiations per family × 5 arms:
  - duplicate keys: 0;
  - scenario dict changed by any arm: 0 (deep comparison after every arm);
  - negotiation-id mismatches: 0;
  - key sets identical across all arms.
- **Reproduction:** every saved aggregate in `final_walk_experiment.json` (score, deals, feasible, feasible-deal rate, deadlocks, walks) is reproduced **exactly**.

### Feasible-deal rate: definition and audit

The authority is `evaluate.py:49` and `:97`:
- **`feasible`** is a property of a **scenario**: the buyer's private reservation × the list total of the full sellable basket ≥ that basket's floor total. It is fixed before the negotiation and is the same for every arm.
- **Feasible-deal rate** = deals in evaluator-feasible scenarios ÷ evaluator-feasible scenarios.
- **Correction to how the earlier tables read:** the "feasible" column counts **scenarios** (1,544 official, 1,538 perturbed), not deals. On official seeds V1 happens to close exactly those 1,544, with no deal in any infeasible scenario.
- **Consistency check:** the benchmark's `aggregate` matches the evaluator's own `evaluate.summarise` on identical rows (`tests/test_phase4_audit.py`). The audit's recomputation from `score_one` rows matches `summarise` in every arm.

Raw counts (each family: 2,100 negotiations per arm):

| Family | Arm | Feasible / infeasible scenarios | Deals (in feasible / in infeasible) | Feasible-deal rate | Seller walk | Buyer walk | Deadlock | Void deal | Lost V1 deals | Strict false rejections |
|---|---|---|---|---|---|---|---|---|---|---|
| Official | V1 | 1544 / 556 | 1544 (1544 / 0) | 1544/1544 = 1.0000 | 374 | 75 | 107 | 0 | 0 | 0 |
| Official | T1500 | 1544 / 556 | 1542 (1542 / 0) | 1542/1544 = 0.9987 | 513 | 33 | 12 | 0 | 2 | 2 |
| Official | T2000 | 1544 / 556 | 1544 (1544 / 0) | 1.0000 | 497 | 35 | 24 | 0 | 0 | 0 |
| Official | T2500 | 1544 / 556 | 1544 (1544 / 0) | 1.0000 | 481 | 39 | 36 | 0 | 0 | 0 |
| Official | T3000 | 1544 / 556 | 1544 (1544 / 0) | 1.0000 | 458 | 45 | 53 | 0 | 0 | 0 |
| Perturbed | V1 | 1538 / 562 | 1499 (1499 / 0) | 1499/1538 = 0.9746 | 324 | 199 | 78 | 0 | 0 | 0 |
| Perturbed | T1500 | 1538 / 562 | 1488 (1488 / 0) | 1488/1538 = 0.9675 | 433 | 168 | 11 | 0 | 11 | 11 |
| Perturbed | T2000 | 1538 / 562 | 1491 (1491 / 0) | 1491/1538 = 0.9694 | 420 | 172 | 17 | 0 | 8 | 8 |
| Perturbed | T2500 | 1538 / 562 | 1494 (1494 / 0) | 1494/1538 = 0.9714 | 401 | 178 | 27 | 0 | 5 | 5 |
| Perturbed | T3000 | 1538 / 562 | 1497 (1497 / 0) | 1497/1538 = 0.9733 | 386 | 183 | 34 | 0 | 2 | 2 |

- Every lost V1 deal is also a strict false rejection: the candidate's seller walk is caused by the rule. No deal was lost as a buyer walk-away or a deadlock.
- The two families are reported separately. The perturbed regressions are not hidden by the official results.

### False rejections, case by case

There are 13 distinct scenarios, 26 (arm, scenario) cases in all.

For every case:
- **Divergence:** the first transcript difference is the seller's round-10 message. V1 offers exactly the floor total; the candidate walks away.
- **V1's offer:** passes `harness.check_items`.
- **Outcome:** the buyer **accepted it in round 11** (`buyers.py:80`). The offer total is within the buyer's round-10 limit, ratio(10) × list + 1, which equals its reservation because deadline is at most 10.
- **Feasibility:** the scenario is evaluator-feasible.
- **Decision:** the candidate's condition was −5000 ≤ ext < −θ.

| Family | Scenario | Buyer | Candidates that walk | V1 final offer (sku × qty @ unit price; unit floor) | Latest buyer bid (round 10) | Observations (round, bp) | ext | Buyer limit at round 10 (ratio × list + 1) | Round-11 reply to V1 | Evaluator-feasible | Message problems |
|---|---|---|---|---|---|---|---|---|---|---|---|
| official | 1/neg-137 | hard_bargainer | T1500 | S035×1 @ 1023 (floor 1023) = 1023 | S035×1 @ 950 | (9, -17500), (10, -9606) | -1712 | 1031.09 (ratio 0.9373) | accept | True | none |
| official | 2/neg-158 | hard_bargainer | T1500 | S086×3 @ 3645 (floor 3645) = 10935 | S086×3 @ 3270 | (9, -35050), (10, -18383) | -1716 | 11029.54 (ratio 0.9551) | accept | True | none |
| perturbed | 200/neg-030 | retracting | T1500, T2000 | S066×2 @ 1012 (floor 1012) = 2024 | S066×2 @ 950 | (9, -1247), (10, -1840) | -2433 | 2131.34 (ratio 0.7896) | accept | True | none |
| perturbed | 200/neg-174 | retracting | T1500, T2000, T2500 | S016×1 @ 1575 (floor 1575); S024×3 @ 6142 (floor 6142); S030×1 @ 1200 (floor 1200) = 21201 | S016×1 @ 1860; S024×3 @ 5560; S030×1 @ 1410 | (9, -7329), (10, -5119) | -2909 | 22378.63 (ratio 0.9464) | accept | True | none |
| perturbed | 201/neg-083 | noisy_hard | T1500 | S035×1 @ 1023 (floor 1023) = 1023 | S035×1 @ 960 | (9, -14869), (10, -8290) | -1711 | 1044.72 (ratio 0.9497) | accept | True | none |
| perturbed | 201/neg-168 | retracting | T1500, T2000 | S034×2 @ 1500 (floor 1500) = 3000 | S034×2 @ 1410 | (9, -1403), (10, -1804) | -2205 | 3171.01 (ratio 0.7929) | accept | True | none |
| perturbed | 202/neg-011 | noisy_hard | T1500, T2000, T2500 | S086×1 @ 3645 (floor 3645) = 3645 | S086×1 @ 3260 | (9, -35050), (10, -18873) | -2696 | 3662.17 (ratio 0.9512) | accept | True | none |
| perturbed | 204/neg-102 | retracting | T1500, T2000, T2500, T3000 | S010×2 @ 593 (floor 593) = 1186 | S010×2 @ 560 | (9, -3114), (10, -3114) | -3114 | 1238.09 (ratio 0.8849) | accept | True | none |
| perturbed | 206/neg-030 | retracting | T1500, T2000 | S008×2 @ 976 (floor 976); S060×1 @ 1260 (floor 1260) = 3212 | S008×2 @ 950; S060×1 @ 1160 | (9, -3215), (10, -2842) | -2469 | 3373.3 (ratio 0.9) | accept | True | none |
| perturbed | 206/neg-108 | retracting | T1500 | S018×1 @ 606 (floor 606); S032×2 @ 2083 (floor 2083) = 4772 | S018×1 @ 590; S032×2 @ 2000 | (9, -2691), (10, -2207) | -1723 | 5123.37 (ratio 0.9152) | accept | True | none |
| perturbed | 207/neg-072 | retracting | T1500 | S080×1 @ 1875 (floor 1875) = 1875 | S080×1 @ 1750 | (9, -2484), (10, -2004) | -1524 | 1978.71 (ratio 0.7914) | accept | True | none |
| perturbed | 207/neg-180 | retracting | T1500, T2000, T2500 | S008×1 @ 976 (floor 976) = 976 | S008×1 @ 900 | (9, -4305), (10, -3409) | -2513 | 1024.23 (ratio 0.8534) | accept | True | qty 4 above stock 0 (structurally valid) |
| perturbed | 209/neg-126 | retracting | T1500, T2000, T2500, T3000 | S065×1 @ 1511 (floor 1511) = 1511 | S065×1 @ 1380 | (9, -5244), (10, -4549) | -3854 | 1592.22 (ratio 0.8845) | accept | True | none |

**Decision-path verification** (source with case values):

| # | Check | Result |
|---|---|---|
| 1 | Final-turn detection (`state.py:43-45`) | Correct: round 10 is the seller's last turn (`harness.py:214, 233`). |
| 2 | V1 decision (`strategy.py:29-38`) | ext ≥ −5000 → floor offer (`engine.py:160`). |
| 3 | Candidate difference | Only θ. |
| 4 | Uses an extrapolation | Yes: linear, from the last two observations (`numeric.py:68-72`). |
| 5 | Extrapolation treated as certainty | Yes: a single comparison decides. |
| 6 | Latest bid read correctly | Yes. Example 1/neg-137: bid 950 on a basket with list 1,099 and floor 1,023 (room 76) gives (950 − 1023) · 10000 // 76 = −9606, which matches the recorded observation. |
| 7 | Sign and units | Correct: basis points of room, negative below the floor. Example: ext = −9606 + (−9606 − −17500) · (11 − 10) / 1 = −1712. |
| 8 | Comparison direction | Correct: walk iff ext < −θ. |
| 9 | Runs at the right turn | Yes. |
| 10 | Abandons a valid final offer | **Yes, in every false rejection.** |
| 11 | Buyer still had a chance to accept | **Yes:** a round-10 offer can be accepted in the buyer's 11th message (`harness.py:226` runs before `:233`). |
| 12 | Walk happens before the buyer's final response | **Yes:** `harness.py:263-265` ends the negotiation at once. |
| 13 | Confuses a likely deadlock with a viable deal | **Yes.** See the separation evidence below. |

**Why this is not an implementation defect:**
- Every arithmetic and control-flow step matches its specification.
- The failure is the decision's *information*. The bids give the seller only lower bounds on the buyer's private limit (bid ratio ≤ limit, `buyers.py:37-47`), never an upper bound, so no observable value proves that the buyer will refuse the floor.
- The two-point extrapolation misreads these buyers, as their bid histories show:
  - convex concession (hard_bargainer, exponent 2.5);
  - random jitter (noisy_hard);
  - 5% retractions (retracting).

**Separation evidence** (every rule-divergent negotiation of the widest arm, T1500, whose walk states contain every other candidate's; ext by V1 outcome):

| Family | V1 deal (lost) | V1 deadlock | V1 buyer walk |
|---|---|---|---|
| Official | n = 2, ext −1716 … −1712 | n = 95, −4992 … −1595 | n = 42, −4900 … −1716 |
| Perturbed | n = 11, −3854 … −1524 | n = 67, −5000 … −1524 | n = 31, −4929 … −1817 |

The lost deals lie inside the deadlock range, so no value of θ separates them in this evidence.

A θ above 3,854 would show zero false rejections on these particular seeds **by construction**. Choosing it would be selecting on the development outcome. That is a new threshold search, which is prohibited, and the overlap gives no reason to expect it to generalise. It was **not tested**.

**Phase 5 relevance** (per case):
- All 13 scenarios: every buyer message before the divergence is valid under the protocol (0 problems). The exception is `207/neg-180`, whose round-1 request names an out-of-stock SKU at quantity 4. That is structurally valid, the official scenario generator can produce it (`buyers.py:212-213`), and the seller correctly leaves it out of the basket.
- **Classification:** valid input; final-turn decision defect.
- **Phase 5 cannot fix any of these false rejections.**

### Lost V1 deals

- Lost V1 deals (any reason) equal strict false rejections in every arm.
- No lost deal ended as a buyer walk-away, a deadlock or a void deal.

### The 13 phase 3 missed opportunities (V1, official dev; test-only oracle)

All 13 are **evaluator-infeasible**: the full-basket floor ratio exceeds the reservation in every case. **None is a missed feasible deal.**

| What | Evidence |
|---|---|
| Where the ceiling comes from | In every case the oracle's best basket is **smaller** than the full sellable basket: a theoretical sub-basket opportunity, never an evaluator-feasible one. |
| Channels | 11 offer channel, 2 bid channel. The bid channel at the reservation is attainable only if the buyer bids at its limit. |
| V1 outcomes | 6 seller walk-aways, 5 deadlocks, 2 buyer walk-aways |
| Cases | 1/neg-096, 2/neg-170, 4/neg-051, 4/neg-093, 5/neg-096, 6/neg-113, 7/neg-048, 7/neg-075, 7/neg-083, 7/neg-149, 7/neg-207, 8/neg-053, 9/neg-101 |

Capturing them would require the seller to drop requested lines on its own initiative. That is a new strategy, out of scope.

### Gates (development families, θ candidates; no candidate re-run, none corrected)

| Gate | T1500 | T2000 | T2500 | T3000 |
|---|---|---|---|---|
| Paired score (pooled 4,200 pairs, bootstrap 10,000 resamples, seed 12345) | PASS | PASS | PASS | PASS |
| False rejections = 0 | FAIL (2 + 11) | FAIL (0 + 8) | FAIL (0 + 5) | FAIL (0 + 2) |
| Lost V1 deals = 0 | FAIL (13) | FAIL (8) | FAIL (5) | FAIL (2) |
| Feasible-deal rate ≥ V1, each family | FAIL (both) | FAIL (perturbed) | FAIL (perturbed) | FAIL (perturbed) |
| Archetype stability (mean ≥ −0.5 points) | PASS* | PASS* | PASS* | PASS* |
| Policy / truth / engine faults / text faults / harness crashes = 0 | PASS | PASS | PASS | PASS |
| Flag-OFF byte-identical (`e0de4aa1…`) | PASS | PASS | PASS | PASS |

\* Passes on means only. Some perturbed archetype confidence intervals include zero (see the Phase 4 section above).

Zero false rejections is a property of the tested scenarios only, not a universal claim.

### Decision and open question

**Decision:**
- Outcome B. The final-turn walk rule is rejected and `theta_bp` stays 5000.
- No candidate is carried forward, and no further thresholds will be tried.
- All historical evidence is kept.

**Open question, not investigated (it would need an arm that was not authorised):** V1's own R6 walks (ext < −5000) rest on the same kind of evidence, so they could in principle also forgo floor offers a buyer would accept. Measuring that is a decision for you.

## Phase 5 readiness: tolerant parsing (plan only; not started)

**Phase 5 cannot fix the Phase 4 failures.** All 13 Phase 4 false rejections arise from protocol-valid input and the walk decision (see above).

### Parser contract today (source)

**The wire format** (`harness.py:3-19`):
- Buyer messages are `request`, `counter`, `accept` and `walk_away`, with `items: [{sku, qty, unit_price?}]` and `text`.
- The harness adds `round`.
- The harness binds the buyer's **entire** last priced item list as `last_bid`, and only if every item is a dict with `unit_price` (`harness.py:229-232`).
- A seller `accept` deals that whole list or voids it (`harness.py:254-256`).
- **Therefore a seller can never accept part of a bid.** Partial processing is safe only for the price *signal*, never for the transaction.

**Each stage of P2 parsing:**

| Stage | Source | Behaviour |
|---|---|---|
| `parse_buyer_message` | `messages.py:36-55` | Never raises. Unknown type becomes `unknown`. A non-int round becomes `None`. Non-string text becomes `""`. Items are deep-copied. `harness_bid` mirrors `harness.py:229-232`. Anomalies are recorded. |
| `parse_lines` | `messages.py:58-75` | All or nothing: typed lines only if **every** line is well formed (str SKU, int qty, whole-rupee price). Otherwise `None`. |
| `NegotiationSession.receive` | `session.py:67-100` | Records every harness bid in the ledger with the P1 validation result. A request or counter that is not a harness bid adds an anomaly. A bad round falls back to the turn count. |
| `ProtocolAdapter.respond` | `adapter.py:33-53` | Any exception falls back to `say`, or to `walk_away` on the final turn. |
| `BasketView.build` | `basket.py` | Per-line tolerance for the commercial **signal**: skips non-dicts, non-string or unsellable SKUs and duplicate SKUs (first line wins). A bad quantity falls back to the requested quantity. Unusable prices give no signal (`signal_price`). Phase 2's hygiene flag drops prices ≤ 0 and quantities ≤ 0. |
| `merge_request_lines` | `basket.py` | Requested lines need a str SKU and an int qty ≥ 1. Duplicates are summed. |

**Existing tests:** `tests/test_messages.py` (13), `tests/test_adapter.py` (11), `tests/test_adapter_harness.py`, `tests/test_basket.py`, `tests/test_engine_safety.py` (random negotiations), `tests/test_input_hygiene.py` (19), and `tests/test_arena_buyers.py` (the adversarial buyer, 12 attack kinds).

**Coverage still missing** (to confirm by test first, not by assumption):

| Gap | Note |
|---|---|
| Combinations of malformed fields within one message | — |
| Numeric strings (`"800"`, `"2"`) | They must stay rejected. Converting them would turn invalid values into valid ones. |
| Integral-float quantities (`2.0`) | Rejected today, as `harness.check_items` also does. |
| Booleans as qty or price | — |
| Missing `sku` | — |
| Nested or odd structures (items as a dict, items containing lists) | — |
| Unhashable SKUs (a list) | These crash the official harness itself (P5 finding), so they are only testable at the parser level. |
| Duplicate SKUs with conflicting prices | — |
| `accept` or `walk_away` carrying items | — |
| Messages after the negotiation ends | — |
| Very large numbers | — |

### Expected behaviour (requirements for the future implementation)

1. Keep valid components for the signal only. Never fabricate or convert values.
2. Never accept a bid unless the whole harness-bound item list passes P1. The transaction stays atomic.
3. Never record invalid observations in history. This reuses the Phase 2 rule.
4. Do not bypass P1, P2, the ledger or P4.
5. Never raise. Keep the existing fallback when nothing usable remains.
6. Change no strategy, acceptance rule, final-turn behaviour, extrapolation or pricing.

**Feature flag:** if Phase 5 changes any existing behaviour, add `EngineParams.tolerant_parsing: bool = False` (the existing parameter mechanism). It stays OFF until Phase 5 passes its gates and you approve it. It must not be combined with `input_hygiene` until combined validation.

### MessyBuyer test plan

- **Fixtures:** one per category above, plus mixed-validity messages.
- **Test double:** a deterministic `MessyBuyer` that wraps the official bots and injects one category per round.
- **Assertions for every case:**
  - no exception;
  - typed ledger lines only for fully valid bids;
  - no invalid observation in history;
  - offers within floor, list and stock;
  - 0 policy and 0 truth violations;
  - 0 engine faults, 0 text faults, 0 harness crashes;
  - valid-input behaviour byte-identical (golden fixture, and the official default-run hash `e0de4aa1…`).
- **Paired run:** flag OFF vs ON on arena seeds 500-509 plus a MessyBuyer family.
- **Claims:** results establish behaviour on the tested inputs only, not universal robustness.

## Filesystem diagnosis: `OSError: [Errno 89] Operation canceled`

On macOS errno 89 is `ECANCELED`.

**Occurrences captured** (full tracebacks kept in the session scratchpad):

| # | Context | Failing operation | Path |
|---|---|---|---|
| 1 | Phase 3 full suite, `tests.test_p4_tooling.P4ArmTests.test_p3_and_p4_arms_give_identical_rows` | `harness.load_store` → `csv.DictReader` → first read (`harness.py:42`). The `open()` had succeeded. | `ps2-selling-to-machines/store.csv` |
| 2 | Phase 4 follow-up, `python3 -m tests.benchmark.phase4_audit` | Import of `src/trustseller/ledger.py` (`importlib` `get_data`) | `src/trustseller/ledger.py` |
| 3 | Phase 4 follow-up, full suite run 3 | Import of the test module `tests.test_textgate` (`get_data`). Only 382 tests ran; exit 1. | `tests/test_textgate.py` |

**Evidence:**
- **Location:**
  - `~/Documents` carries `com.apple.file-provider-domain-id: com.apple.CloudDocs.iCloudDriveFileProvider/…`.
  - `~/Library/Mobile Documents/com~apple~CloudDocs/Documents` is a symlink to `~/Documents`.
  - `fileproviderctl` reports the replicated folders as "desktop, documents".
  - `brctl status` listed an active download inside this repository's `.git/objects`.
  - The repository is **inside iCloud Drive (Desktop & Documents)**.
- **Eviction:**
  - `find . -flags +dataless` found 128 evicted files during the investigation, including `src/seller.py`, all 18 `src/trustseller` modules, both files that failed to import (#2, #3) and many test files.
  - The count changed over time: 128, then 39, then 25, so files are evicted and re-downloaded continually.
  - The data volume is 97% full (6.4 GiB free).
- **The CSV itself is stable:** 20,000 consecutive read-and-parse cycles of `store.csv` gave 0 errors, and its SHA-256 (`4fc456d4…`) was identical before and after. Its flags showed it materialised at that time.
- **Controlled comparison** against a copy at `/private/tmp/…/diagcopy` (outside iCloud; 119, later 123, files hash-identical; 0 dataless files):

| Run | Original location | Diagnostic copy |
|---|---|---|
| Exact failing test, 10× | 10 / 10 OK | 10 / 10 OK |
| Full suite, 3× sequential | 2 OK, **1 Errno 89** (#3) | 3 / 3 OK (403 tests) |
| Final full suite (408 tests) | OK, exit 0, 177 s | OK, exit 0, 90 s |

**Other causes ruled out:**
- **Concurrency:** `unittest` runs tests sequentially, and the evaluator uses `--workers 1` in these tests.
- **File modification:** the CSV hash never changed.
- **File-handle misuse:** every failure was a first read of a freshly opened file, through two different code paths (`csv` and `importlib`).

**Most likely root cause** (supported, but the exact cancellation mechanism inside `fileproviderd` is not observable from here):
- iCloud Drive evicts repository files from local storage ("dataless"), consistent with the near-full disk.
- When Python reads an evicted file, the File Provider must download it on demand. When that materialisation is cancelled, the read fails with `ECANCELED`.

This is **environmental, not a code defect**. The failures hit three unrelated files through two read paths, never occurred outside iCloud, and the code paths pass deterministically elsewhere.

**Fix:**
- **None in code.** A retry would only mask an incomplete read.
- **Recommended (your action; I did not move or reconfigure anything):**
  - run and validate the project from a clone outside iCloud-synced folders, or
  - free disk space and turn off "Optimize Mac Storage".
- Until then, a full-suite run in `~/Documents` can fail for environmental reasons, and the final validation (S3) should be done outside iCloud.

## Change inventory (Phase 4 follow-up)

**New files:**
- `tests/benchmark/phase4_audit.py`: test-only audit replay.
- `tests/test_phase4_audit.py`: 5 tests covering message validity, the feasible-deal metric against `evaluate.summarise`, pairing integrity, and the false rejection shared by all four candidates (`perturbed 204/neg-102`).
- `tests/benchmark/results/v3/phase4_audit.{json,md}`: audit output.

**Modified:** this report (sections appended; earlier sections unchanged).

**Unchanged** (all 31 hashes verified):
- production source (only the phase 2 changes remain);
- the evaluator and buyers;
- the golden fixture;
- all earlier results, including `final_walk_experiment.*`;
- the hold-out locks.

**Nothing was removed.** The scratchpad diagnostic copy is outside the repository.

## Phase 4 addendum: count correction (22 Nov 2026)

The follow-up section above says "13 distinct scenarios, 26 (arm, scenario) cases". **The 26 is wrong.** Recounted from `tests/benchmark/results/v3/phase4_audit.json`, which is unchanged:

| Count | Value |
|---|---|
| Unique affected negotiations (scenarios) | **13**: 2 official + 11 perturbed |
| Distinct scenario-threshold pairs | **28**: 2 official + 26 perturbed |
| False-rejection events per threshold | T1500 13 (2 + 11), T2000 8, T2500 5, T3000 2. Total **28**, equal to the pairs. |

The "26" was the perturbed-only pair count. The case table, the counts table and the conclusion (Outcome B; V1's `theta_bp = 5000` kept) are unchanged. Phase 5 does not recover these losses: they came from valid messages.

## Phase 5: Tolerant Parsing (malformed-quantity signal isolation)

Full specification and results: `docs/v3-phase5-tolerant-parsing.md`.

**Verdict:** implemented and validated in an external working copy outside iCloud, behind `tolerant_parsing`, which is **OFF by default**. It is not enabled and awaits your review. V1 remains the default and the submission recommendation.

**Working environment:**
- The original repository (`main` @ `21d2f2d`, tracked modifications only the three Phase 2 files) was copied with `rsync -a`, including `.git`, to `/private/tmp/…/p5work/`.
- The copy's branch, HEAD and status were identical, all 124 working-tree SHA-256s matched, there were 0 dataless files, and `git fsck` was clean.
- All edits, tests and benchmarks ran in the copy. The original was written only by the verified transfer.

**Test runs in the copy (Python 3.9.6):**

| Run | Tests | Result | Runtime |
|---|---|---|---|
| `python3 -B -m unittest tests.test_tolerant_parsing` | 24 | OK, exit 0 | 8.4 s |
| `python3 -B -m unittest tests.test_messy_buyer` | 6 | OK, exit 0 | 2.9 s |
| Integration and golden: `test_engine`, `test_engine_safety`, `test_p4_integration`, `test_seller_harness`, `test_adapter`, `test_adapter_harness`, `test_input_hygiene`, `test_final_turn_walk`, `test_basket`, `test_messages`, `test_session`, `test_golden`, `test_p4_preservation` | 165 | OK, exit 0 | 55 s |
| `python3 -B -m tests.benchmark.p5_differential` | — | exit 0 | 43 s |
| `python3 -B -m tests.benchmark.p5_parser_experiment` | — | exit 0 | 58 s |
| `python3 ps2-selling-to-machines/evaluate.py --seller src/seller.py --log …` | — | exit 0; SCORE 50.7 vs 48.5, 0 policy, 0 truth, 9 deadlocks | — |
| **Full suite:** `python3 -B -m unittest discover -s tests -t .` | **438** | **OK, exit 0**, 0 failures, 0 errors, 0 skipped | 105 s |

The default-run log SHA-256 is `e0de4aa1c17e686d7753daffab2664f7c871ac12022a666eb99639e8aefa0692`, equal to the evidence file.

While writing the tests, four test-design errors were found and corrected (details in the Phase 5 document, section 5). No production code changed as a result.

**Errno 89:** no occurrence in the copy during Phase 5. The original-location result is recorded after the transfer.

**Gates:**

| Gate | Result | Evidence |
|---|---|---|
| Raw quantity predicate matches the official harness | PASS | `PredicateTests`, `HelperTests` (checked against `harness.check_items`) |
| Malformed-quantity price signal excluded (flag ON) | PASS | `RawQuantityIsolationTests` |
| Current-signal contamination 0 | PASS | twin equality of `bid_bp`, `bid_total`, `all_priced` |
| History contamination 0 | PASS | unit tests; diagnostic 638 → 0 |
| Extrapolation contamination 0 | PASS | `ExtrapolationTests` |
| R2/R3 contamination 0 | PASS | `R3RegressionTests`; diagnostic R3 on malformed messages 0 |
| Sequential contamination 0 | PASS | `SequenceTests` (both parameter bases) |
| Repeated-message contamination 0 | PASS | `test_repeated_malformed_messages` |
| Invalid audit records kept correctly | PASS | `LedgerStateTests`, `CategoryBIsolatedTests` |
| Valid parsed lines keep all-or-nothing semantics | PASS | `LedgerStateTests`, `MixedMessageTests` |
| Partial transactions 0 | PASS | MessyBuyer A (`deal_is_whole`); diagnostic 0 |
| Invalid acceptance 0 | PASS | void deals 0; no accept in any malformed test |
| Numeric coercion 0 | PASS | malformed-price and predicate tests |
| Valid-input A/B differential | PASS | 4,200 × 5 groups, 0 differences |
| Valid-input A/C differential | PASS | 4,200 × 5 groups, 0 differences |
| Flag OFF = V1 | PASS | A/B differential; default-run hash |
| All four flag combinations tested | PASS | `FlagCombinationTests` |
| Defaults (`theta_bp` 5000, `input_hygiene` False, `tolerant_parsing` False) | PASS | `FlagTests`; checked again at the end |
| Seller-originated policy violations 0 (supported families) | PASS | MessyBuyer A unit tests; diagnostic and dev families |
| Truth violations 0 | PASS | as above |
| Engine faults 0 | PASS | as above |
| Text faults 0 | PASS | as above |
| Harness crashes 0 (Category A) | PASS | diagnostic 0; unit tests |
| Category B separately reported, not counted end to end | PASS | 3 cases, isolated layers only |
| Golden fixture unchanged | PASS | hash checked at transfer |
| Historical results unchanged | PASS | hash checked at transfer |
| Protected source (kit, evaluator, P3/P4 evidence) unchanged | PASS | hash checked at transfer |
| Full suite in the external copy, exit 0 | PASS | 438 tests |
| Original-location suite | Reported separately after transfer | — |
| Documentation | PASS | this section and the Phase 5 document |
| No commit or push | PASS | `git status` only |

**Post-transfer verification (original location, `~/Documents`, iCloud-managed):**
- **Transfer:** 17 manifest files copied with `cp -p`. Each SHA-256 equals the tested copy's. No file outside the manifest changed (all 124 baseline files compared). `git status` added only the 13 new untracked paths. HEAD is still `21d2f2d` on `main`.
- **Full suite in the original** (`python3 -B -m unittest discover -s tests -t .`): **438 tests, OK, exit 0**, 102.5 s. 0 dataless files at the start. **No Errno 89** in this run.
- **Errno 89 classification:** no Phase 5 occurrence in either location. Earlier occurrences remain classified as described in the Phase 4 follow-up section. One clean run does not show that the underlying iCloud risk has gone.
