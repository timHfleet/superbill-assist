# Security and HIPAA

Superbill Assist will handle protected health information (PHI): visit audio, transcripts, notes,
diagnoses and claims. This file lists what the code already does, what a deployment needs, and what
HIPAA requires of the company behind it.

This is a planning checklist, not legal advice. Before the first real patient visit, review it with
a healthcare privacy attorney.

## 1. Already done in this code

| Protection | Where |
| --- | --- |
| Content Security Policy with a new nonce on every request: only the app's own scripts run | `app.py` `content_security_policy()` |
| HTTPS redirect, HSTS and `upgrade-insecure-requests` when `SUPERBILL_FORCE_HTTPS=1` | `app.py` `security_checks()` |
| Fonts served by the app itself: visitors' IP addresses aren't sent to Google | `web/static/` |
| Rate limit on the API (60 requests a minute per client by default) | `superbill/ratelimit.py` |
| JSON-only API, 64 KB body limit, 20,000-character note limit, validated input | `app.py` |
| `no-store` caching on API responses, `nosniff`, `no-referrer`, frame blocking, restricted browser permissions | `app.py` `security_headers()` |
| Notes analyzed in memory only: never stored or written to logs | `app.py`, `serve.py` |
| Accounts: scrypt password hashes, 12-character minimum, common and personal passwords refused | `superbill/accounts.py` |
| Lockout for 15 minutes after 5 wrong passwords; sign-in and register rate limits; no hint whether an email exists | `superbill/accounts.py`, `app.py` |
| Server-side sessions (token hashes only), ended on sign-out, after 15 idle minutes (automatic logoff) and after 12 hours | `superbill/accounts.py` |
| `HttpOnly`, `SameSite=Lax` cookies; `Secure` and `__Host-` under HTTPS; anti-forgery token on every form and API call | `app.py` |
| Append-only audit log of account events, enforced by the database; each user sees their own activity | `superbill/db.py` |
| Workbench and API need a signed-in user | `app.py` |
| Production server (Waitress) that ignores proxy headers it doesn't trust | `serve.py` |
| Dependency scan with `pip-audit`: no known vulnerabilities as of 2 December 2026 | `requirements.txt` |
| Automated tests for each protection above | `tests/` |

## 2. Before anyone else can use it

- [ ] Host on a platform that provides HTTPS (TLS 1.2 or higher), and set `SUPERBILL_FORCE_HTTPS=1` and `SUPERBILL_PROXY_COUNT`.
- [x] Sign-in, roles stored per user, and automatic logout after 15 minutes idle.
- [ ] Add multi-factor authentication, password reset by email, and an admin page to manage users and roles.
- [ ] Set `SUPERBILL_SECRET_KEY` from the host's secret store, and `SUPERBILL_ALLOW_REGISTRATION=0` once accounts exist.
- [ ] Move the database to managed PostgreSQL with encryption at rest and automatic backups (SQLite suits one server).
- [ ] Check the site with [Mozilla Observatory](https://developer.mozilla.org/en-US/observatory) and securityheaders.com.
- [ ] Turn on automatic dependency updates, and run `pip-audit` in CI on every change.
- [ ] Keep secrets (API keys, database passwords) in the host's secret store, never in code.
- [ ] If you run more than one server process, move rate limiting to a shared store such as Redis.

## 3. Before any real patient data (HIPAA)

**Who you are under HIPAA.** Clinics are *covered entities*. A company that handles PHI for them is a
*business associate*. Business associates are directly responsible for the HIPAA Security Rule and
for parts of the Privacy Rule and the Breach Notification Rule.

### Contracts
- [ ] Sign a **Business Associate Agreement (BAA)** with every clinic.
- [ ] Sign a BAA with **every vendor that touches PHI**: cloud host, database, speech-to-text, AI model
      provider, backups, email, support desk, and error tracking. No BAA means no PHI goes to that vendor.
- [ ] AI and transcription vendors: confirm zero data retention, and that PHI is never used to train their models.

### Security Rule: administrative safeguards
- [ ] Do a written **security risk analysis**. It's required, and it has to be updated when the system
      changes. HHS publishes a free Security Risk Assessment Tool.
- [ ] Name a security officer and a privacy officer. In a small company, one person can hold both roles.
- [ ] Write policies for access, incident response, backups and disaster recovery, device use, and
      sanctions for staff who break the rules. Keep them for 6 years.
- [ ] Train everyone with access when they start, and again every year.
- [ ] Give each person only the access their job needs, and remove it the day they leave.

### Security Rule: technical safeguards
- [ ] Give every user their own login, with no shared accounts, plus emergency access.
- [ ] **Encrypt** data in transit (TLS) and at rest (database, files, backups), with keys in a key
      management service. Encrypted data that is lost or stolen usually doesn't count as a reportable breach.
- [ ] Keep an **audit log** of who viewed, changed, exported or deleted PHI. Make it tamper-evident, and review it.
      Account events are logged already; PHI access isn't yet, because no PHI is stored.
- [ ] Never put PHI in logs, URLs, error trackers, analytics or email subject lines.
- [ ] Keep production apart from development, and use only invented or de-identified data outside production.
- [ ] Delete audio once it's transcribed, as the website promises. Test that the deletion really happens.
- [ ] Set retention periods for notes and transcripts, and delete data when they end.

### Privacy Rule
- [ ] **Minimum necessary:** send billing only what the claim needs.
- [ ] Use PHI only as the BAA allows: no marketing, no selling, and no product analytics on PHI.
- [ ] De-identify data before any other use, by Safe Harbor (remove the 18 listed identifiers) or by
      an expert's determination.

### Recording consent (state law, on top of HIPAA)
- [ ] Get the patient's written consent before recording. About a dozen states require consent from
      everyone in a conversation, including California, Florida, Pennsylvania and Washington. Get
      consent everywhere, so the rules are the same in every clinic.
- [ ] Let the provider pause listening, and show that listening is on.

### Breaches
- [ ] Have an incident response plan, and practice it.
- [ ] A business associate must tell the clinic about a breach without unreasonable delay, and no
      later than 60 days after finding it. The clinic then notifies patients, HHS, and, for breaches of
      500 or more people, the media.
- [ ] Carry cyber liability insurance.

### Other rules to check
- Substance use disorder treatment records (42 CFR Part 2) have stricter rules.
- Some states have stricter health privacy laws, such as California's CMIA and Texas HB 300.

## 4. What clinics will ask for

Clinics and health systems usually send a security questionnaire, and they often ask for:
- A signed BAA, plus your list of subcontractor vendors
- A **SOC 2 Type II** report, or **HITRUST** certification for larger health systems
- A recent penetration test summary from an outside firm
- Your risk analysis date, incident response plan and training records

Compliance platforms such as Vanta or Drata can track most of this list and prepare you for SOC 2.

## Reporting a security problem

If you find a vulnerability, report it privately to the project owner rather than in a public issue.
