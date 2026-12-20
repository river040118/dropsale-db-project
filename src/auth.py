from __future__ import annotations
import hashlib
import hmac
import os
from dataclasses import dataclass

import psycopg

from errors import AuthError, DuplicateLoginError, InvalidInputError

SCRYPT_N = 2 ** 14
SCRYPT_R = 8
SCRYPT_P = 1


@dataclass
class Member:
    member_id: int
    name: str
    role: str


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    if algo != "scrypt":
        return False
    expected = hash_password(password, bytes.fromhex(salt_hex)).split("$")[2]
    return hmac.compare_digest(expected, digest_hex)


def register_member(conn, login_id: str, password: str, name: str) -> int:
    if not login_id or not password or not name:
        raise InvalidInputError("로그인 ID, 비밀번호, 이름을 모두 입력해야 합니다.")
    try:
        with conn.transaction():
            row = conn.execute(
                """
                INSERT INTO member (login_id, password_hash, name, role)
                VALUES (%s, %s, %s, 'MEMBER')
                RETURNING member_id;
                """,
                (login_id, hash_password(password), name),
            ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise DuplicateLoginError(f"이미 사용 중인 로그인 ID입니다: {login_id}")
    except psycopg.errors.StringDataRightTruncation:
        raise InvalidInputError("입력 값이 너무 깁니다.")
    return row[0]


def authenticate(conn, login_id: str, password: str) -> Member:
    row = conn.execute(
        """
        SELECT member_id, password_hash, name, role
        FROM member
        WHERE login_id = %s;
        """,
        (login_id,),
    ).fetchone()
    if row is None or not verify_password(password, row[1]):
        raise AuthError("로그인 ID 또는 비밀번호가 올바르지 않습니다.")
    return Member(member_id=row[0], name=row[2], role=row[3])
