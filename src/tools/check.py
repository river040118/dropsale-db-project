import _path
import sys
from pathlib import Path

from db import connect


def check_consistency(conn) -> list:
    return conn.execute(
        """
        WITH c AS (
            SELECT drop_id,
                   count(*) FILTER (WHERE status = 'HELD') AS held,
                   count(*) FILTER (WHERE status = 'PAID') AS sold
            FROM stock_hold
            GROUP BY drop_id
        )
        SELECT d.drop_id, d.held_qty, coalesce(c.held, 0) AS real_held,
               d.sold_qty, coalesce(c.sold, 0) AS real_sold
        FROM drop_event d
        LEFT JOIN c ON c.drop_id = d.drop_id
        WHERE d.held_qty <> coalesce(c.held, 0)
           OR d.sold_qty <> coalesce(c.sold, 0);
        """
    ).fetchall()


def main() -> int:
    with connect() as conn:
        rows = check_consistency(conn)
        sql = Path(__file__).with_name("verify_readonly.sql").read_text()
        with conn.execute(sql) as cur:
            cur.nextset()
            checks = cur.fetchall()
        for name, count in checks:
            print(f"{name}: {count}")
    print(f"정합성 점검: 불일치 {len(rows)}건")
    for r in rows:
        print(f"  회차 {r[0]}: held_qty {r[1]} / 실제 HELD {r[2]}, sold_qty {r[3]} / 실제 PAID {r[4]}")
    return 1 if rows or any(n for _, n in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
