"""Accounts: registration, sign-in, lockout, timeouts, and protection against forged requests."""
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import app as app_module
from superbill import accounts, db
from superbill.accounts import AccountError
from tests.conftest import PASSWORD, csrf, register


def login(client, email="coder@example.com", password=PASSWORD, next_="/app"):
    return client.post("/login", data={"csrf": csrf(client), "email": email, "password": password, "next": next_})


def database():
    return db.connect(app_module.app.config["DATABASE"])


def test_signed_out_visitors_are_sent_to_sign_in(anon):
    assert anon.get("/").status_code == 200 and anon.get("/video").status_code == 200    # public pages stay public
    r = anon.get("/app")
    assert r.status_code == 302 and r.headers["Location"] == "/login?next=/app"
    assert anon.get("/account").status_code == 302
    r = anon.get("/api/visits")
    assert r.status_code == 401 and "Sign in" in r.get_json()["error"]
    assert b'href="/login">Sign in</a>' in anon.get("/").data


def test_register_signs_you_in_and_first_user_is_admin(anon):
    r = register(anon)
    assert r.status_code == 302 and r.headers["Location"] == "/app"
    page = anon.get("/app").get_data(as_text=True)
    assert "Casey Coder" in page and "Sign out" in page and "csrf-token" in page
    account = anon.get("/account").get_data(as_text=True)
    assert "Admin" in account and "Account created" in account
    other = app_module.app.test_client()
    register(other, "second@example.com", "Sam Second")
    assert "Coder" in other.get("/account").get_data(as_text=True)


def test_passwords_are_hashed_never_stored(anon):
    register(anon)
    row = database().execute("SELECT password_hash FROM users").fetchone()
    assert PASSWORD not in row[0] and row[0].startswith("scrypt:")


@pytest.mark.parametrize("password, message", [
    ("short", "at least 12"),
    ("password1234", "too easy"),
    ("aaaaaaaaaaaaaaa", "too easy"),
    ("my name is casey coder", "name or email"),
])
def test_weak_passwords_are_refused(anon, password, message):
    r = register(anon, password=password)
    assert r.status_code == 400 and message in r.get_data(as_text=True)


def test_duplicate_email_and_bad_input(anon):
    register(anon)
    other = app_module.app.test_client()
    r = register(other, email="CODER@example.com")              # emails are case-insensitive
    assert r.status_code == 400 and "already exists" in r.get_data(as_text=True)
    assert register(other, email="not-an-email").status_code == 400
    r = other.post("/register", data={"csrf": csrf(other, "/register"), "name": "A", "email": "a@example.com",
                                      "password": PASSWORD, "confirm": PASSWORD + "x"})
    assert "don&#x27;t match" in r.get_data(as_text=True) or "don't match" in r.get_data(as_text=True)


def test_names_are_escaped(anon):
    register(anon, name="<script>alert(1)</script>")
    page = anon.get("/account").get_data(as_text=True)
    assert "<script>alert(1)" not in page and "&lt;script&gt;" in page


def test_login_logout_and_wrong_password(anon):
    register(anon)
    anon.post("/logout", data={"csrf": csrf(anon, "/account")})
    assert anon.get("/app").status_code == 302
    r = login(anon, password="wrong password here")
    assert r.status_code == 401 and "don&#x27;t match" in r.get_data(as_text=True)
    r = login(anon, email="nobody@example.com")
    assert r.status_code == 401 and "don&#x27;t match" in r.get_data(as_text=True)   # same message: no email probing
    r = login(anon)
    assert r.status_code == 302 and anon.get("/app").status_code == 200


def test_signing_out_ends_the_session_on_the_server(anon):
    register(anon)
    stolen = anon.get_cookie("superbill").value                  # a copy of the cookie, as if stolen
    anon.post("/logout", data={"csrf": csrf(anon, "/account")})
    thief = app_module.app.test_client()
    thief.set_cookie("superbill", stolen)
    assert thief.get("/app").status_code == 302                  # the old cookie no longer works


def test_account_locks_after_repeated_failures(anon):
    register(anon)
    anon.post("/logout", data={"csrf": csrf(anon, "/account")})
    for _ in range(accounts.MAX_FAILED):
        login(anon, password="wrong password here")
    r = login(anon)                                              # even the right password is refused while locked
    assert r.status_code == 401 and "locked" in r.get_data(as_text=True)
    events = [r[0] for r in database().execute("SELECT event FROM audit_log ORDER BY id")]
    assert "account_locked" in events and events[-1] == "login_blocked_locked"


def test_idle_session_times_out(client):
    assert client.get("/app").status_code == 200
    old = (datetime.now(timezone.utc) - timedelta(minutes=accounts.IDLE_MINUTES + 1)).isoformat(timespec="seconds")
    database().execute("UPDATE sessions SET last_seen = ?", (old,))
    assert client.get("/app").status_code == 302
    assert client.get("/api/visits").status_code == 401


def test_forged_requests_are_refused(client):
    client.environ_base.pop("HTTP_X_CSRF_TOKEN")
    r = client.post("/api/analyze", json={"note": "Established patient with hypertension."})
    assert r.status_code == 403 and "token" in r.get_json()["error"]
    r = client.post("/api/analyze", json={"note": "x"}, headers={"X-CSRF-Token": "guess"})
    assert r.status_code == 403
    r = client.post("/logout")                                   # a form posted from another site has no token
    assert r.status_code == 403 and client.get("/app").status_code == 200


def test_no_open_redirect_after_sign_in(anon):
    register(anon)
    anon.post("/logout", data={"csrf": csrf(anon, "/account")})
    r = login(anon, next_="https://evil.example.com/")
    assert r.headers["Location"] == "/app"


def test_sign_in_is_rate_limited(anon):
    app_module.auth_limiter.limit = 3
    try:
        codes = [login(anon, password="wrong password here").status_code for _ in range(4)]
        assert codes[-1] == 429
    finally:
        app_module.auth_limiter.limit = app_module.AUTH_LIMIT


def test_registration_can_be_closed(anon, monkeypatch):
    monkeypatch.setattr(app_module, "ALLOW_REGISTRATION", False)
    assert anon.get("/register").status_code == 403
    assert "Create an account" not in anon.get("/login").get_data(as_text=True)


def test_audit_log_is_append_only(anon):
    register(anon)
    conn = database()
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("DELETE FROM audit_log")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE audit_log SET event = 'x'")


def test_session_tokens_are_stored_hashed(anon):
    register(anon)
    token_hash = database().execute("SELECT token_hash FROM sessions").fetchone()[0]
    assert re.fullmatch(r"[0-9a-f]{64}", token_hash)


def test_accounts_module_directly(tmp_path):
    conn = db.connect(tmp_path / "x.db")
    db.migrate(conn)
    db.migrate(conn)                                             # running migrations twice is safe
    u = accounts.register(conn, " Pat@Example.com ", "Pat  Provider", PASSWORD)
    assert u.email == "Pat@Example.com" and u.name == "Pat Provider"
    assert accounts.authenticate(conn, "pat@example.com", PASSWORD).id == u.id
    with pytest.raises(AccountError):
        accounts.authenticate(conn, "pat@example.com", "x" * 500)
