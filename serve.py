"""Production server (Waitress). Put it behind an HTTPS proxy or a host that provides HTTPS.

Environment settings:
  SUPERBILL_HOST           address to listen on (default 127.0.0.1; use 0.0.0.0 inside a container)
  SUPERBILL_PORT           port (default: $PORT if the host sets it, else 8080)
  SUPERBILL_FORCE_HTTPS=1  redirect HTTP to HTTPS and send HSTS (turn on in production)
  SUPERBILL_PROXY_COUNT=1  number of trusted proxies in front, so client IPs and HTTPS are seen correctly
  SUPERBILL_API_LIMIT      API requests per client per minute (default 60)
  SUPERBILL_AUTH_LIMIT     sign-in and register attempts per client per minute (default 10)
  SUPERBILL_SECRET_KEY     long random value that signs session cookies (required in production)
  SUPERBILL_DB             database file (default instance/superbill.db)
  SUPERBILL_ALLOW_REGISTRATION=0  close self-registration once your team's accounts exist
"""
import logging
import os

from waitress import serve

from app import app

if __name__ == "__main__":
    # Access logs record method, path and status only. Request bodies (visit notes) are never logged.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    host = os.environ.get("SUPERBILL_HOST", "127.0.0.1")
    port = int(os.environ.get("SUPERBILL_PORT") or os.environ.get("PORT") or "8080")   # hosts like Render set PORT
    print(f"Superbill Assist on http://{host}:{port}  (HTTPS enforced: {os.environ.get('SUPERBILL_FORCE_HTTPS') == '1'})")
    # With no proxy, Waitress drops X-Forwarded-* headers so clients can't fake their IP or scheme.
    # Behind a proxy (SUPERBILL_PROXY_COUNT > 0), they pass through to the app, whose ProxyFix
    # trusts exactly that many proxies. Dropping them there would loop HTTPS redirects forever.
    behind_proxy = int(os.environ.get("SUPERBILL_PROXY_COUNT", "0")) > 0
    serve(app, host=host, port=port, threads=8, ident=None, clear_untrusted_proxy_headers=not behind_proxy)
