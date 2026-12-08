"""Run all checks for one posting and save it."""
from __future__ import annotations

from datetime import date, datetime, timezone

import httpx
from sqlalchemy.orm import Session

from app.checks.authenticity import company_key, description_hash, evaluate_authenticity
from app.checks.legality import evaluate_legality
from app.checks.legitimacy import evaluate_legitimacy
from app.checks.registry import RegistryProvider
from app.location import describe
from app.models import PostingRecord
from app.nlp import model_name
from app.schemas import AnalyzeRequest
from app.scoring import combine, deductions


def analyze(
    session: Session,
    req: AnalyzeRequest,
    today: date | None = None,
    transport: httpx.BaseTransport | None = None,
    registry: RegistryProvider | None = None,
    save: bool = True,
) -> dict:
    today = today or date.today()
    authenticity = evaluate_authenticity(
        session, req.description, req.company_name, req.company_website, req.apply_link, req.posted_date, today, transport
    )
    legality = evaluate_legality(req.description, req.country, req.state, req.posted_date, today)
    legitimacy = evaluate_legitimacy(
        req.company_name, req.company_website, req.apply_link, req.country, req.state, today, transport, registry
    )
    pillars = [authenticity, legality, legitimacy]
    summary = combine(pillars)
    result = {
        **summary,
        "pillars": [p.to_dict() for p in pillars],
        "deductions": deductions(pillars),
        "unknown_checks": [
            {"pillar": p.name, "check": c.name, "reason": c.reason}
            for p in pillars for c in p.checks if c.status == "unknown"
        ],
        "input": {
            "company_name": req.company_name,
            "location": describe(req.country, req.state),
            "posted_date": req.posted_date.isoformat() if req.posted_date else None,
        },
        "nlp_model": model_name(),
        "checked_on": today.isoformat(),
    }
    if save:
        record = PostingRecord(
            company_name=req.company_name,
            company_key=company_key(req.company_name),
            description=req.description,
            description_hash=description_hash(req.description),
            company_website=req.company_website,
            apply_link=req.apply_link,
            location=describe(req.country, req.state),
            posted_date=req.posted_date,
            created_at=datetime.now(timezone.utc),
            trust_score=summary["trust_score"],
            band=summary["band"],
            result_json=result,
        )
        session.add(record)
        session.commit()
        # No record id in the response: ids are sequential and would reveal
        # how many postings other people have checked.
    return result
