"""Tài khoản mạng xã hội đã nối (bảng `accounts`). Token nằm trong SecretsStore, không ở đây."""
from __future__ import annotations

from dataclasses import dataclass

from ..store import Store
from ..util import now

STATUSES = ("ok", "can_dang_nhap_lai")


@dataclass
class Account:
    id: int
    platform: str
    remote_id: str
    name: str
    auto_post: bool
    status: str
    token_expires_at: float | None
    created_at: float


def _acc(r) -> Account:
    return Account(r["id"], r["platform"], r["remote_id"], r["name"], bool(r["auto_post"]),
                   r["status"], r["token_expires_at"], r["created_at"])


def token_key(account_id: int) -> str:
    return f"token:{account_id}"


def list_accounts(store: Store) -> list[Account]:
    return [_acc(r) for r in store._conn.execute("SELECT * FROM accounts ORDER BY id")]


def get_account(store: Store, account_id: int) -> Account | None:
    r = store._conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
    return _acc(r) if r else None


def find_account(store: Store, platform: str, remote_id: str) -> Account | None:
    r = store._conn.execute("SELECT * FROM accounts WHERE platform=? AND remote_id=?",
                            (platform, remote_id)).fetchone()
    return _acc(r) if r else None


def upsert_account(store: Store, platform: str, remote_id: str, name: str,
                   token_expires_at: float | None = None) -> Account:
    """Nối lại cùng tài khoản thì giữ id, auto_post; đặt lại trạng thái ok."""
    with store._conn:
        store._conn.execute(
            "INSERT INTO accounts (platform, remote_id, name, token_expires_at, created_at)"
            " VALUES (?,?,?,?,?) ON CONFLICT(platform, remote_id) DO UPDATE SET"
            " name=excluded.name, token_expires_at=excluded.token_expires_at, status='ok'",
            (platform, remote_id, name, token_expires_at, now()))
    r = store._conn.execute("SELECT * FROM accounts WHERE platform=? AND remote_id=?",
                            (platform, remote_id)).fetchone()
    return _acc(r)


def set_auto_post(store: Store, account_id: int, value: bool) -> None:
    with store._conn:
        store._conn.execute("UPDATE accounts SET auto_post=? WHERE id=?", (int(value), account_id))


def set_status(store: Store, account_id: int, status: str) -> None:
    if status not in STATUSES:
        raise ValueError(f"Trạng thái tài khoản không hợp lệ: {status}")
    with store._conn:
        store._conn.execute("UPDATE accounts SET status=? WHERE id=?", (status, account_id))


def set_token_expires_at(store: Store, account_id: int, value: float | None) -> None:
    with store._conn:
        store._conn.execute("UPDATE accounts SET token_expires_at=? WHERE id=?", (value, account_id))


def delete_account(store: Store, account_id: int) -> None:
    with store._conn:
        store._conn.execute("DELETE FROM accounts WHERE id=?", (account_id,))
