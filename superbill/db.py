"""The database: user accounts and an audit log of sign-in activity.

SQLite, from Python's standard library, so there's nothing extra to install or run. The file lives
at SUPERBILL_DB (default: instance/superbill.db, which git ignores). For a multi-server deployment,
move to PostgreSQL: the SQL here is plain enough to port.

Visit notes are NOT stored. The database holds account details and the audit log only.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

# Each entry upgrades the schema by one version. Append new ones; never edit old ones.
MIGRATIONS = [
    """
    CREATE TABLE users (
        id              INTEGER PRIMARY KEY,
        email           TEXT NOT NULL UNIQUE COLLATE NOCASE,
        name            TEXT NOT NULL,
        password_hash   TEXT NOT NULL,
        role            TEXT NOT NULL DEFAULT 'coder' CHECK (role IN ('admin', 'provider', 'coder')),
        created_at      TEXT NOT NULL,
        last_login_at   TEXT,
        failed_logins   INTEGER NOT NULL DEFAULT 0,
        locked_until    TEXT
    );
    CREATE TABLE audit_log (
        id          INTEGER PRIMARY KEY,
        at          TEXT NOT NULL,
        user_id     INTEGER REFERENCES users(id),
        event       TEXT NOT NULL,
        ip          TEXT
    );
    CREATE INDEX audit_log_user ON audit_log(user_id, at);
    -- Sign-in sessions live on the server, so signing out or timing out really ends them.
    -- Only a hash of each session token is stored: a copy of the database can't be used to sign in.
    CREATE TABLE sessions (
        id          INTEGER PRIMARY KEY,
        token_hash  TEXT NOT NULL UNIQUE,
        user_id     INTEGER NOT NULL REFERENCES users(id),
        created_at  TEXT NOT NULL,
        last_seen   TEXT NOT NULL,
        ended_at    TEXT
    );
    -- The audit log is append-only: the database refuses edits and deletes.
    CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
        BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
    CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
        BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
    """,
]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: str | Path) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), isolation_level=None)       # autocommit; use BEGIN for multi-step changes
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for i, sql in enumerate(MIGRATIONS[version:], start=version + 1):
        conn.executescript(f"BEGIN; {sql}; PRAGMA user_version = {i}; COMMIT;")


def audit(conn: sqlite3.Connection, event: str, user_id: int | None = None, ip: str | None = None) -> None:
    """Record who did what, when, from where. Never pass passwords or note text here."""
    conn.execute("INSERT INTO audit_log (at, user_id, event, ip) VALUES (?, ?, ?, ?)", (now(), user_id, event, ip))
