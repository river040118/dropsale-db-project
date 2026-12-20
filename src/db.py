import os
import time

import psycopg

ISOLATION_SQL = {
    "rc": "SET TRANSACTION ISOLATION LEVEL READ COMMITTED",
    "rr": "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ",
}


def connect():
    return psycopg.connect("", autocommit=True, connect_timeout=8)


def debug_pause(message):
    value = os.environ.get("DROPHOLD_PAUSE")
    if not value:
        return
    seconds = float(value)
    print(f"[디버그] {message}, {seconds:g}초 대기 중...", flush=True)
    time.sleep(seconds)
