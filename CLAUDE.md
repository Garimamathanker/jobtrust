# JobTrust — Project Requirements

A web app that shows risk signals in a job posting and gives a Trust Score from 0 to 100.
Owner is a fresher developer on Windows (PowerShell).

## Stack
Python, FastAPI, SQLAlchemy, spaCy, scikit-learn, plain HTML/CSS/JS, pytest.
SQLite by default; PostgreSQL allowed through the `DATABASE_URL` env var.
Use a virtual environment (`.venv`) and free tools only.

## Input (web form)
Job description, company name, company website, apply link, country/state, posted date (optional).
Do NOT scrape LinkedIn, Indeed or Glassdoor.

## Score
T = 0.45*Authenticity + 0.30*Legality + 0.25*Legitimacy

### Authenticity (start 100, minimum 0)
- subtract min(40, max(0, (days_active - 14) / 30 * 40))
- reposted more than 3 times in 90 days (our own database): -25
- not on the company's Greenhouse or Lever public job board: -35 (only if the board was found and loaded)
- more than 85% TF-IDF similarity to a generic template: -20

### Legality (start 100, minimum 0)
- asks about age, marital status, pregnancy, children, health or disability: -50
- salary range missing where the local rule requires it: -30
- unpaid task over 3 hours before the first interview: -20
- Rules live in a YAML file with source link and last-checked date.
- Do not treat proposed bills as law. Do not require salary unless a rule has a verified source.

### Legitimacy
- domain under 90 days old, or apply link not HTTPS: 0
- company registration verified and apply link matches company domain or known ATS: 100
- registration verified but link does not match: 70
- otherwise: unknown
- The registry check must be a replaceable module. Do not fake verification.

## Result rules
- A check that cannot run is "unknown", never pass or fail.
- One pillar unknown: reweight the others. Two or more unknown: "Not enough data".
- Legitimacy 0 forces High Risk.
- 90-100 Low Risk (only if all three pillars are known), 60-89 Caution, below 60 High Risk.
- Show every deduction with its reason and matching text. Never claim a job is proven fake or illegal.

## How to work
1. Requirements saved here (CLAUDE.md).
2. Build order: setup, legality, authenticity, legitimacy, scoring + API + frontend, tests, README.
3. After each step: run tests, fix errors, git commit.
4. Complete working code, no placeholders.
5. Only stop to ask for things the user must do (install, password, account).
6. At the end: run the app, give local URL, 3 sample postings, simple Hinglish explanation, list what is not working / not tested.

## Dev commands (Windows PowerShell)
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt   # runtime deps + spaCy model + pytest
pytest -q
uvicorn app.main:app --reload
```

## Deployment and privacy rules
- Render: Python pinned in `.python-version` (3.12.4); spaCy model is a pinned wheel in requirements.txt.
- Never add an endpoint that lists or returns stored postings (tests/test_privacy.py guards this).
