"""Explore a UTF-8 CSV or filter records to standard output or a new file."""

import argparse
import csv
import sys
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from exports import staged_export

SAMPLE = Path(__file__).resolve().with_name("data.csv")


def checked_rows(reader, width):
    for row in reader:
        if not row:
            continue
        if len(row) != width:
            raise ValueError(
                f"Line {reader.line_num} has {len(row)} fields, expected {width}"
            )
        yield row


@contextmanager
def open_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        header = next(reader, None)
        if not header or any(not name.strip() for name in header):
            raise ValueError("Expected a header with a name for every column")
        if len(set(header)) != len(header):
            raise ValueError("Column names must be unique")
        yield header, checked_rows(reader, len(header))


@contextmanager
def csv_output(destination: Path | None):
    if destination is None:
        yield sys.stdout
        return
    with (
        staged_export(destination) as staged,
        staged.open("w", encoding="utf-8", newline="") as output,
    ):
        yield output


def search_data(path, query, output, *, where=()):
    """Apply exact column filters before an optional substring search."""
    if query is not None and not query.strip():
        raise ValueError("Enter a nonempty search term")
    needle = query.casefold() if query is not None else None
    writer = csv.writer(output)
    with open_csv(path) as (header, rows):
        # Resolve column names once, before emitting even the header.
        positions = {name: i for i, name in enumerate(header)}
        filters = []
        for column, value in where:
            if column not in positions:
                raise ValueError(
                    f"Unknown column {column!r}. Choose from {', '.join(header)}"
                )
            filters.append((positions[column], value))

        writer.writerow(header)
        for row in rows:
            if filters and any(row[i] != value for i, value in filters):
                continue
            if needle is None or any(needle in cell.casefold() for cell in row):
                writer.writerow(row)


def visualize_data(path, column):
    with open_csv(path) as (header, rows):
        if column not in header:
            raise ValueError(f"Choose a column from {', '.join(header)}")
        index = header.index(column)
        counts = Counter(row[index] for row in rows if row[index])
    if not counts:
        raise ValueError(f"No values to plot in {column}")
    try:
        import matplotlib.pyplot as plt
    except ImportError as exc:
        raise ValueError("For charts, run python -m pip install matplotlib") from exc

    labels, values = zip(*counts.most_common(), strict=True)
    fig, ax = plt.subplots(figsize=(10, 6))
    ax.bar(labels, values)
    ax.set(title=f"Distribution of {column}", xlabel=column, ylabel="Count")
    ax.tick_params(axis="x", labelrotation=45)
    fig.tight_layout()
    plt.show()
    plt.close(fig)


def explore(path):
    with open_csv(path) as (header, _):
        print(f"{path.name} | Columns: {', '.join(header)}")
    while True:
        print("\n1. Search data\n2. Visualize data\n3. Exit")
        choice = input("Enter your choice: ").strip()
        try:
            if choice == "1":
                search_data(path, input("Enter search query: "), sys.stdout)
            elif choice == "2":
                visualize_data(path, input("Column to plot: "))
            elif choice == "3":
                return
            else:
                print("Choose 1, 2 or 3.")
        except ValueError as exc:
            print(exc, file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", nargs="?", type=Path, default=SAMPLE)
    parser.add_argument(
        "--search",
        metavar="TEXT",
        help="Find a case-insensitive substring in any field",
    )
    parser.add_argument(
        "--where",
        nargs=2,
        metavar=("COLUMN", "VALUE"),
        action="append",
        default=[],
        help="Match an exact, case-sensitive field. Repeat to require every match.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        metavar="FILE",
        help="Save matches to a new CSV file after checking all input rows.",
    )
    args = parser.parse_args()
    try:
        if args.search is None and not args.where:
            if args.output is not None:
                parser.error("--output requires --search or --where")
            explore(args.file)
        else:
            with csv_output(args.output) as output:
                search_data(args.file, args.search, output, where=args.where)
    except EOFError:
        return
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    # Let csv.writer handle line endings, including quoted newlines on Windows.
    sys.stdout.reconfigure(encoding="utf-8", newline="")
    main()
