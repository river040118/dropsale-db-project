from __future__ import annotations
from datetime import datetime

import psycopg

from errors import InvalidInputError

CONSTRAINT_MESSAGES = {
    "product_price_ck": "가격은 0보다 커야 합니다.",
    "drop_event_time_ck": "마감 시각은 오픈 시각보다 늦어야 합니다.",
    "drop_event_total_ck": "총 수량은 0보다 커야 합니다.",
    "drop_event_hold_minutes_ck": "확보 유지 시간은 1~60분이어야 합니다.",
    "drop_event_product_id_fkey": "존재하지 않는 상품 번호입니다.",
}


def constraint_message(e: psycopg.Error) -> str:
    name = e.diag.constraint_name
    return f"{CONSTRAINT_MESSAGES.get(name, '제약조건 위반')} ({name})"


def create_product(conn, name: str, category: str, price: int, description: str | None = None) -> int:
    try:
        with conn.transaction():
            row = conn.execute(
                """
                INSERT INTO product (name, category, price, description)
                VALUES (%s, %s, %s, %s)
                RETURNING product_id;
                """,
                (name, category, price, description),
            ).fetchone()
    except psycopg.errors.IntegrityError as e:
        raise InvalidInputError(constraint_message(e))
    return row[0]


def create_drop(conn, product_id: int, open_at: datetime, close_at: datetime, total_qty: int,
                hold_minutes: int = 10) -> int:
    try:
        with conn.transaction():
            row = conn.execute(
                """
                INSERT INTO drop_event (product_id, open_at, close_at, total_qty, available_qty, hold_minutes)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING drop_id;
                """,
                (product_id, open_at, close_at, total_qty, total_qty, hold_minutes),
            ).fetchone()
    except psycopg.errors.IntegrityError as e:
        raise InvalidInputError(constraint_message(e))
    return row[0]
