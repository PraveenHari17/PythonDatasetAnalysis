"""Check SQL equivalence and row counts without assuming a particular runtime."""

import sqlite3
import unittest
from contextlib import closing

from benchmark import load_case, measure, read_queries
from reconcile import SCHEMA


class BenchmarkTests(unittest.TestCase):
    def test_equal_input_sizes_produce_different_pair_counts(self):
        for lines, refunds, pairs in [(1, 1, 100), (50, 1, 5000), (25, 26, 65000)]:
            with self.subTest(lines=lines), closing(sqlite3.connect(":memory:")) as db:
                expected = load_case(db, lines, refunds)
                self.assertEqual(len(expected), 100)
                self.assertEqual(sum(row[5] for row in expected), 740000)
                count = db.execute(
                    "SELECT COUNT(*) FROM lines LEFT JOIN refunds USING (order_id)"
                ).fetchone()[0]
                self.assertEqual(count, pairs)
                for name, query in read_queries().items():
                    self.assertEqual(db.execute(query).fetchall(), expected, name)

    def test_equal_amounts_are_distinct_and_unmatched_sales_survive(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(SCHEMA)
            db.executemany(
                "INSERT INTO lines VALUES (?, ?, ?, ?)",
                [("A", "1", 2, 50), ("A", "2", 1, 100), ("B", "1", 3, 25)],
            )
            db.executemany(
                "INSERT INTO refunds VALUES (?, ?, ?)",
                [("r1", "A", 100), ("r2", "A", 100)],
            )
            # A's raw net is also zero. Check gross and refunds separately.
            expected = [("A", 2, 200, 2, 200, 0, 0), ("B", 1, 75, 0, 0, 75, 75)]
            for name, query in read_queries().items():
                self.assertEqual(db.execute(query).fetchall(), expected, name)

    def test_wrong_result_aborts_measurement(self):
        with (
            closing(sqlite3.connect(":memory:")) as db,
            self.assertRaisesRegex(ValueError, "disagrees"),
        ):
            measure(db, {"Incorrect": "SELECT 0"}, [(1,)])
