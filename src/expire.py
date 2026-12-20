from db import debug_pause
from errors import ExpireBusyError

BATCH_SIZE = 1000
EXPIRE_LOCK_KEY = 20261130


def expire_holds(conn) -> int:
    total = 0
    with conn.transaction():
        got_lock = conn.execute("SELECT pg_try_advisory_xact_lock(%s);", (EXPIRE_LOCK_KEY,)).fetchone()[0]
        if not got_lock:
            raise ExpireBusyError("다른 만료 처리가 실행 중입니다.")
        while True:
            hold_ids = [r[0] for r in conn.execute(
                """
                SELECT hold_id
                FROM stock_hold
                WHERE status = 'HELD' AND expires_at <= now()
                ORDER BY expires_at
                LIMIT %s
                FOR UPDATE SKIP LOCKED;
                """,
                (BATCH_SIZE,),
            ).fetchall()]
            if total == 0:
                debug_pause(f"만료 대상 {len(hold_ids)}건 잠금 완료")
            if not hold_ids:
                break
            conn.execute(
                """
                UPDATE drop_event d
                SET available_qty = d.available_qty + x.cnt,
                    held_qty = d.held_qty - x.cnt
                FROM (SELECT drop_id, count(*)::int AS cnt
                      FROM stock_hold
                      WHERE hold_id = ANY(%s)
                      GROUP BY drop_id) x
                WHERE d.drop_id = x.drop_id
                RETURNING d.drop_id;
                """,
                (hold_ids,),
            )
            conn.execute(
                """
                UPDATE stock_hold
                SET status = 'EXPIRED', closed_at = now()
                WHERE hold_id = ANY(%s);
                """,
                (hold_ids,),
            )
            total += len(hold_ids)
            if len(hold_ids) < BATCH_SIZE:
                break
    return total
