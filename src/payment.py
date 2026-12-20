from db import debug_pause
from errors import (AlreadyPaidError, HoldExpiredError, HoldNotFoundError,
                    InsufficientPointError, NotOwnerError)
from point import QRY_04_LEDGER


def pay_hold(conn, member_id: int, hold_id: int) -> tuple[int, int, int]:
    with conn.transaction():
        row = conn.execute(
            """
            SELECT h.hold_id, h.member_id, h.status, h.expires_at, h.drop_id, p.price,
                   h.expires_at <= now() AS is_expired
            FROM stock_hold h
            JOIN drop_event d ON d.drop_id = h.drop_id
            JOIN product p ON p.product_id = d.product_id
            WHERE h.hold_id = %s
            FOR UPDATE OF h;
            """,
            (hold_id,),
        ).fetchone()
        if row is None:
            raise HoldNotFoundError(f"확보 번호 {hold_id}가 없습니다.")
        _, owner_id, status, _, drop_id, price, is_expired = row
        if owner_id != member_id:
            raise NotOwnerError("본인의 확보가 아닙니다.")
        if status == "PAID":
            raise AlreadyPaidError("이미 결제된 확보입니다.")
        if status == "EXPIRED" or is_expired:
            raise HoldExpiredError("만료된 확보입니다.")

        paid = conn.execute(
            """
            UPDATE member
            SET point_balance = point_balance - %s
            WHERE member_id = %s AND point_balance >= %s
            RETURNING point_balance;
            """,
            (price, member_id, price),
        ).fetchone()
        if paid is None:
            raise InsufficientPointError(f"포인트가 부족합니다. (필요 {price:,}P)")

        debug_pause("포인트 차감 완료")

        order_id = conn.execute(
            """
            INSERT INTO orders (hold_id, amount)
            VALUES (%s, %s)
            RETURNING order_id;
            """,
            (hold_id, price),
        ).fetchone()[0]
        conn.execute(QRY_04_LEDGER, (member_id, -price, "PAYMENT", order_id))
        conn.execute(
            """
            UPDATE stock_hold
            SET status = 'PAID', closed_at = now()
            WHERE hold_id = %s AND status = 'HELD';
            """,
            (hold_id,),
        )
        conn.execute(
            """
            UPDATE drop_event
            SET held_qty = held_qty - 1,
                sold_qty = sold_qty + 1
            WHERE drop_id = %s;
            """,
            (drop_id,),
        )
    return order_id, price, paid[0]
