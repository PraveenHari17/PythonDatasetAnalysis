"""Trace repeated CSV keys to both source records before publishing a report."""

import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from reconcile import ROOT, analyze


class DuplicateKeyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.lines = self.folder / "lines.csv"
        self.refunds = self.folder / "refunds.csv"
        self.lines.write_text(
            "order_id,line_id,quantity,unit_cents\n"
            "A,1,1,700\nB,1,1,500\nA,01,2,100\na,1,1,800\n",
            encoding="utf-8",
        )
        self.refunds.write_text(
            "refund_id,order_id,amount_cents\nR1,A,100\nR2,B,100\n", encoding="utf-8"
        )

    def assert_rejected(self, *args, message):
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-S",
                ROOT / "reconcile.py",
                "--json",
                "--snapshot",
                "audit.sqlite",
                *args,
            ],
            cwd=self.folder,
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(message, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse((self.folder / "audit.sqlite").exists())

    def test_line_ids_keep_case_leading_zeros_and_order_scope(self):
        report = analyze(self.folder)
        self.assertEqual(
            [(row["order_id"], row["net_cents"]) for row in report["orders"]],
            [("A", 800), ("B", 400), ("a", 800)],
        )

    def test_equivalent_rows_are_rejected_after_trimming_and_integer_parsing(self):
        with self.lines.open("a", encoding="utf-8") as output:
            output.write(" A , 01 ,002,0100\n")
        self.assert_rejected(
            ".",
            message="lines.csv line 6 repeats key (order_id, line_id) from line 4. "
            "All values match after normalization.",
        )

    def test_refund_id_conflicts_across_orders_list_all_changed_fields(self):
        with self.refunds.open("a", encoding="utf-8") as output:
            output.write(" R1 ,B,200\n")
        self.assert_rejected(
            ".",
            message="refunds.csv line 4 repeats key (refund_id) from line 2. "
            "Values differ in order_id, amount_cents.",
        )

    def test_conflicting_report_fails_even_when_the_last_value_matches(self):
        self.assert_rejected(
            "--compare",
            ROOT / "sample" / "invalid" / "duplicate_order.csv",
            message="duplicate_order.csv line 5 repeats key (order_id) from line 2. "
            "Values differ in net_cents.",
        )

    def test_line_numbers_point_to_the_start_of_multiline_records(self):
        self.lines.write_text(
            'order_id,line_id,quantity,unit_cents\n"A\n",1,1,700\n'
            'B,1,1,500\nA,1,1,"800\n"\n',
            encoding="utf-8",
        )
        self.assert_rejected(
            ".",
            message="lines.csv line 5 repeats key (order_id, line_id) from line 2. "
            "Values differ in unit_cents.",
        )
