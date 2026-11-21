"""P4 benchmark tooling and P3 integrity (T23, T24)."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tests.benchmark import arms, run_benchmark, scenarios
from tests.benchmark.run_benchmark import (LOCK_PATH, P4_LOCK_PATH, check_holdout_allowed, default_lock_path,
                                           frozen_hash, record_holdout, resolve_seeds)
from trustseller.params import FROZEN_PARAMS

RESULTS = run_benchmark.RESULTS_DIR
P3_RESULT_SHA256 = {                                       # the committed P3 evidence, unchanged by P4
    "holdout_lock.json": "deac4456e052ccdb5346e4aa5d6b5168bef350340806303e5e06ae49557dce03",
    "dev_primary.json": "b064de40937e714b4951c90f4e9e98949860e53ed6e8a1361ae558e8e8d90232",
    "perturbed_dev.json": "d08e31c8adb5dfb3ab5a8064b5405662369e85e19a4a1b9ed79e3144fc70f2e3",
    "dev_ablations.json": "dc7f2e5809ebe9e9c574952f3bd584c22f442eb47e29c1e65914a3ac8a96d6b9",
    "perturbed_dev_ablations.json": "a0c012b98311635c554a029e87f65df05fe4e72eba0d041508747db979614089",
    "default_run_transcripts.jsonl": "67b532231f4abfe5958e7ca3dd2d888d84da534ee868a96cca98cb98d76f130e",
}
P3_FROZEN_HASH = "2184f9d62ef7c27cf52b39c118010fc748ac6318d10291b18d1afecf1ed1fc3e"


class P3IntegrityTests(unittest.TestCase):  # T23
    def test_p3_results_and_lock_are_byte_identical(self):
        for name, expected in P3_RESULT_SHA256.items():
            self.assertEqual(hashlib.sha256((RESULTS / name).read_bytes()).hexdigest(), expected, name)

    def test_the_p3_lock_records_only_the_p3_hash_and_p3_seeds(self):
        runs = json.loads(LOCK_PATH.read_text(encoding="utf-8"))["runs"]
        self.assertEqual(sorted(runs), ["holdout", "perturbed-holdout"])
        self.assertTrue(all(r["frozen_hash"] == P3_FROZEN_HASH for r in runs.values()))


class P4SeedTests(unittest.TestCase):  # T24
    def test_p4_seed_sets_are_fresh_and_disjoint_from_every_registry_set(self):
        p4 = {"p4-holdout": set(range(9001, 9021)), "p4-perturbed-holdout": set(range(9101, 9121))}
        for name, seeds in p4.items():
            self.assertEqual(set(scenarios.SEED_SETS[name]), seeds)
        used = set(scenarios.CONSUMED_SEEDS)
        for name, seeds in scenarios.SEED_SETS.items():
            if name not in p4:
                used |= set(seeds)
        self.assertFalse((p4["p4-holdout"] | p4["p4-perturbed-holdout"]) & used)
        self.assertFalse(p4["p4-holdout"] & p4["p4-perturbed-holdout"])

    def test_p4_seeds_appear_in_no_committed_result_or_lock(self):
        for path in sorted(RESULTS.glob("*.json")):
            if path.name == P4_LOCK_PATH.name:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            recorded = set(data.get("seeds", []))
            for run in data.get("runs", {}).values():
                recorded |= set(run.get("seeds", []))
            self.assertFalse(recorded & set(range(9001, 9021)) | recorded & set(range(9101, 9121)), path.name)

    def test_families_and_default_locks(self):
        self.assertEqual(resolve_seeds("p4-holdout")[1], "official")
        self.assertEqual(resolve_seeds("p4-perturbed-holdout")[1], "perturbed")
        self.assertEqual(resolve_seeds("perturbed-holdout")[1], "perturbed")
        self.assertEqual(default_lock_path("p4-holdout"), P4_LOCK_PATH)
        self.assertEqual(default_lock_path("p4-perturbed-holdout"), P4_LOCK_PATH)
        self.assertEqual(default_lock_path("holdout"), LOCK_PATH)
        self.assertNotEqual(P4_LOCK_PATH, LOCK_PATH)


class P4LockTests(unittest.TestCase):  # T24
    def test_p4_holdouts_need_the_hash_a_recorded_freeze_their_own_lock_and_run_once(self):
        current = frozen_hash(FROZEN_PARAMS)
        with tempfile.TemporaryDirectory() as tmp:
            adr, lock = Path(tmp) / "adr", Path(tmp) / "holdout_lock_p4.json"
            adr.mkdir()
            self.assertIn("frozen-hash", check_holdout_allowed("p4-holdout", None, lock, False, FROZEN_PARAMS, adr))
            self.assertIn("freeze first", check_holdout_allowed("p4-holdout", current, lock, False, FROZEN_PARAMS, adr))
            (adr / "0002-p4.md").write_text("frozen hash: deadbeef", encoding="utf-8")
            self.assertIn("freeze first", check_holdout_allowed("p4-holdout", current, lock, False, FROZEN_PARAMS, adr))
            (adr / "0002-p4.md").write_text(f"frozen hash: {current}", encoding="utf-8")
            self.assertIsNone(check_holdout_allowed("p4-holdout", current, lock, False, FROZEN_PARAMS, adr))
            self.assertIn("own lock", check_holdout_allowed("p4-holdout", current, LOCK_PATH, False, FROZEN_PARAMS, adr))
            record_holdout("p4-holdout", {"seeds": [9001], "arms": {"P4": {}}}, lock, False, FROZEN_PARAMS)
            self.assertIn("already run", check_holdout_allowed("p4-holdout", current, lock, False, FROZEN_PARAMS, adr))
            self.assertIsNone(check_holdout_allowed("p4-perturbed-holdout", current, lock, False, FROZEN_PARAMS, adr))
        self.assertEqual(hashlib.sha256(LOCK_PATH.read_bytes()).hexdigest(), P3_RESULT_SHA256["holdout_lock.json"])

    def test_the_consumed_p3_holdouts_stay_refused(self):
        current = frozen_hash(FROZEN_PARAMS)
        for spec in ("holdout", "perturbed-holdout"):
            self.assertIn("already run", check_holdout_allowed(spec, current, LOCK_PATH, False, FROZEN_PARAMS))


class P4ArmTests(unittest.TestCase):
    def test_p3_and_p4_arms_give_identical_rows(self):
        p3, _ = run_benchmark.play_arm("P3", "official", [3], 60)
        p4, _ = run_benchmark.play_arm("P4", "official", [3], 60)
        identity = run_benchmark.row_identity(p3, p4)
        self.assertEqual((identity["identical"], identity["n"], identity["max_abs_score_diff"]), (60, 60, 0.0))
        self.assertIn("P3", arms.ARM_NAMES)
        self.assertIn("P4", arms.ARM_NAMES)

    def test_row_identity_detects_a_difference(self):
        a = {(1, "x"): {"score": 0.5}, (1, "y"): {"score": 0.1}}
        b = {(1, "x"): {"score": 0.5}, (1, "y"): {"score": 0.2}}
        identity = run_benchmark.row_identity(a, b)
        self.assertEqual((identity["identical"], identity["differing"]), (1, [[1, "y"]]))
        self.assertAlmostEqual(identity["max_abs_score_diff"], 10.0)


if __name__ == "__main__":
    unittest.main()
