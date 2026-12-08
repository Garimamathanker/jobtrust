"""Full pipeline with fake internet: all three pillars known -> Low Risk is reachable."""
from datetime import date, timedelta

import httpx
import pytest

from app.checks.registry import RegistryResult
from app.location import normalize_country, region_tokens
from app.schemas import AnalyzeRequest
from app.service import analyze

TODAY = date(2026, 12, 8)
DESC = (
    "Data Engineer\nAcme builds supply-chain software. Build Spark and Airflow pipelines on AWS. "
    "Salary: $110,000 - $140,000 per year."
)


class Verified:
    name = "Fake registry"

    def verify(self, company, country, state, client):
        return RegistryResult("verified", self.name, "verified in test", source="https://example.org/registry")


def fake_internet(request: httpx.Request) -> httpx.Response:
    if request.url.host == "rdap.org":
        return httpx.Response(200, json={"events": [{"eventAction": "registration", "eventDate": "2001-01-01T00:00:00Z"}]})
    if request.url.host == "boards-api.greenhouse.io" and "/boards/acme/" in request.url.path:
        return httpx.Response(200, json={"jobs": [{"id": 4242, "title": "Data Engineer", "absolute_url": "x", "content": "Spark"}]})
    return httpx.Response(404)


def req(**kw):
    base = dict(description=DESC, company_name="Acme Inc", company_website="https://acme.com",
                apply_link="https://boards.greenhouse.io/acme/jobs/4242", country="US", state="CO",
                posted_date=TODAY - timedelta(days=3))
    base.update(kw)
    return AnalyzeRequest(**base)


def test_low_risk_when_everything_checks_out(db_session):
    r = analyze(db_session, req(), TODAY, httpx.MockTransport(fake_internet), Verified())
    assert r["unknown_pillars"] == []
    assert r["trust_score"] == 100
    assert r["band"] == "Low Risk"
    assert r["deductions"] == []


def test_not_on_board_and_old_gives_caution(db_session):
    r = analyze(db_session, req(apply_link="https://acme.com/careers/77", description=DESC.replace("Data Engineer", "Platform Lead")),
                TODAY, httpx.MockTransport(fake_internet), Verified())
    auth = next(p for p in r["pillars"] if p["name"] == "Authenticity")
    assert auth["score"] == 65  # -35 not on board
    assert r["band"] == "Caution"
    d = next(x for x in r["deductions"] if x["check"] == "Listed on company's public job board")
    assert d["evidence"] and d["points"] == 35


def test_reposts_detected_through_service(db_session):
    t = httpx.MockTransport(fake_internet)
    for i in range(5):
        analyze(db_session, req(posted_date=TODAY - timedelta(days=5 + 10 * i)), TODAY, t, Verified())
    r = analyze(db_session, req(posted_date=TODAY - timedelta(days=1)), TODAY, t, Verified())
    flagged = {d["check"] for d in r["deductions"]}
    assert "Reposted many times (our database)" in flagged
    assert "How long the job has been advertised" in flagged  # first seen 45 days ago


@pytest.mark.parametrize("value,code", [("USA", "US"), ("india", "IN"), ("U.K.", "GB"), ("", "")])
def test_normalize_country(value, code):
    assert normalize_country(value) == code


def test_region_tokens():
    assert {"ny", "new york"} <= region_tokens("NY")
    assert "co" in region_tokens("Denver, Colorado")
