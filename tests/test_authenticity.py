from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from app.checks.authenticity import (
    age_deduction,
    check_days_active,
    check_job_board,
    check_reposts,
    check_template,
    company_key,
    description_hash,
    evaluate_authenticity,
    find_same_postings,
    load_templates,
)
from app.checks.job_boards import candidate_tokens
from app.models import PostingRecord

TODAY = date(2026, 12, 8)
DESC = "Backend Engineer at Acme. Build Python APIs with FastAPI and PostgreSQL. Salary $120,000 - $150,000."


def add_record(session, desc=DESC, company="Acme Inc", posted=None, created=None):
    session.add(
        PostingRecord(
            company_name=company,
            company_key=company_key(company),
            description=desc,
            description_hash=description_hash(desc),
            posted_date=posted,
            created_at=created or datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
    )
    session.commit()


# ------------------------------------------------------------------ age

@pytest.mark.parametrize("days,expected", [(0, 0), (14, 0), (29, 20), (44, 40), (400, 40)])
def test_age_formula(days, expected):
    assert age_deduction(days) == pytest.approx(expected)


def test_days_active_unknown_without_any_date():
    assert check_days_active(None, [], TODAY).status == "unknown"


def test_days_active_from_posted_date():
    r = check_days_active(TODAY - timedelta(days=44), [], TODAY)
    assert r.status == "flag" and r.deduction == 40


def test_days_active_recent_passes():
    assert check_days_active(TODAY - timedelta(days=5), [], TODAY).status == "pass"


# -------------------------------------------------------------- reposts

def test_same_posting_found_by_company_and_text(db_session):
    add_record(db_session, desc=DESC + " Apply today.")
    add_record(db_session, desc="Completely different marketing role in Paris.")
    same = find_same_postings(db_session, "ACME, Inc.", DESC, TODAY)
    assert len(same) == 1


def test_reposts_flag_when_more_than_three(db_session):
    for i in range(4):
        add_record(db_session, posted=TODAY - timedelta(days=10 * (i + 1)))
    history = find_same_postings(db_session, "Acme Inc", DESC, TODAY)
    r = check_reposts(TODAY, history, TODAY)
    assert r.status == "flag" and r.deduction == 25


def test_three_reposts_is_ok(db_session):
    for i in range(3):
        add_record(db_session, posted=TODAY - timedelta(days=10 * (i + 1)))
    history = find_same_postings(db_session, "Acme Inc", DESC, TODAY)
    assert check_reposts(TODAY, history, TODAY).status == "pass"


def test_rechecking_same_posting_is_not_a_repost(db_session):
    for _ in range(6):
        add_record(db_session, posted=TODAY - timedelta(days=3))
    history = find_same_postings(db_session, "Acme Inc", DESC, TODAY)
    assert check_reposts(TODAY - timedelta(days=3), history, TODAY).status == "pass"


def test_old_reposts_outside_window_ignored(db_session):
    for i in range(5):
        add_record(db_session, posted=TODAY - timedelta(days=100 + i))
    history = find_same_postings(db_session, "Acme Inc", DESC, TODAY)
    assert check_reposts(None, history, TODAY).status == "pass"


# ------------------------------------------------------------ job board

def gh_transport(jobs, token="acme"):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "boards-api.greenhouse.io" and f"/boards/{token}/" in request.url.path:
            return httpx.Response(200, json={"jobs": jobs})
        return httpx.Response(404, json={"error": "not found"})
    return httpx.MockTransport(handler)


def test_candidate_tokens_from_apply_link():
    toks = candidate_tokens("Acme Inc", "https://www.acme.com", "https://boards.greenhouse.io/acmehq/jobs/123")
    assert toks[0] == ("greenhouse", "acmehq")
    assert ("any", "acme") in toks


def test_board_offline_is_unknown():
    r = check_job_board("Acme", "acme.com", "", DESC)
    assert r.status == "unknown"


def test_board_found_and_job_listed():
    t = gh_transport([{"id": 555, "title": "Backend Engineer", "absolute_url": "x", "content": "&lt;p&gt;Python&lt;/p&gt;"}])
    r = check_job_board("Acme Inc", "https://acme.com", "https://acme.com/careers", DESC, t)
    assert r.status == "pass"


def test_board_found_by_job_id_in_link():
    t = gh_transport([{"id": 98765, "title": "Other", "absolute_url": "x", "content": ""}])
    r = check_job_board("Acme Inc", "https://acme.com", "https://boards.greenhouse.io/acme/jobs/98765", DESC, t)
    assert r.status == "pass"


def test_board_found_but_job_missing_deducts_35():
    t = gh_transport([{"id": 1, "title": "Sales Manager", "absolute_url": "x", "content": "Sell things to retail clients"}])
    r = check_job_board("Acme Inc", "https://acme.com", "", DESC, t)
    assert r.status == "flag" and r.deduction == 35
    assert "Sales Manager" in " ".join(r.evidence)


def test_no_board_found_is_unknown_not_fail():
    t = httpx.MockTransport(lambda req: httpx.Response(404))
    r = check_job_board("Acme Inc", "https://acme.com", "", DESC, t)
    assert r.status == "unknown"


def test_network_error_is_unknown():
    def boom(request):
        raise httpx.ConnectError("no network")
    r = check_job_board("Acme Inc", "https://acme.com", "", DESC, httpx.MockTransport(boom))
    assert r.status == "unknown"


def test_lever_board():
    def handler(request):
        if request.url.host == "api.lever.co" and "/postings/acme" in request.url.path:
            return httpx.Response(200, json=[{"id": "abc", "text": "Backend Engineer", "hostedUrl": "x", "descriptionPlain": "Python"}])
        return httpx.Response(404)
    r = check_job_board("Acme", "", "", DESC, httpx.MockTransport(handler))
    assert r.status == "pass"


# ------------------------------------------------------------- template

def test_template_copy_is_flagged():
    tpl = load_templates()[0]["text"]
    r = check_template(tpl)
    assert r.status == "flag" and r.deduction == 20


def test_specific_posting_not_flagged():
    assert check_template(DESC).status == "pass"


# --------------------------------------------------------------- pillar

def test_pillar_offline_new_posting(db_session):
    p = evaluate_authenticity(db_session, DESC, "Acme Inc", posted=TODAY - timedelta(days=2), today=TODAY)
    assert p.score == 100
    statuses = {c.id: c.status for c in p.checks}
    assert statuses["job_board"] == "unknown"
