"""No public endpoint may expose postings submitted by other users."""
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
import pytest

from app.db import get_session
from app.main import app

# Every public route, reviewed for privacy. Adding a route makes this test fail
# on purpose: check it does not return stored postings, then add it here.
REVIEWED_ROUTES = {
    ("GET", "/"),
    ("GET", "/api/health"),
    ("POST", "/api/analyze"),
    ("GET", "/api/rules"),
}

SECRET_TEXT = "Confidential role at Zephyrine Biotech: Python developer building lab tools, salary $90,000 - $100,000."
OTHER_USER = {
    "description": SECRET_TEXT,
    "company_name": "Zephyrine Biotech",
    "company_website": "https://zephyrine-bio.example",
    "apply_link": "https://zephyrine-bio.example/apply",
    "country": "US",
    "state": "CO",
}


@pytest.fixture()
def client(db_session):
    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_only_reviewed_routes_exist():
    routes = {
        (method, r.path)
        for r in app.routes if isinstance(r, APIRoute)
        for method in r.methods
    }
    assert routes == REVIEWED_ROUTES


@pytest.mark.parametrize("path", ["/api/history", "/api/analyses/1", "/api/postings", "/api/analyses"])
def test_old_listing_endpoints_are_gone(client, path):
    client.post("/api/analyze", json=OTHER_USER)
    assert client.get(path).status_code in (404, 405)


def test_other_users_posting_not_visible_on_any_get(client):
    client.post("/api/analyze", json=OTHER_USER)
    for method, path in REVIEWED_ROUTES:
        if method == "GET":
            body = client.get(path).text
            assert "Zephyrine" not in body, path


def test_different_user_response_contains_no_other_submission(client):
    client.post("/api/analyze", json=OTHER_USER)
    mine = {**OTHER_USER, "description": "Warehouse associate in Denver, forklift experience. Pay $20 - $24 per hour.",
            "company_name": "Different Co", "company_website": "https://different.example",
            "apply_link": "https://different.example/jobs/1"}
    body = client.post("/api/analyze", json=mine).text
    assert "Zephyrine" not in body and "Confidential" not in body
