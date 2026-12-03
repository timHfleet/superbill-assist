"""The GitHub Pages site: its browser engine must match Python, and its pages must be locked down."""
import base64
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from superbill import analyze, apply_answer, superbill_text

ROOT = Path(__file__).resolve().parent.parent
REF = json.loads((ROOT / "tests" / "js_reference.json").read_text(encoding="utf-8"))
NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="Node.js is not installed")
def test_browser_engine_matches_python():
    script = """
      const e = require(process.argv[1]); const notes = JSON.parse(require('fs').readFileSync(0, 'utf8'));
      const out = {};
      for (const [k, n] of Object.entries(notes)) {
        const r = e.analyze(n), o = {result: r, superbill: e.superbillText(n, 'Visit')};
        const fix = r.alerts.find(a => a.can_apply);
        if (fix) { o.fixed = e.applyAnswer(n, fix.id); o.fixed_result = e.analyze(o.fixed); }
        out[k] = o;
      }
      process.stdout.write(JSON.stringify(out));
    """
    proc = subprocess.run([NODE, "-e", script, str(ROOT / "web" / "static" / "engine.js")],
                          input=json.dumps(REF["notes"]), capture_output=True, text=True, encoding="utf-8", check=True)
    js = json.loads(proc.stdout)
    for key, note in REF["notes"].items():
        py = analyze(note).to_dict()
        assert js[key]["result"] == py, key
        assert js[key]["superbill"] == superbill_text(note, "Visit"), key
        fix = next((a for a in py["alerts"] if a["can_apply"]), None)
        if fix:
            fixed = apply_answer(note, fix["id"])
            assert js[key]["fixed"] == fixed
            assert js[key]["fixed_result"] == analyze(fixed).to_dict()


@pytest.fixture(scope="module")
def docs():
    subprocess.run(["python", str(ROOT / "scripts" / "build_pages.py")], check=True, capture_output=True)
    return ROOT / "docs"


def _sha(text):
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode() + "'"


@pytest.mark.parametrize("name", ["index.html", "demo.html", "video.html"])
def test_pages_are_locked_down(docs, name):
    html = (docs / name).read_text(encoding="utf-8")
    csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html).group(1)
    assert "default-src 'none'" in csp and "unsafe-eval" not in csp and "script-src 'self' 'sha" in csp
    assert "'unsafe-inline'" not in csp.split("style-src-attr")[0]       # no inline scripts or style blocks without a hash
    for block in re.findall(r"<script>(.*?)</script>", html, re.S) + re.findall(r"<style>(.*?)</style>", html, re.S):
        assert _sha(block) in csp
    assert "fonts.googleapis.com" not in html and "claude.ai/artifact" not in html
    assert '<meta name="viewport"' in html and '<meta charset="utf-8">' in html


def test_site_links_and_files_exist(docs):
    index = (docs / "index.html").read_text(encoding="utf-8")
    assert 'href="demo.html"' in index and 'href="video.html"' in index
    for name in ["index.html", "demo.html", "video.html"]:
        for ref in re.findall(r'(?:src|href)="((?:static|video-assets)/[^"]+)"', (docs / name).read_text(encoding="utf-8")):
            assert (docs / ref).exists(), ref
    for i in range(1, 13):
        assert (docs / "video-assets" / f"vo{i}.wav").exists()
    css = (docs / "static" / "fonts.css").read_text(encoding="utf-8")
    for ref in re.findall(r"url\(([^)]+)\)", css):
        assert (docs / "static" / ref).exists(), ref
    assert "inside your browser" in (docs / "demo.html").read_text(encoding="utf-8")
