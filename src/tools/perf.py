import _path
import argparse

from db import connect

QRY_25 = """
EXPLAIN (ANALYZE, BUFFERS)
SELECT hold_id
FROM stock_hold
WHERE status = 'HELD' AND expires_at <= now()
ORDER BY expires_at
LIMIT 100;
"""

QRY_26 = """
EXPLAIN (ANALYZE, BUFFERS)
SELECT h.hold_id, p.name, h.status, h.held_at, h.expires_at,
       o.order_id, o.amount
FROM stock_hold h
JOIN drop_event d ON d.drop_id = h.drop_id
JOIN product p ON p.product_id = d.product_id
LEFT JOIN orders o ON o.hold_id = h.hold_id
WHERE h.member_id = %s
ORDER BY h.held_at DESC, h.hold_id DESC
LIMIT 10;
"""


def explain_queries(conn, member_id: int) -> str:
    plan25 = "\n".join(r[0] for r in conn.execute(QRY_25).fetchall())
    plan26 = "\n".join(r[0] for r in conn.execute(QRY_26, (member_id,)).fetchall())
    return f"[QRY-25 만료 대상 조회]\n{plan25}\n\n[QRY-26 회원별 구매 내역 조회 member_id={member_id}]\n{plan26}"


def main() -> None:
    parser = argparse.ArgumentParser(description="인덱스 적용 전후 실행 계획 비교")
    parser.add_argument("--member", default="user001", help="구매 내역을 조회할 회원 로그인 ID")
    parser.add_argument("--mode", choices=["compare", "current"], default="compare",
                        help="compare: 두 인덱스를 트랜잭션 안에서 지운 상태와 원래 상태를 차례로 출력")
    args = parser.parse_args()

    with connect() as conn:
        conn.execute("ANALYZE stock_hold;")
        member_id = conn.execute("SELECT member_id FROM member WHERE login_id = %s;", (args.member,)).fetchone()[0]
        if args.mode == "compare":
            from concurrent_test import require_lab
            require_lab(conn)
            conn.execute("BEGIN;")
            conn.execute("DROP INDEX idx_hold_expire;")
            conn.execute("DROP INDEX idx_hold_member;")
            print("========== 인덱스 적용 전 (idx_hold_expire, idx_hold_member 없음) ==========")
            print(explain_queries(conn, member_id))
            conn.execute("ROLLBACK;")
            print()
        print("========== 인덱스 적용 후 ==========")
        print(explain_queries(conn, member_id))


if __name__ == "__main__":
    main()
