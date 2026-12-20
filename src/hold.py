import time
from datetime import datetime

import psycopg

from db import ISOLATION_SQL
from errors import AlreadyHoldingError, SoldOutOrClosedError

QRY_10_INSERT_HOLD = """
INSERT INTO stock_hold (drop_id, member_id, status, held_at, expires_at)
VALUES (%s, %s, 'HELD', now(), now() + make_interval(mins => %s))
RETURNING hold_id, expires_at;
"""


def _insert_hold(conn, drop_id: int, member_id: int, hold_minutes: int):
    try:
        return conn.execute(QRY_10_INSERT_HOLD, (drop_id, member_id, hold_minutes)).fetchone()
    except psycopg.errors.UniqueViolation as e:
        if e.diag.constraint_name == "ux_hold_one_per_member":
            raise AlreadyHoldingError("이 회차에서 이미 확보했거나 구매한 상품이 있습니다.") from e
        raise


def hold_stock(conn, member_id: int, drop_id: int, isolation: str = "rc") -> tuple[int, datetime]:
    with conn.transaction():
        conn.execute(ISOLATION_SQL[isolation])
        row = conn.execute(
            """
            UPDATE drop_event
            SET available_qty = available_qty - 1,
                held_qty = held_qty + 1
            WHERE drop_id = %s
              AND available_qty > 0
              AND now() >= open_at AND now() < close_at
            RETURNING hold_minutes;
            """,
            (drop_id,),
        ).fetchone()
        if row is None:
            raise SoldOutOrClosedError("매진되었거나 판매 시간이 아닙니다.")
        hold_id, expires_at = _insert_hold(conn, drop_id, member_id, row[0])
    return hold_id, expires_at


def hold_stock_naive(conn, member_id: int, drop_id: int, isolation: str = "rc", pause: float = 0.3) -> int:
    with conn.transaction():
        conn.execute(ISOLATION_SQL[isolation])
        row = conn.execute(
            """
            SELECT available_qty, hold_minutes
            FROM drop_event
            WHERE drop_id = %s
              AND now() >= open_at AND now() < close_at;
            """,
            (drop_id,),
        ).fetchone()
        if row is None or row[0] <= 0:
            raise SoldOutOrClosedError("매진되었거나 판매 시간이 아닙니다.")
        available, hold_minutes = row
        time.sleep(pause)
        conn.execute(
            """
            UPDATE drop_event
            SET available_qty = %s,
                held_qty = held_qty + 1
            WHERE drop_id = %s;
            """,
            (available - 1, drop_id),
        )
        hold_id, _ = _insert_hold(conn, drop_id, member_id, hold_minutes)
    return hold_id
