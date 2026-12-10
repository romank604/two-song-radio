"""SQLite access and a tiny migration runner.

Migrations are numbered .sql files in app/migrations/, applied in order once each.
The DB path comes from DB_PATH (default: data/app.sqlite). On Fly.io it points at the volume.
"""
import os
import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def db_path() -> str:
    return os.environ.get("DB_PATH", "data/app.sqlite")


def connect(path: str | None = None) -> sqlite3.Connection:
    path = path or db_path()
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")  # safe concurrent reads; Litestream needs WAL too
    return conn


def migrate(conn: sqlite3.Connection) -> list[str]:
    """Apply pending migrations. Returns the names applied this call."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (datetime('now')))")
    done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
    applied = []
    for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if f.name in done:
            continue
        with conn:
            conn.executescript(f.read_text())
            conn.execute("INSERT INTO schema_migrations(name) VALUES (?)", (f.name,))
        applied.append(f.name)
    return applied


if __name__ == "__main__":
    c = connect()
    print("applied:", migrate(c) or "nothing (up to date)", "db:", db_path())
