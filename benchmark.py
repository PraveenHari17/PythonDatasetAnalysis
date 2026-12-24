"""Compare two correct order queries while varying the number of rows per order."""

import platform
import sqlite3
from contextlib import closing
from statistics import median
from time import perf_counter_ns

from reconcile import ROOT, SCHEMA

ORDER_COUNT = 100
GROSS_CENTS = 10_000
REFUND_CENTS = 2_600
CASES = ((1, 1), (50, 1), (25, 26))
REPEATS = 6


def read_queries():
    return {
        "Join first": (ROOT / "join_first.sql").read_text(encoding="utf-8"),
        "Group first": (ROOT / "reconcile.sql").read_text(encoding="utf-8"),
    }


def load_case(db, lines, refunds):
    """Split the same sale and credit evenly across distinct source IDs."""
    if lines < 1 or refunds < 1:
        raise ValueError("Each benchmark order needs at least one line and refund")
    if GROSS_CENTS % lines or REFUND_CENTS % refunds:
        raise ValueError("Choose counts that split both amounts into whole cents")
    db.executescript(SCHEMA)
    orders = [f"A{i:03d}" for i in range(ORDER_COUNT)]
    db.executemany(
        "INSERT INTO lines VALUES (?, ?, 1, ?)",
        ((order, i, GROSS_CENTS // lines) for order in orders for i in range(lines)),
    )
    db.executemany(
        "INSERT INTO refunds VALUES (?, ?, ?)",
        (
            (f"{order}-{i}", order, REFUND_CENTS // refunds)
            for order in orders
            for i in range(refunds)
        ),
    )
    db.commit()
    # Expected values come from the fixture, independently of either SQL query.
    return [
        (
            order,
            lines,
            GROSS_CENTS,
            refunds,
            REFUND_CENTS,
            GROSS_CENTS - REFUND_CENTS,
            GROSS_CENTS * refunds - REFUND_CENTS * lines,
        )
        for order in orders
    ]


def measure(db, queries, expected):
    """Warm each query, then alternate which one goes first on each pass."""
    samples = {name: [] for name in queries}
    for run in range(REPEATS + 1):
        sequence = reversed(queries) if run % 2 else queries
        for name in sequence:
            start = perf_counter_ns()
            rows = db.execute(queries[name]).fetchall()
            elapsed = perf_counter_ns() - start
            if rows != expected:
                raise ValueError(f"{name} disagrees with the synthetic orders")
            if run:
                samples[name].append(elapsed / 1_000_000)
    return {name: median(times) for name, times in samples.items()}


def main():
    queries = read_queries()
    print(f"Python {platform.python_version()} | SQLite {sqlite3.sqlite_version}")
    print(f"{ORDER_COUNT} orders per case | median of {REPEATS} warm runs")
    print("Lines/order  Refunds/order  Source rows  Strategy     Join rows   Median ms")
    for lines, refunds in CASES:
        with closing(sqlite3.connect(":memory:")) as db:
            expected = load_case(db, lines, refunds)
            timings = measure(db, queries, expected)
            # The grouped query emits exactly one joined row per order.
            raw_count = db.execute(
                "SELECT COUNT(*) FROM lines LEFT JOIN refunds USING (order_id)"
            ).fetchone()[0]
            counts = {"Join first": raw_count, "Group first": len(expected)}
            source_rows = ORDER_COUNT * (lines + refunds)
            for name, ms in timings.items():
                print(
                    f"{lines:>11}  {refunds:>13}  {source_rows:>11,}  "
                    f"{name:<11} {counts[name]:>10,}  {ms:>10.2f}"
                )


if __name__ == "__main__":
    main()
