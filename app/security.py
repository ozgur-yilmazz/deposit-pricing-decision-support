"""Kimlik doğrulama, roller ve değişikliği belli eden denetim kaydı."""
import hashlib
import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

GENESIS = "0" * 64


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def hash_key(key: str) -> str:
    # Anahtar 256 bit rastgele olduğu için tek SHA-256 yeterli; parola olsaydı yavaş özet gerekirdi.
    return hashlib.sha256(key.encode()).hexdigest()


def create_user(conn: sqlite3.Connection, name: str, role: str) -> str:
    """Yeni anahtar üretir ve bir kez döndürür. Veritabanında yalnızca özeti durur."""
    key = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO users VALUES (?, ?, ?) ON CONFLICT(name) DO UPDATE SET role = excluded.role, key_hash = excluded.key_hash",
        (name, role, hash_key(key)),
    )
    return key


def find_user(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    return conn.execute("SELECT name, role FROM users WHERE key_hash = ?", (hash_key(key),)).fetchone()


@contextmanager
def transaction(conn: sqlite3.Connection):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _digest(seq: int, ts: str, actor: str, action: str, payload: str, prev: str) -> str:
    return hashlib.sha256(json.dumps([seq, ts, actor, action, payload, prev], ensure_ascii=False).encode()).hexdigest()


def audit(conn: sqlite3.Connection, actor: str, action: str, payload: dict) -> None:
    """transaction() içinde çağrılır: iş kaydı ile denetim kaydı ya birlikte yazılır ya hiç."""
    last = conn.execute("SELECT seq, hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
    seq, prev = (last["seq"] + 1, last["hash"]) if last else (1, GENESIS)
    ts, body = now(), json.dumps(payload, ensure_ascii=False, sort_keys=True)
    conn.execute("INSERT INTO audit_log VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (seq, ts, actor, action, body, prev, _digest(seq, ts, actor, action, body, prev)))


def verify_chain(conn: sqlite3.Connection) -> dict:
    prev, count = GENESIS, 0
    for r in conn.execute("SELECT * FROM audit_log ORDER BY seq"):
        count += 1
        expected = _digest(r["seq"], r["ts"], r["actor"], r["action"], r["payload"], prev)
        if r["seq"] != count or r["prev_hash"] != prev or r["hash"] != expected:
            return {"valid": False, "broken_at": count, "count": count}
        prev = r["hash"]
    return {"valid": True, "broken_at": None, "count": count}
