QRY_04_LEDGER = """
INSERT INTO point_ledger (member_id, change_amount, reason, order_id)
VALUES (%s, %s, %s, %s);
"""


def charge_point(conn, member_id: int, amount: int) -> int:
    if amount <= 0:
        raise ValueError("충전 금액은 0보다 커야 합니다.")
    with conn.transaction():
        row = conn.execute(
            """
            UPDATE member
            SET point_balance = point_balance + %s
            WHERE member_id = %s
            RETURNING point_balance;
            """,
            (amount, member_id),
        ).fetchone()
        conn.execute(QRY_04_LEDGER, (member_id, amount, "CHARGE", None))
    return row[0]
