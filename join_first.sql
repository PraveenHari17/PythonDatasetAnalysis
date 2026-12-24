-- Comparison query for benchmark.py. Keep each source ID's amount once
-- even when it appears in several pairs. Equal prices can be separate sales.
WITH pairs AS (
    SELECT l.order_id, l.quantity * l.unit_cents AS sale, r.amount_cents AS refund,
           ROW_NUMBER() OVER (
               PARTITION BY l.order_id, l.line_id ORDER BY r.refund_id
           ) AS sale_copy,
           ROW_NUMBER() OVER (
               PARTITION BY l.order_id, r.refund_id ORDER BY l.line_id
           ) AS refund_copy
    FROM lines AS l
    LEFT JOIN refunds AS r ON r.order_id = l.order_id
),
per_order AS (
    SELECT order_id,
           COUNT(CASE WHEN sale_copy = 1 THEN 1 END) AS line_count,
           SUM(CASE WHEN sale_copy = 1 THEN sale ELSE 0 END) AS gross_cents,
           COUNT(CASE WHEN refund_copy = 1 THEN refund END) AS refund_count,
           SUM(CASE WHEN refund_copy = 1 THEN COALESCE(refund, 0) ELSE 0 END) AS refund_cents,
           SUM(sale - COALESCE(refund, 0)) AS naive_net_cents
    FROM pairs
    GROUP BY order_id
)
SELECT order_id, line_count, gross_cents, refund_count, refund_cents,
       gross_cents - refund_cents AS net_cents, naive_net_cents
FROM per_order
ORDER BY order_id;
