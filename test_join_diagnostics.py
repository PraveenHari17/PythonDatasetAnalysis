"""Check the predicted duplication against the rows of an actual raw join."""

import json
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from reconcile import ROOT, analyze


class JoinDiagnosticsTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [
                sys.executable,
                "-B",
                "-S",
                ROOT / "reconcile.py",
                "--explain-join",
                *args,
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        ).stdout

    def test_equal_net_still_exposes_both_overcounts(self):
        output = self.run_cli("sample/cancellation")
        self.assertIn("Raw join minus net (CAD): $0.00", output)
        self.assertEqual(
            output.splitlines()[-1].split(),
            ["B200", "6", "$100.00", "$100.00", "$0.00"],
        )

    def test_json_breaks_down_the_sample_error_and_omits_clean_orders(self):
        report = json.loads(self.run_cli("--json"))
        self.assertEqual(
            report["join_diagnostics"],
            [
                {
                    "order_id": "A100",
                    "joined_rows": 4,
                    "extra_sales_cents": 12000,
                    "extra_refunds_cents": 2500,
                    "net_error_cents": 9500,
                },
                {
                    "order_id": "A101",
                    "joined_rows": 2,
                    "extra_sales_cents": 0,
                    "extra_refunds_cents": 500,
                    "net_error_cents": -500,
                },
            ],
        )

    def test_snapshot_view_matches_the_raw_join_as_inputs_change(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "audit.sqlite"
            analyze(ROOT / "sample" / "cancellation", snapshot=path)
            with closing(sqlite3.connect(path)) as db:
                # Include one line with two refunds, two lines with no refunds,
                # and one line with one refund alongside the cancelling order.
                db.executemany(
                    "INSERT INTO lines VALUES (?, ?, 1, 500)",
                    [("C", "1"), ("D", "1"), ("D", "2"), ("E", "1")],
                )
                db.executemany(
                    "INSERT INTO refunds VALUES (?, ?, 100)",
                    [("r1", "C"), ("r2", "C"), ("r3", "E")],
                )
                actual = db.execute("""
                    WITH raw AS (
                        SELECT order_id, COUNT(*) AS pairs,
                               SUM(quantity * unit_cents) AS sales,
                               SUM(COALESCE(amount_cents, 0)) AS credits
                        FROM lines LEFT JOIN refunds USING (order_id)
                        GROUP BY order_id
                    )
                    SELECT order_id, pairs, sales - gross_cents, credits - refund_cents,
                           sales - credits - net_cents
                    FROM raw JOIN order_totals USING (order_id)
                    WHERE sales <> gross_cents OR credits <> refund_cents
                    ORDER BY order_id
                """).fetchall()
                predicted = db.execute(
                    "SELECT * FROM join_diagnostics ORDER BY order_id"
                ).fetchall()
                self.assertEqual(
                    actual, [("B200", 6, 10000, 10000, 0), ("C", 2, 500, 0, 500)]
                )
                self.assertEqual(predicted, actual)
