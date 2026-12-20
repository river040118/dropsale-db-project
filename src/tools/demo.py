"""Run the web demo and inspect its disposable PostgreSQL schema."""
import _path
import argparse
import os
import secrets
import subprocess
import sys
import threading
from pathlib import Path
from http.server import ThreadingHTTPServer

from db import connect
from web import Handler, api_race
import auth, hold, payment, point


class DemoHandler(Handler):
    def log_message(self, fmt, *args):
        if self.command != "GET" or len(args) < 2 or str(args[1]) != "200":
            super().log_message(fmt, *args)


def prepare_scene4(c):
    uid = auth.register_member(c, "garam", "1234", "garam")
    point.charge_point(c, uid, 50000)
    hid, _ = hold.hold_stock(c, uid, 2)
    _, _, balance = payment.pay_hold(c, uid, hid)
    result = api_race(c, None, {}, {"drop_id": 1, "clients": 20})
    if balance != 38000 or result["success"] != 1 or result["failures"] != {"SoldOutOrClosed": 19}:
        raise RuntimeError("시연 시작 조건을 확인하지 못했습니다.")
    print("새 시연 데이터 준비 완료: garam 38,000P, 2회차 결제 완료, 1회차 동시 신청 1명 성공")

ROOT = Path(__file__).resolve().parents[1]
QUERIES = {
    "1": """SELECT h.drop_id, h.hold_id, h.status, m.point_balance,
       o.order_id, o.amount, l.change_amount
FROM member m JOIN stock_hold h USING(member_id)
LEFT JOIN orders o USING(hold_id)
LEFT JOIN point_ledger l ON l.order_id=o.order_id
WHERE m.login_id='garam' ORDER BY h.hold_id""",
    "2": """SELECT d.drop_id, total_qty, available_qty, held_qty, sold_qty,
       count(h.hold_id) FILTER (WHERE h.status='HELD') AS actual_held
FROM drop_event d LEFT JOIN stock_hold h USING(drop_id)
WHERE d.drop_id IN (1,2,7)
GROUP BY d.drop_id ORDER BY d.drop_id""",
    "3": """SELECT count(*) AS rounds,
       count(*) FILTER (WHERE total_qty<=0) AS invalid_qty,
       count(*) FILTER (WHERE product_id=999) AS missing_product
FROM drop_event""",
    "4": """SELECT h.hold_id, h.status, m.point_balance,
       d.available_qty, d.held_qty, d.sold_qty,
       (SELECT count(*) FROM orders WHERE hold_id=h.hold_id) AS orders,
       (SELECT count(*) FROM point_ledger WHERE member_id=m.member_id) AS ledger
FROM member m JOIN stock_hold h USING(member_id)
JOIN drop_event d USING(drop_id)
WHERE m.login_id='garam' AND h.drop_id=7 ORDER BY h.hold_id DESC LIMIT 1"""
}


def show(c, key):
    print(QUERIES[key])
    with c.transaction():
        c.execute("SET TRANSACTION READ ONLY")
        cur = c.execute(QUERIES[key])
        rows = cur.fetchall()
        print(" | ".join(col.name for col in cur.description))
        for row in rows:
            print(" | ".join("NULL" if x is None else str(x) for x in row))
        if not rows:
            print("조회 결과 0건")
        return rows


def menu(c, port=8016):
    print(f"시연 웹 http://127.0.0.1:{port}  | PostgreSQL", c.execute("SHOW server_version").fetchone()[0])
    while True:
        try:
            key = input("\n1 주문  2 재고  3 회차  4 중단 전후  p 결제 중단 실습  c 정합성  q 종료 > ").strip().lower()
            if key == "q":
                if input("이번 시연 데이터를 삭제하고 종료할까요? 종료하려면 yes 입력 > ").strip() == "yes":
                    return
                continue
        except KeyboardInterrupt:
            print("\n시연을 유지합니다. 종료하려면 q를 입력하세요.")
            continue
        if key in QUERIES:
            show(c,key)
        elif key == "c":
            subprocess.run([sys.executable,"tools/check.py"],cwd=ROOT)
        elif key == "p":
            rows = show(c,"4")
            if not rows or rows[0][1] != "HELD":
                print("garam으로 7회차를 먼저 신청하세요.")
                continue
            print("포인트 차감 완료가 표시되면 20초 안에 Ctrl+C를 한 번 누르세요.")
            with subprocess.Popen([sys.executable,"app.py","pay",str(rows[0][0]),"--user","garam"],
                                  cwd=ROOT,env=dict(os.environ,DROPHOLD_PASSWORD="1234",DROPHOLD_PAUSE="20")) as proc:
                try:
                    proc.wait()
                except KeyboardInterrupt:
                    proc.wait()
            show(c,"4")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8016, help="시연 웹 포트 (기본 8016)")
    parser.add_argument("--scene4", action="store_true", help="새 스키마에서 4번 촬영 직전 상태 재현")
    args = parser.parse_args()
    name = "dropsale_lab_" + secrets.token_hex(10)
    with ThreadingHTTPServer(("127.0.0.1",args.port),DemoHandler) as server, connect() as owner:
        owner.execute(f"CREATE SCHEMA {name}")
        try:
            os.environ.update(PGOPTIONS=f"-c search_path={name}", DROPHOLD_LAB="1")
            os.environ.pop("DROPHOLD_PAUSE",None)
            with connect() as c:
                if c.execute("SELECT current_schemas(false)").fetchone()[0] != [name]:
                    raise RuntimeError("실험 스키마 확인 실패")
                for path in ("schema.sql","seed.sql"):
                    c.execute((ROOT.parent/"sql"/path).read_text())
                if args.scene4:
                    prepare_scene4(c)
                threading.Thread(target=server.serve_forever,daemon=True).start()
                try:
                    while True:
                        try:
                            menu(c, server.server_port)
                            break
                        except KeyboardInterrupt:
                            print("\n작업을 중단했습니다. 시연은 계속됩니다.")
                finally:
                    server.shutdown()
        finally:
            owner.execute(f"DROP SCHEMA {name} CASCADE")
            print("이번 시연용 스키마를 정리했습니다.")


if __name__ == "__main__":
    main()
