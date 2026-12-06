"""SQLite connection management for the vulnerable app.

The database file lives at the project root (``vulnerable_app.db``) and is
resolved relative to this file, so it does not depend on the working directory.
"""

import sqlite3
from pathlib import Path

# db -> app -> backend -> <project root>
DB_PATH = Path(__file__).resolve().parents[3] / "vulnerable_app.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE,
    email    TEXT,
    password TEXT
)
"""


def get_db() -> sqlite3.Connection:
    """Open a connection with dict-style rows.

    The idempotent schema DDL runs on every connection, so a database file
    deleted while the app is running is recreated (with its table) on the
    next request. Callers are responsible for committing and closing.
    """
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    return conn


def init_db() -> None:
    """Create the database file and ``users`` table if they do not exist."""
    conn = get_db()
    try:
        conn.execute(SCHEMA)
        conn.commit()
    finally:
        conn.close()
