"""Trace one synthetic order through both CLIs and the saved SQLite view."""

import json
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent


class OrderAuditTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def run_cli(self, script, *args, exit_code=0):
        result = subprocess.run(
            [sys.executable, "-B", "-S", ROOT / script, *args],
            cwd=self.folder,
            capture_output=True,
            check=False,
            timeout=15,
        )
        self.assertEqual(result.returncode, exit_code, result.stderr)
        self.assertEqual(result.stderr, b"")
        return result.stdout

    def audit_order(self, order_id, *, exit_code):
        for name in ("lines.csv", "refunds.csv", "reported.csv"):
            stdout = self.run_cli(
                "main.py",
                ROOT / "sample" / name,
                "--where",
                "order_id",
                order_id,
                "--output",
                name,
            )
            self.assertEqual(stdout, b"")

        snapshot = self.folder / "audit.sqlite"
        output = self.run_cli(
            "reconcile.py",
            ".",
            "--compare",
            "reported.csv",
            "--snapshot",
            snapshot,
            "--json",
            exit_code=exit_code,
        )
        report = json.loads(output)
        self.assertEqual([row["order_id"] for row in report["orders"]], [order_id])
        self.assertEqual(
            report["orders"][0]["net_cents"], report["totals"]["net_cents"]
        )
        with closing(sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            saved = [dict(row) for row in db.execute("SELECT * FROM order_totals")]
        self.assertEqual(saved, report["orders"])
        return report

    def test_two_lines_and_two_refunds_expose_a_five_dollar_overstatement(self):
        report = self.audit_order("A100", exit_code=1)
        self.assertEqual(len(report["lines"]), 2)
        self.assertEqual(len(report["refunds"]), 2)
        self.assertEqual(report["totals"]["net_cents"], 9500)
        self.assertEqual(report["totals"]["naive_net_cents"], 19000)
        self.assertEqual(
            report["comparison"]["differences"],
            [
                {
                    "order_id": "A100",
                    "status": "mismatch",
                    "expected_cents": 9500,
                    "reported_cents": 10000,
                }
            ],
        )

    def test_header_only_refund_export_keeps_the_sale(self):
        report = self.audit_order("A102", exit_code=0)
        self.assertEqual(report["refunds"], [])
        self.assertEqual(report["totals"]["net_cents"], 4000)
        self.assertEqual(report["comparison"]["differences"], [])
