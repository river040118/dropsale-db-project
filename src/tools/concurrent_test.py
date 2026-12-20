import _path
import argparse
import os
from errors import InvalidInputError
import threading
from collections import Counter

from db import connect
from hold import hold_stock, hold_stock_naive


def error_name(e: Exception) -> str:
    name = type(e).__name__
    return name[:-5] if name.endswith("Error") and name != "Error" else name


def pick_members(conn, drop_id: int, count: int, same_member: bool) -> list:
    rows = conn.execute(
        """
        SELECT m.member_id
        FROM member m
        WHERE m.role = 'MEMBER'
          AND NOT EXISTS (SELECT 1 FROM stock_hold h
                          WHERE h.drop_id = %s AND h.member_id = m.member_id
                            AND h.status IN ('HELD', 'PAID'))
        ORDER BY m.member_id
        LIMIT %s;
        """,
        (drop_id, 1 if same_member else count),
    ).fetchall()
    ids = [r[0] for r in rows]
    if not ids or (not same_member and len(ids) < count):
        raise SystemExit("신청할 수 있는 회원이 부족합니다. --reset 옵션으로 회차를 초기화하세요.")
    return ids * count if same_member else ids


def reset_drop(conn, drop_id: int) -> None:
    require_lab(conn)
    with conn.transaction():
        conn.execute("SELECT drop_id FROM drop_event WHERE drop_id=%s FOR UPDATE", (drop_id,))
        conn.execute(
            """
            UPDATE member m
            SET point_balance = m.point_balance + x.amount
            FROM (SELECT h.member_id, sum(o.amount)::int AS amount
                  FROM orders o JOIN stock_hold h ON h.hold_id = o.hold_id
                  WHERE h.drop_id = %s GROUP BY h.member_id) x
            WHERE m.member_id = x.member_id;
            """,
            (drop_id,),
        )
        conn.execute(
            """
            DELETE FROM point_ledger
            WHERE order_id IN (SELECT o.order_id FROM orders o
                               JOIN stock_hold h ON h.hold_id = o.hold_id WHERE h.drop_id = %s);
            """,
            (drop_id,),
        )
        conn.execute("DELETE FROM orders WHERE hold_id IN (SELECT hold_id FROM stock_hold WHERE drop_id = %s);",
                     (drop_id,))
        conn.execute("DELETE FROM stock_hold WHERE drop_id = %s;", (drop_id,))
        conn.execute(
            "UPDATE drop_event SET available_qty = total_qty, held_qty = 0, sold_qty = 0 WHERE drop_id = %s;",
            (drop_id,),
        )


def require_lab(conn):
    schema, path = conn.execute("SELECT current_schema(), current_schemas(false)").fetchone()
    if (os.getenv("DROPHOLD_LAB") != "1" or not schema
            or not schema.startswith("dropsale_lab") or path != [schema]):
        raise InvalidInputError("실험 전용 스키마와 DROPHOLD_LAB=1 설정이 필요합니다.")


def race(drop_id, member_ids, mode, isolation):
    barrier = threading.Barrier(len(member_ids), timeout=15)
    results = ["NotStarted"] * len(member_ids)

    def worker(i):
        started = False
        try:
            with connect() as c:
                require_lab(c)
                c.execute("SET statement_timeout = '15s'")
                barrier.wait()
                started = True
                action = hold_stock if mode == "safe" else hold_stock_naive
                action(c, member_ids[i], drop_id, isolation)
                results[i] = None
        except Exception as e:
            results[i] = error_name(e)
            if not started:
                barrier.abort()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(len(member_ids))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return Counter(r for r in results if r is not None)


def run_concurrent(drop_id, clients, mode, isolation, same_member):
    with connect() as conn:
        require_lab(conn)
        member_ids = pick_members(conn, drop_id, clients, same_member)
    failures = race(drop_id, member_ids, mode, isolation)
    success = clients - sum(failures.values())
    print(f"요청 {clients}건 / 성공 {success}건 / 실패 {sum(failures.values())}건 {dict(failures)}")

    with connect() as conn:
        a, h, s, t = conn.execute(
            "SELECT available_qty, held_qty, sold_qty, total_qty FROM drop_event WHERE drop_id = %s;",
            (drop_id,),
        ).fetchone()
        records = conn.execute(
            "SELECT count(*) FROM stock_hold WHERE drop_id = %s AND status = 'HELD';", (drop_id,)
        ).fetchone()[0]
    print(f"최종 수량: 판매가능 {a}, 확보중 {h}, 판매완료 {s} (합계 {a + h + s}, 총 수량 {t})")
    print(f"HELD 확보 기록: {records}건")
    if a + h + s != t:
        print("※ 수량 합계가 총 수량과 다릅니다: 초과 판매 발생")


def main() -> None:
    parser = argparse.ArgumentParser(description="동시 구매 신청 실험")
    parser.add_argument("--drop", type=int, required=True)
    parser.add_argument("--clients", type=int, default=20)
    parser.add_argument("--mode", choices=["safe", "naive"], default="safe")
    parser.add_argument("--isolation", choices=["rc", "rr"], default="rc")
    parser.add_argument("--same-member", action="store_true")
    parser.add_argument("--reset", action="store_true", help="실험 전에 해당 회차의 확보·주문을 지우고 수량을 초기화")
    parser.add_argument("--reset-only", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.clients <= 50:
        parser.error("clients must be 1..50")

    if args.reset or args.reset_only:
        with connect() as conn:
            reset_drop(conn, args.drop)
        print(f"회차 {args.drop} 초기화 완료")
    if args.reset_only:
        return
    run_concurrent(args.drop, args.clients, args.mode, args.isolation, args.same_member)


if __name__ == "__main__":
    try:
        main()
    except InvalidInputError as exc:
        raise SystemExit(str(exc))
