from datetime import date

QRY_22_DROPS = """
WITH s AS (
    SELECT drop_id,
           count(*) AS holds,
           count(*) FILTER (WHERE status = 'PAID') AS paid,
           count(*) FILTER (WHERE status = 'EXPIRED') AS expired
    FROM stock_hold
    GROUP BY drop_id
)
SELECT d.drop_id, p.name, d.total_qty, d.sold_qty,
       round(100.0 * d.sold_qty / d.total_qty, 1) AS sell_rate,
       coalesce(s.holds, 0) AS holds,
       round(100.0 * s.paid / NULLIF(s.holds, 0), 1) AS conversion_rate,
       round(100.0 * s.expired / NULLIF(s.holds, 0), 1) AS expire_rate
FROM drop_event d
JOIN product p ON p.product_id = d.product_id
LEFT JOIN s ON s.drop_id = d.drop_id
WHERE d.open_at >= %s AND d.open_at < %s
ORDER BY d.open_at;
"""

QRY_23_SALES = """
SELECT p.category,
       date_trunc('month', o.ordered_at)::date AS month,
       count(*) AS order_count,
       sum(o.amount) AS revenue
FROM orders o
JOIN stock_hold h ON h.hold_id = o.hold_id
JOIN drop_event d ON d.drop_id = h.drop_id
JOIN product p ON p.product_id = d.product_id
WHERE o.ordered_at >= %s AND o.ordered_at < %s
GROUP BY ROLLUP (p.category, date_trunc('month', o.ordered_at))
ORDER BY p.category NULLS LAST, month NULLS LAST;
"""


def report(conn, kind: str, date_from: date, date_to: date) -> list:
    if kind == "drops":
        sql = QRY_22_DROPS
    elif kind == "sales":
        sql = QRY_23_SALES
    else:
        raise ValueError("kind는 drops 또는 sales여야 합니다.")
    return conn.execute(sql, (date_from, date_to)).fetchall()
