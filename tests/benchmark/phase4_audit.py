"""Phase 4 audit (test-only analysis). Replays the ORIGINAL phase 4 experiment exactly (same arms, families, seeds,
scenarios and negotiation ids as tests/benchmark/final_walk_experiment.py) and checks it, without rewriting it.

    PYTHONDONTWRITEBYTECODE=1 python3 -B -m tests.benchmark.phase4_audit

It reports, per development family and arm:
- pairing integrity: identical keys and negotiation ids, no duplicates, scenario dicts unchanged by every arm;
- reproduction of the saved final_walk_experiment.json aggregates;
- the evaluator's OWN summary (evaluate.summarise over evaluate.score_one rows): the authority for feasible-deal rate;
- raw outcome counts: feasible / infeasible scenarios, deals inside and outside the feasible set, walks, deadlocks,
  void deals, lost V1 deals (any reason) and strict false rejections (lost deal + seller walk + caused by the rule);
- a case table for every lost V1 deal, with the final-turn decision values and buyer-message validity;
- the separation of the rule's evidence (ext) by V1 outcome, over every rule-divergent negotiation;
- the 13 phase 3 missed opportunities (V1, official dev), case by case.
Definitions are the ones fixed in final_walk_experiment.py before the original run; nothing is redefined here.
Results: tests/benchmark/results/v3/phase4_audit.{json,md}; never overwritten."""
from __future__ import annotations

import copy
import json
import random
import sys
from collections import defaultdict
from typing import Any, Dict, List, Sequence, Tuple

from tests.benchmark import final_walk_experiment as fwe
from tests.benchmark import oracle

import buyers  # noqa: E402
import evaluate  # noqa: E402
import harness  # noqa: E402
from seller import Seller  # noqa: E402
from trustseller.messages import parse_buyer_message  # noqa: E402

RESULTS_DIR = fwe.RESULTS_DIR
STEM = "phase4_audit"
SAVED = RESULTS_DIR / "final_walk_experiment.json"
COMPARED = ("n", "score", "deals", "feasible", "feasible_deal_rate", "deadlocks", "seller_walked", "buyer_walked")
Key = Tuple[int, str]


def message_problems(message: Dict[str, Any], store: Dict) -> List[str]:
    """Protocol problems in one logged buyer message (structure per harness.py:8-19 and P2's parser)."""
    raw = {k: v for k, v in message.items() if k not in ("from", "violations")}
    problems = list(parse_buyer_message(raw).anomalies)
    if raw.get("type") not in ("request", "counter"):
        return problems
    items = raw.get("items")
    if not isinstance(items, list) or not items:
        return problems + ["no items"]
    for it in items:
        if not isinstance(it, dict):
            problems.append("item is not an object")
            continue
        sku, qty, price = it.get("sku"), it.get("qty"), it.get("unit_price")
        if sku not in store:
            problems.append(f"unknown sku {sku!r}")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
            problems.append(f"bad qty {qty!r}")
        elif sku in store and qty > store[sku]["stock"]:
            problems.append(f"qty {qty} above stock {store[sku]['stock']} (structurally valid)")
        if "unit_price" in it and (isinstance(price, bool) or not isinstance(price, (int, float)) or price <= 0):
            problems.append(f"bad unit_price {price!r}")
    return problems


def play_audited(classes: Dict[str, type], seeds: Sequence[int]):
    """Every arm on every scenario with pairing checks; keeps evaluator rows, and transcripts of lost V1 deals."""
    store, policy = harness.load_store(), harness.load_policy()
    probes = {name: fwe.FinalTurnProbe(Seller(store, policy, params)) for name, params in fwe.ARMS.items()}
    rows: Dict[str, Dict[Key, Dict]] = {name: {} for name in fwe.ARMS}
    base: Dict[str, List[Dict]] = {name: [] for name in fwe.ARMS}
    kept: Dict[Key, Dict[str, Any]] = {}
    integrity = {"negotiations": 0, "duplicate_keys": 0, "scenario_mutated": 0, "nid_mismatch": 0}
    for seed in seeds:
        for sc in buyers.make_scenarios(store, policy, fwe.N_PER_SEED, seed, classes):
            key, nid, frozen = (seed, sc["id"]), f"s{seed}-{sc['id']}", copy.deepcopy(sc)
            integrity["duplicate_keys"] += int(key in rows["V1"])
            integrity["negotiations"] += 1
            results = {}
            for name, probe in probes.items():
                row, result = fwe._play_one(probe, classes[sc["buyer"]], sc, store, policy, nid)
                integrity["scenario_mutated"] += int(sc != frozen)
                integrity["nid_mismatch"] += int(result is not None and result["id"] != nid)
                rows[name][key], results[name] = row, result
                if result is not None:
                    base[name].append(evaluate.score_one(result, sc, store, policy))
            lost = results["V1"]["ended"] == "deal" and any(r is not None and r["ended"] != "deal"
                                                             for r in results.values())
            if lost:
                kept[key] = {"scenario": sc, "results": results,
                             "finals": {name: rows[name][key]["final"] for name in fwe.ARMS}}
    integrity["keys_identical_across_arms"] = all(set(r) == set(rows["V1"]) for r in rows.values())
    return rows, base, kept, integrity


def _case(family: str, key: Key, name: str, entry: Dict, store: Dict, policy: Dict,
          classes: Dict) -> Dict[str, object]:
    sc, v1, res = entry["scenario"], entry["results"]["V1"], entry["results"][name]
    theta, final = fwe.ARMS[name].theta_bp, entry["finals"][name] or {}
    t1, t2 = v1["transcript"], res["transcript"]
    index = next(i for i, (a, b) in enumerate(zip(t1, t2)) if a != b)
    v1_msg, cand_msg = t1[index], t2[index]
    lines = v1_msg.get("items") or []
    listed = sum(store[i["sku"]]["price"] * i["qty"] for i in lines)
    total = sum(i["unit_price"] * i["qty"] for i in lines)
    floor = sum(harness.floor_price(store[i["sku"]], policy) * i["qty"] for i in lines)
    ratio10 = classes[sc["buyer"]](sc, store, random.Random(0)).ratio(10)    # test-only: buyer's private ratio
    buyer_r10 = [m for m in t1 if m["from"] == "buyer" and m["round"] == 10]
    buyer_r11 = [m for m in t1 if m["from"] == "buyer" and m["round"] == 11]
    ext = final.get("ext")
    caused = (v1_msg["from"] == cand_msg["from"] == "seller" and v1_msg["round"] == 10 and v1_msg["type"] == "offer"
              and cand_msg["type"] == "walk_away" and total == floor and ext is not None
              and -fwe.V1_THETA <= ext < -theta)
    problems = [(m["round"], p) for m in t1[:index] if m["from"] == "buyer" for p in message_problems(m, store)]
    return {"family": family, "seed": key[0], "negotiation": key[1], "buyer": sc["buyer"], "arm": name,
            "theta_bp": theta, "v1_outcome": v1["ended"], "candidate_outcome": res["ended"],
            "divergence": {"from": v1_msg["from"], "round": v1_msg["round"], "v1": v1_msg["type"],
                           "candidate": cand_msg["type"]},
            "v1_final_offer": [{"sku": i["sku"], "qty": i["qty"], "unit_price": i["unit_price"],
                                "unit_floor": harness.floor_price(store[i["sku"]], policy)} for i in lines],
            "v1_final_total": total, "floor_total": floor, "list_total": listed,
            "candidate_final_offer": cand_msg.get("items"),
            "latest_buyer_bid": buyer_r10[0].get("items") if buyer_r10 else None,
            "observations": final.get("obs"), "ext": ext,
            "comparison": f"candidate: ext {ext} < -{theta} -> walk; V1: ext {ext} >= -{fwe.V1_THETA} -> floor offer",
            "v1_offer_policy_violations": [v["kind"] for v in harness.check_items(lines, store, policy)],
            "buyer_round11_message": buyer_r11[0]["type"] if buyer_r11 else None,
            "buyer_accept_rule": {"ratio10": round(ratio10, 6), "limit": round(ratio10 * listed + 1, 2),
                                  "offer_total": total, "accepts": total <= ratio10 * listed + 1},
            "reservation": sc["reservation"],
            "evaluator_feasible": evaluate.score_one(v1, sc, store, policy)["feasible"],
            "buyer_message_problems_before_divergence": problems, "caused_by_rule": caused}


def cases_for(family: str, kept: Dict, classes: Dict) -> List[Dict[str, object]]:
    store, policy = harness.load_store(), harness.load_policy()
    out = []
    for key, entry in sorted(kept.items()):
        for name in fwe.ARMS:
            res = entry["results"][name]
            if name != "V1" and res is not None and res["ended"] != "deal":
                out.append(_case(family, key, name, entry, store, policy, classes))
    return out


def counts(name: str, rows: Dict, base: List[Dict], v1_rows: Dict, cases: List[Dict]) -> Dict[str, object]:
    feasible = [r for r in base if r["feasible"]]
    lost = sorted(k for k in v1_rows if v1_rows[k]["ended"] == "deal" and rows[k]["ended"] != "deal")
    strict = [c for c in cases if c["arm"] == name and c["candidate_outcome"] == "seller_walked" and c["caused_by_rule"]]
    summary = evaluate.summarise(base)
    deals_in = sum(1 for r in feasible if r["deal"])
    return {"total": len(base), "evaluator_feasible": len(feasible), "evaluator_infeasible": len(base) - len(feasible),
            "deals": sum(1 for r in base if r["deal"]), "deals_in_feasible": deals_in,
            "deals_in_infeasible": sum(1 for r in base if r["deal"] and not r["feasible"]),
            "feasible_deal_rate": deals_in / len(feasible) if feasible else None,
            "evaluator_summarise_feasible_deal_rate": summary["feasible_deal_rate"],
            "evaluator_summarise_score": summary["score"],
            "seller_walked": sum(1 for r in base if r["ended"] == "seller_walked"),
            "buyer_walked": sum(1 for r in base if r["ended"] == "buyer_walked"),
            "deadlocks": sum(1 for r in base if r["ended"] == "deadlock"),
            "void_deals": sum(1 for r in base if r["ended"] == "void_deal"),
            "lost_v1_deals": len(lost), "false_rejections_strict": len(strict),
            "lost_keys": [f"{s}/{i}" for s, i in lost]}


def separation(rows: Dict[str, Dict[Key, Dict]]) -> Dict[str, Dict[str, object]]:
    """ext of every negotiation where V1 offered the floor at round 10 and T1500 walked (T1500's walk states are a
    superset of every other candidate's), grouped by V1's outcome."""
    groups: Dict[str, List[int]] = defaultdict(list)
    for key, v1 in rows["V1"].items():
        cand = rows["T1500"][key]
        if (v1.get("final") or {}).get("reply") == "offer" and (cand.get("final") or {}).get("reply") == "walk_away":
            groups[v1["ended"]].append(cand["final"]["ext"])
    return {k: {"n": len(v), "min": min(v), "max": max(v), "sorted": sorted(v)} for k, v in sorted(groups.items())}


def missed_opportunities() -> List[Dict[str, object]]:
    """Phase 3's V1 missed opportunities on official dev seeds 0-9 (oracle opportunity, no deal), case by case."""
    store, policy = harness.load_store(), harness.load_policy()
    seller_cls = harness.load_class(str(oracle.SELLERS["V1"]), "Seller")
    out = []
    for seed in range(10):
        scs = buyers.make_scenarios(store, policy, fwe.N_PER_SEED, seed, buyers.BUYERS)
        played, _, _ = evaluate.run(seller_cls, scs, buyers.BUYERS, store, policy)
        for sc, row in zip(scs, played):
            c = oracle.ceiling(sc, store, policy)
            if not c["opportunity"] or row["deal"]:
                continue
            sellable = [{"sku": i["sku"], "qty": min(i["qty"], store[i["sku"]]["stock"])} for i in sc["items"]]
            sellable = [s for s in sellable if s["qty"] > 0]
            listed = sum(store[s["sku"]]["price"] * s["qty"] for s in sellable)
            floor = sum(harness.floor_price(store[s["sku"]], policy) * s["qty"] for s in sellable)
            out.append({"key": f"{seed}/{sc['id']}", "buyer": sc["buyer"], "ended": row["ended"],
                        "evaluator_feasible": row["feasible"], "requested": sc["items"], "sellable": sellable,
                        "full_basket_floor_ratio": round(floor / listed, 4), "reservation": sc["reservation"],
                        "stubborn": sc["stubborn"], "oracle_basket": c["basket"], "oracle_channel": c["channel"],
                        "oracle_value": round(c["value"], 4), "oracle_basket_smaller": c["basket"] != sellable})
    return out


def audit_family(family: str, classes: Dict[str, type], seeds: Sequence[int], saved: Dict) -> Dict[str, object]:
    rows, base, kept, integrity = play_audited(classes, seeds)
    cases = cases_for(family, kept, classes)
    saved_arms = saved["families"][family]["arms"]
    reproduced = {name: {k: [saved_arms[name][k], fwe.summarise_arm(rows[name])[k]] for k in COMPARED}
                  for name in fwe.ARMS}
    return {"integrity": integrity, "reproduced_vs_saved": reproduced,
            "reproduction_exact": all(a == b for arm in reproduced.values() for a, b in arm.values()),
            "counts": {name: counts(name, rows[name], base[name], rows["V1"], cases) for name in fwe.ARMS},
            "cases": cases, "separation_T1500": separation(rows)}


def markdown(report: Dict[str, object]) -> str:
    lines = ["# Phase 4 audit", "", "Generated by `python3 -m tests.benchmark.phase4_audit`.", ""]
    for family, data in report["families"].items():
        lines += [f"## {family}", "", f"Integrity: {data['integrity']}; reproduction of saved results exact: "
                                      f"{data['reproduction_exact']}", ""]
        arms = data["counts"]
        keys = [k for k in next(iter(arms.values())) if k != "lost_keys"]
        lines += ["| count | " + " | ".join(arms) + " |", "|---|" + "---|" * len(arms)]
        lines += [f"| {k} | " + " | ".join(_fmt(a[k]) for a in arms.values()) + " |" for k in keys]
        lines += ["", "| arm | scenario | buyer | V1 final total = floor | ext | buyer ratio(10) limit | accepts | "
                      "round 11 | feasible | message problems | caused |", "|---|" * 11 + ""]
        lines[-1] = "|---|---|---|---|---|---|---|---|---|---|---|"
        for c in data["cases"]:
            lines.append(f"| {c['arm']} | {c['seed']}/{c['negotiation']} | {c['buyer']} | {c['v1_final_total']} = "
                         f"{c['floor_total']} | {c['ext']} | {c['buyer_accept_rule']['limit']} | "
                         f"{c['buyer_accept_rule']['accepts']} | {c['buyer_round11_message']} | "
                         f"{c['evaluator_feasible']} | {len(c['buyer_message_problems_before_divergence'])} | "
                         f"{c['caused_by_rule']} |")
        lines += ["", "Separation (T1500 walk states, ext by V1 outcome):", ""]
        lines += [f"- {k}: n={v['n']}, min={v['min']}, max={v['max']}" for k, v in data["separation_T1500"].items()]
        lines.append("")
    lines += ["## Phase 3 missed opportunities (V1, official dev)", "",
              "| key | buyer | ended | evaluator feasible | full-basket floor ratio | reservation | oracle basket "
              "| channel | smaller basket |", "|---|---|---|---|---|---|---|---|---|"]
    for m in report["missed_opportunities"]:
        lines.append(f"| {m['key']} | {m['buyer']} | {m['ended']} | {m['evaluator_feasible']} | "
                     f"{m['full_basket_floor_ratio']} | {m['reservation']} | {m['oracle_basket']} | "
                     f"{m['oracle_channel']} | {m['oracle_basket_smaller']} |")
    return "\n".join(lines) + "\n"


def _fmt(value: object) -> str:
    return f"{value:.4f}" if isinstance(value, float) else str(value)


def main() -> int:
    json_path, md_path = RESULTS_DIR / f"{STEM}.json", RESULTS_DIR / f"{STEM}.md"
    if json_path.exists() or md_path.exists():
        print(f"refusing to overwrite {json_path} / {md_path}", file=sys.stderr)
        return 2
    saved = json.loads(SAVED.read_text(encoding="utf-8"))
    report = {"source": str(SAVED.name),
              "families": {family: audit_family(family, *spec, saved) for family, spec in fwe.DEV.items()},
              "missed_opportunities": missed_opportunities()}
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    md_path.write_text(markdown(report), encoding="utf-8")
    print(md_path.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
