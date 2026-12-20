#!/usr/bin/env python3
"""시연용 웹 UI. 기존 모듈을 그대로 호출하므로 CLI와 같은 트랜잭션·제약조건으로 동작합니다.

    python web.py [--port 8000]
    브라우저에서 http://127.0.0.1:8000
"""
import argparse
import json
import os
import secrets
import sys
import threading
from datetime import date, datetime, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import psycopg

import admin
import auth
import expire
import hold
import payment
import point
import query
import report
from db import connect
from errors import AppError, AuthError, InvalidInputError, PermissionDeniedError

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
from concurrent_test import race, require_lab, pick_members, reset_drop  # noqa: E402

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "index.html")
SESSIONS: dict[str, auth.Member] = {}
SESSION_LOCK = threading.Lock()


def to_json(v):
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    raise TypeError(type(v).__name__)


def as_int(body: dict, key: str, default=None) -> int:
    v = body.get(key, default)
    if v is None or v == "":
        raise InvalidInputError(f"{key} 값이 필요합니다.")
    try:
        return int(v)
    except (TypeError, ValueError):
        raise InvalidInputError(f"{key}는 정수여야 합니다.")


def parse_dt(s: str) -> datetime:
    try:
        return datetime.fromisoformat(s).astimezone()
    except (TypeError, ValueError):
        raise InvalidInputError(f"시각 형식이 올바르지 않습니다: {s}")


# ---------- API ----------

def api_me(conn, member, q, body):
    row = conn.execute(
        "SELECT login_id, name, role, point_balance FROM member WHERE member_id = %s;",
        (member.member_id,),
    ).fetchone()
    return {"login_id": row[0], "name": row[1], "role": row[2], "balance": row[3]}


def api_drops(conn, member, q, body):
    page = max(as_int(q, "page", 1), 1)
    category = q.get("category") or None
    min_price = as_int(q, "min_price", 0) if q.get("min_price") else 0
    max_price = as_int(q, "max_price", 0) if q.get("max_price") else query.MAX_PRICE
    rows = query.list_drops(conn, category, min_price, max_price, page)
    has_next = bool(query.list_drops(conn, category, min_price, max_price, page + 1))
    now = conn.execute("SELECT now();").fetchone()[0]
    keys = ["drop_id", "name", "category", "price", "open_at", "close_at",
            "available", "held", "sold", "state"]
    return {"now": now, "page": page, "has_next": has_next, "drops": [dict(zip(keys, r)) for r in rows]}


def api_history(conn, member, q, body):
    page = int(q.get("page", 1))
    rows = query.list_my_holds(conn, member.member_id, page)
    now = conn.execute("SELECT now();").fetchone()[0]
    keys = ["hold_id", "name", "status", "held_at", "expires_at", "order_id", "amount"]
    return {"now": now, "page": page, "holds": [dict(zip(keys, r)) for r in rows]}


def api_charge(conn, member, q, body):
    amount = as_int(body, "amount")
    if amount <= 0:
        raise InvalidInputError("충전 금액은 0보다 커야 합니다.")
    return {"balance": point.charge_point(conn, member.member_id, amount)}


def api_hold(conn, member, q, body):
    hold_id, expires_at = hold.hold_stock(conn, member.member_id, as_int(body, "drop_id"))
    return {"hold_id": hold_id, "expires_at": expires_at}


def api_pay(conn, member, q, body):
    order_id, price, balance = payment.pay_hold(conn, member.member_id, as_int(body, "hold_id"))
    return {"order_id": order_id, "price": price, "balance": balance}


def api_expire(conn, member, q, body):
    return {"expired": expire.expire_holds(conn)}


def api_report(conn, member, q, body):
    kind = q.get("kind", "drops")
    d_from = date.fromisoformat(q.get("from") or (date.today() - timedelta(days=365)).isoformat())
    d_to = date.fromisoformat(q.get("to") or date.today().isoformat())
    rows = report.report(conn, kind, d_from, d_to + timedelta(days=1))
    return {"kind": kind, "rows": [list(r) for r in rows]}


def api_add_product(conn, member, q, body):
    pid = admin.create_product(conn, (body.get("name") or "").strip(), (body.get("category") or "").strip(),
                               as_int(body, "price"), body.get("description") or None)
    return {"product_id": pid}


def api_add_drop(conn, member, q, body):
    did = admin.create_drop(conn, as_int(body, "product_id"), parse_dt(body.get("open_at")),
                            parse_dt(body.get("close_at")), as_int(body, "qty"),
                            as_int(body, "hold_minutes", 10))
    return {"drop_id": did}


def api_race(conn, member, q, body):
    """tools/concurrent_test.py와 같은 실험: 서로 다른 회원 N명이 동시에 구매 신청."""
    drop_id = as_int(body, "drop_id")
    clients = as_int(body, "clients", 20)
    mode = body.get("mode", "safe")
    isolation = body.get("isolation", "rc")
    same_member = bool(body.get("same_member"))
    if not 1 <= clients <= 50:
        raise InvalidInputError("동시 요청 수는 1~50이어야 합니다.")
    if mode not in ("safe", "naive") or isolation not in ("rc", "rr"):
        raise InvalidInputError("mode 또는 isolation 값이 올바르지 않습니다.")

    require_lab(conn)
    if body.get("reset"):
        reset_drop(conn, drop_id)
    try:
        member_ids = pick_members(conn, drop_id, clients, same_member)
    except SystemExit as e:
        raise AppError(str(e))

    failures = race(drop_id, member_ids, mode, isolation)
    a, h, s, t = conn.execute(
        "SELECT available_qty, held_qty, sold_qty, total_qty FROM drop_event WHERE drop_id = %s;",
        (drop_id,),
    ).fetchone()
    held_rows = conn.execute(
        "SELECT count(*) FROM stock_hold WHERE drop_id = %s AND status = 'HELD';", (drop_id,)
    ).fetchone()[0]
    return {
        "clients": clients, "success": clients - sum(failures.values()), "failures": dict(failures),
        "available": a, "held": h, "sold": s, "total": t, "held_rows": held_rows,
        "oversold": a + h + s != t or held_rows != h,
    }


# (메서드, 경로) -> (함수, 권한: None=로그인 불필요, "member", "admin")
ROUTES = {
    ("GET", "/api/me"): (api_me, "member"),
    ("GET", "/api/drops"): (api_drops, None),
    ("GET", "/api/history"): (api_history, "member"),
    ("POST", "/api/charge"): (api_charge, "member"),
    ("POST", "/api/hold"): (api_hold, "member"),
    ("POST", "/api/pay"): (api_pay, "member"),
    ("POST", "/api/expire"): (api_expire, "admin"),
    ("GET", "/api/report"): (api_report, "admin"),
    ("POST", "/api/add-product"): (api_add_product, "admin"),
    ("POST", "/api/add-drop"): (api_add_drop, "admin"),
    ("POST", "/api/race"): (api_race, "admin"),
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write(f"[web] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}\n")

    def send_json(self, status: int, data) -> None:
        payload = json.dumps(data, default=to_json, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if urlparse(self.path).path in ("/", "/index.html"):
            with open(STATIC, "rb") as f:
                payload = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def read_body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length))
        except json.JSONDecodeError:
            raise InvalidInputError("요청 본문이 JSON이 아닙니다.")

    def dispatch(self, method: str) -> None:
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            body = self.read_body() if method == "POST" else {}
            if (method, url.path) == ("POST", "/api/login"):
                return self.send_json(200, self.login(body))
            if (method, url.path) == ("POST", "/api/signup"):
                return self.send_json(200, self.signup(body))
            if (method, url.path) == ("POST", "/api/logout"):
                with SESSION_LOCK:
                    SESSIONS.pop(self.headers.get("X-Session", ""), None)
                return self.send_json(200, {})

            route = ROUTES.get((method, url.path))
            if route is None:
                return self.send_json(404, {"error": "없는 경로입니다."})
            func, need = route
            member = None
            if need:
                with SESSION_LOCK:
                    member = SESSIONS.get(self.headers.get("X-Session", ""))
                if member is None:
                    raise AuthError("로그인이 필요합니다.")
                if need == "admin" and member.role != "ADMIN":
                    raise PermissionDeniedError("관리자만 실행할 수 있습니다.")
            with connect() as conn:
                self.send_json(200, func(conn, member, q, body))
        except AuthError as e:
            self.send_json(401, {"error": str(e), "type": type(e).__name__})
        except (AppError, ValueError) as e:
            self.send_json(400, {"error": str(e), "type": type(e).__name__})
        except psycopg.errors.DeadlockDetected:
            self.send_json(409, {"error": "교착 상태로 작업을 취소했습니다. 다시 시도하세요."})
        except psycopg.OperationalError:
            self.send_json(503, {"error": "DB 연결 또는 처리 오류", "type": "OperationalError"})
        except psycopg.Error as e:
            msg = e.diag.message_primary or str(e)
            self.send_json(500, {"error": f"DB 오류: {msg}", "type": type(e).__name__})

    def login(self, body: dict) -> dict:
        with connect() as conn:
            member = auth.authenticate(conn, (body.get("login_id") or "").strip(), body.get("password") or "")
        token = secrets.token_hex(16)
        with SESSION_LOCK:
            SESSIONS[token] = member
        return {"token": token, "name": member.name, "role": member.role}

    def signup(self, body: dict) -> dict:
        login_id = (body.get("login_id") or "").strip()
        with connect() as conn:
            member_id = auth.register_member(conn, login_id, body.get("password") or "",
                                             (body.get("name") or "").strip() or login_id)
        return {"member_id": member_id}


def main() -> None:
    parser = argparse.ArgumentParser(description="한정판 드롭 판매 시스템 시연용 웹 UI")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"웹 UI: http://{args.host}:{args.port}  (종료: Ctrl+C)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n종료합니다.")


if __name__ == "__main__":
    main()
