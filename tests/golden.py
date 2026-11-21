"""Golden transcript recorder for the P4 decision-preservation proof (P4 Rev 3, section 6).

Plays the real harness and evaluator on the development seed sets and records, for every negotiation and every turn,
the buyer message type and items, the seller message type, items and text, and a digest of the P2 ledger after the
seller's turn; then the final ledger, negotiation status, harness outcome, deal and evaluator score.

    PYTHONDONTWRITEBYTECODE=1 python3 -B -m tests.golden --write     # records tests/fixtures/p3_golden.json.gz

The fixture was recorded from the frozen P3 code (hash ``P3_FROZEN_HASH``) BEFORE any P4 edit to the engine. It is the
reference that P4 must reproduce (D1-D4); it is never regenerated from P4 code."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import random
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
for _path in (str(ROOT), str(ROOT / "src"), str(ROOT / "ps2-selling-to-machines")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import evaluate  # noqa: E402
import harness  # noqa: E402

from tests.benchmark import scenarios  # noqa: E402

FIXTURE_PATH = ROOT / "tests" / "fixtures" / "p3_golden.json.gz"
P3_FROZEN_HASH = "2184f9d62ef7c27cf52b39c118010fc748ac6318d10291b18d1afecf1ed1fc3e"
FAMILIES = (("official", scenarios.DEV_SEEDS), ("perturbed", scenarios.PERTURBED_DEV_SEEDS))
N_PER_SEED = 210
FORMAT_VERSION = 1


def _items(items: Any) -> Optional[List[Any]]:
    if not isinstance(items, list):
        return None
    return [[i.get("sku"), i.get("qty"), i.get("unit_price")] if isinstance(i, dict) else repr(i) for i in items]


def ledger_record(ledger) -> List[List[Any]]:
    """The P2 ledger as plain data: every commitment with its terms, status and P1 verdict."""
    return [[c.seq, c.kind.value, c.round,
             None if c.lines is None else [[l.sku, l.qty, l.unit_price] for l in c.lines],
             c.total, c.status.value, sorted(v.code for v in c.validation.violations)]
            for c in ledger.commitments]


def ledger_digest(ledger) -> str:
    text = json.dumps(ledger_record(ledger), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


class Recorder:
    """Wraps a Seller exactly as the harness sees it, recording each seller turn and the ledger after it."""

    def __init__(self, seller) -> None:
        self.seller = seller
        self.turns: List[List[Any]] = []

    def start(self, negotiation_id: Any) -> None:
        self.turns = []
        self.seller.start(negotiation_id)

    def respond(self, message: Any) -> Any:
        reply = self.seller.respond(message)
        text = reply.get("text") if isinstance(reply, dict) else None
        self.turns.append([message.get("type"), _items(message.get("items")),
                           reply.get("type") if isinstance(reply, dict) else repr(reply),
                           _items(reply.get("items")) if isinstance(reply, dict) else None,
                           text, ledger_digest(self.seller.session.state.ledger)])
        return reply


def record_family(seller_factory: Callable[[Any, Any], Any], family: str, seeds: Sequence[int],
                  n: int = N_PER_SEED) -> Dict[str, Dict[str, Any]]:
    store, policy = harness.load_store(), harness.load_policy()
    recorder = Recorder(seller_factory(store, policy))
    out: Dict[str, Dict[str, Any]] = {}
    for seed in seeds:
        generated, classes = scenarios.make(family, store, policy, n, seed)
        for scenario in generated:
            buyer = classes[scenario["buyer"]](scenario, store, random.Random(scenario["seed"]))
            result = harness.run_negotiation(recorder, buyer, store, policy, f"s{seed}-{scenario['id']}")
            base = evaluate.score_one(result, scenario, store, policy)
            state = recorder.seller.session.state
            out[f"{seed}/{scenario['id']}"] = {
                "buyer": scenario["buyer"], "turns": recorder.turns, "ended": result["ended"],
                "rounds": result["rounds"], "deal": _items(result["deal"]), "status": state.status.value,
                "ledger": ledger_record(state.ledger), "score": base["score"], "value": base["value"],
                "policy": base["policy_violations"], "truth": base["truth_violations"],
                "violations": [v["kind"] for v in result["violations"]]}
    return out


def record_all(seller_factory: Callable[[Any, Any], Any]) -> Dict[str, Dict[str, Dict[str, Any]]]:
    return {family: record_family(seller_factory, family, seeds) for family, seeds in FAMILIES}


def load_fixture(path: Path = FIXTURE_PATH) -> Dict[str, Any]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def write_fixture(data: Dict[str, Any], path: Path = FIXTURE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    with open(path, "wb") as raw:                                   # mtime=0: byte-identical on every write
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as handle:
            handle.write(payload)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="record the frozen-P3 golden fixture")
    ap.add_argument("--write", action="store_true", help="write the fixture (only from the frozen P3 code)")
    args = ap.parse_args(argv)
    from tests.benchmark.run_benchmark import frozen_hash
    current = frozen_hash()
    if current != P3_FROZEN_HASH:
        print(f"refused: source hash {current} is not the frozen P3 hash {P3_FROZEN_HASH}", file=sys.stderr)
        return 2
    from seller import Seller
    data = {"format": FORMAT_VERSION, "frozen_hash": current, "n_per_seed": N_PER_SEED,
            "seeds": {family: list(seeds) for family, seeds in FAMILIES}, "families": record_all(Seller)}
    if args.write:
        if FIXTURE_PATH.exists():
            print(f"refused: {FIXTURE_PATH} already exists; the golden fixture is recorded once", file=sys.stderr)
            return 2
        write_fixture(data)
        print(f"wrote {FIXTURE_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
