"""Superbill Assist web app: the product website, accounts, a coding workbench, and a JSON API.

Development:  python app.py        then open http://127.0.0.1:5000
Production:   python serve.py      (see README: HTTPS, proxy and rate-limit settings)
"""
from __future__ import annotations

import hmac
import html
import os
import re
import secrets
from pathlib import Path

from flask import Flask, Response, abort, g, jsonify, redirect, request, send_from_directory, session
from werkzeug.middleware.proxy_fix import ProxyFix

from superbill import analyze, apply_answer, load_sample_visits, superbill_text
from superbill import accounts, db
from superbill.accounts import AccountError
from superbill.ratelimit import RateLimiter

HERE = Path(__file__).parent
WEB = HERE / "web"
MAX_NOTE_CHARS = 20_000
APP_ARTIFACT = "https://claude.ai/artifact/GMhBwbW3qQs7LUQJAbtRJQ"
VIDEO_ARTIFACT = "https://claude.ai/artifact/DE8Dqd1MfGxnPP11XXfXXX"

# Settings come from the environment so production needs no code changes.
FORCE_HTTPS = os.environ.get("SUPERBILL_FORCE_HTTPS") == "1"          # redirect to HTTPS, send HSTS
PROXY_COUNT = int(os.environ.get("SUPERBILL_PROXY_COUNT", "0"))       # reverse proxies in front (for real client IP and scheme)
API_LIMIT = int(os.environ.get("SUPERBILL_API_LIMIT", "60"))           # API requests per client per minute
AUTH_LIMIT = int(os.environ.get("SUPERBILL_AUTH_LIMIT", "10"))         # sign-in and register attempts per client per minute
ALLOW_REGISTRATION = os.environ.get("SUPERBILL_ALLOW_REGISTRATION", "1") == "1"
DATABASE = os.environ.get("SUPERBILL_DB", str(HERE / "instance" / "superbill.db"))

app = Flask(__name__, static_folder=str(WEB / "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024        # reject oversized bodies before reading them
app.config.update(
    DATABASE=DATABASE,
    SECRET_KEY=None,                                   # set below
    SESSION_COOKIE_NAME="__Host-superbill" if FORCE_HTTPS else "superbill",   # __Host-: HTTPS only, this site only
    SESSION_COOKIE_HTTPONLY=True,                      # page scripts can't read it
    SESSION_COOKIE_SECURE=FORCE_HTTPS,
    SESSION_COOKIE_SAMESITE="Lax",                     # not sent on requests from other sites' forms
)
if PROXY_COUNT:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=PROXY_COUNT, x_proto=PROXY_COUNT, x_host=PROXY_COUNT)



def secret_key() -> bytes:
    """Signs the session cookie. Set SUPERBILL_SECRET_KEY in production (from the host's secret store)."""
    if os.environ.get("SUPERBILL_SECRET_KEY"):
        return os.environ["SUPERBILL_SECRET_KEY"].encode()
    path = HERE / "instance" / "secret_key"                 # development: a random key, kept out of git
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(secrets.token_bytes(32))
    return path.read_bytes()


app.secret_key = secret_key()
SAMPLES = load_sample_visits()
limiter = RateLimiter(API_LIMIT, 60)
auth_limiter = RateLimiter(AUTH_LIMIT, 60)
_migrated: set[str] = set()
SIGNED_IN_ONLY = ("/app", "/account", "/api/")
SAFE_NEXT = {"/app", "/account", "/video", "/"}


def get_db():
    if "db" not in g:
        path = app.config["DATABASE"]
        g.db = db.connect(path)
        if path not in _migrated:
            db.migrate(g.db)
            _migrated.add(path)
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def csrf_token() -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]

_GOOGLE_FONTS = re.compile(r"<link[^>]+fonts\.(googleapis|gstatic)\.com[^>]*>\s*")


def page(name: str, title: str) -> str:
    """Wrap a page body: self-hosted fonts, and a per-request nonce on every inline script and style."""
    body = (WEB / name).read_text(encoding="utf-8").replace(APP_ARTIFACT, "/app").replace(VIDEO_ARTIFACT, "/video")
    body = _GOOGLE_FONTS.sub("", body)
    body = re.sub(r"<title>.*?</title>\s*|<meta name=\"claude:[^>]*>\s*", "", body, flags=re.S)
    nonce = g.csp_nonce
    body = body.replace("<script>", f'<script nonce="{nonce}">').replace("<script src=", f'<script nonce="{nonce}" src=').replace("<style>", f'<style nonce="{nonce}">')
    user = g.get("user")
    if user:
        body = body.replace('aria-current="page">Coding workbench</a></header>',
                            'aria-current="page">Coding workbench</a>' + account_links(user) + "</header>")
    else:
        body = body.replace('<a class="l" href="#faq">FAQ</a></div>', '<a class="l" href="#faq">FAQ</a><a class="l" href="/login">Sign in</a></div>')
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            + (f"<meta name='csrf-token' content='{csrf_token()}'>" if user else "") +
            "<meta name='viewport' content='width=device-width,initial-scale=1,viewport-fit=cover'>"
            f"<title>{title}</title><link rel='stylesheet' href='/static/fonts.css'></head><body>{body}</body></html>")


def account_links(user) -> str:
    return (f'<a href="/account">{html.escape(user.name)}</a>'
            '<form method="post" action="/logout" style="display:inline;margin:0">'
            f'<input type="hidden" name="csrf" value="{csrf_token()}">'
            '<button type="submit" style="font:inherit;color:#cfe9e1;background:none;border:1px solid #2f6a5e;'
            'border-radius:999px;min-height:44px;padding:0 14px;cursor:pointer">Sign out</button></form>')


def content_security_policy(nonce: str) -> str:
    rules = [
        "default-src 'none'",
        f"script-src 'nonce-{nonce}'",                     # only our own inline scripts, never injected ones
        f"style-src 'self' 'nonce-{nonce}'",
        "style-src-attr 'unsafe-inline'",                   # style="" attributes in the page markup
        "font-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
    ]
    if FORCE_HTTPS:
        rules.append("upgrade-insecure-requests")
    return "; ".join(rules)


@app.before_request
def security_checks():
    g.csp_nonce = secrets.token_urlsafe(16)
    if FORCE_HTTPS and not request.is_secure:
        return redirect(request.url.replace("http://", "https://", 1), code=308)
    if request.path.startswith("/api/"):
        allowed, retry = limiter.check(request.remote_addr or "unknown")
        if not allowed:
            resp = jsonify(error="Too many requests. Try again shortly.")
            resp.status_code, resp.headers["Retry-After"] = 429, str(retry)
            return resp
        if request.method == "POST" and not request.is_json:
            abort(415, description="Send the request body as JSON.")
    if request.path in ("/login", "/register") and request.method == "POST":
        allowed, retry = auth_limiter.check(request.remote_addr or "unknown")
        if not allowed:
            return auth_page("Slow down", f"<h1>Too many attempts</h1><p>Wait {retry} seconds, then try again.</p>"), 429
    if request.method == "POST":
        sent = request.form.get("csrf") or request.headers.get("X-CSRF-Token") or ""
        expected = session.get("csrf", "")
        if not expected or not hmac.compare_digest(sent, expected):       # stops other sites submitting on your behalf
            if request.path.startswith("/api/"):
                abort(403, description="Missing or invalid security token. Reload the page.")
            return auth_page("Expired", "<h1>That form expired</h1><p>Go back, reload the page and try again.</p>"), 403
    g.user = accounts.load_session(get_db(), session.get("sid"), request.remote_addr) if "sid" in session else None
    if g.user is None and "sid" in session:
        session.pop("sid")
    if g.user is None and request.path.startswith(SIGNED_IN_ONLY):
        if request.path.startswith("/api/"):
            return jsonify(error="Sign in to use the API."), 401
        return redirect("/login?next=" + request.path)


@app.after_request
def security_headers(resp: Response) -> Response:
    h = resp.headers
    if resp.mimetype == "text/html":
        h["Content-Security-Policy"] = content_security_policy(getattr(g, "csp_nonce", "none"))
    if request.path.startswith("/api/") or resp.mimetype == "text/html":
        h["Cache-Control"] = "no-store"                     # notes and account pages may hold private information
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "no-referrer"
    h["X-Frame-Options"] = "DENY"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    h["Cross-Origin-Resource-Policy"] = "same-origin"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
    if FORCE_HTTPS:
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return resp


def note_from_request() -> str:
    data = request.get_json(silent=True)
    note = data.get("note") if isinstance(data, dict) else None
    if not isinstance(note, str) or not note.strip():
        abort(400, description="Send JSON with a non-empty 'note' string.")
    if len(note) > MAX_NOTE_CHARS:
        abort(413, description=f"Notes are limited to {MAX_NOTE_CHARS:,} characters.")
    return note


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
@app.errorhandler(415)
def json_error(err):
    if request.path.startswith("/api/"):
        return jsonify(error=err.description), err.code
    return err


@app.get("/")
def website():
    return page("site.html", "Superbill Assist")


@app.get("/app")
def workbench():
    return page("workbench.html", "Superbill Assist · Coding workbench")


def auth_page(title: str, inner: str, wide: bool = False) -> str:
    """Account pages: plain server-rendered HTML with every value escaped, and no inline scripts."""
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)} · Superbill Assist</title>"
            "<link rel='stylesheet' href='/static/fonts.css'><link rel='stylesheet' href='/static/auth.css'></head><body>"
            "<header><strong><a href='/'>Superbill Assist</a></strong><a href='/'>Website</a><a href='/video'>Video</a></header>"
            f"<main class='{'wide' if wide else ''}'><div class='card'>{inner}</div></main></body></html>")


def field(label: str, name: str, kind: str = "text", value: str = "", hint: str = "", auto: str = "") -> str:
    return (f"<label for='{name}'>{label}</label>"
            f"<input id='{name}' name='{name}' type='{kind}' value='{html.escape(value)}' autocomplete='{auto or 'off'}' required>"
            + (f"<p class='hint'>{hint}</p>" if hint else ""))


def safe_next(value: str | None) -> str:
    return value if value in SAFE_NEXT else "/app"           # never redirect to another site


def sign_in(user) -> Response:
    session.clear()                                          # new session on sign-in (stops session fixation)
    session["sid"] = accounts.start_session(get_db(), user.id)
    csrf_token()
    return redirect(safe_next(request.form.get("next")))


@app.route("/register", methods=["GET", "POST"])
def register():
    if not ALLOW_REGISTRATION:
        return auth_page("Registration closed", "<h1>Registration is closed</h1><p>Ask your administrator for an account.</p>"
                         "<p class='switch'><a href='/login'>Sign in</a></p>"), 403
    if g.user:
        return redirect("/app")
    f, error = request.form, ""
    if request.method == "POST":
        if f.get("password", "") != f.get("confirm", ""):
            error = "The two passwords don't match."
        else:
            try:
                user = accounts.register(get_db(), f.get("email", ""), f.get("name", ""), f.get("password", ""),
                                         request.remote_addr)
                return sign_in(user)
            except AccountError as e:
                error = str(e)
    inner = ("<h1>Create your account</h1><p class='muted'>For the coding workbench.</p>"
             + (f"<p class='error' role='alert'>{html.escape(error)}</p>" if error else "")
             + "<form method='post' action='/register'>"
             f"<input type='hidden' name='csrf' value='{csrf_token()}'>"
             f"<input type='hidden' name='next' value='{html.escape(safe_next(request.values.get('next')))}'>"
             + field("Full name", "name", value=f.get("name", ""), auto="name")
             + field("Work email", "email", "email", f.get("email", ""), auto="email")
             + field("Password", "password", "password", hint=f"At least {accounts.MIN_PASSWORD} characters. "
                     "A short phrase of unrelated words works well. Don't reuse a password from another site.",
                     auto="new-password")
             + field("Confirm password", "confirm", "password", auto="new-password")
             + "<button class='btn' type='submit'>Create account</button></form>"
             "<p class='priv'>Passwords are stored only as scrypt hashes. Prototype: use invented sample "
             "notes only, never real patient information.</p>"
             "<p class='switch'>Already have an account? <a href='/login'>Sign in</a></p>")
    return auth_page("Create account", inner), (400 if error else 200)


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(safe_next(request.values.get("next")))
    f, error = request.form, ""
    if request.method == "POST":
        try:
            return sign_in(accounts.authenticate(get_db(), f.get("email", ""), f.get("password", ""), request.remote_addr))
        except AccountError as e:
            error = str(e)
    reg = "<p class='switch'>New here? <a href='/register'>Create an account</a></p>" if ALLOW_REGISTRATION else ""
    inner = ("<h1>Sign in</h1><p class='muted'>to the Superbill Assist workbench.</p>"
             + (f"<p class='error' role='alert'>{html.escape(error)}</p>" if error else "")
             + "<form method='post' action='/login'>"
             f"<input type='hidden' name='csrf' value='{csrf_token()}'>"
             f"<input type='hidden' name='next' value='{html.escape(safe_next(request.values.get('next')))}'>"
             + field("Email", "email", "email", f.get("email", ""), auto="username")
             + field("Password", "password", "password", auto="current-password")
             + "<button class='btn' type='submit'>Sign in</button></form>"
             f"<p class='priv'>For your security, you're signed out after {accounts.IDLE_MINUTES} minutes without "
             f"activity, and the account locks for {accounts.LOCK_MINUTES} minutes after {accounts.MAX_FAILED} wrong passwords.</p>"
             + reg)
    return auth_page("Sign in", inner), (401 if error else 200)


@app.post("/logout")
def logout():
    accounts.end_session(get_db(), session.get("sid"), request.remote_addr)
    session.clear()
    return redirect("/login")


EVENTS = {"register": "Account created", "login": "Signed in", "logout": "Signed out",
          "login_failed": "Wrong password", "account_locked": "Locked after failed attempts",
          "login_blocked_locked": "Sign-in blocked while locked", "session_timeout": "Signed out for inactivity"}


@app.get("/account")
def account():
    u = g.user
    rows = accounts.recent_activity(get_db(), u.id)
    activity = "".join(f"<tr><td>{html.escape(r['at'].replace('T', ' ').replace('+00:00', ' UTC'))}</td>"
                       f"<td>{html.escape(EVENTS.get(r['event'], r['event']))}</td><td>{html.escape(r['ip'] or '')}</td></tr>"
                       for r in rows)
    inner = (f"<h1>{html.escape(u.name)}</h1><p class='muted'>Your account</p>"
             f"<dl><dt>Email</dt><dd>{html.escape(u.email)}</dd><dt>Role</dt><dd>{html.escape(u.role.title())}</dd>"
             f"<dt>Member since</dt><dd>{html.escape(u.created_at[:10])}</dd></dl>"
             "<h2>Recent sign-in activity</h2>"
             "<p class='muted'>From the audit log. If you don't recognize something, change your password and tell your administrator.</p>"
             f"<table><thead><tr><th>When</th><th>What</th><th>From</th></tr></thead><tbody>{activity}</tbody></table>"
             "<div class='row'><a class='btn' href='/app'>Open the workbench</a>"
             "<form method='post' action='/logout'>"
             f"<input type='hidden' name='csrf' value='{csrf_token()}'>"
             "<button class='btn ghost' type='submit'>Sign out</button></form></div>")
    return auth_page("Account", inner, wide=True)


@app.get("/video")
def video():
    return page("video.html", "Superbill Assist · Demo video")


@app.get("/video-assets/<path:name>")
def video_assets(name: str):
    return send_from_directory(WEB / "video-assets", name)


@app.get("/api/visits")
def visits():
    v = SAMPLES["visits"]
    return jsonify([{"id": k, "title": v[k]["ttl"], "time": v[k]["time"], "patient": v[k]["pt"],
                     "setting": "Urgent care" if v[k]["niche"] == "uc" else "Primary care",
                     "transcript": v[k]["lines"], "note": SAMPLES["notes"][k]} for k in v])


@app.post("/api/analyze")
def api_analyze():
    return jsonify(analyze(note_from_request()).to_dict())


@app.post("/api/answer")
def api_answer():
    note = note_from_request()
    alert_id = (request.get_json(silent=True) or {}).get("alert_id")
    try:
        fixed = apply_answer(note, str(alert_id))
    except (KeyError, ValueError) as e:
        abort(400, description=str(e.args[0]))
    return jsonify(note=fixed, analysis=analyze(fixed).to_dict())


@app.post("/api/superbill")
def api_superbill():
    note = note_from_request()
    label = re.sub(r"[^\w .,:-]", "", str((request.get_json(silent=True) or {}).get("label") or "Visit"))[:60]
    return Response(superbill_text(note, label), mimetype="text/plain",
                    headers={"Content-Disposition": "attachment; filename=superbill.txt"})


if __name__ == "__main__":
    # Development only. Flask's built-in server is not for production: use serve.py.
    app.run(host="127.0.0.1", port=5000, debug=False)
