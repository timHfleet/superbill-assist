import importlib
import re

import pytest

import app as app_module
from superbill.ratelimit import RateLimiter


@pytest.fixture()
def https_app(monkeypatch):
    """The app as it runs in production: HTTPS enforced, behind one proxy."""
    monkeypatch.setenv("SUPERBILL_FORCE_HTTPS", "1")
    monkeypatch.setenv("SUPERBILL_PROXY_COUNT", "1")
    mod = importlib.reload(app_module)
    mod.app.config.update(TESTING=True)
    yield mod.app.test_client()
    monkeypatch.delenv("SUPERBILL_FORCE_HTTPS")
    monkeypatch.delenv("SUPERBILL_PROXY_COUNT")
    importlib.reload(app_module)


@pytest.mark.parametrize("path", ["/", "/app"])
def test_csp_nonce_matches_every_inline_script_and_style(client, path):
    r = client.get(path)
    csp = r.headers["Content-Security-Policy"]
    nonce = re.search(r"script-src 'nonce-([^']+)'", csp).group(1)
    html = r.get_data(as_text=True)
    assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp and "unsafe-eval" not in csp
    scripts, styles = re.findall(r"<script([^>]*)>", html), re.findall(r"<style([^>]*)>", html)
    assert scripts and styles
    assert all(f'nonce="{nonce}"' in s for s in scripts + styles)


def test_nonce_is_new_on_every_request(client):
    a = client.get("/").headers["Content-Security-Policy"]
    b = client.get("/").headers["Content-Security-Policy"]
    assert a != b


def test_fonts_are_self_hosted(client):
    for path in ["/", "/app"]:
        html = client.get(path).get_data(as_text=True)
        assert "fonts.googleapis.com" not in html and "fonts.gstatic.com" not in html
        assert "/static/fonts.css" in html
    css = client.get("/static/fonts.css")
    assert css.status_code == 200
    for url in set(re.findall(r"url\((/static/fonts/[^)]+)\)", css.get_data(as_text=True))):
        assert client.get(url).status_code == 200


def test_security_headers_everywhere(client):
    for r in [client.get("/"), client.get("/api/visits"), client.get("/static/fonts.css")]:
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert r.headers["X-Frame-Options"] == "DENY"
        assert r.headers["Referrer-Policy"] == "no-referrer"
        assert "microphone=()" in r.headers["Permissions-Policy"]
        assert "Strict-Transport-Security" not in r.headers      # only when HTTPS is enforced


def test_api_responses_are_never_cached(client):
    assert client.get("/api/visits").headers["Cache-Control"] == "no-store"


def test_rate_limit_returns_429(client):
    app_module.limiter.limit = 3
    try:
        codes = [client.get("/api/visits").status_code for _ in range(4)]
        assert codes == [200, 200, 200, 429]
        r = client.get("/api/visits")
        assert r.get_json()["error"] and int(r.headers["Retry-After"]) >= 1
        assert client.get("/").status_code == 200              # pages aren't limited, only the API
    finally:
        app_module.limiter.limit = app_module.API_LIMIT


def test_oversized_body_is_rejected(client):
    r = client.post("/api/analyze", data="x" * 70_000, content_type="application/json")
    assert r.status_code == 413


def test_https_redirect_and_hsts(https_app):
    r = https_app.get("/login")
    assert r.status_code == 308 and r.headers["Location"].startswith("https://")
    secure = https_app.get("/login", headers={"X-Forwarded-Proto": "https"})
    assert secure.status_code == 200
    cookie = secure.headers["Set-Cookie"]                       # session cookie: HTTPS only, hidden from scripts
    assert cookie.startswith("__Host-superbill=") and "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert "max-age=31536000" in secure.headers["Strict-Transport-Security"]
    assert "upgrade-insecure-requests" in secure.headers["Content-Security-Policy"]


def test_rate_limiter_window():
    now = [0.0]
    rl = RateLimiter(2, 60, clock=lambda: now[0])
    assert rl.check("a")[0] and rl.check("a")[0]
    allowed, retry = rl.check("a")
    assert not allowed and 1 <= retry <= 61
    assert rl.check("b")[0]                                    # limits are per client
    now[0] = 61
    assert rl.check("a")[0]                                    # window has passed


def test_rate_limiter_memory_is_bounded():
    rl = RateLimiter(5, 60, max_keys=100, clock=lambda: 0.0)
    for i in range(1000):
        rl.check(f"client-{i}")
    assert len(rl._hits) <= 100


def test_production_server_behind_a_proxy(tmp_path):
    """serve.py as Render runs it: the proxy's HTTPS header must reach the app, or HTTPS redirects loop."""
    import os
    import socket
    import subprocess
    import sys
    import time
    import urllib.error
    import urllib.request
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, PORT=str(port), SUPERBILL_HOST="127.0.0.1", SUPERBILL_FORCE_HTTPS="1",
               SUPERBILL_PROXY_COUNT="1", SUPERBILL_SECRET_KEY="test-only", SUPERBILL_DB=str(tmp_path / "p.db"))
    proc = subprocess.Popen([sys.executable, str(root / "serve.py")], cwd=root, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)

    def get(headers):
        try:
            return opener.open(urllib.request.Request(f"http://127.0.0.1:{port}/login", headers=headers), timeout=5)
        except urllib.error.HTTPError as e:
            return e
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        assert get({}).status == 308                                       # plain HTTP is sent to HTTPS
        r = get({"X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.7"})
        assert r.status == 200                                             # HTTPS via the proxy is served
        assert r.headers["Set-Cookie"].startswith("__Host-superbill=") and "Secure" in r.headers["Set-Cookie"]
    finally:
        proc.terminate()
        proc.wait(timeout=10)
