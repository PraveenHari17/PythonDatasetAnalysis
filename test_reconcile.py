"""Reconciliation checks using only synthetic CSV data."""

import random
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from reconcile import ROOT, SCHEMA, analyze

LINE_HEADER = "order_id,line_id,quantity,unit_cents\n"
REFUND_HEADER = "refund_id,order_id,amount_cents\n"
ONE_LINE = "A,1,2,500\n"


class ReconciliationTests(unittest.TestCase):
    def run_report(
        self,
        lines=ONE_LINE,
        refunds="",
        *,
        line_header=LINE_HEADER,
        refund_header=REFUND_HEADER,
    ):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "lines.csv").write_text(line_header + lines, encoding="utf-8")
            (root / "refunds.csv").write_text(refund_header + refunds, encoding="utf-8")
            return analyze(root)

    def assert_amounts(self, row, gross, refunded, net, naive):
        self.assertEqual(row["gross_cents"], gross)
        self.assertEqual(row["refund_cents"], refunded)
        self.assertEqual(row["net_cents"], net)
        self.assertEqual(row["naive_net_cents"], naive)

    def test_multiple_lines_and_refunds_full_refund_and_no_refund(self):
        # Line IDs are scoped to the order. Input order should not affect output.
        report = self.run_report(
            lines="C,1,1,400\nA,2,1,250\nB,1,1,800\nA,1,2,500\n",
            refunds="r1,A,130\nr2,B,800\nr3,A,170\n",
        )
        orders = report["orders"]
        self.assertEqual([row["order_id"] for row in orders], ["A", "B", "C"])
        # A direct join produces four rows for A, counting each amount twice.
        self.assert_amounts(orders[0], 1250, 300, 950, 1900)
        self.assert_amounts(orders[1], 800, 800, 0, 0)
        self.assert_amounts(orders[2], 400, 0, 400, 400)
        self.assert_amounts(report["totals"], 2450, 1100, 1350, 2300)

    def test_header_only_refunds_keep_every_sale(self):
        report = self.run_report(lines="A,1,3,101\nA,2,2,50\n")
        self.assert_amounts(report["totals"], 403, 0, 403, 403)

    def test_sample_predicts_the_actual_raw_join(self):
        report = analyze(ROOT / "sample", include_rows=True)
        self.assert_amounts(report["totals"], 24000, 3000, 21000, 30000)
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(SCHEMA)
            db.executemany(
                "INSERT INTO lines VALUES (:order_id, :line_id, :quantity, :unit_cents)",
                report["lines"],
            )
            db.executemany(
                "INSERT INTO refunds VALUES (:refund_id, :order_id, :amount_cents)",
                report["refunds"],
            )
            raw = db.execute("""
                SELECT order_id, SUM(quantity * unit_cents - COALESCE(amount_cents, 0))
                FROM lines LEFT JOIN refunds USING (order_id)
                GROUP BY order_id
                ORDER BY order_id
            """).fetchall()
        predicted = [(r["order_id"], r["naive_net_cents"]) for r in report["orders"]]
        self.assertEqual(predicted, raw)

    def test_one_refund_is_subtracted_only_once(self):
        report = self.run_report(lines="A,1,1,300\nA,2,1,700\n", refunds="r1,A,175\n")
        self.assert_amounts(report["totals"], 1000, 175, 825, 650)

    def test_mixed_orders_match_independent_sums(self):
        rng = random.Random(42)
        lines, refunds = [], []
        gross = returned = naive = 0
        for order in range(1, 41):
            line_count = rng.randint(1, 5)
            refund_count = rng.randint(0, 4)
            sales = credits = 0
            for line in range(1, line_count + 1):
                qty, price = rng.randint(1, 4), rng.randint(500, 10000)
                lines.append(f"{order},{line},{qty},{price}\n")
                sales += qty * price
            for refund in range(1, refund_count + 1):
                amount = rng.randint(1, 100)
                refunds.append(f"r{order}-{refund},{order},{amount}\n")
                credits += amount
            gross += sales
            returned += credits
            naive += sales * max(1, refund_count) - credits * line_count

        report = self.run_report("".join(lines), "".join(refunds))
        self.assertEqual(len(report["orders"]), 40)
        self.assert_amounts(report["totals"], gross, returned, gross - returned, naive)

    def test_invalid_input_is_rejected(self):
        cases = {
            "missing sales header": {"line_header": ""},
            "missing refund header": {"refund_header": ""},
            "no sales": {"lines": ""},
            "control in ID": {"lines": "A\tB,1,1,10\n"},
            "product overflow": {"lines": "A,1,2,9223372036854775807\n"},
            "sum overflow": {"lines": "A,1,1,9223372036854775807\nA,2,1,1\n"},
            "missing field": {"lines": "A,1,2\n"},
            "extra field": {"refunds": "r1,A,5,extra\n"},
            "blank order": {"lines": ",1,1,100\n"},
            "blank line": {"lines": "A,,1,100\n"},
            "blank refund": {"refunds": ",A,10\n"},
            "zero quantity": {"lines": "A,1,0,100\n"},
            "fractional quantity": {"lines": "A,1,1.5,100\n"},
            "negative price": {"lines": "A,1,1,-100\n"},
            "fractional price": {"lines": "A,1,1,1.25\n"},
            "zero refund": {"refunds": "r1,A,0\n"},
            "fractional refund": {"refunds": "r1,A,1.25\n"},
            "duplicate line": {"lines": ONE_LINE + "A,1,1,100\n"},
            "duplicate refund across orders": {
                "lines": ONE_LINE + "B,1,1,100\n",
                "refunds": "r1,A,10\nr1,B,10\n",
            },
            "unknown order": {"refunds": "r1,B,100\n"},
            "cumulative over-refund": {"refunds": "r1,A,750\nr2,A,251\n"},
        }
        for reason, inputs in cases.items():
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                self.run_report(**inputs)


if __name__ == "__main__":
    unittest.main()
