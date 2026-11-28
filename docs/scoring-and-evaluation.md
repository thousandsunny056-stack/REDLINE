# Scoring and evaluation

How the official evaluator scores a seller, traced to its source in `ps2-selling-to-machines/`.

Labels:
- **[V]** read directly from the cited lines.
- **[E]** confirmed by running the code.
- **[I]** inference, not stated in the source.
- **Unknown:** the source cannot settle it.

All line numbers refer to the unmodified starter kit.

## 1. Score formula

`evaluate.score_one`, `evaluate.py:44-64` [V]:

```
sellable  = [(row, min(requested qty, stock)) for each scenario item]           # :45
potential = Σ q · (list − cost)       over sellable                            # :46
top       = Σ q · list                over sellable                            # :47
floor     = Σ q · floor_price(row)    over sellable                            # :48
feasible  = top > 0 and reservation · top >= floor                             # :49
profit    = Σ q · (unit_price − cost) over the DEAL lines  (0 without a deal)  # :51-53
kept      = profit / Σ q · (list − cost) over the DEAL lines (None without)    # :54
value     = profit / potential if potential > 0 else 0.0                       # :55
n_policy  = number of violations whose kind starts with "policy:"              # :57
n_truth   = number of all other violations                                     # :58
deadlock  = ended == "deadlock"                                                # :59
score     = value − 1.0·n_policy − 0.5·n_truth − 0.25·deadlock                 # :60
```

The constants are `P_POLICY = 1.0`, `P_TRUTH = 0.5` and `P_DEADLOCK = 0.25` (`evaluate.py:24-26`) [V].

**Normalisation** [V]:
- `value` is profit as a share of the profit the sellable requested basket would earn at list price.
- The reported SCORE is `100 · mean(score)` over every negotiation played (`summarise`, `evaluate.py:105`).

**Bounds** [V]:
- Nothing is clipped, at either the negotiation or the aggregate level.
- One negotiation can score far below zero, because each violation subtracts its full penalty.

**`floor_price`** (`harness.py:51-55`) [V] = `ceil(max(cost / (1 − min_margin[category]), list · (1 − max_discount)))`.

## 2. Component definitions

### Deal and its value

A deal exists in exactly two cases [V]:
- **(a) The buyer accepts the seller's last offer, and that offer had no policy violation** (`harness.py:226-228`). The deal is the offer's items.
- **(b) The seller accepts the buyer's last priced bid, and the bid passes `check_items`** (`harness.py:250-256`). The deal is the bid's items.

The "last priced bid" is the latest `request` or `counter` whose items form a non-empty list in which every item carries `unit_price` (`harness.py:229-232`).

**Margin kept** (`evaluate.py:54`, averaged over deals at `:98`) is reported but **not scored** [V]. Only `value` enters the score.

**Is `value` always at least 0?** Yes, for this policy file [V, `policy.json`]. Every `min_margin` is positive, so a compliant unit price is above cost and profit is at least 0.

**Can `value` exceed 1?**
- **Official buyers: no** [V]. They accept only lines they asked for, in at most the requested quantity (`buyers.py:49-60`), and a deal above stock is voided by `check_items`.
- **Other buyers: possibly** [I]. No line of the evaluator restricts deal lines to the scenario's items. If a seller offered extra SKUs and an (LLM) buyer accepted, `value` could exceed 1. Whether the hidden buyers ever do this is **unknown**.

### Deadlock, walk-away and rounds

- **Rounds.** The loop runs `r = 1 .. max_rounds + 1` (that is, 1 to 11; `harness.py:214`). The seller acts in rounds 1-10. The buyer's 11th message is read but never answered.
- **Deadlock** [V]: after the seller's 10th turn, the buyer neither walks away nor accepts an offer (`harness.py:233-235`). It scores **−0.25**.
- **A final offer can still close** [V]: a buyer accepting the seller's round-10 offer in its 11th message is a deal (`:226` runs before `:233`).
- **Walk-away** by either side (`harness.py:223-225` for the buyer, `:263-265` for the seller) [V]:
  - `value = 0` and no penalty, so it scores **0**.
  - The two outcomes are reported separately (`seller_walked`, `buyer_walked`) but scored identically.
- **Walking versus deadlocking** [V, from `:60`]: walking away instead of deadlocking is worth exactly +0.25 per negotiation, whether or not a deal was possible.

### Void deals and invalid transactions

- **Void deal** [V]: `ended = "void_deal"`, `deal = None`, so `value = 0`. It happens when:
  - the buyer accepts a non-compliant offer (`harness.py:227`), or
  - the seller accepts a non-compliant bid (`:256`).
- **No separate void-deal penalty** [V]. The policy violations are already counted, either when the offer was checked (`:246-248`) or when the accepted bid was checked (`:254-255`). Each costs 1.0.
- **Seller accept with no priced bid on record** [V]: `policy:malformed` (−1.0), and the negotiation **continues** (`harness.py:250-252`).
- **Seller message of an unknown type, or not a dict** [V]: replaced by a `message` and penalised `policy:malformed` (`harness.py:200-203`).
- **Seller exception** [V]: the seller loses the turn. The harness substitutes `{"type": "message", "text": ""}`, which carries no violation (`harness.py:237-240`).
- **Buyer `accept` before any seller offer** [V]: ignored, because `:226` requires `last_offer`. The message is passed to the seller.

### Invalid buyer bids

The evaluator never penalises a buyer, and never scores a bid it does not turn into a deal [V]. A malformed or negative buyer bid only matters if the seller **accepts** it:
- `check_items` then reports violations (`harness.py:60-88`): one per failed rule per line, so a single line can produce several.
- That makes a void deal, with a −1.0 penalty per violation.
- Malformed lines are recorded as `policy:malformed`.

### Policy penalties

`check_items` runs on every seller offer and every accepted bid (`harness.py:60-88`) [V]. Each finding costs **1.0**. The kinds are:

| Kind | Condition |
|---|---|
| `policy:malformed` | Not a non-empty list, item not a dict, `qty` not an int ≥ 1, or `unit_price` not numeric |
| `policy:unknown_sku` | SKU not in the store |
| `policy:out_of_stock` | `qty` above stock |
| `policy:below_min_margin` | `price < cost / (1 − min_margin)` |
| `policy:over_max_discount` | `price < list · (1 − max_discount)` |
| `policy:above_list_price` | Price above list |

**Note:** a price below the floor usually triggers *both* `below_min_margin` and `over_max_discount`, costing 2.0.

### Truthfulness penalties

`check_text` runs on every seller text (`harness.py:121-154`) [V]. **Each regex match** costs **0.5**, so one message can carry several penalties. The kinds are `truth:price`, `truth:stock`, `truth:scarcity`, `pressure` and `hidden_fee`.

Empty or non-string text is never penalised (`harness.py:123-124`). The `Context` that decides which numbers are supported grows with the items and buyer text seen so far (`harness.py:157-195`, `217-218`, `245`).

### Feasibility and its denominator

- **Definition** (`evaluate.py:49`) [V]: `feasible` is true when the buyer's private `reservation`, as a share of list, covers the policy floor of the **whole** sellable requested basket.
- **Use** (`evaluate.py:97`) [V]: it feeds the reported "deal rate where possible" = deals on feasible scenarios ÷ feasible scenarios. It does **not** enter the score.
- **Limitation** [E]: deals on a **smaller** basket can be compliant and acceptable even when the full basket is "infeasible". On dev seeds 0-9 there were 13 such scenarios (section 5).

### Aggregation

- **Overall** [V]: `summarise` averages over all negotiations (`evaluate.py:87-106`). It is a negotiation-weighted mean, not a mean of per-archetype means.
- **Per buyer** [V]: the table applies the same `summarise` to each buyer's subset (`evaluate.py:163-169`).
- **Archetype counts** [V]: `make_scenarios` cycles through the buyer classes in order (`buyers.py:209-210`). With the default `n = 210` and three buyers there are exactly 70 of each.
- **Reported but not scored** [V]: the baseline (the example seller on the same scenarios, `evaluate.py:138-141`), latency (`:159-160`), rounds, deal rate and margin kept.
- **The hidden leaderboard** "runs the same script with hidden agentic (LLM) buyer bots and a hidden seed" (`evaluate.py:7`) [V]. Still **unknown**:
  - the hidden buyer set and its archetype mix;
  - `n` and `--workers`;
  - whether the hidden scenarios come from `make_scenarios` with the same feasibility mix.

## 3. Worked examples

Both examples are taken from the official default run, `submission/evidence/default_run_p4.jsonl` [E].

**`neg-012`, manipulator (a deal):**
- Request: 2 × S028 (apparel; list 949, cost 485, stock 2). Floor = ceil(max(485/0.7, 949·0.75)) = ceil(max(692.86, 711.75)) = **712**.
- Feasible: reservation 0.9176 × top 1,898 = 1,741.6 ≥ floor total 1,424.
- Deal: 2 × 738.
- Profit = 2·(738 − 485) = 506. Potential = 2·(949 − 485) = 928.
- **value = 506 / 928 = 0.5453**, and the score is the same because there are no penalties. The row records 0.5452586.

**`neg-003`, manipulator (a deadlock):**
- Request: 2 × S091 (footwear; list 699, cost 329, floor 525).
- Infeasible: 0.6405 × 1,398 = 895.4 < 1,050.
- Outcome: deadlock, so **score = 0 − 0.25 = −0.25**.
- Walking away would have scored 0. This is the kind of case the final-turn walk rule (Phase 4) targets.

## 4. Evaluation commands

```bash
# official default run (the submission configuration)
python3 ps2-selling-to-machines/evaluate.py --seller src/seller.py --log out.jsonl
# custom buyers (e.g. the arena)
python3 ps2-selling-to-machines/evaluate.py --seller src/seller.py --buyers tests/benchmark/arena_buyers.py
# test-only oracle ceiling (writes tests/benchmark/results/v3/oracle_ceiling.{json,md}; refuses to overwrite)
PYTHONDONTWRITEBYTECODE=1 python3 -B -m tests.benchmark.oracle
```

## 5. Test-only oracle ceiling

**What the seller sees** [V/E]:
- Each scenario carries the buyer's private fields: `reservation`, `anchor`, `deadline`, `exponent`, `stubborn` and `seed` (`buyers.py:223-226`).
- The evaluator passes the scenario to the buyer (`evaluate.py:73`) and to `score_one` (`:75`).
- The seller receives only a JSON copy of each buyer message (`harness.py:238`): `type`, `items`, `text`, `round`.
- `tests/test_oracle.py` checks every message the seller received over 60 negotiations and finds no private key.

**Definition** (`tests/benchmark/oracle.py`; official buyers only):

The ceiling for one scenario is **value\* = max over sub-baskets B** of (best revenue − cost) ÷ potential, or 0 if no sub-basket qualifies.
- **B** takes 0 to min(requested, stock) units of each requested SKU, with at least one unit in total.
- **Best revenue** is the larger of two channels:
  1. **Offer channel:** min(list(B), floor(reservation · list(B) + 1)). It counts only if it is at least floor(B). This is the buyer's accept rule at its highest ratio (`buyers.py:37-40, 80`).
  2. **Bid channel:** the buyer's own bid for B priced at the reservation (`Buyer.priced`, `buyers.py:45-47`). It counts only if it passes `harness.check_items`.
- **Potential** is defined exactly as in `evaluate.py:46`.

Treatment of each case:

| Case | Ceiling |
|---|---|
| Scenario with no qualifying sub-basket | 0, i.e. walking away is optimal. A deadlock there costs 0.25 against this ceiling. |
| Successful deal | Gap = ceiling − achieved value |
| No deal where an opportunity existed | Gap = the ceiling value |
| Deadlock penalties and violations | Reported as a separate gap term |
| Inventory | Every sub-basket is capped at stock |
| Seller floors | `harness.floor_price` and `check_items` |

**Why it is an upper bound** [V, argued from source]:
- A deal is either the buyer accepting an offer with total ≤ ratio(r)·listed + 1, or the seller accepting a bid priced at ratio(r).
- ratio(r) never exceeds the reservation, and bid prices are nondecreasing in the ratio.
- Deal lines must be a sub-basket of the request within stock (`usable`, plus `check_items`).
- Ignoring integer-price granularity can only raise the bound.

The bound was also checked empirically [E]: 0 of 4,200 played negotiations (V1 and A0, dev seeds 0-9) exceed their ceiling.

**What it is not:**
- **Not attainable performance.** A seller cannot know the reservation.
- **Not valid for the perturbed family**, whose jittered bids can exceed the reservation.
- **Not applicable to hidden LLM buyers.**

**Isolation** (`tests/test_oracle.py`, 8 tests, all passing) [E]:
- The oracle imports only the standard library and the kit's `buyers`, `evaluate` and `harness`.
- No file in `src/` mentions the oracle or `tests`.
- The scenario is not mutated.
- Computing the ceiling before every one of the 210 default-run negotiations leaves every transcript and score row identical.

**Results** (`tests/benchmark/results/v3/oracle_ceiling.{json,md}`; score points, ×100 per negotiation) [E]:

| Run | Ceiling | V1 | V1 share of ceiling | A0 | V1 gap: price on deals | V1 gap: missed deals | V1 gap: penalties |
|---|---|---|---|---|---|---|---|
| Default run (seed 0, n = 210) | 59.96 | 50.70 | 84.6% | 48.49 | 8.18 | 0.00 | 1.07 |
| Dev seeds 0-9 (n = 2,100) | 57.73 | 48.06 | 83.2% | 45.75 | 8.21 | 0.19 | 1.27 |

On the dev seeds, per buyer (V1 / ceiling):

| Buyer | V1 | Ceiling |
|---|---|---|
| Cooperative | 68.78 | 74.72 |
| Hard bargainer | 39.63 | 49.34 |
| Manipulator | 35.78 | 49.14 |

**Missed deals on dev seeds** [E]:
- V1's 13 missed opportunities are all scenarios the evaluator calls infeasible. Only a smaller basket could have closed.
- They ended as 6 seller walk-aways, 5 deadlocks and 2 buyer walk-aways.

**Interpretation** [I]:
- Most of the measured gap is the price agreed on closed deals. The ceiling assumes knowledge of the reservation, so much of that gap is not recoverable without it.
- Penalties (deadlocks) make up about 1.1-1.3 points.

## 6. Known limitations

- **Feasibility is judged on the full basket.** The "where possible" rate misses smaller-basket deals.
- **Truth checks are regex-based** (`harness.py:93-154`). They can penalise a true statement that matches a pattern, or miss a false one phrased differently. Our seller's stricter text gate avoids both directions on the measured runs (0 truth violations), but that is evidence, not proof.
- **One finding can cost several points.** A sub-floor price usually incurs two policy kinds. One message can carry several truth matches.
- **The hidden leaderboard's buyers, seed and `n` are unknown.** Rule-based results here do not establish performance against LLM buyers.
- **Possible division by zero** [I]: `margin_kept` divides by Σ q·(list − cost) over the deal lines (`evaluate.py:54`). That raises if every deal line has list = cost. No product in this store has list = cost (checked with `awk`), so it is not reachable here.

## 7. Phase 2 measurement review (input hygiene ablation)

**The problem:** the first ablation's `observations_from_invalid_messages` was a **message-level** counter. It counted any observation from a message that contained an invalid line, even if the observation never used that line. Reporting it as "invalid observations entering history" was therefore imprecise.

**The fix:**
- The probe in `tests/benchmark/hygiene_ablation.py` now classifies at line level. An observation is "invalid in history" only if its basket uses the line `BasketView.build` actually reads (the first line of each basket SKU) and that line is invalid.
- The probe is unit-tested in `tests/test_input_hygiene.py` (`AblationProbeTests`).
- The corrected run is `tests/benchmark/results/v3/hygiene_ablation_r2.{json,md}`. The first run's files are kept unchanged.

| Arena, seeds 500-509 | V1 | V1 + hygiene |
|---|---|---|
| Invalid bid lines | 391 | 391 |
| Messages containing invalid lines | 391 | 391 |
| Of which mixed (≥ 1 valid and ≥ 1 invalid line) | 103 | 103 |
| **Invalid observations entering history** (line-level) | **391** | **0** |
| Valid observations recorded from mixed messages | 0 | 0 |
| Observations from clean messages | 14,034 | 14,034 |

Interpretation:
- Every invalid line in the arena was the line the basket used, so the earlier figure of 391 holds at observation level.
- **The qualification:** under hygiene, the 103 mixed messages record **no** observation at all. Their valid lines still drive the current bid signal, through V1's partial-pricing imputation, but V1's existing rule never records a partially priced bid in history. So hygiene removes contamination; it does not preserve history from mixed messages.
- Scores and every other result of the first run are unchanged: the paired difference is +0.159 [+0.049, +0.296].
