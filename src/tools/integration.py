"""Run only in a new disposable schema. No existing schema is reset."""
import _path
import os
import secrets
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event
from unittest.mock import patch

import admin, auth, errors, expire, hold, payment, point
from concurrent_test import pick_members, race, reset_drop
from db import connect

ROOT = Path(__file__).resolve().parents[1]


def expect(error, fn, *args):
    try:
        fn(*args)
    except error as exc:
        print(type(exc).__name__, str(exc))
        return
    raise AssertionError(error)


def exercise(c):
    def row(sql, *params):
        return c.execute(sql, params).fetchone()

    def stock(d):
        return row("""SELECT available_qty,held_qty,sold_qty,
            (SELECT count(*) FROM stock_hold WHERE drop_id=%s AND status='HELD')
            FROM drop_event WHERE drop_id=%s""", d, d)

    def state(m, h):
        return row("""SELECT point_balance,status,
            (SELECT count(*) FROM orders WHERE hold_id=%s),
            (SELECT count(*) FROM point_ledger WHERE member_id=%s)
            FROM member JOIN stock_hold USING(member_id) WHERE hold_id=%s""", h, m, h)

    def tool(name):
        subprocess.run([sys.executable, str(ROOT / "tools" / name)], check=True)

    print("PostgreSQL", row("SHOW server_version"), "Python", sys.version.split()[0])
    print("TEST-08", row("SELECT count(*),count(*) FILTER(WHERE status='HELD') FROM stock_hold"))
    tool("perf.py")
    for test,d,n,same in [(2,1,20,False),(4,2,2,True)]:
        reset_drop(c,d)
        failures = race(d,pick_members(c,d,n,same),"safe","rc")
        print(f"TEST-{test:02}",failures,stock(d))
        assert failures == {("AlreadyHolding" if same else "SoldOutOrClosed"): n-1}
        assert stock(d) == (0 if d==1 else 2,1,0,1)
    reset_drop(c,2)
    m = auth.register_member(c, "garam", "1234", "demo")
    assert auth.authenticate(c, "garam", "1234").member_id == m
    point.charge_point(c, m, 50000)
    h = hold.hold_stock(c, m, 2)[0]
    print("TEST-01", stock(2), payment.pay_hold(c, m, h), state(m,h), stock(2))
    assert state(m,h) == (38000,"PAID",1,2) and stock(2) == (2,0,1,0)
    expect(errors.AlreadyPaidError, payment.pay_hold, c, m, h)
    for ck,iso in [(False,"rc"),(True,"rc"),(True,"rr")]:
        reset_drop(c,1)
        if not ck:
            c.execute("ALTER TABLE drop_event DROP CONSTRAINT drop_event_qty_sum_ck")
        failures = race(1,pick_members(c,1,5,False),"naive",iso)
        print("TEST-03",ck,iso,failures,stock(1))
        assert stock(1)[1] == 5-sum(failures.values())
        if not ck:
            assert stock(1)[1]>1
            reset_drop(c,1)
            c.execute("ALTER TABLE drop_event ADD CONSTRAINT drop_event_qty_sum_ck CHECK(available_qty+held_qty+sold_qty=total_qty)")
        else:
            assert stock(1)==(0,1,0,1)
    h = hold.hold_stock(c,m,7)[0]
    before = state(m,h), stock(7)
    with subprocess.Popen([sys.executable,str(ROOT/"app.py"),"pay",str(h),"--user","garam"],
                          env=dict(os.environ,DROPHOLD_PASSWORD="1234",DROPHOLD_PAUSE="10"),
                          stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) as proc:
        msg = proc.stdout.readline()
        assert "포인트 차감 완료" in msg
        proc.send_signal(signal.SIGINT)
        print("TEST-05",msg.strip(),proc.communicate(timeout=15)[0].strip())
        assert proc.returncode == 130
    print("before/after",before,(state(m,h),stock(7)))
    assert before == (state(m,h),stock(7))
    assert payment.pay_hold(c,m,h)[2]==26000
    expect(errors.AlreadyPaidError,payment.pay_hold,c,m,h)
    print("retry",state(m,h))
    assert state(m,h)==(26000,"PAID",1,3)
    print("past expired",expire.expire_holds(c))
    mina = auth.authenticate(c,"mina","1234").member_id
    for pay_first,d in [(True,8),(False,4)]:
        h = hold.hold_stock(c,mina,d)[0]
        seconds = 2 if pay_first else -1
        c.execute("""UPDATE stock_hold SET held_at=now()-interval '2 minutes',
            expires_at=now()+make_interval(secs=>%s) WHERE hold_id=%s""",(seconds,h))
        locked, release = Event(), Event()

        def pause(msg):
            locked.set()
            if not release.wait(10):
                raise TimeoutError(msg)

        def first():
            with connect() as other:
                if pay_first:
                    return payment.pay_hold(other,mina,h)
                return expire.expire_holds(other)

        with patch.object(payment if pay_first else expire,"debug_pause",pause), ThreadPoolExecutor(2) as pool:
            future = pool.submit(first)
            try:
                assert locked.wait(8)
                if pay_first:
                    time.sleep(2.1)
                    assert expire.expire_holds(c)==0
                else:
                    second = pool.submit(expect,errors.HoldExpiredError,payment.pay_hold,c,mina,h)
                    time.sleep(.3)
                    assert not second.done()
            finally:
                release.set()
            print("TEST-06",pay_first,future.result())
            if not pay_first:
                second.result()
        print(state(mina,h),stock(d))
        assert state(mina,h)[:3] == (25000,"PAID" if pay_first else "EXPIRED",int(pay_first))
        assert stock(d)==((19,0,1,0) if pay_first else (50,0,0,0))
    print("TEST-07")
    poor = auth.register_member(c,"poor","1234","demo")
    point.charge_point(c,poor,1000)
    h = hold.hold_stock(c,poor,7)[0]
    expect(errors.InsufficientPointError,payment.pay_hold,c,poor,h)
    assert state(poor,h)==(1000,"HELD",0,1)
    now = datetime.now(timezone.utc)
    for pid,qty,days in [(1,0,1),(1,10,-1),(999,10,1)]:
        expect(errors.InvalidInputError,admin.create_drop,c,pid,now,now+timedelta(days=days),qty)
    assert row("SELECT count(*) FROM drop_event")== (258,)
    tool("check.py")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    schema = "dropsale_lab_" + secrets.token_hex(10)
    with connect() as owner:
        owner.execute(f"CREATE SCHEMA {schema}")
        try:
            os.environ.update(PGOPTIONS=f"-c search_path={schema} -c statement_timeout=60000", DROPHOLD_LAB="1")
            with connect() as c:
                assert c.execute("SELECT current_schema()").fetchone()==(schema,)
                for file in ("schema.sql","seed.sql"):
                    c.execute((ROOT.parent / "sql" / file).read_text())
                exercise(c)
        finally:
            owner.execute(f"DROP SCHEMA {schema} CASCADE")
            print("Disposable schema removed")
