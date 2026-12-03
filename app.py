"""Superbill Assist web app: the product website, a coding workbench, and a JSON API.

Development:  python app.py        then open http://127.0.0.1:5000
Production:   python serve.py      (see README: HTTPS, proxy and rate-limit settings)
"""
from __future__ import annotations

import os
import re
import secrets
from pathlib import Path

from flask import Flask, Response, abort, g, jsonify, redirect, request, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

from superbill import analyze, apply_answer, load_sample_visits, superbill_text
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

app = Flask(__name__, static_folder=str(WEB / "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024        # reject oversized bodies before reading them
if PROXY_COUNT:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=PROXY_COUNT, x_proto=PROXY_COUNT, x_host=PROXY_COUNT)

SAMPLES = load_sample_visits()
limiter = RateLimiter(API_LIMIT, 60)

_GOOGLE_FONTS = re.compile(r"<link[^>]+fonts\.(googleapis|gstatic)\.com[^>]*>\s*")


def page(name: str, title: str) -> str:
    """Wrap a page body: self-hosted fonts, and a per-request nonce on every inline script and style."""
    body = (WEB / name).read_text(encoding="utf-8").replace(APP_ARTIFACT, "/app").replace(VIDEO_ARTIFACT, "/video")
    body = _GOOGLE_FONTS.sub("", body)
    body = re.sub(r"<title>.*?</title>\s*|<meta name=\"claude:[^>]*>\s*", "", body, flags=re.S)
    nonce = g.csp_nonce
    body = body.replace("<script>", f'<script nonce="{nonce}">').replace("<style>", f'<style nonce="{nonce}">')
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1,viewport-fit=cover'>"
            f"<title>{title}</title><link rel='stylesheet' href='/static/fonts.css'></head><body>{body}</body></html>")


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


@app.after_request
def security_headers(resp: Response) -> Response:
    h = resp.headers
    if resp.mimetype == "text/html":
        h["Content-Security-Policy"] = content_security_policy(getattr(g, "csp_nonce", "none"))
    if request.path.startswith("/api/"):
        h["Cache-Control"] = "no-store"                     # notes may hold health information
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
