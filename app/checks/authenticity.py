"""Authenticity pillar: is this a real, current, specific job opening?

Start 100, minimum 0:
  - age:      subtract min(40, max(0, (days_active - 14) / 30 * 40))
  - reposts:  more than 3 reposts in 90 days (our own database): -25
  - board:    not on the company's Greenhouse/Lever public board: -35
              (only if the board was found and loaded)
  - template: more than 85% TF-IDF similarity to a generic template: -20
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import httpx
import yaml
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.checks.job_boards import COMPANY_SUFFIXES, find_board, match_posting
from app.checks.result import CheckResult, PillarResult, score_from_checks
from app.config import get_settings
from app.models import PostingRecord
from app.net import OfflineError, make_client

REPOST_WINDOW_DAYS = 90
REPOST_LIMIT = 3
SAME_POSTING_SIMILARITY = 0.9
TEMPLATE_THRESHOLD = 0.85


# ------------------------------------------------------------------ helpers

def company_key(name: str) -> str:
    base = COMPANY_SUFFIXES.sub(" ", (name or "").lower())
    return " ".join(re.findall(r"[a-z0-9]+", base))


def normalize_text(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))


def description_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def age_deduction(days_active: int) -> float:
    return min(40.0, max(0.0, (days_active - 14) / 30 * 40))


def find_same_postings(session: Session, company: str, description: str, today: date) -> list[PostingRecord]:
    """Earlier records in our DB that look like this same job (same company + near-identical text)."""
    key = company_key(company)
    h = description_hash(description)
    since = datetime.combine(today - timedelta(days=365), datetime.min.time(), tzinfo=timezone.utc)
    rows = session.scalars(
        select(PostingRecord).where(
            or_(PostingRecord.company_key == key, PostingRecord.description_hash == h),
            PostingRecord.created_at >= since,
        )
    ).all()
    if not rows:
        return []
    same = [r for r in rows if r.description_hash == h]
    others = [r for r in rows if r.description_hash != h and r.company_key == key]
    if others:
        vec = TfidfVectorizer(sublinear_tf=True)
        try:
            m = vec.fit_transform([description] + [r.description for r in others])
            sims = cosine_similarity(m[0:1], m[1:]).ravel()
            same += [r for r, s in zip(others, sims) if s >= SAME_POSTING_SIMILARITY]
        except ValueError:
            pass
    return same


def _record_date(r: PostingRecord) -> date:
    created = r.created_at.date() if r.created_at else date.today()
    return r.posted_date or created


# ------------------------------------------------------------------- checks

def check_days_active(posted: date | None, history: list[PostingRecord], today: date) -> CheckResult:
    cid, name = "days_active", "How long the job has been advertised"
    dates = [d for d in [posted] + [_record_date(r) for r in history] if d]
    if not dates:
        return CheckResult(cid, name, "unknown", 0, "No posted date given and we have not seen this posting before.")
    first = min(dates)
    days = max(0, (today - first).days)
    ded = round(age_deduction(days), 1)
    source = "posted date" if posted == first else "first time we saw it in our database"
    evidence = [f"First seen: {first.isoformat()} ({source}); {days} days active."]
    if ded <= 0:
        return CheckResult(cid, name, "pass", 0, f"Active for {days} days (14 days or less is normal).", evidence)
    return CheckResult(
        cid, name, "flag", ded,
        f"Active for {days} days. Jobs open a long time are sometimes 'ghost' postings that are not really hiring.",
        evidence,
    )


def check_reposts(posted: date | None, history: list[PostingRecord], today: date) -> CheckResult:
    """A repost = the same job showing up again with a different posted date.
    Re-checking the same posting many times does not count as a repost."""
    cid, name = "reposts", "Reposted many times (our database)"
    since = today - timedelta(days=REPOST_WINDOW_DAYS)
    post_dates = {d for d in [posted] + [r.posted_date for r in history] if d and since <= d <= today}
    reposts = max(0, len(post_dates) - 1)
    evidence = [f"Posted dates seen in last {REPOST_WINDOW_DAYS} days: " + ", ".join(sorted(d.isoformat() for d in post_dates))] if post_dates else []
    if reposts > REPOST_LIMIT:
        return CheckResult(
            cid, name, "flag", 25,
            f"This job was posted {len(post_dates)} times ({reposts} reposts) in {REPOST_WINDOW_DAYS} days in our database.",
            evidence,
        )
    return CheckResult(
        cid, name, "pass", 0,
        f"{reposts} repost(s) in the last {REPOST_WINDOW_DAYS} days in our database (limit {REPOST_LIMIT}). "
        "Our database only knows postings checked with JobTrust.",
        evidence,
    )


def check_job_board(
    company: str, website: str, apply_link: str, description: str, transport: httpx.BaseTransport | None = None
) -> CheckResult:
    cid, name = "job_board", "Listed on company's public job board"
    try:
        client = make_client(transport)
    except OfflineError as exc:
        return CheckResult(cid, name, "unknown", 0, str(exc))
    with client:
        board = find_board(client, company, website, apply_link)
    if board.status != "found":
        return CheckResult(cid, name, "unknown", 0, board.message or "No public board found, so this could not be checked.")
    found, why = match_posting(board, description, apply_link)
    if found:
        return CheckResult(cid, name, "pass", 0, why, [board.url], board.url)
    titles = ", ".join(j.title for j in board.jobs[:8]) or "(board is empty)"
    return CheckResult(
        cid, name, "flag", 35,
        f"Found {company}'s {board.provider} board but this job is not on it. {why}",
        [f"Board: {board.url}", f"Jobs on board: {titles}"],
        board.url,
    )


@lru_cache(maxsize=2)
def load_templates(path: Path | None = None) -> list[dict]:
    path = path or get_settings().templates_file
    return (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("templates", [])


def template_similarity(description: str) -> tuple[float, dict | None]:
    templates = load_templates()
    if not templates or not normalize_text(description):
        return 0.0, None
    vec = TfidfVectorizer(stop_words="english", sublinear_tf=True, ngram_range=(1, 2))
    try:
        m = vec.fit_transform([description] + [t["text"] for t in templates])
    except ValueError:
        return 0.0, None
    sims = cosine_similarity(m[0:1], m[1:]).ravel()
    best = int(sims.argmax())
    return float(sims[best]), templates[best]


def check_template(description: str) -> CheckResult:
    cid, name = "generic_template", "Copied from a generic template"
    if not normalize_text(description):
        return CheckResult(cid, name, "unknown", 0, "No description text to compare.")
    sim, tpl = template_similarity(description)
    if tpl and sim > TEMPLATE_THRESHOLD:
        return CheckResult(
            cid, name, "flag", 20,
            f'Description is {sim:.0%} similar to the generic template "{tpl["name"]}" (limit {TEMPLATE_THRESHOLD:.0%}).',
            [f'Template text: "{tpl["text"][:160]}..."'],
        )
    closest = f' Closest: "{tpl["name"]}" at {sim:.0%}.' if tpl else ""
    return CheckResult(cid, name, "pass", 0, f"Not close to any generic template.{closest}")


# ------------------------------------------------------------------- pillar

def evaluate_authenticity(
    session: Session,
    description: str,
    company: str,
    website: str = "",
    apply_link: str = "",
    posted: date | None = None,
    today: date | None = None,
    transport: httpx.BaseTransport | None = None,
) -> PillarResult:
    today = today or date.today()
    history = find_same_postings(session, company, description, today)
    checks = [
        check_days_active(posted, history, today),
        check_reposts(posted, history, today),
        check_job_board(company, website, apply_link, description, transport),
        check_template(description),
    ]
    return score_from_checks("Authenticity", checks)
