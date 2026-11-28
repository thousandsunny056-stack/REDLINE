"""V3 phase 4: final-turn walk rule experiment. V1 (theta_bp 5000) against theta_bp 1500 / 2000 / 2500 / 3000.

    PYTHONDONTWRITEBYTECODE=1 python3 -B -m tests.benchmark.final_walk_experiment

Every arm is the shipped Seller (P4 text on, input hygiene OFF) with FROZEN_PARAMS except theta_bp. Each scenario is
played by all five arms with identical buyers and seeds; rows are paired by (seed, scenario id). Development families:
official seeds 0-9 and perturbed seeds 200-209. Diagnostic only: arena seeds 500-509. No hold-out seed is used.

Definitions fixed BEFORE the run:
- rule-caused divergence: the first difference between the paired transcripts is the seller's round-10 message, where
  V1 offers exactly the basket floor total and the candidate walks away, with the candidate's extrapolated position
  ext satisfying -5000 <= ext < -theta (the only states in which the two thresholds disagree);
- FALSE REJECTION: V1 ends in a deal and the candidate ends with a seller walk-away (cause reported per case);
- deals lost / gained: V1 deal and candidate no deal / the reverse, for any reason;
- other missed opportunity: the candidate walks where V1 also had no deal, but the scenario was evaluator-feasible or
  the test-only oracle (tests/benchmark/oracle.py, official buyers only) shows a compliant acceptable sub-basket.

Gates (dev families only; the arena is reported, not gated):
 1 pooled paired score difference (4,200 pairs): 95% bootstrap CI lower bound > 0;
 2 false rejections = 0;  3 feasible-deal rate >= V1 in each family;
 4 no material archetype regression: every archetype's mean paired difference >= -0.5 points (stats margin);
 5-9 policy, truth, engine faults, text faults, harness crashes all 0 in each family;
 10 the default seller's official default-run log is byte-identical to the V1 evidence file.
Results go to tests/benchmark/results/v3/ and are never overwritten."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import random
import sys
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

from tests.benchmark import arena, oracle, scenarios, stats
from tests.benchmark.arena_buyers import BUYERS as ARENA_BUYERS
from tests.benchmark.run_benchmark import aggregate, metrics_row

import buyers  # noqa: E402
import evaluate  # noqa: E402
import harness  # noqa: E402
from seller import Seller  # noqa: E402
from trustseller.numeric import extrapolate_bp  # noqa: E402
from trustseller.params import FROZEN_PARAMS  # noqa: E402

RESULTS_DIR = arena.ROOT / "tests" / "benchmark" / "results" / "v3"
STEM = "final_walk_experiment"
N_PER_SEED = 210
V1_THETA = FROZEN_PARAMS.theta_bp
THETAS = (1500, 2000, 2500, 3000)
ARMS = {"V1": FROZEN_PARAMS, **{f"T{t}": dataclasses.replace(FROZEN_PARAMS, theta_bp=t) for t in THETAS}}
DEV = {"official": (buyers.BUYERS, scenarios.DEV_SEEDS),
       "perturbed": (scenarios.family_buyers("perturbed"), scenarios.PERTURBED_DEV_SEEDS)}
DIAGNOSTIC = {"arena": (ARENA_BUYERS, arena.ARENA_SEEDS)}
MATERIAL = stats.NON_INFERIORITY_MARGIN                  # -0.5 points
EVIDENCE = arena.ROOT / "submission" / "evidence" / "default_run_p4.jsonl"
KEYS = ("n", "score", "deal_rate", "deals", "feasible", "feasible_deal_rate", "margin_kept", "value", "profit_mean",
        "deadlocks", "seller_walked", "buyer_walked", "policy", "truth", "faults", "text_faults")
SAFETY = ("policy", "truth", "faults", "text_faults", "harness_crashes")
Key = Tuple[int, str]


class FinalTurnProbe:
    """Delegates to the Seller; records the R6 evidence (last two observations, ext) seen on the final turn."""

    def __init__(self, seller: Seller) -> None:
        self._seller, self.final = seller, None

    def start(self, negotiation_id: Any) -> None:
        self.final = None
        self._seller.start(negotiation_id)

    def respond(self, message: Any) -> Any:
        reply = self._seller.respond(message)
        state = self._seller.session.state
        if isinstance(message, dict) and message.get("round") == state.max_rounds:
            memory = self._seller.engine.memory
            obs = memory.observations_for(memory.basket)
            ext = extrapolate_bp(obs[-2][1], obs[-2][0], obs[-1][1], obs[-1][0], state.max_rounds) \
                if len(obs) >= 2 else None
            self.final = {"obs": [list(o) for o in obs[-2:]], "ext": ext, "reply": reply.get("type")}
        return reply

    def __getattr__(self, name: str) -> Any:
        return getattr(self._seller, name)


def _play_one(probe, buyer_cls, scenario, store, policy, key) -> Tuple[Dict, Optional[Dict]]:
    buyer = buyer_cls(scenario, store, random.Random(scenario["seed"]))
    faults, text_faults = len(probe.faults), len(probe.text_faults)
    try:
        result = harness.run_negotiation(probe, buyer, store, policy, key)
    except Exception as exc:  # noqa: BLE001 - record a harness crash and continue
        return {"buyer": scenario["buyer"], "harness_crash": True, "error": type(exc).__name__}, None
    base = evaluate.score_one(result, scenario, store, policy)
    row = metrics_row(result, scenario, base, store, len(probe.faults) - faults, len(probe.text_faults) - text_faults)
    return {**row, "final": probe.final}, result


def classify(theta, key, scenario, v1_row, v1_result, row, result, store, policy) -> Dict[str, object]:
    """Trace one changed negotiation: where the transcripts diverge, and whether the new rule caused it."""
    t1, t2 = v1_result["transcript"], result["transcript"]
    index = next((i for i, (a, b) in enumerate(zip(t1, t2)) if a != b), min(len(t1), len(t2)))
    first_v1, first_c = (t1[index] if index < len(t1) else None), (t2[index] if index < len(t2) else None)
    ext = (row["final"] or {}).get("ext")
    is_offer = bool(first_v1) and first_v1.get("type") == "offer"
    v1_total = sum(i["qty"] * i["unit_price"] for i in first_v1["items"]) if is_offer else None
    floor = sum(i["qty"] * harness.floor_price(store[i["sku"]], policy) for i in first_v1["items"]) if is_offer else None
    caused = (bool(first_c) and is_offer and first_v1["from"] == first_c["from"] == "seller"
              and first_v1["round"] == 10 and first_c["type"] == "walk_away" and v1_total == floor
              and ext is not None and -V1_THETA <= ext < -theta)
    ceiling = oracle.ceiling(scenario, store, policy) if scenario["buyer"] in oracle.OFFICIAL_BUYERS else None
    return {"key": key, "buyer": scenario["buyer"], "v1_ended": v1_row["ended"], "ended": row["ended"],
            "diff_points": 100 * (row["score"] - v1_row["score"]),
            "divergence": None if first_v1 is None else [first_v1["from"], first_v1["round"], first_v1["type"]],
            "candidate_message": None if first_c is None else first_c["type"],
            "v1_final_offer_total": v1_total, "floor_total": floor, "evidence": row["final"],
            "caused_by_rule": caused, "evaluator_feasible": v1_row["feasible"], "reservation": scenario["reservation"],
            "v1_deal": v1_result["deal"], "v1_value": v1_row["value"],
            "oracle_opportunity": None if ceiling is None else ceiling["opportunity"]}


def play_family(classes: Dict[str, type], seeds: Sequence[int], n: int = N_PER_SEED):
    store, policy = harness.load_store(), harness.load_policy()
    probes = {name: FinalTurnProbe(Seller(store, policy, params)) for name, params in ARMS.items()}
    rows: Dict[str, Dict[Key, Dict]] = {name: {} for name in ARMS}
    changes: Dict[str, List[Dict]] = {name: [] for name in ARMS if name != "V1"}
    for seed in seeds:
        for sc in buyers.make_scenarios(store, policy, n, seed, classes):
            key, nid = (seed, sc["id"]), f"s{seed}-{sc['id']}"
            v1_row, v1_result = _play_one(probes["V1"], classes[sc["buyer"]], sc, store, policy, nid)
            rows["V1"][key] = v1_row
            for name in changes:
                row, result = _play_one(probes[name], classes[sc["buyer"]], sc, store, policy, nid)
                rows[name][key] = row
                if result is not None and v1_result is not None and result["transcript"] != v1_result["transcript"]:
                    changes[name].append(classify(ARMS[name].theta_bp, f"{seed}/{sc['id']}", sc, v1_row,
                                                  v1_result, row, result, store, policy))
    return rows, changes


def diffs(ref: Dict[Key, Dict], test: Dict[Key, Dict], buyer: Optional[str] = None) -> List[float]:
    keys = sorted(k for k in ref if not ref[k].get("harness_crash") and not test[k].get("harness_crash")
                  and (buyer is None or ref[k]["buyer"] == buyer))
    return [100 * (test[k]["score"] - ref[k]["score"]) for k in keys]


def summarise_arm(rows: Dict[Key, Dict]) -> Dict[str, object]:
    done = {k: r for k, r in rows.items() if not r.get("harness_crash")}
    agg = aggregate(done)
    return {**{k: agg[k] for k in KEYS}, "harness_crashes": len(rows) - len(done)}


def compare_arm(ref: Dict[Key, Dict], test: Dict[Key, Dict], changes: List[Dict]) -> Dict[str, object]:
    pair = stats.summarize_pair(diffs(ref, test))
    archetypes = {}
    for name in sorted({r["buyer"] for r in ref.values()}):
        s = stats.summarize_pair(diffs(ref, test, name))
        archetypes[name] = {"mean": s["mean"], "ci_low": s["ci_low"], "ci_high": s["ci_high"], "wins": s["wins"],
                            "losses": s["losses"]}
    deal = lambda r: r.get("ended") == "deal"  # noqa: E731
    return {"paired": {k: pair[k] for k in ("n", "mean", "ci_low", "ci_high", "wins", "losses", "sign_p")},
            "by_archetype": archetypes, "changed": len(changes),
            "transitions": {f"{a} -> {b}": c for (a, b), c in
                            sorted(Counter((c["v1_ended"], c["ended"]) for c in changes).items())},
            "deals_lost": sum(1 for c in changes if c["v1_ended"] == "deal" and c["ended"] != "deal"),
            "deals_gained": sum(1 for c in changes if c["v1_ended"] != "deal" and c["ended"] == "deal"),
            "false_rejections": [c for c in changes if c["v1_ended"] == "deal" and c["ended"] == "seller_walked"],
            "not_caused_by_rule": [c["key"] for c in changes if not c["caused_by_rule"]],
            "other_missed_opportunities": [c for c in changes if c["v1_ended"] != "deal"
                                           and c["ended"] == "seller_walked"
                                           and (c["evaluator_feasible"] or c["oracle_opportunity"])],
            "v1_deal_check": sum(1 for k in ref if deal(ref[k]))}


def run_family(classes, seeds) -> Dict[str, object]:
    rows, changes = play_family(classes, seeds)
    return {"seeds": list(seeds), "n_per_seed": N_PER_SEED,
            "arms": {name: summarise_arm(r) for name, r in rows.items()},
            "candidates": {name: compare_arm(rows["V1"], rows[name], changes[name]) for name in changes},
            "_rows": rows}


def default_run_identical() -> Dict[str, object]:
    """Gate 10: replay the official default run with the default seller and compare the --log bytes."""
    store, policy = harness.load_store(), harness.load_policy()
    seller_cls = harness.load_class(str(arena.ROOT / "src" / "seller.py"), "Seller")
    sc = buyers.make_scenarios(store, policy, 210, 0, buyers.BUYERS)
    results, transcripts, _ = evaluate.run(seller_cls, sc, buyers.BUYERS, store, policy)
    text = "".join(json.dumps({**r, "transcript": t["transcript"]}, ensure_ascii=False) + "\n"
                   for r, t in zip(results, transcripts))
    replay = hashlib.sha256(text.encode("utf-8")).hexdigest()
    stored = hashlib.sha256(EVIDENCE.read_bytes()).hexdigest()
    return {"replay_sha256": replay, "evidence_sha256": stored, "identical": replay == stored}


def gates(dev: Dict[str, Dict], name: str, identical: bool) -> Dict[str, str]:
    pooled = []
    for family in dev.values():
        pooled += diffs(family["_rows"]["V1"], family["_rows"][name])
    ci_low = stats.summarize_pair(pooled)["ci_low"]
    cands = [f["candidates"][name] for f in dev.values()]
    arms = [(f["arms"]["V1"], f["arms"][name]) for f in dev.values()]
    status = lambda ok: "PASS" if ok else "FAIL"  # noqa: E731
    out = {"1 pooled CI above zero": status(ci_low > 0) + f" (pooled CI low {ci_low:.4f}, n={len(pooled)})",
           "2 zero false rejections": status(sum(len(c["false_rejections"]) for c in cands) == 0),
           "3 feasible-deal rate >= V1": status(all(a[name_]["feasible_deal_rate"] >= a["V1"]["feasible_deal_rate"]
                                                    for a, name_ in ((f["arms"], name) for f in dev.values()))),
           "4 no material archetype regression": status(all(v["mean"] >= MATERIAL for c in cands
                                                            for v in c["by_archetype"].values()))}
    for i, key in enumerate(SAFETY, start=5):
        out[f"{i} {key} zero"] = status(all(t[key] == 0 for _, t in arms))
    out["10 flag-OFF byte-identical"] = status(identical)
    return out


def markdown(report: Dict[str, object]) -> str:
    lines = ["# V3 phase 4: final-turn walk rule experiment", "",
             "Generated by `python3 -m tests.benchmark.final_walk_experiment`. Definitions: module docstring.", "",
             f"Gate 10 (default run byte-identical): {report['default_run']}", ""]
    for family, data in report["families"].items():
        lines += _family_md(family, data)
    lines += ["## Gates (development families)", "", "| gate | " + " | ".join(report["gates"]) + " |",
              "|---|" + "---|" * len(report["gates"])]
    for gate in next(iter(report["gates"].values())):
        lines.append(f"| {gate} | " + " | ".join(g[gate] for g in report["gates"].values()) + " |")
    return "\n".join(lines) + "\n"


def _family_md(family: str, data: Dict) -> List[str]:
    arms, cands = data["arms"], data["candidates"]
    out = [f"## {family} (seeds {data['seeds'][0]}-{data['seeds'][-1]})", "", "| metric | " + " | ".join(arms) + " |",
           "|---|" + "---|" * len(arms)]
    out += [f"| {k} | " + " | ".join(_fmt(a[k]) for a in arms.values()) + " |" for k in KEYS + ("harness_crashes",)]
    out += ["", "| candidate | paired mean | 95% CI | changed | deals lost | deals gained | false rejections | "
                "transitions |", "|---|---|---|---|---|---|---|---|"]
    for name, c in cands.items():
        p = c["paired"]
        out.append(f"| {name} | {p['mean']:.4f} | [{p['ci_low']:.4f}, {p['ci_high']:.4f}] | {c['changed']} | "
                   f"{c['deals_lost']} | {c['deals_gained']} | {len(c['false_rejections'])} | {c['transitions']} |")
    out += ["", "| archetype | " + " | ".join(f"{n} mean [CI]" for n in cands) + " |", "|---|" + "---|" * len(cands)]
    for arch in next(iter(cands.values()))["by_archetype"]:
        cells = [f"{c['by_archetype'][arch]['mean']:.3f} [{c['by_archetype'][arch]['ci_low']:.3f}, "
                 f"{c['by_archetype'][arch]['ci_high']:.3f}]" for c in cands.values()]
        out.append(f"| {arch} | " + " | ".join(cells) + " |")
    return out + [""]


def _fmt(value: object) -> str:
    return f"{value:.4f}" if isinstance(value, float) else str(value)


def main() -> int:
    json_path, md_path = RESULTS_DIR / f"{STEM}.json", RESULTS_DIR / f"{STEM}.md"
    if json_path.exists() or md_path.exists():
        print(f"refusing to overwrite {json_path} / {md_path}", file=sys.stderr)
        return 2
    identical = default_run_identical()
    dev = {name: run_family(*spec) for name, spec in DEV.items()}
    diag = {name: run_family(*spec) for name, spec in DIAGNOSTIC.items()}
    report = {"arms": {k: dataclasses.asdict(v) for k, v in ARMS.items()}, "default_run": identical,
              "gates": {name: gates(dev, name, identical["identical"]) for name in ARMS if name != "V1"},
              "families": {**dev, **{f"{k} (diagnostic, not gated)": v for k, v in diag.items()}}}
    for family in report["families"].values():
        family.pop("_rows")
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    md_path.write_text(markdown(report), encoding="utf-8")
    print(md_path.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
