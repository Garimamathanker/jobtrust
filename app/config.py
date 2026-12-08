"""Settings read from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DIR = BASE_DIR / "app"


def _load_dotenv(path: Path) -> None:
    """Very small .env reader so we do not need an extra package.

    Values already present in the environment win over the file.
    """
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")


def _bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(int(default))).strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    database_url: str = field(
        default_factory=lambda: os.environ.get("DATABASE_URL") or f"sqlite:///{(BASE_DIR / 'jobtrust.db').as_posix()}"
    )
    offline: bool = field(default_factory=lambda: _bool("JOBTRUST_OFFLINE", False))
    http_timeout: float = field(default_factory=lambda: float(os.environ.get("JOBTRUST_HTTP_TIMEOUT", "6")))
    registries: list[str] = field(
        default_factory=lambda: [
            r.strip() for r in os.environ.get("JOBTRUST_REGISTRIES", "edgar,companies_house").split(",") if r.strip()
        ]
    )
    companies_house_api_key: str = field(default_factory=lambda: os.environ.get("COMPANIES_HOUSE_API_KEY", ""))
    sec_user_agent: str = field(default_factory=lambda: os.environ.get("SEC_USER_AGENT", "JobTrust student project"))
    rules_file: Path = APP_DIR / "rules" / "legal_rules.yaml"
    templates_file: Path = APP_DIR / "data" / "generic_templates.yaml"
    cache_dir: Path = APP_DIR / "data" / "cache"


def get_settings() -> Settings:
    return Settings()
