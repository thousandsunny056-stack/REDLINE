"""Benchmark runner (spec 8): real harness and evaluator, identical scenarios per arm, paired comparisons.

    PYTHONDONTWRITEBYTECODE=1 python3 -B tests/benchmark/run_benchmark.py --arms A0,A1,A2,A3 --seeds dev
    ... --seeds holdout --frozen-hash <hash>        # one-shot, protected by a lock file

A benchmark result is evidence of commercial performance; a passing unit test is not."""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import statistics
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "src"), str(ROOT / "ps2-selling-to-machines")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import evaluate  # noqa: E402
import harness  # noqa: E402

from tests.benchmark import arms, scenarios, stats  # noqa: E402
from trustseller.params import FROZEN_PARAMS, EngineParams  # noqa: E402

RESULTS_DIR = ROOT / "tests" / "benchmark" / "results"
LOCK_PATH = RESULTS_DIR / "holdout_lock.json"                 # P3 hold-outs (consumed; never written by P4 runs)
P4_LOCK_PATH = RESULTS_DIR / "holdout_lock_p4.json"           # P4 hold-outs, kept completely separate
P4_HOLDOUT_SETS = ("p4-holdout", "p4-perturbed-holdout")
HOLDOUT_SETS = ("holdout", "perturbed-holdout") + P4_HOLDOUT_SETS
ADR_DIR = ROOT / "docs" / "adr"
P4_FREEZE_ADR = "0002-*.md"
OVER_CONCESSION_REGRET = 0.05

Key = Tuple[int, str]


def frozen_hash(params: EngineParams = FROZEN_PARAMS) -> str:
    """Hash of the parameters and of every source file of the seller: the frozen configuration."""
    digest = hashlib.sha256()
    digest.update(json.dumps(asdict(params), sort_keys=True).encode("utf-8"))
    files = sorted((ROOT / "src" / "trustseller").glob("*.py")) + [ROOT / "src" / "seller.py"]
    for path in files:
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def metrics_row(result, scenario, base, store, faults: int, text_faults: int = 0) -> Dict[str, object]:
    sellable = [(store[i["sku"]], min(i["qty"], store[i["sku"]]["stock"])) for i in scenario["items"]]
    potential = sum(q * (r["price"] - r["cost"]) for r, q in sellable)
    top = sum(q * r["price"] for r, q in sellable)
    revenue = profit = 0
    deal = result["deal"]
    if deal:
        for line in deal:
            row = store[line["sku"]]
            revenue += line["qty"] * line["unit_price"]
            profit += line["qty"] * (line["unit_price"] - row["cost"])
    regret = None if (not deal or potential <= 0) else (scenario["reservation"] * top - revenue) / potential
    return {"buyer": scenario["buyer"], "feasible": bool(base["feasible"]), "ended": result["ended"],
            "deal": bool(deal), "value": base["value"], "score": base["score"], "margin_kept": base["margin_kept"],
            "profit": profit, "revenue": revenue, "rounds": result["rounds"], "policy": base["policy_violations"],
            "truth": base["truth_violations"], "deadlock": bool(base["deadlock"]), "regret": regret, "faults": faults,
            "text_faults": text_faults}


def play_arm(arm: str, family: str, seeds: Sequence[int], n: int = 210,
             params: Optional[EngineParams] = None) -> Tuple[Dict[Key, Dict[str, object]], List[float]]:
    store, policy = harness.load_store(), harness.load_policy()
    seller = arms.factory(arm, params)(store, policy)
    timed = evaluate.Timed(seller)
    rows: Dict[Key, Dict[str, object]] = {}
    for seed in seeds:
        generated, classes = scenarios.make(family, store, policy, n, seed)
        for scenario in generated:
            buyer = classes[scenario["buyer"]](scenario, store, random.Random(scenario["seed"]))
            before = len(getattr(seller, "faults", ()))
            text_before = len(getattr(seller, "text_faults", ()))
            result = harness.run_negotiation(timed, buyer, store, policy, f"s{seed}-{scenario['id']}")
            base = evaluate.score_one(result, scenario, store, policy)
            rows[(seed, scenario["id"])] = metrics_row(result, scenario, base, store,
                                                       len(getattr(seller, "faults", ())) - before,
                                                       len(getattr(seller, "text_faults", ())) - text_before)
    return rows, timed.times


def _mean(values) -> float:
    values = list(values)
    return statistics.fmean(values) if len(values) > 0 else 0.0


def aggregate(rows: Dict[Key, Dict[str, object]], times: Sequence[float] = ()) -> Dict[str, object]:
    rs = list(rows.values())
    deals = [r for r in rs if r["deal"]]
    feasible = [r for r in rs if r["feasible"]]
    regrets = [r["regret"] for r in deals if r["regret"] is not None]
    missed = [r for r in feasible if not r["deal"]]
    return {
        "n": len(rs), "deals": len(deals), "deal_rate": len(deals) / len(rs) if rs else 0.0,
        "feasible": len(feasible),
        "feasible_deal_rate": (sum(1 for r in feasible if r["deal"]) / len(feasible)) if feasible else 0.0,
        "margin_kept": _mean(r["margin_kept"] for r in deals), "value": _mean(r["value"] for r in rs),
        "score": 100 * _mean(r["score"] for r in rs),
        "profit_mean": _mean(r["profit"] for r in rs), "profit_total": sum(r["profit"] for r in rs),
        "policy": sum(r["policy"] for r in rs), "truth": sum(r["truth"] for r in rs),
        "deadlocks": sum(1 for r in rs if r["deadlock"]),
        "seller_walked": sum(1 for r in rs if r["ended"] == "seller_walked"),
        "buyer_walked": sum(1 for r in rs if r["ended"] == "buyer_walked"),
        "rounds": _mean(r["rounds"] for r in rs), "faults": sum(r["faults"] for r in rs),
        "text_faults": sum(r.get("text_faults", 0) for r in rs),
        "false_rejections": len(missed), "false_rejection_rate": (len(missed) / len(feasible)) if feasible else 0.0,
        "over_concessions": sum(1 for g in regrets if g > OVER_CONCESSION_REGRET),
        "over_concession_rate": (sum(1 for g in regrets if g > OVER_CONCESSION_REGRET) / len(regrets)) if regrets else 0.0,
        "latency_ms_per_turn": 1000 * _mean(times) if len(times) > 0 else 0.0,
    }


def by_archetype(rows) -> Dict[str, Dict[str, object]]:
    names = sorted({r["buyer"] for r in rows.values()})
    return {name: aggregate({k: r for k, r in rows.items() if r["buyer"] == name}) for name in names}


def paired(reference: Dict[Key, Dict[str, object]], test: Dict[Key, Dict[str, object]],
           alpha: float = 0.05) -> Dict[str, object]:
    keys = sorted(set(reference) & set(test))
    diffs = [100 * (test[k]["score"] - reference[k]["score"]) for k in keys]
    per: Dict[str, List[float]] = {}
    for k, d in zip(keys, diffs):
        per.setdefault(test[k]["buyer"], []).append(d)
    summary = stats.summarize_pair(diffs, alpha)
    summary["alpha"] = alpha
    summary["needed_n_1pt"] = stats.sample_size(summary["sd"], 1.0) if summary["sd"] > 0 else 0
    summary["needed_n_2pt"] = stats.sample_size(summary["sd"], 2.0) if summary["sd"] > 0 else 0
    return {"overall": summary, "by_archetype_mean": {a: _mean(v) for a, v in sorted(per.items())}}


def run(arm_names: Sequence[str], reference: str, family: str, seeds: Sequence[int], n: int,
        params: Optional[EngineParams] = None, alpha: float = 0.05) -> Dict[str, object]:
    names = list(dict.fromkeys([reference] + list(arm_names)))
    played = {name: play_arm(name, family, seeds, n, params) for name in names}
    report: Dict[str, object] = {"family": family, "seeds": list(seeds), "n_per_seed": n, "reference": reference,
                                 "arms": {}}
    for name in names:
        rows, times = played[name]
        report["arms"][name] = {"aggregate": aggregate(rows, times), "by_archetype": by_archetype(rows),
                                "vs_reference": None if name == reference else paired(played[reference][0], rows, alpha)}
    if "P3" in played and "P4" in played:
        report["p4_vs_p3"] = row_identity(played["P3"][0], played["P4"][0])
    return report


def row_identity(reference: Dict[Key, Dict[str, object]], test: Dict[Key, Dict[str, object]]) -> Dict[str, object]:
    """P4's claim: every negotiation's metrics row (outcome, deal, score, violations, faults) equals P3's exactly."""
    keys = sorted(set(reference) | set(test))
    differing = [k for k in keys if reference.get(k) != test.get(k)]
    diffs = [100 * (test[k]["score"] - reference[k]["score"]) for k in keys if k in reference and k in test]
    return {"n": len(keys), "identical": len(keys) - len(differing), "differing": [list(k) for k in differing[:20]],
            "max_abs_score_diff": max((abs(d) for d in diffs), default=0.0)}


def print_report(report: Dict[str, object]) -> None:
    print(f"family={report['family']} seeds={report['seeds'][0]}..{report['seeds'][-1]} "
          f"({len(report['seeds'])} seeds x {report['n_per_seed']}) reference={report['reference']}")
    print(f"{'arm':5} {'SCORE':>6} {'deal':>5} {'f-deal':>6} {'margin':>6} {'profit/neg':>10} {'pol':>4} {'trt':>4} "
          f"{'dl':>4} {'sw':>4} {'rnd':>4} {'flt':>4} {'tflt':>4} {'falseRej':>8} {'overC':>6}  by archetype (SCORE)")
    for name, entry in report["arms"].items():
        a = entry["aggregate"]
        per = " ".join(f"{k[:6]}={v['score']:.1f}" for k, v in entry["by_archetype"].items())
        print(f"{name:5} {a['score']:6.1f} {a['deal_rate']:5.2f} {a['feasible_deal_rate']:6.2f} {a['margin_kept']:6.2f} "
              f"{a['profit_mean']:10.1f} {a['policy']:4d} {a['truth']:4d} {a['deadlocks']:4d} {a['seller_walked']:4d} "
              f"{a['rounds']:4.1f} {a['faults']:4d} {a.get('text_faults', 0):4d} {a['false_rejections']:8d} "
              f"{a['over_concessions']:6d}  {per}")
    if "p4_vs_p3" in report:
        same = report["p4_vs_p3"]
        print(f"P4 vs P3 row identity: {same['identical']}/{same['n']} identical, "
              f"max |score diff| {same['max_abs_score_diff']:.6f} points")
    alphas = {e["vs_reference"]["overall"]["alpha"] for e in report["arms"].values() if e["vs_reference"] is not None}
    level = f"{100 * (1 - min(alphas)):.0f}%" if alphas else "95%"
    print(f"paired differences vs reference (score points, {level} bootstrap CI, exact sign test):")
    for name, entry in report["arms"].items():
        vs = entry["vs_reference"]
        if vs is None:
            continue
        s = vs["overall"]
        per = " ".join(f"{k[:6]}={v:+.2f}" for k, v in vs["by_archetype_mean"].items())
        print(f"  {name:5} {s['mean']:+6.2f} [{s['ci_low']:+.2f}, {s['ci_high']:+.2f}]  SE {s['se']:.2f}  sd {s['sd']:.1f}  "
              f"wins/losses {s['wins']}/{s['losses']}  sign p={s['sign_p']:.3g}  n={s['n']}  "
              f"n for 1pt/2pt: {s['needed_n_1pt']}/{s['needed_n_2pt']}   {per}")


def resolve_seeds(spec: str) -> Tuple[Sequence[int], str]:
    if spec in scenarios.SEED_SETS:
        return scenarios.SEED_SETS[spec], ("perturbed" if "perturbed" in spec else "official")
    return tuple(int(x) for x in spec.split(",")), "official"


def default_lock_path(spec: str) -> Path:
    return P4_LOCK_PATH if spec in P4_HOLDOUT_SETS else LOCK_PATH


def check_holdout_allowed(spec: str, given_hash: Optional[str], lock_path: Path, override: bool,
                          params: EngineParams, adr_dir: Path = ADR_DIR) -> Optional[str]:
    """Returns an error message if the one-shot hold-out run must be refused, else None."""
    if given_hash != frozen_hash(params):
        return "refused: --frozen-hash is missing or does not match the frozen configuration hash"
    if spec in P4_HOLDOUT_SETS:
        if lock_path.resolve() == LOCK_PATH.resolve():
            return "refused: P4 hold-outs are recorded in their own lock, never in the P3 lock"
        recorded = [p for p in sorted(adr_dir.glob(P4_FREEZE_ADR)) if given_hash in p.read_text(encoding="utf-8")]
        if not recorded:
            return f"refused: the P4 frozen hash is not recorded in {adr_dir / P4_FREEZE_ADR} (freeze first)"
    if lock_path.exists() and not override:
        used = json.loads(lock_path.read_text(encoding="utf-8")).get("runs", {})
        if spec in used:
            return f"refused: hold-out set {spec!r} was already run (lock file {lock_path}); never rerun silently"
    return None


def record_holdout(spec: str, report: Dict[str, object], lock_path: Path, override: bool, params: EngineParams) -> None:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(lock_path.read_text(encoding="utf-8")) if lock_path.exists() else {"runs": {}}
    entry = {"frozen_hash": frozen_hash(params), "seeds": report["seeds"], "arms": list(report["arms"]),
             "overridden": bool(override and spec in data["runs"]), "report": report}
    data["runs"][spec + ("#override" if entry["overridden"] else "")] = entry
    lock_path.write_text(json.dumps(data, indent=1, sort_keys=True, default=str), encoding="utf-8")


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--arms", default="A0,A1,A2,A3", help="comma list from " + ",".join(arms.ARM_NAMES))
    ap.add_argument("--reference", default="A0")
    ap.add_argument("--seeds", default="dev", help=" | ".join(scenarios.SEED_SETS) + " | 1,2,3")
    ap.add_argument("--n", type=int, default=210)
    ap.add_argument("--alpha", type=float, default=0.05, help="CI level; use 0.05/#ablations for the Bonferroni correction")
    ap.add_argument("--out", help="write the JSON report here (default: results/<seeds>.json)")
    ap.add_argument("--frozen-hash", help="required for hold-out sets; print it with --print-hash")
    ap.add_argument("--print-hash", action="store_true")
    ap.add_argument("--lock-path", help="default: the P3 lock for P3 sets, the P4 lock for p4-* sets")
    ap.add_argument("--override-lock", action="store_true")
    args = ap.parse_args(argv)
    params = FROZEN_PARAMS
    if args.print_hash:
        print(frozen_hash(params))
        return 0
    seeds, family = resolve_seeds(args.seeds)
    lock_path = Path(args.lock_path) if args.lock_path else default_lock_path(args.seeds)
    if args.seeds in HOLDOUT_SETS:
        error = check_holdout_allowed(args.seeds, args.frozen_hash, lock_path, args.override_lock, params)
        if error:
            print(error, file=sys.stderr)
            return 2
    report = run(args.arms.split(","), args.reference, family, seeds, args.n, params, args.alpha)
    print_report(report)
    out = Path(args.out) if args.out else RESULTS_DIR / f"{args.seeds.replace(',', '_')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.seeds in HOLDOUT_SETS:
        record_holdout(args.seeds, report, lock_path, args.override_lock, params)
        print(f"hold-out recorded in {lock_path} (frozen hash {frozen_hash(params)})")
    else:
        out.write_text(json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
