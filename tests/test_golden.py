"""Step 0 gate (P4 Rev 3, section 9): the golden fixture was recorded from the frozen P3 code and reproduces the
committed P3 development benchmark results exactly. The fixture is pinned by digest so it can never be regenerated."""
import hashlib
import json
import statistics
import unittest

from tests import golden

FIXTURE_SHA256 = "4d9bfe69f9da669677124753c911135477bd4c900b7fc91905970b63908572b5"
RESULT_FILES = {"official": "dev_primary.json", "perturbed": "perturbed_dev.json"}


class GoldenFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = golden.load_fixture()

    def test_fixture_is_the_pinned_recording_of_the_frozen_p3_code(self):
        self.assertEqual(hashlib.sha256(golden.FIXTURE_PATH.read_bytes()).hexdigest(), FIXTURE_SHA256)
        self.assertEqual(self.fixture["frozen_hash"], golden.P3_FROZEN_HASH)
        self.assertEqual(self.fixture["format"], golden.FORMAT_VERSION)
        self.assertEqual(self.fixture["seeds"], {"official": list(range(10)), "perturbed": list(range(200, 210))})

    def test_fixture_reproduces_the_committed_p3_dev_aggregates_exactly(self):
        for family, name in RESULT_FILES.items():
            report = json.loads((golden.ROOT / "tests" / "benchmark" / "results" / name).read_text(encoding="utf-8"))
            expected = report["arms"]["A3"]["aggregate"]
            rows = list(self.fixture["families"][family].values())
            self.assertEqual(len(rows), expected["n"], family)
            self.assertEqual(len(rows), 2100, family)
            self.assertEqual(sum(1 for r in rows if r["deal"]), expected["deals"], family)
            self.assertEqual(100 * statistics.fmean(r["score"] for r in rows), expected["score"], family)
            self.assertEqual(statistics.fmean(r["value"] for r in rows), expected["value"], family)
            self.assertEqual((sum(r["policy"] for r in rows), sum(r["truth"] for r in rows)), (0, 0), family)
            self.assertEqual(sum(1 for r in rows if r["ended"] == "seller_walked"), expected["seller_walked"], family)
            self.assertEqual(sum(1 for r in rows if r["ended"] == "deadlock"), expected["deadlocks"], family)

    def test_every_p3_seller_text_is_empty_and_every_turn_has_a_ledger_digest(self):
        for family in ("official", "perturbed"):
            for key, row in self.fixture["families"][family].items():
                self.assertTrue(row["turns"], key)
                for turn in row["turns"]:
                    self.assertEqual(len(turn), 6, key)
                    self.assertEqual(turn[4], "", key)
                    self.assertEqual(len(turn[5]), 24, key)


if __name__ == "__main__":
    unittest.main()
