"""Reconcile order lines and refunds from two CSV files using SQLite."""

import argparse
import csv
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from exports import staged_export

ROOT = Path(__file__).resolve().parent
SCHEMA = """
    CREATE TABLE lines (
        order_id TEXT, line_id TEXT, quantity INTEGER, unit_cents INTEGER,
        PRIMARY KEY (order_id, line_id)
    );
    CREATE TABLE refunds (
        refund_id TEXT PRIMARY KEY, order_id TEXT, amount_cents INTEGER
    );
"""
MONEY = ("gross_cents", "refund_cents", "net_cents", "naive_net_cents")


def parse_row(row, header, location):
    """Trim fields and validate types before comparing records or loading SQLite."""
    fields = [cell.strip() for cell in row]
    if len(fields) != len(header) or not all(fields):
        raise ValueError(f"{location} requires {len(header)} nonempty fields")
    for i, field in enumerate(header):
        if field.endswith("_id"):
            if not fields[i].isprintable():
                raise ValueError(f"{location} requires a printable {field}")
            continue
        value = fields[i]
        # A report under review can contain a negative or zero net.
        signed = field == "net_cents"
        digits = value[1:] if signed and value[0] in "+-" else value
        if not digits.isascii() or not digits.isdecimal():
            raise ValueError(f"{location} requires an integer for {field}")
        fields[i] = int(value)
        if not signed and fields[i] <= 0:
            raise ValueError(f"{location} requires a positive {field}")
    return tuple(fields)


def read_rows(path, header, *, key_fields):
    """Validate one CSV and retain the first normalized record for each key."""
    key_indices = [header.index(name) for name in key_fields]
    first_seen = {}
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        if next(reader, None) != header:
            raise ValueError(f"{path.name} requires the header {','.join(header)}")
        while True:
            # A quoted record can span multiple physical lines.
            line = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                return
            location = f"{path.name} line {line}"
            fields = parse_row(row, header, location)
            key = tuple(fields[i] for i in key_indices)
            if key in first_seen:
                first_line, original = first_seen[key]
                changed = [
                    name
                    for name, old, new in zip(header, original, fields, strict=True)
                    if old != new
                ]
                detail = (
                    f"Values differ in {', '.join(changed)}."
                    if changed
                    else "All values match after normalization."
                )
                raise ValueError(
                    f"{location} repeats key ({', '.join(key_fields)}) "
                    f"from line {first_line}. {detail}"
                )
            first_seen[key] = (line, fields)
            yield fields


def write_snapshot(db: sqlite3.Connection, destination: Path):
    """Publish a finished database without ever replacing a previous export."""
    # The backup source must have no open write transaction.
    db.commit()
    with (
        staged_export(destination, label="Snapshot") as staged,
        closing(sqlite3.connect(staged)) as output,
    ):
        db.backup(output)


def analyze(
    directory: Path,
    *,
    include_rows: bool = False,
    compare: Path | None = None,
    snapshot: Path | None = None,
    explain_join: bool = False,
) -> dict:
    """Build an isolated report. A bad input invalidates the whole batch."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        try:
            db.executemany(
                "INSERT INTO lines VALUES (?, ?, ?, ?)",
                read_rows(
                    directory / "lines.csv",
                    ["order_id", "line_id", "quantity", "unit_cents"],
                    key_fields=("order_id", "line_id"),
                ),
            )
            db.executemany(
                "INSERT INTO refunds VALUES (?, ?, ?)",
                read_rows(
                    directory / "refunds.csv",
                    ["refund_id", "order_id", "amount_cents"],
                    key_fields=("refund_id",),
                ),
            )
            orphan = db.execute(
                "SELECT order_id FROM refunds EXCEPT SELECT order_id FROM lines LIMIT 1"
            ).fetchone()
            if orphan:
                raise ValueError(f"Refund refers to unknown order {orphan[0]}")
            query = (ROOT / "reconcile.sql").read_text(encoding="utf-8")
            db.execute("CREATE VIEW order_totals AS " + query)
            orders = [
                dict(row)
                for row in db.execute("SELECT * FROM order_totals ORDER BY order_id")
            ]
        except (csv.Error, sqlite3.IntegrityError, OverflowError) as exc:
            raise ValueError(f"Invalid input: {exc}") from exc
        except sqlite3.OperationalError as exc:
            if "integer overflow" not in str(exc):
                raise
            raise ValueError("Order total exceeds integer range") from exc

        if not orders:
            raise ValueError("Expected at least one order line")
        for row in orders:
            # SQLite may promote overflowing integer products to floating point.
            if any(type(row[key]) is not int for key in MONEY):
                raise ValueError(f"Amount exceeds integer range for {row['order_id']}")
            if row["net_cents"] < 0:
                raise ValueError(f"Refunds exceed sales for {row['order_id']}")
        totals = {key: sum(row[key] for row in orders) for key in MONEY}
        report = {"orders": orders, "totals": totals}
        if explain_join or snapshot is not None:
            diagnostics = (ROOT / "join_diagnostics.sql").read_text(encoding="utf-8")
            db.execute("CREATE VIEW join_diagnostics AS " + diagnostics)
        if explain_join:
            report["join_diagnostics"] = [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM join_diagnostics ORDER BY order_id"
                )
            ]
        if include_rows:
            report["lines"] = [
                dict(row)
                for row in db.execute("SELECT * FROM lines ORDER BY order_id, line_id")
            ]
            report["refunds"] = [
                dict(row)
                for row in db.execute("SELECT * FROM refunds ORDER BY refund_id")
            ]
        if compare is not None:
            report["comparison"] = compare_orders(orders, compare)
        if snapshot is not None:
            write_snapshot(db, snapshot)
        return report


def compare_orders(orders, path: Path) -> dict:
    """Check both directions so a missing order cannot hide behind a matching total."""
    expected = {row["order_id"]: row["net_cents"] for row in orders}
    reported = dict(
        read_rows(path, ["order_id", "net_cents"], key_fields=("order_id",))
    )

    differences = []
    absolute_total = 0
    for order_id in sorted(expected.keys() | reported.keys()):
        if order_id not in reported:
            status = "missing"
        elif order_id not in expected:
            status = "unexpected"
        elif expected[order_id] != reported[order_id]:
            status = "mismatch"
        else:
            continue
        # Default to zero only for arithmetic. Keep missing amounts as None below.
        absolute_total += abs(reported.get(order_id, 0) - expected.get(order_id, 0))
        differences.append(
            {
                "order_id": order_id,
                "status": status,
                "expected_cents": expected.get(order_id),
                "reported_cents": reported.get(order_id),
            }
        )

    expected_total = sum(expected.values())
    reported_total = sum(reported.values())
    return {
        "expected_total_cents": expected_total,
        "reported_total_cents": reported_total,
        "difference_cents": reported_total - expected_total,
        "sum_absolute_differences_cents": absolute_total,
        "differences": differences,
    }


def dollars(cents):
    whole, fraction = divmod(abs(cents), 100)
    return f"{'-' if cents < 0 else ''}${whole:,}.{fraction:02d}"


def print_report(report):
    rows = report["orders"]
    width = max(6, max(len(row["order_id"]) for row in rows))
    print(
        f"{'Order':<{width}} {'Sales':>12} {'Refunds':>12} {'Net':>12} {'Raw join':>12}"
    )
    for row in [*rows, {"order_id": "Total", **report["totals"]}]:
        amounts = " ".join(f"{dollars(row[key]):>12}" for key in MONEY)
        print(f"{row['order_id']:<{width}} {amounts}")
    totals = report["totals"]
    print(
        f"Raw join minus net (CAD): {dollars(totals['naive_net_cents'] - totals['net_cents'])}"
    )


def print_join_diagnostics(rows):
    if not rows:
        print("The raw join counts each sale and refund once.")
        return
    width = max(5, max(len(row["order_id"]) for row in rows))
    print("\nAmounts counted more than once by the raw join (CAD)")
    print(
        f"{'Order':<{width}} {'Joined rows':>12} {'Extra sales':>14} "
        f"{'Extra refunds':>14} {'Net error':>12}"
    )
    for row in rows:
        print(
            f"{row['order_id']:<{width}} {row['joined_rows']:>12} "
            f"{dollars(row['extra_sales_cents']):>14} "
            f"{dollars(row['extra_refunds_cents']):>14} "
            f"{dollars(row['net_error_cents']):>12}"
        )


def print_comparison(comparison):
    def display(cents):
        return dollars(cents) if cents is not None else "--"

    print(
        f"Expected {dollars(comparison['expected_total_cents'])} | "
        f"Reported {dollars(comparison['reported_total_cents'])} | "
        f"Difference {dollars(comparison['difference_cents'])} (CAD)"
    )
    differences = comparison["differences"]
    absolute_total = dollars(comparison["sum_absolute_differences_cents"])
    print(
        f"Orders flagged {len(differences)} | "
        f"Sum of absolute differences {absolute_total} (CAD)"
    )
    if not differences:
        print("All orders match.")
        return
    width = max(5, max(len(row["order_id"]) for row in differences))
    print(f"{'Order':<{width}}  {'Status':<10} {'Expected':>12} {'Reported':>12}")
    for row in differences:
        print(
            f"{row['order_id']:<{width}}  {row['status']:<10} "
            f"{display(row['expected_cents']):>12} {display(row['reported_cents']):>12}"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory",
        type=Path,
        nargs="?",
        default=ROOT / "sample",
        help="Folder containing lines.csv and refunds.csv",
    )
    parser.add_argument(
        "--json", action="store_true", help="Emit totals and source rows as JSON"
    )
    parser.add_argument(
        "--explain-join",
        action="store_true",
        help="Show sales and refunds repeated by the raw join, even when net sales match.",
    )
    parser.add_argument(
        "--compare",
        type=Path,
        metavar="FILE",
        help="Check reported order_id,net_cents against source orders. Exit 1 on differences.",
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        metavar="FILE",
        help="Save validated inputs, order totals and join diagnostics in a new SQLite file.",
    )
    args = parser.parse_args()
    try:
        report = analyze(
            args.directory,
            include_rows=args.json,
            compare=args.compare,
            snapshot=args.snapshot,
            explain_join=args.explain_join,
        )
    except (OSError, ValueError, sqlite3.Error, csv.Error) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(report, indent=2))
    elif args.compare:
        print_comparison(report["comparison"])
    else:
        print_report(report)
    if args.explain_join and not args.json:
        print_join_diagnostics(report["join_diagnostics"])
    if args.compare and report["comparison"]["differences"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
