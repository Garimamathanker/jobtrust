# JobTrust

[![tests](https://github.com/Garimamathanker/jobtrust/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Garimamathanker/jobtrust/actions/workflows/tests.yml)

JobTrust is a web app that checks a job posting for **risk signals** and gives it a **Trust Score from 0 to 100**.
It does not decide that a job is fake or illegal. It shows what it found and why, so you can decide.

Built with Python, FastAPI, SQLAlchemy, spaCy, scikit-learn, plain HTML/CSS/JS and pytest.

## Quick start (Windows PowerShell)

```powershell
cd C:\Users\DELL\jobtrust
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements-dev.txt    # includes the spaCy model and pytest
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. Click a **Try a sample** button, then **Check posting**.
API docs are at http://127.0.0.1:8000/docs.

Run the tests (they never use the internet):

```powershell
pytest -q
```

## How the score works

```
T = 0.45 × Authenticity + 0.30 × Legality + 0.25 × Legitimacy
```

### Authenticity: is this a real, current opening? (starts at 100)
| Signal | Deduction |
|---|---|
| Days active (from posted date or first time we saw it) | `min(40, max(0, (days - 14) / 30 × 40))` |
| Reposted more than 3 times in 90 days (our own database) | -25 |
| Company has a public Greenhouse/Lever board, but this job is not on it | -35 (only when the board was found and loaded) |
| More than 85% TF-IDF similar to a generic/scam template | -20 |

A **repost** is the same job (same company and at least 90% similar text) seen with a **different posted date**.
Checking the same posting again does not count as a repost.

### Legality: does it ask for things it may not be allowed to? (starts at 100)
| Signal | Deduction |
|---|---|
| Asks about age, marital status, pregnancy, children, health or disability | -50 |
| No salary range where a verified local law requires it | -30 |
| Unpaid task over 3 hours before the first interview | -20 |

Rules are in [`app/rules/legal_rules.yaml`](app/rules/legal_rules.yaml). Each has a source link and a `last_checked` date.
A salary rule is only enforced when `status: enacted`, `verified: true`, it has a source and a `last_checked` date, and its
effective date has passed. Proposed bills are never used.

| Rule | Enforced | Source checked |
|---|---|---|
| Colorado (SB19-085) | yes | 2026-12-08 |
| New York State (Labor Law 194-b) | yes | 2026-12-08 |
| New York City (pay transparency) | yes | 2026-12-08 |
| Minnesota (181.173) | yes | 2026-12-08 |
| California, Washington, Illinois, Maryland | **no**: the official pages could not be opened by our checker | not yet |

To enable a rule: open its source link yourself, confirm it, then set `verified: true` and `last_checked: <today>`.

### Legitimacy: is the company real and is the link theirs?
| Situation | Score |
|---|---|
| Company or apply-link domain under 90 days old, **or** apply link not HTTPS | 0 |
| Company registration verified **and** apply link is on the company domain or a known ATS (Greenhouse, Lever, Workday...) | 100 |
| Registration verified but the apply link does not match | 70 |
| Anything else | unknown |

### Result rules
- A check that cannot run is **unknown**. It never counts as pass or fail.
- One pillar unknown: the other two are reweighted (e.g. Authenticity 60%, Legality 40%).
- Two or more pillars unknown: **Not enough data**.
- Legitimacy 0 always gives **High Risk**.
- 90-100 **Low Risk** (only if all three pillars are known), 60-89 **Caution**, below 60 **High Risk**.
- Every deduction is shown with its reason and the matching text.

## Outside services used (all free, no scraping)
| Lookup | Service | Key needed |
|---|---|---|
| Domain age | RDAP via https://rdap.org | no |
| Company job board | Greenhouse `boards-api.greenhouse.io`, Lever `api.lever.co` (public APIs) | no |
| Registry (US public companies) | SEC EDGAR `company_tickers.json` | no |
| Registry (UK companies) | Companies House API | free key, optional |

LinkedIn, Indeed and Glassdoor are never contacted.

### The registry is replaceable
`app/checks/registry.py` defines a small interface: any class with `name` and
`verify(company, country, state, client) -> RegistryResult` works. Add your class to `PROVIDERS`
and list it in `JOBTRUST_REGISTRIES`. "Not found" in a registry is treated as **unknown**, because most
real private companies are not in SEC EDGAR or Companies House.

## Settings
Copy `.env.example` to `.env`, or set variables in PowerShell (`$env:NAME = "value"`).

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./jobtrust.db` | Use `postgresql+psycopg://user:pass@localhost:5432/jobtrust` for PostgreSQL |
| `JOBTRUST_OFFLINE` | `0` | `1` turns off all internet lookups (those checks become unknown) |
| `JOBTRUST_HTTP_TIMEOUT` | `6` | Seconds per lookup |
| `JOBTRUST_REGISTRIES` | `edgar,companies_house` | Registry providers, in order |
| `COMPANIES_HOUSE_API_KEY` | empty | Free key for UK lookups |
| `SEC_USER_AGENT` | `JobTrust student project` | SEC asks clients to identify themselves |

## Project layout
```
app/
  main.py            FastAPI routes (/, /api/analyze, /api/rules, /api/health)
  service.py         runs all checks, saves the result
  scoring.py         combines pillars into the Trust Score and band
  checks/
    legality.py      discrimination, salary rules, unpaid task (spaCy sentences + patterns)
    authenticity.py  days active, reposts, job board, template similarity (TF-IDF)
    job_boards.py    Greenhouse / Lever public API lookups
    legitimacy.py    HTTPS, domain age, link match, registry
    domain_age.py    RDAP lookup
    registry.py      replaceable company registry providers
    result.py        CheckResult / PillarResult
  rules/legal_rules.yaml
  data/generic_templates.yaml
  models.py, db.py, config.py, nlp.py, location.py, schemas.py
static/              index.html, style.css, app.js
tests/               pytest suite (offline, fake HTTP)
```

## API example (PowerShell)
```powershell
$body = @{
  description = "Backend Engineer. Python and FastAPI. Salary: `$90,000 - `$110,000 per year."
  company_name = "Acme"; company_website = "https://acme.com"
  apply_link = "https://jobs.lever.co/acme/123"; country = "US"; state = "CO"
} | ConvertTo-Json
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/analyze -Method Post -Body $body -ContentType "application/json"
```

## Privacy
Every checked posting is stored, only so the repost check can recognise the same job later.
**No endpoint lists or returns stored postings**, and the API response carries no record id.
`tests/test_privacy.py` fails if a new route is added without a privacy review.
The only thing another user can learn is indirect: if they submit the *same* job text, the
repost/days-active evidence shows the posted dates seen before (never anyone's text or details).

## Deploy on Render (free web service)

**Easiest: Blueprint.** In Render choose **New > Blueprint**, pick this repo, and Render reads
[`render.yaml`](render.yaml): a free Python web service with the commands and variables below.
When asked for `DATABASE_URL` and `COMPANIES_HOUSE_API_KEY`, leave them empty or paste your values.

**Or by hand:**
1. Push this repo to GitHub, then in Render: **New > Web Service** > pick the repo, branch `main`.
2. Runtime **Python 3**, plan **Free**.
3. **Build Command:**
   `pip install -r requirements.txt && python -c "import spacy; spacy.load('en_core_web_sm')"`
   (the spaCy model is in `requirements.txt`; the second part fails the build if it did not install)
4. **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
5. **Health Check Path:** `/api/health`
6. Environment variables: `PYTHON_VERSION=3.12.4` (also pinned in `.python-version`), `JOBTRUST_OFFLINE=0`,
   optional `DATABASE_URL`, `SEC_USER_AGENT`, `COMPANIES_HOUSE_API_KEY`.

On the free plan the disk is temporary: the default SQLite file is wiped on every deploy or restart,
which resets repost history. For lasting data, create a Render PostgreSQL database and set
`DATABASE_URL` to its **Internal Database URL** (`postgresql://...` works as is).

## Known limits
- Pattern matching can miss cleverly worded questions or flag unusual safe sentences. Always read the evidence.
- The repost check only knows postings checked with this app.
- Registry verification covers only US public companies (SEC) and UK companies (with a key). India (MCA) has no free API,
  so Legitimacy is usually **unknown** for Indian and private companies, and those postings cannot reach Low Risk.
- Employer-size thresholds in salary laws cannot be checked, so the deduction says "appears to require".
- Job titles are not a separate input; board matching uses the description text and the apply link.
