"""GET /api/metrics serves only what the verified evidence files say."""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from .backend_support import ROOT

from backend.metrics import SOURCES, build_metrics

RESULTS = ROOT / "tests" / "benchmark" / "results"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def by_id(items):
    return {item["id"]: item for item in items}


class MetricsTests(unittest.TestCase):
    def test_every_source_is_verified_in_the_build_copy(self):
        report = build_metrics(ROOT)
        self.assertEqual({s["status"] for s in report["sources"]}, {"verified"})
        self.assertEqual(len(report["sources"]), len(SOURCES))
        for source in report["sources"]:
            self.assertEqual(digest(ROOT / source["path"]), source["sha256"], source["id"])

    def test_default_run_matches_the_reproduced_baseline(self):
        run = build_metrics(ROOT)["default_run"]
        self.assertEqual((run["n"], run["deals"], run["deadlocks"], run["policy"], run["truth"]), (210, 162, 9, 0, 0))
        self.assertEqual(run["score"], 50.70452247758247)

    def test_benchmarks_equal_the_source_files(self):
        benchmarks = by_id(build_metrics(ROOT)["benchmarks"])
        self.assertEqual(sorted(benchmarks), ["dev_official", "dev_perturbed", "holdout_p3_official",
                                              "holdout_p3_perturbed", "holdout_p4_official", "holdout_p4_perturbed"])
        source = json.loads((RESULTS / "dev_primary.json").read_text(encoding="utf-8"))["arms"]
        dev = benchmarks["dev_official"]
        self.assertEqual(dev["seller"]["score"], source["A3"]["aggregate"]["score"])
        self.assertEqual(dev["baseline"]["score"], source["A0"]["aggregate"]["score"])
        self.assertEqual(dev["seller_vs_baseline"]["mean"], source["A3"]["vs_reference"]["overall"]["mean"])
        self.assertEqual(dev["by_archetype"]["manipulator"]["seller"]["deadlocks"],
                         source["A3"]["by_archetype"]["manipulator"]["deadlocks"])
        self.assertEqual((dev["seller_arm"], dev["baseline_arm"], dev["n_per_seed"]), ("A3", "A0", 210))
        self.assertEqual(dev["seeds"], list(range(10)))
        self.assertEqual(benchmarks["holdout_p4_official"]["seller_arm"], "P4")
        self.assertEqual(len(benchmarks["holdout_p4_official"]["frozen_hash"]), 64)

    def test_unavailable_results_are_named_not_invented(self):
        self.assertIn("h2b_sweep", {u["id"] for u in build_metrics(ROOT)["unavailable"]})

    def copy_evidence(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for source in SOURCES:
            for relative in source.files:
                (root / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / relative, root / relative)
        return root

    def test_a_tampered_source_is_withheld(self):
        root = self.copy_evidence()
        target = root / "tests/benchmark/results/dev_primary.json"
        target.write_text(target.read_text(encoding="utf-8").replace("48.06", "99.99"), encoding="utf-8")
        metrics = (root / "tests/benchmark/results/v2/b6_v1_baseline_20261123/metrics.txt")
        metrics.write_text(metrics.read_text(encoding="utf-8").replace("deals=162", "deals=999"), encoding="utf-8")
        report = build_metrics(root)
        statuses = {s["id"]: s["status"] for s in report["sources"]}
        self.assertEqual((statuses["dev_official"], statuses["default_run"]), ("hash_mismatch", "hash_mismatch"))
        self.assertIsNone(report["default_run"])
        self.assertNotIn("dev_official", by_id(report["benchmarks"]))
        self.assertIn("dev_perturbed", by_id(report["benchmarks"]))

    def test_missing_sources_are_reported_missing(self):
        with tempfile.TemporaryDirectory() as empty:
            report = build_metrics(Path(empty))
        self.assertEqual({s["status"] for s in report["sources"]}, {"missing"})
        self.assertEqual((report["benchmarks"], report["default_run"]), ([], None))

    def test_reading_metrics_leaves_the_evidence_untouched(self):
        paths = [ROOT / relative for source in SOURCES for relative in source.files]
        before = [(digest(p), p.stat().st_mtime_ns) for p in paths]
        build_metrics(ROOT)
        self.assertEqual([(digest(p), p.stat().st_mtime_ns) for p in paths], before)


if __name__ == "__main__":
    unittest.main()
