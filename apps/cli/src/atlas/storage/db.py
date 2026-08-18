"""stdlib sqlite3 + PRAGMA user_version migrations (plan §12.2) -- not
SQLAlchemy/Alembic, since startup latency matters for Claude-Code-like
snappiness of a terminal REPL.
"""
import sqlite3

from atlas.config.settings import DB_PATH, ensure_atlas_home

_MIGRATIONS: list[str] = [
    # v1
    """
    CREATE TABLE conversations (
        id TEXT PRIMARY KEY,
        title TEXT,
        connection_name TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    CREATE TABLE messages (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_messages_conversation_id ON messages(conversation_id);

    CREATE TABLE audit_log (
        id TEXT PRIMARY KEY,
        conversation_id TEXT,
        tool_name TEXT,
        tool_input TEXT,
        status TEXT NOT NULL,
        result TEXT,
        error TEXT,
        created_at TEXT NOT NULL
    );
    """,
]


def connect() -> sqlite3.Connection:
    ensure_atlas_home()
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = sqlite3.Row
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    for version, script in enumerate(_MIGRATIONS[current:], start=current + 1):
        conn.executescript(script)
        conn.execute(f"PRAGMA user_version = {version}")
    conn.commit()
