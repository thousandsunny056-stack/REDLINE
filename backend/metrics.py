"""Benchmark numbers read from the project's own evidence files.

Every source file is pinned to the SHA-256 it had when verified. A changed or missing file is reported and its numbers
are withheld. Nothing is computed here beyond selecting fields; no file is ever written."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_RESULTS = "tests/benchmark/results/"
_B6 = _RESULTS + "v2/b6_v1_baseline_20261123/"
AGGREGATE_FIELDS = ("n", "score", "deals", "deal_rate", "feasible", "feasible_deal_rate", "margin_kept", "deadlocks",
                    "seller_walked", "buyer_walked", "policy", "truth")
PAIRED_FIELDS = ("n", "mean", "ci_low", "ci_high")


@dataclass(frozen=True)
class Source:
    id: str
    files: Tuple[str, ...]                 # the first file is the one read
    sha256: Tuple[str, ...]                # pinned hash of each file; "" = verified through the first file's listing
    description: str
    run: Optional[str] = None              # key inside a hold-out lock file
    seller_arm: Optional[str] = None


_DEV = "Development seeds; the parameters were selected on these seeds."
_P3 = "One-shot P3 hold-out of the shipped seller without text, recorded on an earlier frozen source hash."
_P4 = "One-shot P4 hold-out of the shipped seller with its text gate, recorded on an earlier frozen source hash."
_LOCK3, _LOCK3_SHA = _RESULTS + "holdout_lock.json", "deac4456e052ccdb5346e4aa5d6b5168bef350340806303e5e06ae49557dce03"
_LOCK4, _LOCK4_SHA = (_RESULTS + "holdout_lock_p4.json",
                      "b2928a95032c68e60253935b95c12f7544cd4cc1eef4175e3ee41401b6138d3c")

SOURCES = (
    Source("default_run", (_B6 + "PUBLIC_MANIFEST.sha256", _B6 + "metrics.txt"),
           ("89e6fbbe2adebd197bef11270c866ca0da4e1e6c78a26b142632c7f422b5602a", ""),
           "Official default evaluator run of V1 in the build copy (seed 0, 210 negotiations)."),
    Source("dev_official", (_RESULTS + "dev_primary.json",),
           ("b064de40937e714b4951c90f4e9e98949860e53ed6e8a1361ae558e8e8d90232",), _DEV, None, "A3"),
    Source("dev_perturbed", (_RESULTS + "perturbed_dev.json",),
           ("d08e31c8adb5dfb3ab5a8064b5405662369e85e19a4a1b9ed79e3144fc70f2e3",), _DEV, None, "A3"),
    Source("holdout_p3_official", (_LOCK3,), (_LOCK3_SHA,), _P3, "holdout", "A3"),
    Source("holdout_p3_perturbed", (_LOCK3,), (_LOCK3_SHA,), _P3, "perturbed-holdout", "A3"),
    Source("holdout_p4_official", (_LOCK4,), (_LOCK4_SHA,), _P4, "p4-holdout", "P4"),
    Source("holdout_p4_perturbed", (_LOCK4,), (_LOCK4_SHA,), _P4, "p4-perturbed-holdout", "P4"),
)
UNAVAILABLE = (
    {"id": "h2b_sweep", "reason": "The H2-B parameter sweep evidence is stored outside this repository."},
    {"id": "hidden_llm_buyers", "reason": "No measurement against the competition's hidden buyers exists."},
)


def build_metrics(root: Path) -> Dict[str, Any]:
    sources: List[Dict[str, Any]] = []
    benchmarks: List[Dict[str, Any]] = []
    default_run = None
    for source in SOURCES:
        status, data = _load(root, source)
        if status == "verified":
            try:
                if source.id == "default_run":
                    default_run = _default_run(data)
                else:
                    benchmarks.append(_benchmark(source, data))
            except (KeyError, ValueError, TypeError):
                status = "unreadable"
        sources.append({"id": source.id, "path": source.files[0], "sha256": source.sha256[0], "status": status,
                        "description": source.description})         # the pinned file and its pinned hash
    return {"sources": sources, "default_run": default_run, "benchmarks": benchmarks,
            "unavailable": [dict(entry) for entry in UNAVAILABLE]}


def _load(root: Path, source: Source) -> Tuple[str, Optional[str]]:
    """``(status, text of the file to read)``; the text is returned only when every hash matches."""
    try:
        blobs = [(root / relative).read_bytes() for relative in source.files]
    except OSError:
        return "missing", None
    listing = blobs[0].decode("utf-8", "replace")
    for relative, blob, pinned in zip(source.files, blobs, source.sha256):
        digest = hashlib.sha256(blob).hexdigest()
        expected = pinned or _listed(listing, Path(relative).name)
        if digest != expected:
            return "hash_mismatch", None
    return "verified", blobs[-1].decode("utf-8", "replace")


def _listed(listing: str, name: str) -> Optional[str]:
    """The hash a ``shasum`` listing records for ``name``."""
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] == name:
            return parts[0]
    return None


def _default_run(text: str) -> Dict[str, Any]:
    pairs = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    counts = ("n", "deals", "feasible", "deadlocks", "policy", "truth", "seller_walked", "buyer_walked")
    return dict({key: int(pairs[key]) for key in counts}, score=float(pairs["score_repr"]))


def _pick(data: Dict[str, Any], fields: Tuple[str, ...]) -> Dict[str, Any]:
    return {field: data[field] for field in fields}


def _benchmark(source: Source, text: str) -> Dict[str, Any]:
    document = json.loads(text)
    entry = None if source.run is None else document["runs"][source.run]
    report = document if entry is None else entry["report"]
    seller, baseline = report["arms"][source.seller_arm], report["arms"][report["reference"]]
    diffs = seller["vs_reference"]["by_archetype_mean"]
    out = {"id": source.id, "family": report["family"], "seeds": list(report["seeds"]),
           "n_per_seed": report["n_per_seed"], "seller_arm": source.seller_arm, "baseline_arm": report["reference"],
           "seller": _pick(seller["aggregate"], AGGREGATE_FIELDS),
           "baseline": _pick(baseline["aggregate"], AGGREGATE_FIELDS),
           "seller_vs_baseline": _pick(seller["vs_reference"]["overall"], PAIRED_FIELDS),
           "by_archetype": {name: {"seller": _pick(values, AGGREGATE_FIELDS),
                                   "baseline": _pick(baseline["by_archetype"][name], AGGREGATE_FIELDS),
                                   "mean_difference": diffs[name]}
                            for name, values in seller["by_archetype"].items()}}
    return out if entry is None else dict(out, frozen_hash=entry["frozen_hash"])
