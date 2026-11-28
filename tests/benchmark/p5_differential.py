"""V3 phase 5: three-arm valid-input differential.

    PYTHONDONTWRITEBYTECODE=1 python3 -B -m tests.benchmark.p5_differential

Arms (each in its own Python subprocess, identical buyers, scenarios and seeds; input_hygiene OFF):
  A  true V1: ``src`` extracted from commit 21d2f2d with ``git archive`` (the shipped Seller with its own defaults);
  B  current source, FROZEN_PARAMS with tolerant_parsing=False;
  C  current source, FROZEN_PARAMS with tolerant_parsing=True.
Scope: the 4,200 golden-fixture negotiations (official seeds 0-9, perturbed seeds 200-209, n=210, shipped Seller with
text) plus the official default run (seed 0). Per negotiation, SHA-256 digests of: the buyer messages, every seller
reply (type, items, text), the semantic ledger after every turn (golden.ledger_record), the engine's observations
after every turn, and the outcome (ended, deal lines, violation kinds, evaluator score row). A vs B and A vs C are
compared group by group; the default-run --log bytes are compared with submission/evidence/default_run_p4.jsonl.
Results: tests/benchmark/results/v3/p5/; never overwritten."""
from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
V1_COMMIT = "21d2f2db86305329265bd4fec54595c115e7c465"
RESULTS_DIR = ROOT / "tests" / "benchmark" / "results" / "v3" / "p5"
EVIDENCE = ROOT / "submission" / "evidence" / "default_run_p4.jsonl"
GROUPS = ("buyer", "replies", "ledger", "observations", "outcome")
ARMS = ("A", "B", "C")
ARM_FIELDS = ("seller_file", "params", "source_sha256", "default_run_log_sha256", "default_run_score")


def digest(obj: Any) -> str:
    text = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=repr)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def extract_v1(dest: Path) -> Path:
    """``git archive 21d2f2d src`` (read-only) unpacked into ``dest``; returns the extracted src directory."""
    tar = subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", V1_COMMIT, "src"],
                         check=True, stdout=subprocess.PIPE).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as archive:
        archive.extractall(dest)
    return dest / "src"


def source_hash(src: Path) -> str:
    h = hashlib.sha256()
    for path in sorted((src / "trustseller").glob("*.py")) + [src / "seller.py"]:
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()


def load_arm(arm: str, src: str):
    """Make ``src`` the only seller source on sys.path, import it, and prove which files were loaded."""
    repo_src = os.path.abspath(str(ROOT / "src"))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p) != repo_src]
    sys.path.insert(0, src)
    for name in [m for m in sys.modules if m == "seller" or m == "trustseller" or m.startswith("trustseller.")]:
        del sys.modules[name]
    import seller as seller_module
    import trustseller.params as params_module
    loaded = Path(seller_module.__file__).resolve().parent
    if loaded != Path(src).resolve():
        raise RuntimeError(f"arm {arm} loaded seller from {loaded}, expected {src}")
    if arm == "A":
        params = None                                                  # V1's own FROZEN_PARAMS (Seller default)
    else:
        params = dataclasses.replace(params_module.FROZEN_PARAMS, tolerant_parsing=(arm == "C"))
    return seller_module.Seller, params, str(loaded), str(Path(params_module.__file__).resolve())


class Recorder:
    def __init__(self, seller, ledger_record) -> None:
        self.seller, self.ledger_record, self.turns = seller, ledger_record, []

    def start(self, negotiation_id: Any) -> None:
        self.turns = []
        self.seller.start(negotiation_id)

    def respond(self, message: Any) -> Any:
        reply = self.seller.respond(message)
        observations = [[o.turn, o.round, [list(s) for s in o.signature], o.bp]
                        for o in self.seller.engine.memory.observations]
        self.turns.append([message, reply, self.ledger_record(self.seller.session.state.ledger), observations])
        return reply


def worker(arm: str, src: str, out: str) -> None:
    import random
    from tests import golden
    from tests.benchmark import scenarios
    import buyers
    import evaluate
    import harness
    seller_cls, params, seller_file, params_file = load_arm(arm, src)
    store, policy = harness.load_store(), harness.load_policy()
    recorder = Recorder(seller_cls(store, policy, params), golden.ledger_record)
    rows: Dict[str, Dict[str, str]] = {}
    for family, seeds in (("official", scenarios.DEV_SEEDS), ("perturbed", scenarios.PERTURBED_DEV_SEEDS)):
        for seed in seeds:
            generated, classes = scenarios.make(family, store, policy, 210, seed)
            for sc in generated:
                bot = classes[sc["buyer"]](sc, store, random.Random(sc["seed"]))
                result = harness.run_negotiation(recorder, bot, store, policy, f"s{seed}-{sc['id']}")
                row = evaluate.score_one(result, sc, store, policy)
                outcome = [result["ended"], result["deal"], [v["kind"] for v in result["violations"]],
                           {k: v for k, v in row.items() if k != "violations"}]
                turns = recorder.turns
                rows[f"{family}/{seed}/{sc['id']}"] = {
                    "buyer": digest([t[0] for t in turns]), "replies": digest([t[1] for t in turns]),
                    "ledger": digest([t[2] for t in turns]), "observations": digest([t[3] for t in turns]),
                    "outcome": digest(outcome)}
    default_cls = type("ArmSeller", (seller_cls,), {"__init__": lambda self, s, p: seller_cls.__init__(self, s, p, params)})
    scs = buyers.make_scenarios(store, policy, 210, 0, buyers.BUYERS)
    results, transcripts, _ = evaluate.run(default_cls, scs, buyers.BUYERS, store, policy)
    log = "".join(json.dumps({**r, "transcript": t["transcript"]}, ensure_ascii=False) + "\n"
                  for r, t in zip(results, transcripts))
    Path(out).write_text(json.dumps({
        "arm": arm, "seller_file": seller_file, "params_file": params_file,
        "params": "V1 FROZEN_PARAMS (Seller default)" if params is None else dataclasses.asdict(params),
        "source_sha256": source_hash(Path(src)), "negotiations": rows,
        "default_run_log_sha256": hashlib.sha256(log.encode("utf-8")).hexdigest(),
        "default_run_score": 100 * sum(r["score"] for r in results) / len(results)}, sort_keys=True), encoding="utf-8")


def compare(ref: Dict, test: Dict) -> Dict[str, object]:
    keys_ref, keys_test = set(ref["negotiations"]), set(test["negotiations"])
    mismatches: Dict[str, List[str]] = {g: [] for g in GROUPS}
    for key in sorted(keys_ref & keys_test):
        for group in GROUPS:
            if ref["negotiations"][key][group] != test["negotiations"][key][group]:
                mismatches[group].append(key)
    return {"negotiations_compared": len(keys_ref & keys_test), "missing_keys": sorted(keys_ref ^ keys_test),
            "mismatches": {g: len(v) for g, v in mismatches.items()},
            "mismatch_examples": {g: v[:10] for g, v in mismatches.items() if v},
            "identical": not (keys_ref ^ keys_test) and not any(mismatches.values())}


def markdown(summary: Dict[str, object]) -> str:
    lines = ["# V3 phase 5: three-arm valid-input differential", "",
             "Generated by `python3 -m tests.benchmark.p5_differential`.", "",
             "| arm | seller loaded from | source SHA-256 | params | default-run log SHA-256 | equals evidence |",
             "|---|---|---|---|---|---|"]
    for arm, info in summary["arms"].items():
        lines.append(f"| {arm} | `{info['seller_file']}` | `{info['source_sha256'][:16]}…` | {info['params']} | "
                     f"`{info['default_run_log_sha256']}` | {info['default_run_matches_evidence']} |")
    lines += ["", f"Evidence: `{summary['evidence_sha256']}`", "",
              "| comparison | negotiations | buyer | replies | ledger | observations | outcome | identical |",
              "|---|---|---|---|---|---|---|---|"]
    for name, c in summary["comparisons"].items():
        m = c["mismatches"]
        lines.append(f"| {name} | {c['negotiations_compared']} | {m['buyer']} | {m['replies']} | {m['ledger']} | "
                     f"{m['observations']} | {m['outcome']} | {c['identical']} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    json_path, md_path = RESULTS_DIR / "differential_summary.json", RESULTS_DIR / "differential.md"
    if json_path.exists() or md_path.exists():
        print(f"refusing to overwrite {json_path} / {md_path}", file=sys.stderr)
        return 2
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        sources = {"A": str(extract_v1(Path(tmp) / "v1")), "B": str(ROOT / "src"), "C": str(ROOT / "src")}
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        for arm in ARMS:
            out = RESULTS_DIR / f"differential_arm_{arm}.json"
            if out.exists():
                print(f"refusing to overwrite {out}", file=sys.stderr)
                return 2
            subprocess.run([sys.executable, "-B", "-m", "tests.benchmark.p5_differential", "--worker", arm,
                            sources[arm], str(out)], cwd=str(ROOT), env=env, check=True)
    data = {arm: json.loads((RESULTS_DIR / f"differential_arm_{arm}.json").read_text(encoding="utf-8")) for arm in ARMS}
    evidence = hashlib.sha256(EVIDENCE.read_bytes()).hexdigest()
    summary = {"v1_commit": V1_COMMIT, "evidence_sha256": evidence,
               "arms": {arm: {**{k: d[k] for k in ARM_FIELDS},
                              "default_run_matches_evidence": d["default_run_log_sha256"] == evidence}
                        for arm, d in data.items()},
               "comparisons": {"A vs B": compare(data["A"], data["B"]), "A vs C": compare(data["A"], data["C"])}}
    json_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path.write_text(markdown(summary), encoding="utf-8")
    print(md_path.read_text(encoding="utf-8"))
    ok = all(c["identical"] for c in summary["comparisons"].values()) and \
        all(a["default_run_matches_evidence"] for a in summary["arms"].values())
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--worker":
        worker(sys.argv[2], sys.argv[3], sys.argv[4])
        sys.exit(0)
    sys.exit(main())
