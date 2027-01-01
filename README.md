# Why a SQL join added $90 to net sales

A shop sold $240 of goods and refunded $30. Joining the two CSVs on order ID and summing the result reports **$300** in net sales. The correct answer is **$210**.

[Explore the three orders](https://praveenhari17.github.io/order-audit/) · [Read the SQL](reconcile.sql) · [Query a snapshot](#query-a-snapshot) · [Compare query strategies](#how-many-rows-does-the-join-produce) · [Test the full pipeline](#test-the-full-pipeline)

## Reproduce the result

The example uses synthetic orders, Python 3.10+ and the SQLite library included with Python. Run these commands from a terminal.

```sh
git clone https://github.com/PraveenHari17/PythonDatasetAnalysis.git
cd PythonDatasetAnalysis
python reconcile.py
python -m unittest -v
```

| Order | Sales | Refunds | Raw join | Actual net | Error |
| :--- | ---: | ---: | ---: | ---: | ---: |
| A100 | $120 | $25 | $190 | $95 | +$95 |
| A101 | $80 | $5 | $70 | $75 | −$5 |
| A102 | $40 | $0 | $40 | $40 | $0 |
| **Total (CAD)** | **$240** | **$30** | **$300** | **$210** | **+$90** |

## Why the totals drift

The following query pairs each sales line with every refund on that order.

```sql
SELECT order_id,
       SUM(quantity * unit_cents - COALESCE(amount_cents, 0)) AS net_cents
FROM lines
LEFT JOIN refunds USING (order_id)
GROUP BY order_id;
```

For **A100**, two sales lines and two refunds create four pairs. Both sales and both refunds count twice. For **A101**, one refund matches two lines, so the query subtracts $5 twice. The errors partially cancel, which makes a check of the grand total alone unreliable.

[The fix](reconcile.sql) sums each table separately by order ID, then joins the two results. A left join keeps A102 even though it has no refunds. The query also predicts the raw join's result from the row counts, so it can diagnose the error without building every pair. A regression test runs the raw join on the sample to check that prediction.

## Can a bad join give the right answer?

Yes. Both queries report **$50 net** for [order B200](sample/cancellation). The raw join counts an extra $100 in sales and subtracts an extra $100 in refunds. Even a check of each order's net would miss this.

```sh
python reconcile.py sample/cancellation --explain-join
```

| B200 (CAD) | Sales | Refunds | Net |
| --- | ---: | ---: | ---: |
| Source records | $100 | $50 | $50 |
| Raw join | $200 | $150 | $50 |
| Overcount | $100 | $100 | $0 |

Three sales lines and two refunds produce six pairs. Each sale appears twice and each refund appears three times. The [diagnostic query](join_diagnostics.sql) uses these counts to check sales and refunds separately. It lists only orders where the raw join repeats an amount.

Run `python reconcile.py --explain-join` on the original batch to see how A100 and A101 produce the $90 error. Add `--json` to read the `join_diagnostics` array in cents. The [tests](test_join_diagnostics.py) check the predictions against an actual left join.

## How many rows does the join produce?

Two batches can each contain 5,100 source rows and still produce very different joins. Run the [SQLite benchmark](benchmark.py) from the repository root to see why.

```sh
python benchmark.py
```

Each batch contains 100 synthetic orders. Every order has $100 in sales and $26 in refunds, so both queries must return $74 per order. Only the number of records making up each amount changes.

| Lines per order | Refunds per order | Total source rows | Join rows before grouping | Join rows after grouping each input |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 200 | 100 | 100 |
| 50 | 1 | 5,100 | 5,000 | 100 |
| 25 | 26 | 5,100 | 65,000 | 100 |

The last two batches have the same input size. The raw join pairs each line with every refund on its order, so changing the split from 50 × 1 to 25 × 26 creates **13 times as many pairs**. Both strategies still return 100 orders.

- [Join first](join_first.sql) uses `ROW_NUMBER()` to count each source ID once across the pairs. Two items can have the same price, so summing distinct prices would lose valid sales.
- [Group first](reconcile.sql) joins one sales total to one refund total per order. This works because the report only needs order-level results.

The benchmark checks every output column against the generated orders. It warms each query once, alternates execution order and reports the median of six runs including result retrieval. Setup and validation are outside the timer. The row counts describe the join results. Runtime also depends on sorting, grouping, hardware and SQLite version, so the [tests](test_benchmark.py) check counts and correctness without a speed threshold.

## Can the total match while individual orders are wrong?

Yes. A separate [synthetic export](sample/reported.csv) and the source data both show $210 in net sales. Comparing each order reveals **$10 in absolute differences**.

```sh
python reconcile.py --compare sample/reported.csv
```

```text
Expected $210.00 | Reported $210.00 | Difference $0.00 (CAD)
Orders flagged 2 | Sum of absolute differences $10.00 (CAD)
Order  Status         Expected     Reported
A100   mismatch         $95.00      $100.00
A101   mismatch         $75.00       $70.00
```

A100 is $5 too high and A101 is $5 too low. Those errors cancel in the grand total. Taking the absolute value **before** summing counts both discrepancies. The $10 measures how much the order records disagree, even though net sales are unchanged.

The command exits with **1** because two orders disagree. To see it pass, copy the export and change A100 to `9500` and A101 to `7500`, then compare the corrected file.

Use the header `order_id,net_cents` with one row per order and signed integer cents. The check compares IDs in both directions, regardless of row order. A missing order and a reported zero are different. Duplicate IDs make the export ambiguous and fail validation.

Add `--json` to read these fields in `comparison`.

| Field | Meaning | Sample |
| --- | --- | --- |
| `difference_cents` | Reported total minus expected total | 0 |
| `sum_absolute_differences_cents` | Sum of the absolute differences across all order IDs | 1000 |
| `differences` | Each flagged ID, its status (`missing`, `unexpected` or `mismatch`) and both amounts | A100 and A101 |

The calculation treats a missing amount as zero. The detail row keeps that amount as `null`. If a $95 sale moves to the wrong ID, the missing ID and the unexpected ID each contribute $95 to the absolute sum. Even an extra ID worth $0 fails the check, so use the [exit code](test_compare.py) to decide whether the report passes.

| Exit | Meaning |
| --- | --- |
| 0 | Every order matches. |
| 1 | The input is valid and at least one order differs. |
| 2 | A file or argument is invalid. Errors go to standard error. |

## Try another batch

Put two UTF-8 CSV files in the same directory, using these exact headers.

| File | Header | Rule |
| --- | --- | --- |
| [lines.csv](sample/lines.csv) | `order_id,line_id,quantity,unit_cents` | Each line ID is unique within its order. |
| [refunds.csv](sample/refunds.csv) | `refund_id,order_id,amount_cents` | Each refund ID is unique across all orders. A header alone is valid. |

```sh
python reconcile.py path/to/batch
python reconcile.py --json > report.json
```

The second command exports the bundled sample, including source rows and totals in cents. Add the directory argument to export another batch.

The [loader](reconcile.py) rejects missing fields, duplicate keys, unknown orders, refunds above an order's gross sales, and nonpositive or fractional quantities and cents. It creates a fresh in-memory database for each run. Use small batches in a single currency. This example treats net sales as line totals less refunds and excludes taxes, shipping and exchange rates.

### Trace a duplicate key

The [conflicting export](sample/invalid/duplicate_order.csv) reports A100 twice, first at $100 and then at $95. Keeping the last row would make every order match and hide the conflict. Run the comparison to locate both records.

```sh
python reconcile.py --compare sample/invalid/duplicate_order.csv
```

```text
duplicate_order.csv line 5 repeats key (order_id) from line 2. Values differ in net_cents.
```

The command exits with code 2 and writes no report or snapshot. The loader keeps the first record for each key in memory while reading that file. It trims spaces and parses amounts and quantities as integers before comparing values. On a repeat, it lists the changed columns or says that all values match. [Tests](test_duplicate_keys.py) cover all three files and check that line numbers point to the start of each record.

## Query a snapshot

Save the sample as a standalone SQLite database to investigate the $90 discrepancy after the CLI exits.

```sh
python reconcile.py --snapshot audit.sqlite
```

Open `audit.sqlite` in a SQLite client and run this query. Each new snapshot includes the `join_diagnostics` view over [order_totals](reconcile.sql). The `lines` and `refunds` tables let you trace each amount back to its source.

```sql
SELECT order_id, joined_rows, extra_sales_cents, extra_refunds_cents, net_error_cents
FROM join_diagnostics
ORDER BY ABS(net_error_cents) DESC, order_id;
```

The two rows explain the difference in cents. A100 contributes +9,500 and A101 contributes −500.

Each export needs a new filename on a filesystem that supports hard links. The CLI validates the batch and finishes the backup before making the file visible. Existing files stay intact. Invalid input produces no snapshot. With `--compare`, a valid report that disagrees still saves the source database and exits with code 1. The external report stays out of the database. [Snapshot tests](test_snapshot.py) cover these cases.

## Trace an order in the source CSVs

Use the [CSV explorer](main.py) to inspect A100 before the join. A text search for `A100` can also find `A1000` or a mention in another field. For an audit, match the complete order ID in the correct column.

```sh
python main.py sample/lines.csv --where order_id A100
python main.py sample/refunds.csv --where order_id A100
```

The first command finds two sales lines and the second finds two refunds. Joining them on order ID creates the four pairs behind A100's $95 error.

Line IDs repeat across orders. To find the second line of A100, use both parts of the key.

```sh
python main.py sample/lines.csv --where order_id A100 --where line_id 2
```

```csv
order_id,line_id,quantity,unit_cents
A100,2,1,5000
```

Every `--where` condition must match. The explorer compares raw fields, preserving case, spaces and leading zeros. For example, `001` and `1` are different IDs. If an ID contains surrounding spaces, include those spaces in the filter even though the reconciliation loader trims them on import.

An unknown column fails before any output. Add `--search TEXT` to look for a literal, case-insensitive substring in any field of the selected rows, or use it alone to search the entire file.

Both modes use only the Python standard library. They read one record at a time and emit UTF-8 CSV with the header, even when no rows match. The [tests](test_explorer.py) cover quoted commas, multiline fields and punctuation such as `[`.

Use unique, nonblank column names. Invalid input exits with code 2. A malformed row can occur after earlier matches have been printed, so check the exit code before using streamed output.

Run `python main.py sample/lines.csv` for the interactive menu, or `python main.py` for the bundled [people sample](data.csv). The chart option requires `python -m pip install matplotlib` and a graphical desktop. Try plotting `order_id` to see how many lines each order contains.

### Save a filtered batch

Use `--output FILE` with `--where` or `--search` when another tool will read the CSV. To audit A100 on its own, start with a new folder and run each command only if the previous one succeeded.

```sh
mkdir a100
python main.py sample/lines.csv --where order_id A100 --output a100/lines.csv
python main.py sample/refunds.csv --where order_id A100 --output a100/refunds.csv
python reconcile.py a100
```

The two files contain two sales lines and two refunds. The audit reports $95 net and $190 from the raw join.

Shell redirection can leave a partial CSV if the last row is malformed. With `--output`, the explorer writes matches to a temporary file as it reads. After the last row passes validation, it closes the file and creates a hard link at the requested path. Each file appears complete or stays absent. An existing file stays intact, even if [two writers race](test_exports.py). This requires a filesystem that supports hard links, just like [SQLite snapshots](#query-a-snapshot).

## Test the full pipeline

```sh
python -m unittest -v test_pipeline
```

The [end-to-end tests](test_pipeline.py) filter all three sample CSVs by order ID, run the reconciliation CLI and reopen the SQLite snapshot read-only. They check that the saved view agrees with the JSON output and that the amounts match the sample.

- **A100** has two lines and two refunds. The raw join gives $190, the correct net is $95 and the external report says $100. The test expects exit code 1 for the $5 discrepancy.
- **A102** has no refunds. The filter writes a header-only refunds file, the left join keeps the $40 sale and the comparison exits with code 0.

The [GitHub Actions workflow](.github/workflows/tests.yml) runs the full suite on Linux and Windows for pushes and pull requests to `main`.
