"""FastAPI app: JSON API + the static web page."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.checks.legality import load_rules
from app.config import BASE_DIR, get_settings
from app.db import get_session, init_db
from app.models import PostingRecord
from app.nlp import get_nlp, model_name
from app.schemas import AnalyzeRequest
from app.service import analyze

STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    get_nlp()  # load spaCy once at startup
    yield


app = FastAPI(title="JobTrust", version="0.1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict:
    s = get_settings()
    return {"status": "ok", "offline": s.offline, "nlp_model": model_name(), "registries": s.registries}


@app.post("/api/analyze")
def analyze_posting(req: AnalyzeRequest, session: Session = Depends(get_session)) -> dict:
    # Plain "def" so FastAPI runs it in a worker thread (it makes network calls).
    return analyze(session, req)


@app.get("/api/analyses/{analysis_id}")
def get_analysis(analysis_id: int, session: Session = Depends(get_session)) -> dict:
    row = session.get(PostingRecord, analysis_id)
    if row is None or row.result_json is None:
        raise HTTPException(404, "Analysis not found")
    return row.result_json


@app.get("/api/history")
def history(limit: int = 10, session: Session = Depends(get_session)) -> list[dict]:
    rows = session.scalars(select(PostingRecord).order_by(PostingRecord.id.desc()).limit(max(1, min(limit, 50)))).all()
    return [
        {"id": r.id, "company": r.company_name, "location": r.location, "trust_score": r.trust_score,
         "band": r.band, "checked_at": r.created_at.isoformat() if r.created_at else None}
        for r in rows
    ]


@app.get("/api/rules")
def rules() -> dict:
    data = load_rules()
    return {
        "salary_rules": [r.to_dict() for r in data["salary_rules"]],
        "discrimination": data["discrimination"],
        "unpaid_task": data["unpaid_task"],
    }
