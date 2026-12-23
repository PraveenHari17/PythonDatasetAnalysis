"""Exercise report comparison through the command-line interface."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
HEADER = "order_id,net_cents\n"


class ComparisonTests(unittest.TestCase):
    def compare(self, contents, exit_code):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "reported.csv"
            path.write_text(contents, encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "reconcile.py"),
                    "--compare",
                    str(path),
                    "--json",
                ],
                cwd=folder,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, exit_code, result.stderr)
        if exit_code == 2:
            self.assertTrue(result.stderr)
            self.assertEqual(result.stdout, "")
            return
        report = json.loads(result.stdout)
        self.assertEqual(report["totals"]["net_cents"], 21000)
        return report["comparison"]

    def test_order_of_rows_does_not_matter(self):
        comparison = self.compare(HEADER + "A102,4000\nA100,9500\nA101,7500\n", 0)
        self.assertEqual(comparison["differences"], [])
        self.assertEqual(comparison["difference_cents"], 0)

    def test_offsetting_errors_survive_a_matching_grand_total(self):
        sample = (ROOT / "sample" / "reported.csv").read_text(encoding="utf-8")
        comparison = self.compare(sample, 1)
        self.assertEqual(comparison["expected_total_cents"], 21000)
        self.assertEqual(comparison["reported_total_cents"], 21000)
        self.assertEqual(comparison["difference_cents"], 0)
        self.assertEqual(
            self.rows(comparison),
            [("A100", "mismatch", 9500, 10000), ("A101", "mismatch", 7500, 7000)],
        )

    def test_missing_order_and_unexpected_zero_are_distinct(self):
        comparison = self.compare(HEADER + "Z,0\nA102,4000\nA101,7500\n", 1)
        self.assertEqual(comparison["difference_cents"], -9500)
        self.assertEqual(
            self.rows(comparison),
            [("A100", "missing", 9500, None), ("Z", "unexpected", None, 0)],
        )

    def test_negative_reported_amount_is_a_valid_difference(self):
        comparison = self.compare(HEADER + "A100,9500\nA101,7500\nA102,-1\n", 1)
        self.assertEqual(comparison["difference_cents"], -4001)
        self.assertEqual(self.rows(comparison), [("A102", "mismatch", 4000, -1)])

    def test_malformed_reports_fail_without_partial_output(self):
        cases = {
            "missing header": "A100,9500\n",
            "wrong header": "order_id,net\nA100,9500\n",
            "duplicate ID": HEADER + "A100,9500\nA100,9500\n",
            "fractional cents": HEADER + "A100,12.5\n",
            "blank amount": HEADER + "A100,\n",
            "blank ID": HEADER + ",100\n",
        }
        for case, contents in cases.items():
            with self.subTest(case=case):
                self.compare(contents, 2)

    @staticmethod
    def rows(comparison):
        return [
            (d["order_id"], d["status"], d["expected_cents"], d["reported_cents"])
            for d in comparison["differences"]
        ]
