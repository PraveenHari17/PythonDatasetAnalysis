-- Predict the raw LEFT JOIN from one row per order. Without refunds, each
-- sales line still appears once. Each refund appears once per sales line.
WITH effects AS (
    SELECT order_id,
           line_count * MAX(1, refund_count) AS joined_rows,
           gross_cents * MAX(0, refund_count - 1) AS extra_sales_cents,
           refund_cents * (line_count - 1) AS extra_refunds_cents,
           naive_net_cents - net_cents AS net_error_cents
    FROM order_totals
)
-- Equal overcounts cancel in the net, so check the two components separately.
SELECT *
FROM effects
WHERE extra_sales_cents > 0 OR extra_refunds_cents > 0;
