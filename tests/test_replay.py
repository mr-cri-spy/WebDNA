import json
from pathlib import Path
import subprocess
import sys
import unittest

from webdna import replay


ROOT = Path(__file__).resolve().parents[1]
SCENARIO = ROOT / "examples/quote.json"


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(SCENARIO.read_text(encoding="utf-8"))

    def test_cli_targets_only_the_affected_quote(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "webdna.py"), str(SCENARIO)],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(json.loads(result.stdout), [{
            "answer_id": "A-price", "source": "catalog-snapshot", "entity": "A",
            "field": "price", "status": "changed",
            "before": "₹500 per item", "after": "₹500 per case",
        }])

    def test_layout_only_is_not_a_fact_change(self):
        self.data["after"] = [
            {**row, "evidence": f"New layout: {row['evidence']}"}
            for row in reversed(self.data["before"])
        ]
        self.assertEqual(replay(**self.data), [])

    def test_missing_unit_is_not_an_asserted_change(self):
        self.data["after"][0].update(unit=None, evidence="₹500")
        self.data["answers"].append(self.data["answers"][0].copy())
        flags = replay(**self.data)
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0]["answer_id"], "A-price")
        self.assertEqual(flags[0]["status"], "needs_verification")
        self.assertEqual(flags[0]["after"], "₹500")
        self.assertEqual(replay(**self.data), flags)

    def test_missing_row_and_source_identity(self):
        row = self.data["after"].pop(0)
        self.data["after"].append({**row, "source": "other-catalog"})
        result = replay(**self.data)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["answer_id"], "A-price")
        self.assertEqual(result[0]["status"], "needs_verification")
        self.assertIsNone(result[0]["after"])

    def test_duplicate_evidence_is_rejected(self):
        self.data["after"].append(self.data["after"][0].copy())
        with self.assertRaisesRegex(ValueError, "Duplicate fact"):
            replay(**self.data)


if __name__ == "__main__":
    unittest.main()
