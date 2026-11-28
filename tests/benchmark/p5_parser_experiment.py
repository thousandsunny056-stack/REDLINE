"""V3 phase 5 diagnostic benchmark: three arms x three families, kept separate.

    PYTHONDONTWRITEBYTECODE=1 python3 -B -m tests.benchmark.p5_parser_experiment

Arms (own subprocess each; see p5_differential.load_arm): A true V1 (git archive 21d2f2d), B current source with
tolerant_parsing OFF, C current source with tolerant_parsing ON (input_hygiene OFF everywhere).
Families: official dev seeds 0-9 and perturbed dev seeds 200-209 (valid input), and the MessyBuyer DIAGNOSTIC family
(Category A cases only, new seeds 600-609). No hold-out seed; nothing is tuned on these results.

Instrumentation is test-only and never changes behaviour: instance-level wrappers around the session's
``accept_buyer_bid`` and the engine's ``_propose_total`` detect R3 exactly as engine.py:151-155 takes it (an accept
refused as INVALID_BID followed, in the same turn, by a proposal with an all-priced bid at or above the floor).
Every evaluator violation is attached to a seller turn (harness.py:243-260), so it is counted as seller-originated;
the buyer's malformations are counted separately by a kit-only message check.
Results: tests/benchmark/results/v3/p5/parser_experiment.{json,md}; never overwritten."""
from __future__ import annotations

import json
import math
import os
import statistics
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = ROOT / "tests" / "benchmark" / "results" / "v3" / "p5"
STEM = "parser_experiment"
MESSY_SEEDS = tuple(range(600, 610))
N_PER_SEED = 210
BUYER_TYPES = ("request", "counter", "accept", "walk_away")


def message_malformed(message: Any, store: Dict, malformed_qty) -> bool:
    """A kit-only structural check of one buyer message against harness.py:3-19 and check_items :60-79."""
    if not isinstance(message, dict) or message.get("type") not in BUYER_TYPES:
        return True
    if "text" in message and not isinstance(message["text"], str):
        return True
    if message["type"] not in ("request", "counter"):
        return False
    items = message.get("items")
    if not isinstance(items, list) or not items:
        return True
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("sku"), str) or it["sku"] not in store:
            return True
        if malformed_qty(it.get("qty")):
            return True
        if "unit_price" in it:
            p = it["unit_price"]
            if isinstance(p, bool) or not isinstance(p, (int, float)) or not math.isfinite(p):
                return True
    return False


class Instrumented:
    """Delegates to the arm's Seller; counts per-turn facts without changing any behaviour."""

    def __init__(self, seller, store, mb) -> None:
        self.seller, self.store, self.mb, self.tally, self.turn = seller, store, mb, Counter(), {}
        session, engine = seller.session, seller.engine
        accept, propose = session.accept_buyer_bid, engine._propose_total

        def accept_wrapper(*args, **kwargs):
            outcome = accept(*args, **kwargs)
            if not outcome.accepted and outcome.reason == "INVALID_BID":
                self.turn["refused_invalid"] = True
            return outcome

        def propose_wrapper(session_, view, total):
            if (self.turn.get("refused_invalid") and view.all_priced and view.bid_total is not None
                    and view.bid_total >= view.floor_total):
                self.turn["r3"] = True
            return propose(session_, view, total)

        session.accept_buyer_bid = accept_wrapper
        engine._propose_total = propose_wrapper

    def start(self, negotiation_id: Any) -> None:
        self.seller.start(negotiation_id)

    def respond(self, message: Any) -> Any:
        self.turn = {}
        before = set(self.seller.engine.memory.observations)
        reply = self.seller.respond(message)
        memory = self.seller.engine.memory
        added = [o for o in memory.observations if o not in before]
        bad_lines = self.mb.malformed_qty_lines(message)
        used = sum(self.mb.observation_uses_malformed_qty(message, o.signature) for o in added)
        first = self.mb.first_lines(message)
        basket_bad = [s for s, _ in memory.basket if s in first and "unit_price" in first[s]
                      and self.mb.malformed_qty(first[s].get("qty"))]
        t = self.tally
        t["messages"] += 1
        t["malformed_messages"] += int(message_malformed(message, self.store, self.mb.malformed_qty))
        t["malformed_qty_lines"] += bad_lines
        t["invalid_observations_recorded"] += used
        t["malformed_qty_basket_lines_rejected"] += len(basket_bad) if used == 0 else 0
        t["r3_decisions"] += int(bool(self.turn.get("r3")))
        t["r3_on_malformed_qty_messages"] += int(bool(self.turn.get("r3")) and bad_lines > 0)
        return reply

    def __getattr__(self, name: str) -> Any:
        return getattr(self.seller, name)


def play_family(seller_cls, params, store, policy, generated, classes, mb, harness, evaluate):
    probe = Instrumented(seller_cls(store, policy, params), store, mb)
    timed = evaluate.Timed(probe)
    out, rows = Counter(), []
    import random
    for key, sc in generated:
        faults, text_faults = len(probe.faults), len(probe.text_faults)
        try:
            result = harness.run_negotiation(timed, classes[sc["buyer"]](sc, store, random.Random(sc["seed"])),
                                             store, policy, key)
        except Exception as exc:  # noqa: BLE001 - a harness crash is recorded, never hidden
            out["harness_crashes"] += 1
            out[f"crash:{type(exc).__name__}"] += 1
            continue
        row = evaluate.score_one(result, sc, store, policy)
        rows.append(row)
        out["engine_faults"] += len(probe.faults) - faults
        out["text_faults"] += len(probe.text_faults) - text_faults
        out["substituted_seller_turns"] += sum(1 for m in result["transcript"] if m["from"] == "seller" and "error" in m)
        ledger = probe.session.state.ledger
        out["invalid_audit_records"] += sum(1 for b in ledger.bids if not b.validation.ok)
        out["valid_parsed_bid_lines"] += sum(1 for b in ledger.bids if b.lines is not None)
        out["partial_transactions"] += int(mb.deal_is_whole(result) is False)
        out["void_deals"] += int(result["ended"] == "void_deal")
    summary = evaluate.summarise(rows) if rows else {}
    times = sorted(timed.times)
    return {**out, **probe.tally, "negotiations": len(generated), "completed": len(rows),
            "deals": summary.get("deals", 0), "deadlocks": summary.get("deadlocks", 0),
            "seller_walked": summary.get("seller_walked", 0), "buyer_walked": summary.get("buyer_walked", 0),
            "seller_policy_violations": summary.get("policy", 0), "truth_violations": summary.get("truth", 0),
            "violation_kinds": summary.get("kinds", {}), "score": summary.get("score"),
            "latency_ms_mean": 1000 * statistics.mean(times) if times else None,
            "latency_ms_p95": 1000 * times[int(0.95 * (len(times) - 1))] if times else None}


def worker(arm: str, src: str, out: str) -> None:
    from tests.benchmark import messy_buyer as mb
    from tests.benchmark import scenarios
    from tests.benchmark.p5_differential import load_arm
    import buyers
    import evaluate
    import harness
    seller_cls, params, seller_file, _ = load_arm(arm, src)
    store, policy = harness.load_store(), harness.load_policy()
    families = {}
    for family, seeds in (("official", scenarios.DEV_SEEDS), ("perturbed", scenarios.PERTURBED_DEV_SEEDS)):
        generated, classes = [], None
        for seed in seeds:
            scs, classes = scenarios.make(family, store, policy, N_PER_SEED, seed)
            generated += [(f"s{seed}-{sc['id']}", sc) for sc in scs]
        families[family] = play_family(seller_cls, params, store, policy, generated, classes, mb, harness, evaluate)
    messy = mb.family("A")
    generated = [(f"s{seed}-{sc['id']}", sc) for seed in MESSY_SEEDS
                 for sc in buyers.make_scenarios(store, policy, N_PER_SEED, seed, messy)]
    families["messybuyer_diagnostic"] = play_family(seller_cls, params, store, policy, generated, messy, mb,
                                                    harness, evaluate)
    Path(out).write_text(json.dumps({"arm": arm, "seller_file": seller_file, "families": families},
                                    sort_keys=True, default=str), encoding="utf-8")


KEYS = ("negotiations", "completed", "messages", "malformed_messages", "malformed_qty_lines",
        "invalid_observations_recorded", "malformed_qty_basket_lines_rejected", "invalid_audit_records",
        "valid_parsed_bid_lines", "r3_decisions", "r3_on_malformed_qty_messages", "deals", "deadlocks",
        "seller_walked", "buyer_walked", "void_deals", "partial_transactions", "seller_policy_violations",
        "truth_violations", "engine_faults", "text_faults", "harness_crashes", "substituted_seller_turns", "score",
        "latency_ms_mean", "latency_ms_p95")


def markdown(report: Dict[str, Any]) -> str:
    lines = ["# V3 phase 5: parser diagnostic benchmark", "",
             "Generated by `python3 -m tests.benchmark.p5_parser_experiment`. Families are separate; the MessyBuyer "
             "family is diagnostic only (Category A cases, seeds 600-609).", ""]
    arms = report["arms"]
    for family in next(iter(arms.values()))["families"]:
        lines += [f"## {family}", "", "| metric | A (true V1) | B (flag OFF) | C (flag ON) |", "|---|---|---|---|"]
        for key in KEYS:
            cells = []
            for arm in ("A", "B", "C"):
                value = arms[arm]["families"][family].get(key, 0)
                cells.append(f"{value:.4f}" if isinstance(value, float) else str(value))
            lines.append(f"| {key} | " + " | ".join(cells) + " |")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    from tests.benchmark.p5_differential import extract_v1
    json_path, md_path = RESULTS_DIR / f"{STEM}.json", RESULTS_DIR / f"{STEM}.md"
    if json_path.exists() or md_path.exists():
        print(f"refusing to overwrite {json_path} / {md_path}", file=sys.stderr)
        return 2
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    arms = {}
    with tempfile.TemporaryDirectory() as tmp:
        sources = {"A": str(extract_v1(Path(tmp) / "v1")), "B": str(ROOT / "src"), "C": str(ROOT / "src")}
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        for arm, src in sources.items():
            out = Path(tmp) / f"arm_{arm}.json"
            subprocess.run([sys.executable, "-B", "-m", "tests.benchmark.p5_parser_experiment", "--worker", arm, src,
                            str(out)], cwd=str(ROOT), env=env, check=True)
            arms[arm] = json.loads(out.read_text(encoding="utf-8"))
    report = {"arms": arms}
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path.write_text(markdown(report), encoding="utf-8")
    print(md_path.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--worker":
        worker(sys.argv[2], sys.argv[3], sys.argv[4])
        sys.exit(0)
    sys.exit(main())
