"""TEST-ONLY diagnostic oracle: an upper bound on the value any seller could obtain from an OFFICIAL buyer.

    PYTHONDONTWRITEBYTECODE=1 python3 -B -m tests.benchmark.oracle

It reads the buyer's private scenario field ``reservation``, which the official evaluator gives to the buyer and to
``evaluate.score_one`` but never to the seller (harness.py:238 hands the seller only a JSON copy of the buyer
message). ``ceiling`` is computed from the scenario, store and policy alone and never talks to a seller. The module
imports nothing from ``src/`` and nothing in ``src/`` imports it; ``evaluate_family`` loads the seller only to play it,
exactly as evaluate.py does (tests/test_oracle.py checks the isolation and that seller decisions are unchanged).

Ceiling, per scenario (definition; see docs/scoring-and-evaluation.md):
    value* = max over sub-baskets B of (best revenue R(B) - cost(B)) / potential, or 0 when no B qualifies,
where B takes 0..min(requested qty, stock) units of each requested SKU (at least one unit), and R(B) is the larger of
  - offer channel: min(list(B), floor(reservation * list(B) + 1)), if it is >= floor(B)   (buyers.py:80)
  - bid channel:   the buyer's own bid for B priced at the reservation (Buyer.priced, buyers.py:45-47), if it passes
                   the official policy check (harness.check_items).
Why it is an upper bound for buyers.Cooperative / HardBargainer / Manipulator: a deal is either the buyer accepting
a seller offer with total <= ratio(r) * listed + 1, ratio(r) <= reservation (buyers.py:37-40, 80), or the seller
accepting the buyer's last bid, whose unit prices are Buyer.priced at ratio(r) <= reservation and are nondecreasing in
the ratio. Either way the deal lines are a sub-basket of the request within stock (otherwise check_items voids the
deal, harness.py:227, 256). Integer-price granularity is ignored, which can only raise the bound. The bound is NOT
claimed to be attainable, and it does NOT hold for the perturbed family (its bid jitter can exceed the reservation).
"""
from __future__ import annotations

import itertools
import json
import math
import random
import statistics
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
KIT = ROOT / "ps2-selling-to-machines"
if str(KIT) not in sys.path:
    sys.path.insert(0, str(KIT))

import buyers  # noqa: E402
import evaluate  # noqa: E402
import harness  # noqa: E402

OFFICIAL_BUYERS = buyers.BUYERS
RESULTS_DIR = ROOT / "tests" / "benchmark" / "results" / "v3"
STEM = "oracle_ceiling"
SELLERS = {"V1": ROOT / "src" / "seller.py", "A0": KIT / "example_seller.py"}
FAMILIES = {"default_run_seed_0": (0,), "dev_seeds_0-9": tuple(range(10))}
N_PER_SEED = 210
TOLERANCE = 1e-9


def _sub_baskets(scenario: Dict, store: Dict) -> List[List[Dict]]:
    ranges = [range(0, min(i["qty"], store[i["sku"]]["stock"]) + 1) for i in scenario["items"]]
    out = []
    for qtys in itertools.product(*ranges):
        lines = [{"sku": i["sku"], "qty": q} for i, q in zip(scenario["items"], qtys) if q > 0]
        if lines:
            out.append(lines)
    return out


def _offer_revenue(lines: List[Dict], scenario: Dict, store: Dict, policy: Dict) -> Optional[int]:
    listed = sum(store[l["sku"]]["price"] * l["qty"] for l in lines)
    floor = sum(harness.floor_price(store[l["sku"]], policy) * l["qty"] for l in lines)
    revenue = min(listed, math.floor(scenario["reservation"] * listed + 1))
    return revenue if revenue >= floor else None


def _bid_revenue(lines: List[Dict], scenario: Dict, store: Dict, policy: Dict) -> Optional[int]:
    pricer = buyers.Buyer(scenario, store, random.Random(0))          # pure pricing helper, no protocol use
    bid = pricer.priced(lines, scenario["reservation"])
    if harness.check_items(bid, store, policy):
        return None
    return sum(b["qty"] * b["unit_price"] for b in bid)


def ceiling(scenario: Dict, store: Dict, policy: Dict) -> Dict[str, object]:
    """The oracle upper bound for one official-buyer scenario (see the module docstring)."""
    sellable = [(store[i["sku"]], min(i["qty"], store[i["sku"]]["stock"])) for i in scenario["items"]]
    potential = sum(q * (r["price"] - r["cost"]) for r, q in sellable)          # as evaluate.py:46
    best: Tuple[int, Optional[List[Dict]], Optional[str]] = (0, None, None)
    for lines in _sub_baskets(scenario, store):
        cost = sum(store[l["sku"]]["cost"] * l["qty"] for l in lines)
        for channel, revenue in (("offer", _offer_revenue(lines, scenario, store, policy)),
                                 ("bid", _bid_revenue(lines, scenario, store, policy))):
            if revenue is not None and revenue - cost > best[0]:
                best = (revenue - cost, lines, channel)
    profit, lines, channel = best
    return {"value": profit / potential if potential > 0 else 0.0, "profit": profit, "basket": lines,
            "channel": channel, "opportunity": lines is not None and potential > 0}


def compare(results: Sequence[Dict], ceilings: Sequence[Dict]) -> Dict[str, object]:
    """Achieved evaluator rows against their ceilings. Gap terms are in score points (x100, per negotiation)."""
    n = len(results)
    rows = list(zip(results, ceilings))
    missed = [c["value"] for r, c in rows if c["opportunity"] and not r["deal"]]
    below = [c["value"] - r["value"] for r, c in rows if r["deal"]]
    penalties = [r["value"] - r["score"] for r, _ in rows]
    ceiling_score = 100 * statistics.mean(c["value"] for c in ceilings)
    achieved = 100 * statistics.mean(r["score"] for r in results)
    return {"n": n, "ceiling_score": ceiling_score, "achieved_score": achieved,
            "share_of_ceiling": achieved / ceiling_score if ceiling_score else 0.0,
            "gap_points": ceiling_score - achieved,
            "gap_missed_deals_points": 100 * sum(missed) / n, "missed_deals": len(missed),
            "gap_price_on_deals_points": 100 * sum(below) / n,
            "gap_penalties_points": 100 * sum(penalties) / n,
            "opportunities": sum(c["opportunity"] for c in ceilings),
            "evaluator_feasible": sum(bool(r["feasible"]) for r in results),
            "opportunity_but_not_evaluator_feasible": sum(1 for r, c in rows if c["opportunity"] and not r["feasible"]),
            "evaluator_feasible_but_no_opportunity": sum(1 for r, c in rows if r["feasible"] and not c["opportunity"]),
            "bound_violations": sum(1 for r, c in rows if r["value"] > c["value"] + TOLERANCE),
            "deals_at_ceiling": sum(1 for r, c in rows if r["deal"] and abs(c["value"] - r["value"]) <= TOLERANCE)}


def play(seller_path: Path, seeds: Sequence[int], n: int = N_PER_SEED) -> Tuple[List[Dict], List[Dict]]:
    """Evaluator rows and ceilings for the official buyers on ``seeds`` (the seller is played exactly as evaluate.py
    plays it; the ceilings are computed separately from the scenarios)."""
    store, policy = harness.load_store(), harness.load_policy()
    seller_cls = harness.load_class(str(seller_path), "Seller")
    results, ceilings = [], []
    for seed in seeds:
        scenarios = buyers.make_scenarios(store, policy, n, seed, OFFICIAL_BUYERS)
        played, _, _ = evaluate.run(seller_cls, scenarios, OFFICIAL_BUYERS, store, policy)
        results += played
        ceilings += [ceiling(sc, store, policy) for sc in scenarios]
    return results, ceilings


def evaluate_family(seller_path: Path, seeds: Sequence[int], n: int = N_PER_SEED) -> Dict[str, object]:
    results, ceilings = play(seller_path, seeds, n)
    report = {"overall": compare(results, ceilings), "by_buyer": {}}
    for name in OFFICIAL_BUYERS:
        idx = [k for k, r in enumerate(results) if r["buyer"] == name]
        report["by_buyer"][name] = compare([results[k] for k in idx], [ceilings[k] for k in idx])
    return report


def markdown(report: Dict[str, object]) -> str:
    keys = ("n", "ceiling_score", "achieved_score", "share_of_ceiling", "gap_points", "gap_missed_deals_points",
            "gap_price_on_deals_points", "gap_penalties_points", "missed_deals", "deals_at_ceiling", "opportunities",
            "evaluator_feasible", "opportunity_but_not_evaluator_feasible", "evaluator_feasible_but_no_opportunity",
            "bound_violations")
    lines = ["# Oracle ceiling (test-only diagnostic, official buyers)", "",
             "Generated by `python3 -m tests.benchmark.oracle`. An upper bound, not achievable performance.", ""]
    for family, sellers in report["families"].items():
        lines += [f"## {family}", "", "| metric | " + " | ".join(sellers) + " |", "|---|" + "---|" * len(sellers)]
        for key in keys:
            cells = [_fmt(s["overall"][key]) for s in sellers.values()]
            lines.append(f"| {key} | " + " | ".join(cells) + " |")
        lines += ["", "| buyer | " + " | ".join(f"{s} achieved / ceiling" for s in sellers) + " |",
                  "|---|" + "---|" * len(sellers)]
        for name in OFFICIAL_BUYERS:
            cells = [f"{s['by_buyer'][name]['achieved_score']:.2f} / {s['by_buyer'][name]['ceiling_score']:.2f}"
                     for s in sellers.values()]
            lines.append(f"| {name} | " + " | ".join(cells) + " |")
        lines.append("")
    return "\n".join(lines)


def _fmt(value: object) -> str:
    return f"{value:.4f}" if isinstance(value, float) else str(value)


def main() -> int:
    json_path, md_path = RESULTS_DIR / f"{STEM}.json", RESULTS_DIR / f"{STEM}.md"
    if json_path.exists() or md_path.exists():
        print(f"refusing to overwrite {json_path} / {md_path}", file=sys.stderr)
        return 2
    report = {"families": {family: {name: evaluate_family(path, seeds) for name, path in SELLERS.items()}
                           for family, seeds in FAMILIES.items()}}
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path.write_text(markdown(report), encoding="utf-8")
    print(md_path.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
