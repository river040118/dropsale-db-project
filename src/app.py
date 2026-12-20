#!/usr/bin/env python3
from __future__ import annotations
import argparse
import getpass
import os
import sys
import unicodedata
from datetime import date, datetime, timedelta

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
from errors import AppError, PermissionDeniedError

STATUS_KO = {"HELD": "확보중", "PAID": "결제완료", "EXPIRED": "만료"}


def text_width(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def pad(s, width: int, right: bool = False) -> str:
    s = "" if s is None else str(s)
    gap = " " * max(width - text_width(s), 0)
    return gap + s if right else s + gap


def print_table(headers: list, rows: list, right_cols: set = frozenset()) -> None:
    cells = [[("" if v is None else str(v)) for v in r] for r in rows]
    widths = [max([text_width(h)] + [text_width(r[i]) for r in cells]) for i, h in enumerate(headers)]
    print("  ".join(pad(h, widths[i], i in right_cols) for i, h in enumerate(headers)).rstrip())
    for r in cells:
        print("  ".join(pad(v, widths[i], i in right_cols) for i, v in enumerate(r)).rstrip())
    if not rows:
        print("(결과 없음)")


def fmt_time(t: datetime | None, seconds: bool = False) -> str:
    if t is None:
        return ""
    return t.astimezone().strftime("%Y-%m-%d %H:%M:%S" if seconds else "%Y-%m-%d %H:%M")


def fmt_point(n) -> str:
    return "" if n is None else f"{n:,}P"


def parse_datetime(s: str) -> datetime:
    for f in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, f).astimezone()
        except ValueError:
            pass
    raise argparse.ArgumentTypeError(f"시각 형식이 올바르지 않습니다: {s} (예: 2026-12-05 12:00)")


def parse_date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"날짜 형식이 올바르지 않습니다: {s} (예: 2026-12-01)")


def read_password(prompt: str = "비밀번호: ") -> str:
    return os.environ.get("DROPHOLD_PASSWORD") or getpass.getpass(prompt)


def login(conn, args, need_admin: bool = False) -> auth.Member:
    if not args.user:
        raise AppError("--user <로그인 ID>가 필요합니다.")
    member = auth.authenticate(conn, args.user, read_password())
    if need_admin and member.role != "ADMIN":
        raise PermissionDeniedError("관리자만 실행할 수 있는 명령입니다.")
    return member


def cmd_signup(conn, args):
    name = args.name or args.login_id
    password = read_password()
    if "DROPHOLD_PASSWORD" not in os.environ and getpass.getpass("비밀번호 확인: ") != password:
        raise AppError("비밀번호가 일치하지 않습니다.")
    member_id = auth.register_member(conn, args.login_id, password, name)
    print(f"가입 완료: 회원 번호 {member_id}")


def cmd_charge(conn, args):
    member = login(conn, args)
    balance = point.charge_point(conn, member.member_id, args.amount)
    print(f"충전 완료: 잔액 {fmt_point(balance)}")


def cmd_drops(conn, args):
    rows = query.list_drops(conn, args.category, args.min_price, args.max_price, args.page)
    print_table(
        ["번호", "상품명", "분류", "가격", "오픈 시각", "마감 시각", "판매가능", "확보중", "판매완료", "상태"],
        [(r[0], r[1], r[2], fmt_point(r[3]), fmt_time(r[4]), fmt_time(r[5]), r[6], r[7], r[8], r[9]) for r in rows],
        right_cols={0, 3, 6, 7, 8},
    )


def cmd_history(conn, args):
    member = login(conn, args)
    rows = query.list_my_holds(conn, member.member_id, args.page)
    print_table(
        ["확보 번호", "상품명", "상태", "확보 시각", "만료 시각", "주문 번호", "결제 금액"],
        [(r[0], r[1], STATUS_KO.get(r[2], r[2]), fmt_time(r[3], True), fmt_time(r[4], True), r[5], fmt_point(r[6]))
         for r in rows],
        right_cols={0, 5, 6},
    )


def cmd_hold(conn, args):
    member = login(conn, args)
    hold_id, expires_at = hold.hold_stock(conn, member.member_id, args.drop_id)
    print(f"확보 완료: 확보 번호 {hold_id}, {expires_at.astimezone():%H:%M:%S}까지 결제해야 합니다.")


def cmd_pay(conn, args):
    member = login(conn, args)
    order_id, price, balance = payment.pay_hold(conn, member.member_id, args.hold_id)
    print(f"결제 완료: 주문 번호 {order_id}, {fmt_point(price)} 사용 (잔액 {fmt_point(balance)})")


def cmd_add_product(conn, args):
    login(conn, args, need_admin=True)
    product_id = admin.create_product(conn, args.name, args.category, args.price, args.description)
    print(f"상품 등록 완료: 상품 번호 {product_id}")


def cmd_add_drop(conn, args):
    login(conn, args, need_admin=True)
    drop_id = admin.create_drop(conn, args.product, args.open, args.close, args.qty, args.hold_minutes)
    print(f"회차 등록 완료: 회차 번호 {drop_id}")


def cmd_expire(conn, args):
    login(conn, args, need_admin=True)
    print(f"만료 처리: {expire.expire_holds(conn)}건")


def cmd_report(conn, args):
    login(conn, args, need_admin=True)
    rows = report.report(conn, args.kind, args.date_from, args.date_to + timedelta(days=1))
    if args.kind == "drops":
        print_table(
            ["회차", "상품명", "총 수량", "판매", "판매율(%)", "확보 건수", "결제 전환율(%)", "만료율(%)"],
            rows,
            right_cols={0, 2, 3, 4, 5, 6, 7},
        )
    else:
        print_table(
            ["분류", "월", "주문 수", "매출"],
            [(r[0] or "(전체)", r[1].strftime("%Y-%m") if r[1] else "(소계)" if r[0] else "", r[2], fmt_point(r[3]))
             for r in rows],
            right_cols={2, 3},
        )


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--user", help="로그인 ID")

    parser = argparse.ArgumentParser(prog="app", description="한정판 드롭 판매 시스템")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("signup", parents=[common], help="회원 가입")
    p.add_argument("login_id")
    p.add_argument("--name")
    p.set_defaults(func=cmd_signup)

    p = sub.add_parser("charge", parents=[common], help="포인트 충전")
    p.add_argument("amount", type=int)
    p.set_defaults(func=cmd_charge)

    p = sub.add_parser("drops", parents=[common], help="드롭 목록 조회")
    p.add_argument("--category")
    p.add_argument("--min-price", type=int, default=0)
    p.add_argument("--max-price", type=int, default=query.MAX_PRICE)
    p.add_argument("--page", type=int, default=1)
    p.set_defaults(func=cmd_drops)

    p = sub.add_parser("history", parents=[common], help="내 구매 내역")
    p.add_argument("--page", type=int, default=1)
    p.set_defaults(func=cmd_history)

    p = sub.add_parser("hold", parents=[common], help="구매 신청(임시 확보)")
    p.add_argument("drop_id", type=int)
    p.set_defaults(func=cmd_hold)

    p = sub.add_parser("pay", parents=[common], help="결제 확정")
    p.add_argument("hold_id", type=int)
    p.set_defaults(func=cmd_pay)

    p = sub.add_parser("add-product", parents=[common], help="상품 등록 (관리자)")
    p.add_argument("--name", required=True)
    p.add_argument("--category", required=True)
    p.add_argument("--price", type=int, required=True)
    p.add_argument("--description")
    p.set_defaults(func=cmd_add_product)

    p = sub.add_parser("add-drop", parents=[common], help="드롭 회차 등록 (관리자)")
    p.add_argument("--product", type=int, required=True)
    p.add_argument("--open", type=parse_datetime, required=True)
    p.add_argument("--close", type=parse_datetime, required=True)
    p.add_argument("--qty", type=int, required=True)
    p.add_argument("--hold-minutes", type=int, default=10)
    p.set_defaults(func=cmd_add_drop)

    p = sub.add_parser("expire", parents=[common], help="만료 처리 (관리자)")
    p.set_defaults(func=cmd_expire)

    p = sub.add_parser("report", parents=[common], help="판매 통계 (관리자)")
    p.add_argument("kind", choices=["drops", "sales"])
    p.add_argument("--from", dest="date_from", type=parse_date, default=date.today() - timedelta(days=365))
    p.add_argument("--to", dest="date_to", type=parse_date, default=date.today())
    p.set_defaults(func=cmd_report)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        with connect() as conn:
            args.func(conn, args)
        return 0
    except KeyboardInterrupt:
        print("\n중단되었습니다. 커밋되지 않은 변경은 모두 취소됩니다.", file=sys.stderr)
        return 130
    except (AppError, ValueError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    except psycopg.errors.DeadlockDetected:
        print("교착 상태로 작업을 취소했습니다. 다시 시도하세요.", file=sys.stderr)
        return 2
    except psycopg.OperationalError:
        print("DB 연결 또는 처리 오류", file=sys.stderr)
        return 2
    except psycopg.Error as e:
        print(f"DB 오류: {e.diag.message_primary or e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
