"""Build the static website for GitHub Pages into docs/.

    python scripts/build_pages.py

Pages:  docs/index.html (website), docs/demo.html (coding demo, runs in the browser),
        docs/video.html (demo video with Bill).
Each page gets a Content Security Policy in a meta tag, with a SHA-256 hash for every inline
script and style, so nothing else can run. Fonts and audio are served from the site itself.
"""
from __future__ import annotations

import base64
import hashlib
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB, DOCS = ROOT / "web", ROOT / "docs"
APP_ARTIFACT = "https://claude.ai/artifact/GMhBwbW3qQs7LUQJAbtRJQ"
VIDEO_ARTIFACT = "https://claude.ai/artifact/DE8Dqd1MfGxnPP11XXfXXX"
GOOGLE_FONTS = re.compile(r"<link[^>]+fonts\.(googleapis|gstatic)\.com[^>]*>\s*")
TITLE = re.compile(r"<title>(.*?)</title>\s*", re.S)


def sha(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode() + "'"


def csp(body: str) -> str:
    scripts = [sha(s) for s in re.findall(r"<script>(.*?)</script>", body, re.S)]
    styles = [sha(s) for s in re.findall(r"<style>(.*?)</style>", body, re.S)]
    return "; ".join([
        "default-src 'none'",
        "script-src 'self' " + " ".join(scripts),
        "style-src 'self' " + " ".join(styles),
        "style-src-attr 'unsafe-inline'",
        "font-src 'self'",
        "img-src 'self' data: blob:",
        "media-src 'self' blob:",
        "connect-src 'self'",
        "form-action 'none'",
        "base-uri 'none'",
        "object-src 'none'",
        "upgrade-insecure-requests",
    ])


def page(src: str, title: str, extra_head: str = "", replace: dict[str, str] | None = None) -> str:
    body = (WEB / src).read_text(encoding="utf-8")
    for a, b in (replace or {}).items():
        assert a in body, f"{src}: expected text not found: {a[:50]}"
        body = body.replace(a, b)
    body = GOOGLE_FONTS.sub("", body)
    body = re.sub(r'<meta name="claude:[^>]*>\s*', "", body)
    m = TITLE.search(body)
    if m:
        title, body = m.group(1), TITLE.sub("", body, count=1)
    return ("<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1,viewport-fit=cover\">\n"
            f"<meta http-equiv=\"Content-Security-Policy\" content=\"{csp(body)}\">\n"
            "<meta name=\"referrer\" content=\"no-referrer\">\n"
            f"<title>{title}</title>\n<link rel=\"stylesheet\" href=\"static/fonts.css\">\n{extra_head}"
            f"</head>\n<body>\n{body}\n</body>\n</html>\n")


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")      # same bytes on Windows and Linux


def build() -> None:
    if DOCS.exists():
        shutil.rmtree(DOCS)
    (DOCS / "static").mkdir(parents=True)
    shutil.copytree(WEB / "static" / "fonts", DOCS / "static" / "fonts")
    write(DOCS / "static" / "fonts.css",
          (WEB / "static" / "fonts.css").read_text(encoding="utf-8").replace("url(/static/fonts/", "url(fonts/"))
    for js in ["engine.js", "superbill-pdf.js"]:
        write(DOCS / "static" / js, (WEB / "static" / js).read_text(encoding="utf-8"))
    shutil.copytree(WEB / "video-assets", DOCS / "video-assets")

    links = {APP_ARTIFACT: "demo.html", VIDEO_ARTIFACT: "video.html"}
    write(DOCS / "index.html", page("site.html", "Superbill Assist", replace=links))
    write(DOCS / "demo.html", page(
        "workbench.html", "Superbill Assist · Coding demo",
        extra_head="<script src=\"static/engine.js\"></script>\n",
        replace={'<a href="/">Website</a><a href="/app" aria-current="page">Coding workbench</a>':
                 '<a href="index.html">Website</a><a href="demo.html" aria-current="page">Coding demo</a><a href="video.html">Video</a>',
                 "In this demo, notes are analyzed in memory and never stored or logged.":
                 "In this online demo, notes are analyzed inside your browser and never leave your device."}))
    write(DOCS / "video.html", page("video.html", "Superbill Assist demo video"))
    write(DOCS / ".nojekyll", "")
    print("Built", ", ".join(sorted(p.name for p in DOCS.glob("*.html"))), "into", DOCS)


if __name__ == "__main__":
    build()
