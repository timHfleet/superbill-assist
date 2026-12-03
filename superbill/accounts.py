"""Accounts: registration, password checks, and sign-in with lockout after repeated failures."""
from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from .db import audit, now

MIN_PASSWORD = 12
MAX_PASSWORD = 128                  # long enough for passphrases, short enough to stop hashing abuse
MAX_FAILED = 5                      # failed sign-ins before the account locks
LOCK_MINUTES = 15
IDLE_MINUTES = 15                   # sign out after this long without activity (HIPAA automatic logoff)
MAX_SESSION_HOURS = 12              # sign in again at least this often
HASH_METHOD = "scrypt"              # memory-hard, so stolen hashes are slow to crack
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
COMMON = {"password1234", "123456789012", "qwertyuiopas", "superbill123", "letmein12345",
          "passwordpassword", "iloveyou1234", "welcome12345", "administrator", "changeme1234"}
# Checked against a dummy hash when the email is unknown, so response time doesn't reveal which emails exist.
_DUMMY_HASH = generate_password_hash("not-a-real-password", method=HASH_METHOD)


class AccountError(ValueError):
    """A problem to show the person, such as a weak password."""


@dataclass
class User:
    id: int
    email: str
    name: str
    role: str
    created_at: str
    last_login_at: str | None


def _user(row: sqlite3.Row | None) -> User | None:
    if row is None:
        return None
    return User(row["id"], row["email"], row["name"], row["role"], row["created_at"], row["last_login_at"])


def get_user(conn: sqlite3.Connection, user_id: int) -> User | None:
    return _user(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())


def check_password(password: str, email: str, name: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"Use at least {MIN_PASSWORD} characters. A short phrase is easiest to remember.")
    if len(password) > MAX_PASSWORD:
        raise AccountError(f"Use at most {MAX_PASSWORD} characters.")
    low = password.lower()
    if low in COMMON or len(set(low)) < 5:
        raise AccountError("That password is too easy to guess. Try a short phrase of unrelated words.")
    local = email.split("@")[0].lower()
    if (len(local) >= 4 and local in low) or (len(name) >= 4 and name.lower() in low):
        raise AccountError("Don't include your name or email in your password.")


def register(conn: sqlite3.Connection, email: str, name: str, password: str, ip: str | None = None) -> User:
    email, name = email.strip(), " ".join(name.split())
    if not EMAIL.match(email) or len(email) > 254:
        raise AccountError("Enter a valid email address.")
    if not 1 <= len(name) <= 80:
        raise AccountError("Enter your name (up to 80 characters).")
    check_password(password, email, name)
    pw_hash = generate_password_hash(password, method=HASH_METHOD)
    conn.execute("BEGIN IMMEDIATE")
    try:
        first = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
        cur = conn.execute(
            "INSERT INTO users (email, name, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            (email, name, pw_hash, "admin" if first else "coder", now()))
        audit(conn, "register", cur.lastrowid, ip)
        conn.execute("COMMIT")
    except sqlite3.IntegrityError:
        conn.execute("ROLLBACK")
        raise AccountError("An account with that email already exists. Sign in instead.") from None
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return get_user(conn, cur.lastrowid)


def authenticate(conn: sqlite3.Connection, email: str, password: str, ip: str | None = None) -> User:
    """Return the user, or raise AccountError with the same message for any wrong email or password."""
    wrong = AccountError("That email and password don't match. Check them and try again.")
    row = conn.execute("SELECT * FROM users WHERE email = ?", (email.strip(),)).fetchone()
    if row is None or len(password) > MAX_PASSWORD:
        check_password_hash(_DUMMY_HASH, password[:MAX_PASSWORD])
        audit(conn, "login_failed", None, ip)
        raise wrong
    t = datetime.now(timezone.utc)
    if row["locked_until"] and datetime.fromisoformat(row["locked_until"]) > t:
        audit(conn, "login_blocked_locked", row["id"], ip)
        raise AccountError(f"Too many failed attempts. This account is locked for {LOCK_MINUTES} minutes.")
    if not check_password_hash(row["password_hash"], password):
        failed = row["failed_logins"] + 1
        locked = (t + timedelta(minutes=LOCK_MINUTES)).isoformat(timespec="seconds") if failed >= MAX_FAILED else None
        conn.execute("UPDATE users SET failed_logins = ?, locked_until = ? WHERE id = ?",
                     (0 if locked else failed, locked, row["id"]))
        audit(conn, "account_locked" if locked else "login_failed", row["id"], ip)
        raise wrong
    conn.execute("UPDATE users SET failed_logins = 0, locked_until = NULL, last_login_at = ? WHERE id = ?",
                 (now(), row["id"]))
    audit(conn, "login", row["id"], ip)
    return get_user(conn, row["id"])


def recent_activity(conn: sqlite3.Connection, user_id: int, limit: int = 10) -> list[sqlite3.Row]:
    return conn.execute("SELECT at, event, ip FROM audit_log WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                        (user_id, limit)).fetchall()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(conn: sqlite3.Connection, user_id: int) -> str:
    """Create a sign-in session and return its token (kept in the browser's signed cookie)."""
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions (token_hash, user_id, created_at, last_seen) VALUES (?, ?, ?, ?)",
                 (_token_hash(token), user_id, now(), now()))
    return token


def load_session(conn: sqlite3.Connection, token: str | None, ip: str | None = None) -> User | None:
    """Return the signed-in user, ending the session if it has been idle or open too long."""
    if not token:
        return None
    row = conn.execute("SELECT * FROM sessions WHERE token_hash = ? AND ended_at IS NULL", (_token_hash(token),)).fetchone()
    if row is None:
        return None
    t = datetime.now(timezone.utc)
    if (t - datetime.fromisoformat(row["last_seen"]) > timedelta(minutes=IDLE_MINUTES)
            or t - datetime.fromisoformat(row["created_at"]) > timedelta(hours=MAX_SESSION_HOURS)):
        conn.execute("UPDATE sessions SET ended_at = ? WHERE id = ?", (now(), row["id"]))
        audit(conn, "session_timeout", row["user_id"], ip)
        return None
    conn.execute("UPDATE sessions SET last_seen = ? WHERE id = ?", (now(), row["id"]))
    return get_user(conn, row["user_id"])


def end_session(conn: sqlite3.Connection, token: str | None, ip: str | None = None) -> None:
    if not token:
        return
    row = conn.execute("SELECT id, user_id FROM sessions WHERE token_hash = ? AND ended_at IS NULL",
                       (_token_hash(token),)).fetchone()
    if row:
        conn.execute("UPDATE sessions SET ended_at = ? WHERE id = ?", (now(), row["id"]))
        audit(conn, "logout", row["user_id"], ip)
