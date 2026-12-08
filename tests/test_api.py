from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.db import get_session
from app.main import app

CLEAN = {
    "description": "Backend Engineer. Build Python APIs with FastAPI and PostgreSQL for hospital reporting. "
                   "Salary: $95,000 - $120,000 per year. Two interviews.",
    "company_name": "BrightLeaf Analytics",
    "company_website": "https://brightleaf-analytics.com",
    "apply_link": "https://jobs.lever.co/brightleaf/123",
    "country": "US",
    "state": "Colorado",
    "posted_date": (date.today() - timedelta(days=3)).isoformat(),
}


@pytest.fixture()
def client(db_session):
    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "JobTrust" in r.text


def test_static_files(client):
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/style.css").status_code == 200


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_rules_endpoint(client):
    rules = client.get("/api/rules").json()["salary_rules"]
    assert any(r["id"] == "us-co" and r["enforced"] for r in rules)
    assert any(r["id"] == "us-ca" and not r["enforced"] for r in rules)


def test_analyze_clean_offline(client):
    r = client.post("/api/analyze", json=CLEAN)
    assert r.status_code == 200
    data = r.json()
    # Offline: Legitimacy can't be verified -> unknown -> reweighted, so at most Caution.
    assert data["unknown_pillars"] == ["Legitimacy"]
    assert data["trust_score"] == 100
    assert data["band"] == "Caution"
    assert data["deductions"] == []
    assert data["id"]


def test_analyze_http_link_high_risk(client):
    payload = {**CLEAN, "apply_link": "http://brightleaf-analytics.com/apply"}
    data = client.post("/api/analyze", json=payload).json()
    assert data["band"] == "High Risk"
    assert any(d["check"] == "Apply link uses HTTPS" for d in data["deductions"])


def test_analyze_legal_issues(client):
    payload = {
        **CLEAN,
        "description": "Sales executive. Mention your date of birth and marital status. "
                       "Before the first interview, do an unpaid assignment of 2 days.",
    }
    data = client.post("/api/analyze", json=payload).json()
    leg = next(p for p in data["pillars"] if p["name"] == "Legality")
    assert leg["score"] == 0
    reasons = " ".join(d["reason"] for d in data["deductions"])
    assert "illegal" not in reasons.lower().replace("not proof", "")


def test_saved_and_history(client):
    rid = client.post("/api/analyze", json=CLEAN).json()["id"]
    assert client.get(f"/api/analyses/{rid}").json()["band"]
    assert client.get("/api/history").json()[0]["id"] == rid


def test_validation_errors(client):
    assert client.post("/api/analyze", json={**CLEAN, "description": "short"}).status_code == 422
    assert client.post("/api/analyze", json={**CLEAN, "company_name": ""}).status_code == 422
    future = (date.today() + timedelta(days=5)).isoformat()
    assert client.post("/api/analyze", json={**CLEAN, "posted_date": future}).status_code == 422


def test_empty_posted_date_allowed(client):
    assert client.post("/api/analyze", json={**CLEAN, "posted_date": ""}).status_code == 200
