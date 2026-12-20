from __future__ import annotations
PAGE_SIZE = 10
MAX_PRICE = 2147483647


def list_drops(conn, category: str | None, min_price: int = 0, max_price: int = MAX_PRICE, page: int = 1) -> list:
    return conn.execute(
        """
        SELECT d.drop_id, p.name, p.category, p.price, d.open_at, d.close_at,
               d.available_qty, d.held_qty, d.sold_qty,
               CASE WHEN now() < d.open_at THEN '예정'
                    WHEN now() < d.close_at AND d.available_qty > 0 THEN '판매중'
                    ELSE '마감' END AS state
        FROM drop_event d
        JOIN product p ON p.product_id = d.product_id
        WHERE (%(category)s::varchar IS NULL OR p.category = %(category)s)
          AND p.price BETWEEN %(min_price)s AND %(max_price)s
        ORDER BY d.open_at DESC, d.drop_id DESC
        LIMIT %(size)s OFFSET %(offset)s;
        """,
        {
            "category": category,
            "min_price": min_price,
            "max_price": max_price,
            "size": PAGE_SIZE,
            "offset": (max(page, 1) - 1) * PAGE_SIZE,
        },
    ).fetchall()


def list_my_holds(conn, member_id: int, page: int = 1) -> list:
    return conn.execute(
        """
        SELECT h.hold_id, p.name, h.status, h.held_at, h.expires_at,
               o.order_id, o.amount
        FROM stock_hold h
        JOIN drop_event d ON d.drop_id = h.drop_id
        JOIN product p ON p.product_id = d.product_id
        LEFT JOIN orders o ON o.hold_id = h.hold_id
        WHERE h.member_id = %s
        ORDER BY h.held_at DESC, h.hold_id DESC
        LIMIT %s OFFSET %s;
        """,
        (member_id, PAGE_SIZE, (max(page, 1) - 1) * PAGE_SIZE),
    ).fetchall()
