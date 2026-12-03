# Superbill Assist

Catches the documentation gaps that get medical claims denied (a missing side, a cut with no
length, a vague word like "uncontrolled") while the provider can still answer in seconds.

**Live site:** https://timhfleet.github.io/superbill-assist/

- [Website](https://timhfleet.github.io/superbill-assist/): the problem, how it works, privacy and security, and a denial-cost calculator
- [Coding demo](https://timhfleet.github.io/superbill-assist/demo.html): pick a visit, see the codes and gaps, answer the provider query
- [Demo video](https://timhfleet.github.io/superbill-assist/video.html): a 100-second walkthrough narrated by Bill, an AI presenter

Prototype on invented sample visits, with no real patient data. Suggestions only: a certified coder
reviews every claim. Don't enter real patient information.

This repo has the coding engine in Python, a Flask app with a JSON API, and the static website.

## Run it

```powershell
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000 for the website, or http://127.0.0.1:5000/app for the workbench.

For production, use the Waitress server behind HTTPS instead of `app.py`:

```powershell
$env:SUPERBILL_FORCE_HTTPS = "1"; $env:SUPERBILL_PROXY_COUNT = "1"; python serve.py
```

Settings are listed at the top of `serve.py`. Security protections and the HIPAA checklist are in
[SECURITY.md](SECURITY.md).

## Test it

```powershell
python -m pytest -q
```

`tests/test_engine.py` checks the Python engine against reference outputs from the original
JavaScript engine (`tests/js_reference.json`), on all sample notes and after each provider answer.
`tests/test_static_site.py` checks that the browser engine used by the live site gives identical
results to Python (needs Node.js), and that every page's security policy matches its content.
Run `pip-audit -r requirements.txt` to scan dependencies for known vulnerabilities.

## The live site (GitHub Pages)

The site in `docs/` is built from `web/` and published by GitHub Pages from the `main` branch.
After changing anything in `web/`, rebuild it and commit `docs/` too:

```powershell
python scripts/build_pages.py
```

The demo page runs the coding engine (`web/static/engine.js`) in the visitor's browser, so notes
never leave their device. Each page carries a strict Content Security Policy with a hash for every
inline script and style.

## What's inside

| Path | What it does |
| --- | --- |
| `superbill/engine.py` | ICD-10-CM and CPT rules, E/M level by 2021 MDM or total time, documentation alerts and provider queries |
| `superbill/data/sample_visits.json` | Five invented visits: sore throat, ankle injury, hand laceration, diabetes, back pain |
| `app.py` | Flask app: website at `/`, workbench at `/app`, video at `/video`, API under `/api/` |
| `serve.py` | Production server (Waitress) |
| `web/` | Source for the website, workbench, video, browser engine and fonts |
| `docs/` | The built static site for GitHub Pages |
| `scripts/build_pages.py` | Builds `docs/` from `web/` |

Fonts are IBM Plex and Instrument Sans, under the SIL Open Font License (see `web/static/fonts/`).

### API

| Method | Path | Body | Returns |
| --- | --- | --- | --- |
| GET | `/api/visits` | none | Sample visits with transcripts and notes |
| POST | `/api/analyze` | `{"note": "..."}` | Codes with evidence, E/M level, MDM, alerts, `ready_for_coder` |
| POST | `/api/answer` | `{"note": "...", "alert_id": "lac-length"}` | Updated note and new analysis |
| POST | `/api/superbill` | `{"note": "...", "label": "10:10 Hand laceration"}` | Plain-text superbill download |

```python
from superbill import analyze, apply_answer
r = analyze("Established patient ... closed with simple repair, 4 sutures ...")
r.em, [c.code for c in r.codes], r.ready_for_coder
```

## Privacy and security in this code

- Notes are analyzed in memory. Nothing is stored or written to logs.
- A Content Security Policy with a new nonce on every request, HTTPS enforcement with HSTS, API rate limiting,
  self-hosted fonts, and `no-store`, `nosniff`, `no-referrer` and frame-blocking headers.
- Input is JSON-only, size-limited and validated.
- A real pilot needs much more (sign-in, encryption at rest, audit logs, BAAs). See [SECURITY.md](SECURITY.md).

## Which language is best for this?

Python is a good fit for the **coding engine**: it's readable for reviewers who aren't engineers,
and it has the strongest tools for the next steps, such as clinical NLP (spaCy, medspaCy), FHIR
libraries, and AI model SDKs.

For the **whole product**, I'd recommend **TypeScript**:

- The live parts (microphone, transcript, alerts updating as the provider talks) have to run in the
  browser, and that means JavaScript or TypeScript anyway.
- One language for the browser and the server means the coding rules are written once and can run
  in either place, with no second copy to keep in sync. This repo needs a parity test for exactly
  that reason.
- Types catch mistakes in code tables and claim data before they reach a payer, and FHIR and EHR
  integrations ship TypeScript types.
- It's the language most health-tech startups hire for.

A sensible split as it grows: a **TypeScript** web app (for example, Next.js), with **Python**
kept for the AI and NLP service. At hospital or payer scale, the backend is often **Java**, **C#**
or **Go**, mainly to fit the IT team and its existing integrations.
