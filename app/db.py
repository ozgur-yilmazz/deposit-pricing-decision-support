import sqlite3
from pathlib import Path

from . import config


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None: işlem sınırlarını (BEGIN/COMMIT) kod açıkça yönetir.
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init(conn: sqlite3.Connection) -> None:
    conn.executescript(config.SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT OR IGNORE INTO products VALUES (?, ?, ?, ?)",
        [(pid, p["name"], p["segment"], p["tenor"]) for pid, p in config.PRODUCTS.items()],
    )
