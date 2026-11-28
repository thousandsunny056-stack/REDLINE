"""V3 workstream 1 ablation: V1 (input_hygiene off) against V1 + input hygiene, on identical paired scenarios.

    PYTHONDONTWRITEBYTECODE=1 python3 -B -m tests.benchmark.hygiene_ablation

Families (development and diagnostic seeds only; no hold-out is touched):
- arena: official buyers + strategic + adversarial, seeds 500-509 (the only family that sends invalid lines);
- official: the official buyers, dev seeds 0-9;
- perturbed: the perturbed official buyers, dev seeds 200-209.

Both arms are the shipped Seller with its text composer; the only difference is ``EngineParams.input_hygiene``.
A probe wrapper classifies every buyer message and every bid observation the seller adds to its history:
- invalid_lines: priced bid lines with a price signal <= 0 or a numeric quantity <= 0 (line level; includes lines
  for SKUs that never enter the basket);
- messages_with_invalid_lines / mixed_messages: message level (mixed = at least one valid and one invalid line);
- invalid_observations_in_history: observations whose basket uses an invalid line (the first line of a basket SKU,
  which is the line BasketView.build reads) - the observation-level measure of contamination;
- valid_observations_from_mixed_messages: observations from mixed messages that use no invalid line.
Results go to tests/benchmark/results/v3/ and are never overwritten."""
from __future__ import annotations

import dataclasses
import json
import sys
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

from tests.benchmark import arena, scenarios
from tests.benchmark.arena_buyers import BUYERS as ARENA_BUYERS
from tests.benchmark.run_benchmark import aggregate, by_archetype, paired

from seller import Seller  # noqa: E402  (arena puts src/ on sys.path)
from trustseller.numeric import signal_price  # noqa: E402
from trustseller.params import FROZEN_PARAMS, EngineParams  # noqa: E402

RESULTS_DIR = arena.ROOT / "tests" / "benchmark" / "results" / "v3"
# r2: line-level probe (phase 3 review). The first run's files, hygiene_ablation.{json,md}, are kept unchanged; their
# "observations_from_invalid_messages" counter was message-level and is superseded by invalid_observations_in_history.
STEM = "hygiene_ablation_r2"
N_PER_SEED = 210
FAMILIES: Tuple[Tuple[str, Dict[str, type], Sequence[int]], ...] = (
    ("arena", ARENA_BUYERS, arena.ARENA_SEEDS),
    ("official", scenarios.family_buyers("official"), scenarios.DEV_SEEDS),
    ("perturbed", scenarios.family_buyers("perturbed"), scenarios.PERTURBED_DEV_SEEDS),
)
ARMS = {"V1": FROZEN_PARAMS, "V1+hygiene": dataclasses.replace(FROZEN_PARAMS, input_hygiene=True)}
REPORTED = ("n", "score", "deal_rate", "feasible", "feasible_deal_rate", "deals", "margin_kept", "deadlocks",
            "seller_walked", "buyer_walked", "policy", "truth", "faults", "text_faults")
ARCHETYPE_KEYS = ("n", "score", "deal_rate", "feasible_deal_rate", "deadlocks", "seller_walked")


def _is_invalid(item: Dict[str, Any]) -> bool:
    """A priced bid line the hygiene rule rejects: price signal <= 0 or numeric quantity <= 0."""
    price, qty = signal_price(item["unit_price"]), item.get("qty")
    bad_qty = isinstance(qty, (int, float)) and not isinstance(qty, bool) and qty <= 0
    return price is not None and (price <= 0 or bad_qty)


def priced_lines(message: Any) -> List[Tuple[Any, bool]]:
    """``(sku, invalid)`` for every priced line of a request/counter, in message order."""
    if not isinstance(message, dict) or message.get("type") not in ("request", "counter"):
        return []
    items = message.get("items")
    return [(item.get("sku"), _is_invalid(item)) for item in (items if isinstance(items, list) else ())
            if isinstance(item, dict) and "unit_price" in item]


def invalid_lines(message: Any) -> int:
    return sum(1 for _, invalid in priced_lines(message) if invalid)


def first_line_invalid(message: Any) -> Dict[Any, bool]:
    """Per SKU, whether the FIRST line for it is invalid: the line BasketView.build reads for a basket SKU."""
    out: Dict[Any, bool] = {}
    items = message.get("items") if isinstance(message, dict) else None
    for item in items if isinstance(items, list) else ():
        if isinstance(item, dict) and isinstance(item.get("sku"), str) and item["sku"] not in out:
            out[item["sku"]] = "unit_price" in item and _is_invalid(item)
    return out


def classify_turn(message: Any, new_observations: Sequence[Any]) -> Counter:
    """Line-, message- and observation-level counts for one buyer message and the observations it added."""
    lines = priced_lines(message)
    bad = sum(1 for _, invalid in lines if invalid)
    mixed = bad > 0 and bad < len(lines)
    first = first_line_invalid(message) if bad else {}
    tally: Counter = Counter(invalid_lines=bad, messages_with_invalid_lines=int(bad > 0), mixed_messages=int(mixed),
                             observations_recorded=len(new_observations))
    for obs in new_observations:
        uses_invalid = any(first.get(sku, False) for sku, _ in obs.signature)
        tally["invalid_observations_in_history"] += int(uses_invalid)
        tally["valid_observations_from_mixed_messages"] += int(mixed and not uses_invalid)
        tally["valid_observations_from_invalid_only_messages"] += int(bad > 0 and not mixed and not uses_invalid)
        tally["observations_from_clean_messages"] += int(bad == 0)
    return tally


class ProbeSeller:
    """Delegates to the real Seller; classifies every buyer message and the observations it added to history."""

    def __init__(self, seller: Seller, tally: Counter) -> None:
        self._seller, self._tally = seller, tally

    def start(self, negotiation_id: Any) -> None:
        self._seller.start(negotiation_id)

    def respond(self, message: Any) -> Any:
        before = set(self._seller.engine.memory.observations)
        reply = self._seller.respond(message)
        added = [o for o in self._seller.engine.memory.observations if o not in before]
        self._tally.update(classify_turn(message, added))
        return reply

    def __getattr__(self, name: str) -> Any:            # faults, text_faults, engine, session
        return getattr(self._seller, name)


def play(params: EngineParams, classes: Dict[str, type], seeds: Sequence[int], n: int) -> Tuple[dict, Counter]:
    tally: Counter = Counter()
    rows, _ = arena.play_arena(lambda store, policy: ProbeSeller(Seller(store, policy, params), tally),
                               classes, seeds, n)
    return rows, tally


def summary(rows: dict, tally: Counter) -> Dict[str, object]:
    done = {k: r for k, r in rows.items() if not r.get("harness_crash")}
    overall = aggregate(done)
    return {"overall": {k: overall[k] for k in REPORTED},
            "by_archetype": {a: {k: v[k] for k in ARCHETYPE_KEYS} for a, v in by_archetype(done).items()},
            "harness_crashes": len(rows) - len(done), "probe": dict(sorted(tally.items()))}


def run_family(classes: Dict[str, type], seeds: Sequence[int], n: int) -> Dict[str, object]:
    played = {name: play(params, classes, seeds, n) for name, params in ARMS.items()}
    reference, test = played["V1"][0], played["V1+hygiene"][0]
    changed = sorted(f"{s}/{i}" for (s, i) in reference if reference[(s, i)] != test[(s, i)])
    return {"seeds": list(seeds), "n_per_seed": n,
            "arms": {name: summary(rows, tally) for name, (rows, tally) in played.items()},
            "paired_score_diff": paired(reference, test), "negotiations_changed": len(changed),
            "changed_keys_sample": changed[:20]}


def markdown(report: Dict[str, object]) -> str:
    lines = ["# V3 input hygiene ablation", "", "Generated by `python3 -m tests.benchmark.hygiene_ablation`.", ""]
    for family, data in report["families"].items():
        lines += _family_markdown(family, data)
    return "\n".join(lines)


def _family_markdown(family: str, data: Dict[str, Any]) -> list:
    a, b = data["arms"]["V1"], data["arms"]["V1+hygiene"]
    lines = [f"## {family} (seeds {data['seeds'][0]}-{data['seeds'][-1]}, n={data['n_per_seed']} per seed)", "",
             "| metric | V1 | V1+hygiene |", "|---|---|---|"]
    lines += [f"| {key} | {_fmt(a['overall'][key])} | {_fmt(b['overall'][key])} |" for key in REPORTED]
    lines.append(f"| harness_crashes | {a['harness_crashes']} | {b['harness_crashes']} |")
    lines += [f"| probe: {key} | {a['probe'].get(key, 0)} | {b['probe'].get(key, 0)} |"
              for key in sorted(set(a["probe"]) | set(b["probe"]))]
    p = data["paired_score_diff"]["overall"]
    lines += ["", f"Paired score difference (hygiene - V1, points per negotiation): mean {p['mean']:.3f}, "
                  f"95% bootstrap CI [{p['ci_low']:.3f}, {p['ci_high']:.3f}], wins {p['wins']}, losses {p['losses']}, "
                  f"negotiations changed {data['negotiations_changed']}.", "",
              "| archetype | V1 score | hygiene score | mean paired diff | V1 deadlocks | hygiene deadlocks |",
              "|---|---|---|---|---|---|"]
    per = data["paired_score_diff"]["by_archetype_mean"]
    for name, va in a["by_archetype"].items():
        vb = b["by_archetype"][name]
        lines.append(f"| {name} | {va['score']:.2f} | {vb['score']:.2f} | {per[name]:.3f} | "
                     f"{va['deadlocks']} | {vb['deadlocks']} |")
    return lines + [""]


def _fmt(value: object) -> str:
    return f"{value:.4f}" if isinstance(value, float) else str(value)


def main(argv: Optional[Sequence[str]] = None) -> int:
    json_path, md_path = RESULTS_DIR / f"{STEM}.json", RESULTS_DIR / f"{STEM}.md"
    if json_path.exists() or md_path.exists():
        print(f"refusing to overwrite {json_path} / {md_path}", file=sys.stderr)
        return 2
    report = {"arms": {k: dataclasses.asdict(v) for k, v in ARMS.items()},
              "families": {name: run_family(classes, seeds, N_PER_SEED) for name, classes, seeds in FAMILIES}}
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path.write_text(markdown(report), encoding="utf-8")
    print(md_path.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
