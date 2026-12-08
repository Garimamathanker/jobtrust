"""render.yaml must stay valid and match the pinned Python and the README."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def service():
    data = yaml.safe_load((ROOT / "render.yaml").read_text(encoding="utf-8"))
    assert len(data["services"]) == 1
    return data["services"][0]


def env(svc):
    return {e["key"]: e for e in svc["envVars"]}


def test_free_python_web_service():
    s = service()
    assert s["type"] == "web" and s["runtime"] == "python" and s["plan"] == "free"
    assert s["branch"] == "main"
    assert s["healthCheckPath"] == "/api/health"


def test_commands():
    s = service()
    assert s["buildCommand"].startswith("pip install -r requirements.txt")
    assert "spacy.load('en_core_web_sm')" in s["buildCommand"]
    assert s["startCommand"] == "uvicorn app.main:app --host 0.0.0.0 --port $PORT"


def test_commands_match_readme():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    s = service()
    assert s["buildCommand"] in readme
    assert s["startCommand"] in readme


def test_python_version_matches_pin():
    pinned = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    assert env(service())["PYTHON_VERSION"]["value"] == pinned


def test_secrets_not_hardcoded():
    e = env(service())
    for key in ("DATABASE_URL", "COMPANIES_HOUSE_API_KEY"):
        assert e[key].get("sync") is False and "value" not in e[key]


def test_spacy_model_in_requirements():
    assert "en_core_web_sm @ https://" in (ROOT / "requirements.txt").read_text(encoding="utf-8")


def test_empty_database_url_falls_back_to_sqlite(monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("DATABASE_URL", "")
    assert Settings().database_url.startswith("sqlite:///")
