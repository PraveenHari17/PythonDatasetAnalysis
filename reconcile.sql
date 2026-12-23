-- Each input can have several rows per order. Collapse each one independently.
WITH sales AS (
    SELECT order_id,
           COUNT(*) AS line_count,
           SUM(quantity * unit_cents) AS gross_cents
    FROM lines
    GROUP BY order_id
),
credits AS (
    SELECT order_id,
           COUNT(*) AS refund_count,
           SUM(amount_cents) AS refund_cents
    FROM refunds
    GROUP BY order_id
),
per_order AS (
    SELECT s.order_id, s.line_count, s.gross_cents,
           COALESCE(c.refund_count, 0) AS refund_count,
           COALESCE(c.refund_cents, 0) AS refund_cents
    FROM sales AS s
    LEFT JOIN credits AS c ON c.order_id = s.order_id
)
SELECT *,
       gross_cents - refund_cents AS net_cents,
       -- Diagnostic only. Predict the result of joining raw rows without
       -- building the Cartesian product. A LEFT JOIN keeps unmatched sales.
       gross_cents * MAX(1, refund_count) - refund_cents * line_count AS naive_net_cents
FROM per_order
ORDER BY order_id;
