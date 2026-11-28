# V3 Phase 5: Tolerant Parsing (malformed-quantity signal isolation)

**Status:**
- Implemented behind `EngineParams.tolerant_parsing`, **default OFF**. It awaits review and is not enabled.
- V1 remains the default and the submission fallback: `theta_bp = 5000`, `input_hygiene = False`, `tolerant_parsing = False`.

**Scope, stated narrowly:** this change does one thing.
- When the flag is ON, a priced bid line whose raw buyer quantity is malformed no longer contributes its price to the seller's commercial reasoning: the current signal, history, extrapolation and R2/R3.
- It is **not** a general parser rewrite, and it makes no claim of universal robustness.
- It does **not** recover the Phase 4 losses: those came from valid messages.

## 1. The defect (source level)

`BasketView.build` (`src/trustseller/basket.py`) reads each buyer line as follows:

| Line | Code | Meaning |
|---|---|---|
| `basket.py:100` | `bid_qty = item.get("qty")` | **Raw quantity** (`raw_bid_qty`). `None` when the field is missing. |
| `basket.py:101-102` | `valid_qty = …`; `qty = bid_qty if valid_qty else min(requested_qty, stock)` | **Effective quantity** (`effective_bid_qty`): V1's substitution of the requested quantity. |
| `basket.py:103` | `price = signal_price(item.get("unit_price"))` | The price is kept whatever the quantity was. |

So in V1, a line such as `{"qty": "2", "unit_price": 990}` is read as "2 × 990, all priced", which has three effects:
- **It enters history:** `memory.after` records an observation.
- **It feeds extrapolation:** the final-turn rule reads that history (`strategy.evidence_choice`).
- **It can drive a repair offer:** R3 (`engine.py:151-155`) proposes `min(bid_total, cap)`. The unit test reproduces V1's repair offer of exactly 2 × 990.

**Why P2 was already safe, and why that was not enough:**
- The official harness binds the buyer's **whole** priced item list and deals it whole or voids it (`harness.py:229-232, 250-256`).
- P2 records every such bid as an audit record with the P1 verdict. `parse_lines` is all or nothing (`messages.py:58-75`), so a malformed bid gets `lines = None` and an invalid validation, and `accept_buyer_bid` refuses it.
- So no malformed transaction could be accepted. The commercial engine, however, consumed the malformed quantity-price pair **before** that point.

## 2. Protocol contract (verified in the official source)

| Field | Contract | Source |
|---|---|---|
| `type` | `request`, `counter`, `accept` or `walk_away` | `harness.py:8-11, 219-235` |
| `items` | A list of objects; a request/counter is the bound bid only if every item has `unit_price` | `harness.py:229-232` |
| `sku` | A catalogue key (unknown SKU → `policy:unknown_sku`) | `harness.py:70-73` |
| `qty` | **int ≥ 1, not bool**: `not isinstance(qty, int) or isinstance(qty, bool) or qty < 1` is `policy:malformed` | `harness.py:74-76` |
| `unit_price` | Optional on a request. A number (int or float), not bool. Anything else is `policy:malformed`. | `harness.py:77-79`, `:17-18` |
| `text` | Optional string | `harness.py:188-191` |
| `round` | Added by the harness | `harness.py:215` |
| Extra fields | Ignored by the harness | `harness.py:17-19` |

**Malformed raw quantities:**
- missing;
- `None`;
- `"1"`, `"2"`;
- `1.0`, `2.5`;
- `True`, `False` (Python's `bool` is a subclass of `int`, so it must be excluded explicitly);
- `0`, `-1`;
- non-finite floats, lists, objects.

**Valid raw quantities:** `1`, `2`, and positive ints **above stock**.
- Over-stock is a different violation (`policy:out_of_stock`), not a malformed one.
- The official manipulator sends it, so V1 behaviour is kept (see Limitations).

**Prices:** malformed prices (numeric strings, bool, `None`, NaN, ±infinity, lists, objects) were already never coerced (`numeric.signal_price`). Phase 5 does not change price handling.

## 3. Implementation (exact)

| File | Change |
|---|---|
| `src/trustseller/params.py` | `tolerant_parsing: bool = False`. `__post_init__` rejects anything that is not a real bool (`"yes"`, `"True"`, `"False"`, `1`, `0`, `None`, `1.0`). `FROZEN_PARAMS` is unchanged. |
| `src/trustseller/basket.py` | `BasketView.build(..., hygiene=False, tolerant=False)`. A comment marks `bid_qty` as the RAW value. New guard: `if tolerant and price is not None and _malformed_qty(bid_qty): price = None`. New helper: `_malformed_qty(raw) = isinstance(raw, bool) or not isinstance(raw, int) or raw < 1` (harness.py:74). |
| `src/trustseller/engine.py` | The one `BasketView.build` call site passes `self._params.tolerant_parsing`. |

**Unchanged:**
- the effective-quantity fallback;
- basket composition and signature;
- P2 parsing and `parse_lines`;
- the session, adapter, ledger and audit records;
- acceptance and validation;
- P3 strategy, the final-turn rule and pricing;
- P4 text.

The Phase 2 `input_hygiene` edits are preserved, and the two flags are independent.

**Effect with the flag ON:** a malformed-quantity price behaves exactly like an unusable price (`"abc"`), which V1 already handled.

## 4. Ledger semantics

The tests distinguish six states for a malformed-quantity bid (`tests/test_tolerant_parsing.py`, `LedgerStateTests`):

1. The raw message is recorded (`state.current.items`).
2. An audit record exists.
3. It is **invalid** and **kept**.
4. It has no valid parsed lines (`lines is None`).
5. It produces no commercial observation (flag ON).
6. It produces no transaction.

Audit records are never deleted.

## 5. Tests

**`tests/test_tolerant_parsing.py`: 24 tests.**

| Area | What is checked |
|---|---|
| Predicate | Equals the official harness's own `check_items` classification for every value in the matrix (known SKU, valid price), not the predicate checked against itself. |
| Flag | Validation, defaults, and independence from hygiene. |
| Raw-quantity isolation (every malformed category) | The effective quantity is the V1 fallback and the signature is unchanged. `bid_price is None`. `bid_bp`, `bid_total` and `all_priced` equal the unusable-price twin's. No observation is added, earlier observations are unchanged, and `observations_for(signature)` is unchanged. The engine replies equal the twin's. |
| Flag OFF | V1 behaviour (price kept, observation recorded) for every category. |
| Valid quantities, including over-stock | The flag changes nothing. |
| Malformed prices with valid quantities | Unchanged by the flag and never coerced. |
| Extrapolation | The final-turn decision with a malformed round-10 price equals the twin's: floor offer. V1 instead walks on the fabricated −26,000 bp observation. |
| R3 regression | Requested qty 2, then `{"qty": "2", "unit_price": 990}`. Flag OFF: V1's 2 × 990 repair offer. Flag ON: the reply sequence equals the twin's, never 2 × 990; the invalid audit record is kept; `lines = None`; no accept. |
| Mixed messages | All valid; all malformed; 1 + 1; several + 1; 1 + several; duplicate SKU (first line wins, as in V1); unknown SKU; missing price (then it is not a bid). V1's partial-pricing signal is preserved. A partially priced bid never enters history, and no mixed bid is ever partially accepted. |
| Sequences | Malformed, then valid, then valid, then a completed deal, identical to the twin under both the unit-test parameters (`eps_bp` 300) and the shipped `FROZEN_PARAMS` (`eps_bp` 4000). Under the shipped parameters V1's R3 repairs to the malformed 900 at round 2, and with the flag ON it cannot. Repeated malformed messages (six kinds in a row) are identical to the twin. |
| Flag combinations | All four hygiene × tolerant combinations: each flag drops exactly its own lines. |
| Commercial constraints | Offers stay within floor, list and stock; no accept; no faults. |
| Differential | Golden fixture with the flag ON: 0 of 4,200 negotiations differ. Default-run `--log` byte-identical with the flag OFF and ON. Per-turn replies, ledger and observations identical OFF vs ON on official seeds 0-1. |

**`tests/test_messy_buyer.py`: 6 tests.**
- A/B classification by execution.
- Category A end to end, for the flag OFF and ON.
- Category B at the isolated layers.
- The probe predicate checked against the harness.
- Determinism.

**Test-design corrections made while writing:**
- The seller did not accept at round 5 as first assumed.
- `Rig` uses the unit default `eps_bp` 300.
- The shipped parameters close the deal by a seller accept.
- Twin ledger records legitimately carry different raw P1 verdicts, so seller commitments are compared instead.

No production code changed as a result of any test failure.

## 6. MessyBuyer

`tests/benchmark/messy_buyer.py` subclasses the official `buyers.Buyer` and corrupts only the message it sends.
- **Schedules:** `open` (round 1), `single` (round 2: malformed then valid, i.e. sequential and recovery), and `repeated` (rounds 2-4).
- **Cases:** 40 in all: 37 in Category A and 3 in Category B.

| Category | A (harness-compatible) cases | B (harness raises) cases |
|---|---|---|
| Valid | valid | — |
| Missing | qty, price, sku, items, type, text | — |
| Types | qty str, bool, null, list; price str, bool, null; sku int; items as object or string; type int; text int | sku as a list |
| Numeric | price 0, negative, NaN, ±infinity; qty 2.5, 1.0, 0, −1 | — |
| Structural | items `[]`, `[{}]`, `[[1, 2]]`; extra fields; non-JSON price¹ | sku as an object, items as an int |
| Items | unknown SKU, malformed duplicate line, over-stock | — |
| Mixed | valid and malformed lines together | — |

¹ A non-JSON price value makes the harness substitute an empty seller turn (`harness.py:237-240`), so the seller never sees that message. This happened on 82 turns in the diagnostic family.

**Classification is by execution:**
- Category A completes through `harness.run_negotiation` and `evaluate.score_one`.
- Category B makes the official harness itself raise `TypeError`: an unhashable SKU at `harness.py:170/222`, and non-iterable items at `:220`. Those cases are tested only at the seller's session, adapter and basket layers. **They are never counted as end-to-end passes.**

**Category A, end to end** (unit test, 37 cases × 3 schedules × 4 scenarios, for each flag state):
- 0 seller-originated policy violations, 0 truth violations, 0 engine and text faults, 0 harness crashes, 0 void deals, 0 partial deals.
- With the flag ON: 0 malformed-quantity observations. With the flag OFF: more than 0 (the V1 defect).

**Category B, isolated** (3 cases, for each flag state):
- No exception escapes, the reply is a protocol message, there is no accept, and there are 0 faults and 0 observations.
- Every bid record is an invalid audit record with `lines = None`.

**Violation accounting:**
- The harness computes violations only for **seller** turns (`harness.py:243-260`). Every evaluator violation is therefore seller-originated, and that attribution is reliable.
- Buyer malformations are not evaluator violations. They are counted separately (malformed messages and malformed-quantity lines).

## 7. Three-arm differential (valid input)

**Runner:** `tests/benchmark/p5_differential.py`. **Results:** `tests/benchmark/results/v3/p5/differential*`.

| Arm | Source | Params |
|---|---|---|
| A | V1 from `git archive 21d2f2d src`. Loaded from the extracted directory, as proved in the subprocess. Source SHA-256 `b55be25b…`. | V1's own defaults |
| B | Current source (`44069019…`) | `FROZEN_PARAMS`, `tolerant_parsing = False` |
| C | Current source | `FROZEN_PARAMS`, `tolerant_parsing = True` |

**Scope:** 4,200 golden-fixture negotiations (official 0-9, perturbed 200-209; shipped seller with text). For each negotiation, digests of the buyer messages, replies, per-turn ledger, per-turn observations and outcome.

| Comparison | Negotiations | Buyer | Replies | Ledger | Observations | Outcome | Identical |
|---|---|---|---|---|---|---|---|
| A vs B | 4200 | 0 | 0 | 0 | 0 | 0 | yes |
| A vs C | 4200 | 0 | 0 | 0 | 0 | 0 | yes |

**Default run** (seed 0, 210 negotiations): the `--log` SHA-256 is `e0de4aa1c17e686d7753daffab2664f7c871ac12022a666eb99639e8aefa0692` for **all three arms**, equal to `submission/evidence/default_run_p4.jsonl`.

## 8. Diagnostic benchmark

**Runner:** `tests/benchmark/p5_parser_experiment.py`. **Results:** `results/v3/p5/parser_experiment.*`. Families are separate, with 2,100 negotiations each.

| Metric | Official A / B / C | Perturbed A / B / C | MessyBuyer (diagnostic) A / B / C |
|---|---|---|---|
| Malformed messages | 0 / 0 / 0 | 0 / 0 / 0 | 2492 / 2492 / 2492 |
| Malformed-quantity lines | 0 / 0 / 0 | 0 / 0 / 0 | 909 / 909 / 909 |
| **Invalid observations recorded** | 0 / 0 / 0 | 0 / 0 / 0 | **638 / 638 / 0** |
| Malformed-quantity basket lines rejected | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 638 |
| R3 decisions (on malformed-quantity messages) | 92 (0) each | 119 (0) each | 201 (0) each |
| Deals / deadlocks / seller walks / buyer walks | 1544 / 107 / 374 / 75 each | 1499 / 78 / 324 / 199 each | 1644 / 0 / 324 / 132 each |
| Void deals / partial transactions | 0 / 0 | 0 / 0 | 0 / 0 |
| Seller policy / truth violations | 0 / 0 | 0 / 0 | 0 / 0 |
| Engine / text faults / harness crashes | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| Harness-substituted seller turns | 0 | 0 | 82 |
| Evaluator score | 48.0618 each | 45.1461 each | 46.6986 each |
| Latency, mean (ms per turn) | 0.32 / 0.31 / 0.31 | 0.30 / 0.31 / 0.31 | 0.30 / 0.30 / 0.30 |

**Two counts need careful reading:**
- "Invalid audit records" (official 12,548, perturbed 12,872, MessyBuyer 11,887 in every arm) counts **all** bids that P1 rejects, mostly ordinary below-floor bids. It is not a malformed-input count.
- "Valid parsed bid lines" counts bids that P2 parsed into typed lines.

**Interpretation:**
- On valid input the flag changes nothing.
- On MessyBuyer it removes the 638 history contaminations.
- In this diagnostic family the contamination never reached an R3 decision or changed an outcome: deals and score are identical across arms. The decision-level isolation (R3 and extrapolation) is demonstrated by the unit regressions in section 5, not by this benchmark.
- There is **no claim of improved commercial score.**

## 9. Limitations

- **Over-stock quantities** (a positive int above stock) are structurally valid under the harness, so the flag keeps V1's behaviour: the price is kept with the fallback quantity. The official manipulator sends such lines, and changing this would change valid-input behaviour.
- **First line wins:** for duplicate-SKU lines the signal still uses the first line (V1). A valid first line keeps its price even if a later duplicate is malformed.
- **Category B inputs crash the official harness itself.** The seller's handling of them is verified only in isolation.
- **Scope of the evidence:** a finite, deterministic test suite and diagnostic family. Robustness to other malformed inputs, or to hidden LLM buyers, is not proven.
- **Phase 4:** this change does not alter the final-turn rule and does not recover the Phase 4 losses.

## 10. Reproduction

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest tests.test_tolerant_parsing tests.test_messy_buyer
PYTHONDONTWRITEBYTECODE=1 python3 -B -m tests.benchmark.p5_differential        # refuses to overwrite results
PYTHONDONTWRITEBYTECODE=1 python3 -B -m tests.benchmark.p5_parser_experiment   # refuses to overwrite results
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t .
```

Full-suite results, the Errno 89 classification and the gate table are in `docs/v3-report.md` (Phase 5 section).
