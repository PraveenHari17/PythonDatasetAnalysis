# Why a SQL join added $90 to net sales

A shop sold $240 of goods and refunded $30. Joining the two CSVs on order ID and summing the result reports **$300** in net sales. The correct answer is **$210**.

[Explore the three orders](https://praveenhari17.github.io/order-audit/) · [Read the SQL](reconcile.sql) · [Review the tests](test_reconcile.py)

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

## Original CSV explorer

For an interactive search and bar chart of the separate [people sample](data.csv), run the following from the repository root in a desktop environment.

```sh
python -m pip install pandas matplotlib
python main.py
```

Try searching for `engineer` or plotting the `Occupation` column.
