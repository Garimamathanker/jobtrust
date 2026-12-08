from app.checks.result import CheckResult, score_from_checks
from app.config import get_settings
from app.db import make_engine
from app.models import PostingRecord
from app.nlp import split_sentences


def test_settings_offline_in_tests():
    assert get_settings().offline is True


def test_postgres_url_gets_driver():
    engine = make_engine("postgresql://u:p@localhost:5432/x")
    assert engine.url.drivername == "postgresql+psycopg"


def test_db_roundtrip(db_session):
    db_session.add(PostingRecord(company_name="Acme", company_key="acme", description="d", description_hash="h"))
    db_session.commit()
    assert db_session.query(PostingRecord).count() == 1


def test_split_sentences_handles_bullets():
    sents = split_sentences("We are hiring.\n- Python\n- SQL. Apply now!")
    assert "Python" in sents and "SQL." in sents


def test_pillar_unknown_when_all_checks_unknown():
    p = score_from_checks("X", [CheckResult("a", "A", "unknown")])
    assert p.score is None


def test_pillar_floor_zero():
    p = score_from_checks("X", [CheckResult("a", "A", "flag", 70), CheckResult("b", "B", "flag", 50)])
    assert p.score == 0
