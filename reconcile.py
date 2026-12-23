"""Reconcile order lines and refunds from two CSV files using SQLite."""

import argparse
import csv
import json
import sqlite3
from contextlib import closing
from pathlib import Path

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


def read_rows(path, header):
    """Trim fields and validate the contract before SQLite can coerce types."""
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        if next(reader, None) != header:
            raise ValueError(f"{path.name} requires the header {','.join(header)}")
        for row in reader:
            fields = [cell.strip() for cell in row]
            location = f"{path.name} line {reader.line_num}"
            if len(fields) != len(header) or not all(fields):
                raise ValueError(f"{location} requires {len(header)} nonempty fields")
            for i, field in enumerate(header):
                if field.endswith("_id"):
                    if not fields[i].isprintable():
                        raise ValueError(f"{location} requires a printable {field}")
                    continue
                value = fields[i]
                if not value.isascii() or not value.isdecimal() or int(value) <= 0:
                    raise ValueError(
                        f"{location} requires a positive integer for {field}"
                    )
                fields[i] = int(value)
            yield fields


def analyze(directory: Path, *, include_rows: bool = False) -> dict:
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
                ),
            )
            db.executemany(
                "INSERT INTO refunds VALUES (?, ?, ?)",
                read_rows(
                    directory / "refunds.csv", ["refund_id", "order_id", "amount_cents"]
                ),
            )
            orphan = db.execute(
                "SELECT order_id FROM refunds EXCEPT SELECT order_id FROM lines LIMIT 1"
            ).fetchone()
            if orphan:
                raise ValueError(f"Refund refers to unknown order {orphan[0]}")
            query = (ROOT / "reconcile.sql").read_text(encoding="utf-8")
            orders = [dict(row) for row in db.execute(query)]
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
        if include_rows:
            report["lines"] = [
                dict(row)
                for row in db.execute("SELECT * FROM lines ORDER BY order_id, line_id")
            ]
            report["refunds"] = [
                dict(row)
                for row in db.execute("SELECT * FROM refunds ORDER BY refund_id")
            ]
        return report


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
    args = parser.parse_args()
    try:
        report = analyze(args.directory, include_rows=args.json)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report)


if __name__ == "__main__":
    main()
