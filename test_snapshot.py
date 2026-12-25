"""Verify the SQLite file from a separate process and connection."""

import json
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.snapshot = self.folder / "order audit.sqlite"

    def run_cli(self, *args, exit_code=0):
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(ROOT / "reconcile.py"),
                "--snapshot",
                self.snapshot.name,
                *args,
            ],
            cwd=self.folder,
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        self.assertEqual(result.returncode, exit_code, result.stderr)
        if exit_code == 2:
            self.assertTrue(result.stderr)
            self.assertEqual(result.stdout, "")
        return result.stdout

    def test_reopened_snapshot_matches_json_and_view_tracks_source_rows(self):
        report = json.loads(self.run_cli("--json"))
        self.assertTrue(self.snapshot.is_file())
        with closing(sqlite3.connect(self.snapshot)) as db:
            db.row_factory = sqlite3.Row
            kind = "SELECT type FROM sqlite_master WHERE name = 'order_totals'"
            self.assertEqual(db.execute(kind).fetchone()[0], "view")
            queries = {
                "lines": "SELECT * FROM lines ORDER BY order_id, line_id",
                "refunds": "SELECT * FROM refunds ORDER BY refund_id",
                "orders": "SELECT * FROM order_totals ORDER BY order_id",
            }
            for key, query in queries.items():
                self.assertEqual([dict(row) for row in db.execute(query)], report[key])

            # A102 starts with no refunds. Change only this temporary database.
            net = "SELECT net_cents FROM order_totals WHERE order_id = 'A102'"
            self.assertEqual(db.execute(net).fetchone()[0], 4000)
            db.execute("INSERT INTO refunds VALUES ('R04', 'A102', 125)")
            self.assertEqual(db.execute(net).fetchone()[0], 3875)

    def test_existing_file_is_preserved(self):
        for contents in (b"", b"existing data"):
            with self.subTest(contents=contents):
                self.snapshot.write_bytes(contents)
                self.run_cli(exit_code=2)
                self.assertEqual(self.snapshot.read_bytes(), contents)

    def test_invalid_source_leaves_no_snapshot(self):
        (self.folder / "lines.csv").write_text(
            "order_id,line_id,quantity,unit_cents\nA,1,1,100\n", encoding="utf-8"
        )
        (self.folder / "refunds.csv").write_text(
            "refund_id,order_id,amount_cents\nR,A,101\n", encoding="utf-8"
        )
        self.run_cli(".", exit_code=2)
        self.assertFalse(self.snapshot.exists())

    def test_invalid_comparison_leaves_no_snapshot(self):
        (self.folder / "bad.csv").write_text(
            "order_id,net_cents\nA,x\n", encoding="utf-8"
        )
        self.run_cli("--compare", "bad.csv", exit_code=2)
        self.assertFalse(self.snapshot.exists())

    def test_comparison_mismatch_preserves_validated_source_amounts(self):
        self.run_cli("--compare", str(ROOT / "sample" / "reported.csv"), exit_code=1)
        self.assertTrue(self.snapshot.is_file())
        with closing(sqlite3.connect(self.snapshot)) as db:
            rows = db.execute("SELECT order_id, net_cents FROM order_totals")
            self.assertEqual(dict(rows), {"A100": 9500, "A101": 7500, "A102": 4000})
