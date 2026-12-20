-- Run in the intended project schema. Expected result for every check is zero.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
WITH h AS (
 SELECT drop_id, count(*) FILTER (WHERE status='HELD') AS held,
        count(*) FILTER (WHERE status='PAID') AS sold
 FROM stock_hold GROUP BY drop_id
), balances AS (
 SELECT member_id,sum(change_amount) AS balance FROM point_ledger GROUP BY member_id
)
SELECT 'stock' AS check_name,count(*) AS violations
FROM drop_event d LEFT JOIN h USING(drop_id)
WHERE d.available_qty+d.held_qty+d.sold_qty<>d.total_qty
   OR d.held_qty<>coalesce(h.held,0) OR d.sold_qty<>coalesce(h.sold,0)
UNION ALL
SELECT 'duplicate_active',count(*) FROM (
 SELECT drop_id,member_id FROM stock_hold WHERE status IN ('HELD','PAID')
 GROUP BY drop_id,member_id HAVING count(*)>1
) x
UNION ALL
SELECT 'balance',count(*) FROM member m LEFT JOIN balances b USING(member_id)
WHERE m.point_balance<>coalesce(b.balance,0)
UNION ALL
SELECT 'paid_order',count(*) FROM stock_hold s LEFT JOIN orders o USING(hold_id)
WHERE (s.status='PAID')<>(o.order_id IS NOT NULL)
UNION ALL
SELECT 'payment_ledger',count(*) FROM orders o JOIN stock_hold s USING(hold_id)
LEFT JOIN point_ledger l ON l.order_id=o.order_id
WHERE l.order_id IS NULL OR l.member_id<>s.member_id OR l.change_amount<>-o.amount OR l.reason<>'PAYMENT';
COMMIT;
