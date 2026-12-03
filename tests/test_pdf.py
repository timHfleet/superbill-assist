"""The superbill PDF (web/static/superbill-pdf.js): a valid PDF file with the right codes and status on it."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from superbill import analyze, apply_answer, load_sample_visits

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="Node.js is not installed")


def make_pdfs(cases):
    """Build one PDF per case in Node, with the same script the browser uses. Returns {name: bytes}."""
    script = """
      const {superbillPdf} = require(process.argv[1]);
      const cases = JSON.parse(require('fs').readFileSync(0, 'utf8')), out = {};
      for (const [k, c] of Object.entries(cases))
        out[k] = Buffer.from(superbillPdf({analysis: c.analysis, visit: c.visit, date: new Date(2026, 11, 2)})).toString('latin1');
      process.stdout.write(JSON.stringify(out));
    """
    proc = subprocess.run([NODE, "-e", script, str(ROOT / "web" / "static" / "superbill-pdf.js")],
                          input=json.dumps(cases), capture_output=True, text=True, encoding="utf-8", check=True)
    return {k: v.encode("latin1") for k, v in json.loads(proc.stdout).items()}


def check_structure(pdf: bytes) -> list[str]:
    """Validate the file the way a PDF reader does, and return the text drawn on its pages."""
    assert pdf.startswith(b"%PDF-1.4\n") and pdf.rstrip().endswith(b"%%EOF")
    startxref = int(re.search(rb"startxref\n(\d+)\n%%EOF", pdf).group(1))
    assert pdf[startxref:].startswith(b"xref\n")
    count = int(re.search(rb"xref\n0 (\d+)\n", pdf).group(1))
    offsets = [int(o) for o in re.findall(rb"(\d{10}) 00000 n ", pdf)]
    assert len(offsets) == count - 1
    for i, off in enumerate(offsets, start=1):
        assert pdf[off:].startswith(f"{i} 0 obj\n".encode()), f"object {i} is not where the xref says"
    for length, body in re.findall(rb"<< /Length (\d+) >>\nstream\n(.*?)\nendstream", pdf, re.S):
        assert int(length) == len(body)
    pages = int(re.search(rb"/Type /Pages /Kids \[[^\]]*\] /Count (\d+)", pdf).group(1))
    assert pages == len(re.findall(rb"/Type /Page /Parent", pdf)) >= 1
    texts = []
    for raw in re.findall(rb"\((.*?)(?<!\\)\) Tj", pdf):
        s = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m.group(1), 8)]), raw)
        texts.append(re.sub(rb"\\([()\\])", rb"\1", s).decode("cp1252"))
    return texts


@pytest.fixture(scope="module")
def pdfs():
    s = load_sample_visits()
    cases = {}
    for k, v in s["visits"].items():
        visit = {"label": f"{v['time']} {v['ttl']}", "patient": v["pt"], "setting": "Urgent care" if v["niche"] == "uc" else "Primary care"}
        cases[k] = {"analysis": analyze(s["notes"][k]).to_dict(), "visit": visit}
    fixed = apply_answer(s["notes"]["lac"], "lac-length")
    cases["lac_fixed"] = {"analysis": analyze(fixed).to_dict(), "visit": cases["lac"]["visit"]}
    cases["custom"] = {"analysis": analyze("New patient with (sore) throat \\ cough.").to_dict(),
                       "visit": {"label": "Walk-in (test) \\ — “A” · café"}}
    return cases, make_pdfs(cases)


def test_every_pdf_is_valid_and_lists_its_codes(pdfs):
    cases, out = pdfs
    for name, case in cases.items():
        text = " ".join(check_structure(out[name]))
        a = case["analysis"]
        assert "SUPERBILL" in text and a["em"] in text
        for c in a["codes"]:
            assert c["code"] in text, (name, c["code"])
        assert ("READY FOR CODER" in text) == a["ready_for_coder"]
        assert ("NOT READY" in text) != a["ready_for_coder"]
        assert "A certified coder reviews and signs off" in text


def test_gap_shows_the_query_and_the_fix_clears_it(pdfs):
    _, out = pdfs
    before, after = " ".join(check_structure(out["lac"])), " ".join(check_structure(out["lac_fixed"]))
    assert "Open documentation gaps" in before and "Query:" in before and "1200-" in before
    assert "Open documentation gaps" not in after and "12001" in after and "READY FOR CODER" in after
    assert "S.R., 27" in before and "Urgent care" in before and "Dec 2, 2026" in before


def test_special_characters_are_escaped(pdfs):
    _, out = pdfs
    text = check_structure(out["custom"])                # brackets, backslash, dash, curly quotes and accents survive
    assert "Walk-in (test) \\ — “A” · café" in " ".join(text)
    assert "Not given" in text
