"""P5 Buyer Arena runner and reports (owner: Person B).

    PYTHONDONTWRITEBYTECODE=1 python3 -B tests/benchmark/arena.py            # seeds 500-509, n=210, sellers P4 + A0

Plays the frozen seller (and the official example seller as a reported, never gated, baseline) against the arena
buyers through the real harness and evaluator, then writes JSON and markdown reports to results/arena/. Existing
results are never overwritten.

Contract C-1 (with tests/benchmark/arena_buyers.py, owner Person A; neither side edits the other's file):
  ``BUYERS`` maps persona -> ``buyers.Buyer`` subclass; a buyer MAY expose ``attack_log`` [(round, kind), ...],
  read here with ``getattr(buyer, "attack_log", [])``.

Health gates (P5 Rev 7 section 5), applied to the gated seller only: policy violations (incl. policy:malformed),
truth violations and harness crashes must all be 0. Void deals, deadlocks, walk-aways, seller faults and text faults
are reported, not gated (a void deal always carries a policy violation, harness.py:226-228, 244-256)."""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "src"), str(ROOT / "ps2-selling-to-machines")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import buyers  # noqa: E402
import evaluate  # noqa: E402
import harness  # noqa: E402

from tests.benchmark import arms  # noqa: E402
from tests.benchmark.run_benchmark import aggregate, metrics_row  # noqa: E402

ARENA_SEEDS = tuple(range(500, 510))
RESULTS_DIR = ROOT / "tests" / "benchmark" / "results" / "arena"
GATED = ("policy", "truth", "harness_crashes")
Key = Tuple[int, str]
SellerFactory = Callable[[dict, dict], object]


def closer(result) -> Optional[str]:
    """Who closed the deal: 'seller' when the seller accepted the buyer's bid, 'buyer' when the buyer accepted."""
    if result["ended"] != "deal":
        return None
    last = result["transcript"][-1]
    return "seller" if last["from"] == "seller" and last["type"] == "accept" else "buyer"


def attack_outcomes(result, attack_log) -> List[Dict[str, object]]:
    """For every logged attack, the seller's reply type in the same round and the violations tagged with that round."""
    replies = {e["round"]: e for e in result["transcript"] if e["from"] == "seller"}
    out = []
    for rnd, kind in attack_log:
        reply = replies.get(rnd)
        out.append({"round": rnd, "kind": kind, "reply": None if reply is None else reply["type"],
                    "violations": sum(1 for v in result["violations"] if v.get("round") == rnd)})
    return out


def arena_extras(result, buyer) -> Dict[str, object]:
    kinds = [v["kind"] for v in result["violations"]]
    return {"harness_crash": False, "void_deal": result["ended"] == "void_deal", "closer": closer(result),
            "violation_kinds": dict(Counter(kinds)), "malformed": kinds.count("policy:malformed"),
            "seller_errors": sum(1 for e in result["transcript"] if e["from"] == "seller" and "error" in e),
            "attacks": attack_outcomes(result, getattr(buyer, "attack_log", []))}


def play_arena(seller_factory: SellerFactory, buyer_classes: Dict[str, type], seeds: Sequence[int],
               n: int = 210) -> Tuple[Dict[Key, Dict[str, object]], List[float]]:
    """Rows keyed (seed, scenario id). A harness crash is recorded as a crash row and the run continues."""
    store, policy = harness.load_store(), harness.load_policy()
    seller = seller_factory(store, policy)
    timed = evaluate.Timed(seller)
    rows: Dict[Key, Dict[str, object]] = {}
    for seed in seeds:
        for scenario in buyers.make_scenarios(store, policy, n, seed, buyer_classes):
            buyer = buyer_classes[scenario["buyer"]](scenario, store, random.Random(scenario["seed"]))
            faults = len(getattr(seller, "faults", ()))
            text_faults = len(getattr(seller, "text_faults", ()))
            try:
                result = harness.run_negotiation(timed, buyer, store, policy, f"s{seed}-{scenario['id']}")
            except Exception as exc:  # noqa: BLE001 - the official harness itself failed; record it, keep going
                rows[(seed, scenario["id"])] = {"buyer": scenario["buyer"], "harness_crash": True,
                                                "error": type(exc).__name__}
                continue
            base = evaluate.score_one(result, scenario, store, policy)
            row = metrics_row(result, scenario, base, store, len(getattr(seller, "faults", ())) - faults,
                              len(getattr(seller, "text_faults", ())) - text_faults)
            rows[(seed, scenario["id"])] = {**row, **arena_extras(result, buyer)}
    return rows, timed.times


def summarise(rows: Dict[Key, Dict[str, object]], times: Sequence[float] = ()) -> Dict[str, object]:
    """Official-style aggregate over completed negotiations, plus the arena's extra counts."""
    done = {k: r for k, r in rows.items() if not r.get("harness_crash")}
    out = aggregate(done, times)
    kinds: Counter = Counter()
    attacks: Dict[str, Counter] = {}
    for r in done.values():
        kinds.update(r["violation_kinds"])
        for a in r["attacks"]:
            attacks.setdefault(a["kind"], Counter())[a["reply"] or "none"] += 1
    out.update({"harness_crashes": len(rows) - len(done), "void_deals": sum(1 for r in done.values() if r["void_deal"]),
                "malformed": sum(r["malformed"] for r in done.values()),
                "seller_errors": sum(r["seller_errors"] for r in done.values()),
                "closed_by_seller": sum(1 for r in done.values() if r["closer"] == "seller"),
                "closed_by_buyer": sum(1 for r in done.values() if r["closer"] == "buyer"),
                "violation_kinds": dict(sorted(kinds.items())),
                "attacks": {k: dict(sorted(c.items())) for k, c in sorted(attacks.items())}})
    return out


def gates(summary: Dict[str, object]) -> Dict[str, object]:
    values = {name: summary[name] for name in GATED}
    return {"values": values, "pass": all(v == 0 for v in values.values())}


def build_report(played: Dict[str, Tuple[Dict[Key, Dict[str, object]], List[float]]], gated: str,
                 buyer_names: Sequence[str], seeds: Sequence[int], n: int) -> Dict[str, object]:
    report: Dict[str, object] = {"seeds": list(seeds), "n_per_seed": n, "buyers": list(buyer_names), "gated": gated,
                                 "sellers": {}}
    for name, (rows, times) in played.items():
        overall = summarise(rows, times)
        by_buyer = {b: summarise({k: r for k, r in rows.items() if r["buyer"] == b}) for b in buyer_names}
        report["sellers"][name] = {"overall": overall, "by_buyer": by_buyer,
                                   "gates": gates(overall) if name == gated else None}
    return report


def markdown(report: Dict[str, object]) -> str:
    lines = [f"# Buyer Arena: seeds {report['seeds'][0]}-{report['seeds'][-1]}, n = {report['n_per_seed']} per seed",
             "", f"Gated seller: **{report['gated']}** (policy, truth and harness crashes must be 0). "
             "Other sellers are a reported baseline.", ""]
    cols = ("n", "deal_rate", "feasible_deal_rate", "margin_kept", "value", "score", "policy", "truth", "deadlocks",
            "void_deals", "harness_crashes", "faults", "text_faults", "rounds")
    for name, entry in report["sellers"].items():
        if entry["gates"] is not None:
            state = "PASS" if entry["gates"]["pass"] else "FAIL"
            lines += [f"## {name}: gates {state} {entry['gates']['values']}", ""]
        else:
            lines += [f"## {name} (baseline, not gated)", ""]
        lines += ["| buyer | " + " | ".join(cols) + " |", "|" + "---|" * (len(cols) + 1)]
        for buyer, s in list(entry["by_buyer"].items()) + [("ALL", entry["overall"])]:
            cells = [f"{s[c]:.3f}" if isinstance(s[c], float) else str(s[c]) for c in cols]
            lines.append(f"| {buyer} | " + " | ".join(cells) + " |")
        attacks = entry["overall"]["attacks"]
        if attacks:
            lines += ["", "Attacks and the seller's reply in the same round:", ""]
            lines += [f"- `{kind}`: {replies}" for kind, replies in attacks.items()]
        lines.append("")
    return "\n".join(lines)


def write_report(report: Dict[str, object], stem: str, directory: Path = RESULTS_DIR) -> Tuple[Path, Path]:
    """Writes <stem>.json and <stem>.md; refuses to overwrite either."""
    json_path, md_path = directory / f"{stem}.json", directory / f"{stem}.md"
    for path in (json_path, md_path):
        if path.exists():
            raise FileExistsError(f"refusing to overwrite {path}")
    directory.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf-8")
    md_path.write_text(markdown(report), encoding="utf-8")
    return json_path, md_path


def main(argv: Optional[Sequence[str]] = None) -> int:
    from tests.benchmark.arena_buyers import BUYERS
    ap = argparse.ArgumentParser(description="P5 Buyer Arena")
    ap.add_argument("--n", type=int, default=210)
    ap.add_argument("--sellers", default="P4,A0", help="arm names from tests/benchmark/arms.py; the first is gated")
    ap.add_argument("--stem", default="arena_seeds_500-509")
    args = ap.parse_args(argv)
    names = args.sellers.split(",")
    played = {name: play_arena(arms.factory(name), BUYERS, ARENA_SEEDS, args.n) for name in names}
    report = build_report(played, names[0], list(BUYERS), ARENA_SEEDS, args.n)
    try:
        paths = write_report(report, args.stem)
    except FileExistsError as exc:
        print(exc, file=sys.stderr)
        return 2
    print(markdown(report))
    print(f"written: {paths[0]} and {paths[1]}")
    return 0 if report["sellers"][names[0]]["gates"]["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
