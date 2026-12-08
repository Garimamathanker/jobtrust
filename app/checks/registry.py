"""Company registration lookup: a REPLACEABLE module.

Any class with a `name` and a `verify(company, country, state, client)` method can
be used. Results are only "verified", "not_found" or "unknown". We never pretend
a company is verified. "not_found" in one registry does NOT mean the company is
fake (most private companies are simply not in these registries), so the
legitimacy pillar treats it the same as unknown.

Built-in providers (all free):
  - edgar:            SEC EDGAR company list (US public companies). No key.
  - companies_house:  UK Companies House search. Needs a free API key.

To add India (MCA), OpenCorporates, etc., write a new class and register it
in PROVIDERS below, then list it in JOBTRUST_REGISTRIES.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from app.config import get_settings
from app.location import normalize_country

LEGAL_SUFFIX = re.compile(
    r"\b(inc|incorporated|llc|l\.l\.c|ltd|limited|corp|corporation|co|company|plc|lp|llp|gmbh|ag|sa|nv|bv|pvt|private|"
    r"holdings?|group|the)\b\.?",
    re.IGNORECASE,
)


def name_key(name: str) -> str:
    cleaned = LEGAL_SUFFIX.sub(" ", (name or "").lower().replace("&", " and "))
    return " ".join(re.findall(r"[a-z0-9]+", cleaned))


@dataclass
class RegistryResult:
    status: str  # "verified" | "not_found" | "unknown"
    provider: str
    message: str = ""
    record: dict = field(default_factory=dict)
    source: str = ""


class RegistryProvider(Protocol):
    name: str

    def verify(self, company: str, country: str, state: str, client: httpx.Client) -> RegistryResult: ...


class EdgarRegistry:
    """US companies that file with the SEC (public companies)."""

    name = "SEC EDGAR"
    URL = "https://www.sec.gov/files/company_tickers.json"
    CACHE_SECONDS = 7 * 24 * 3600

    def _load(self, client: httpx.Client) -> dict:
        settings = get_settings()
        cache = settings.cache_dir / "sec_company_tickers.json"
        if cache.exists() and time.time() - cache.stat().st_mtime < self.CACHE_SECONDS:
            return json.loads(cache.read_text(encoding="utf-8"))
        r = client.get(self.URL, headers={"User-Agent": settings.sec_user_agent, "Accept": "application/json"})
        r.raise_for_status()
        data = r.json()
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(data), encoding="utf-8")
        return data

    def verify(self, company: str, country: str, state: str, client: httpx.Client) -> RegistryResult:
        if normalize_country(country) != "US":
            return RegistryResult("unknown", self.name, "EDGAR only covers US companies.")
        try:
            data = self._load(client)
        except (httpx.HTTPError, ValueError, OSError) as exc:
            return RegistryResult("unknown", self.name, f"Could not load EDGAR list: {exc.__class__.__name__}")
        key = name_key(company)
        for row in data.values():
            if name_key(row.get("title", "")) == key and key:
                cik = str(row.get("cik_str", "")).zfill(10)
                return RegistryResult(
                    "verified", self.name, f'Found "{row.get("title")}" (CIK {cik}) in SEC EDGAR.', row,
                    f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}",
                )
        return RegistryResult("not_found", self.name, "Not in the SEC list (normal for private companies).")


class CompaniesHouseRegistry:
    """UK registered companies. Free key: https://developer.company-information.service.gov.uk/"""

    name = "UK Companies House"
    URL = "https://api.company-information.service.gov.uk/search/companies"

    def verify(self, company: str, country: str, state: str, client: httpx.Client) -> RegistryResult:
        if normalize_country(country) != "GB":
            return RegistryResult("unknown", self.name, "Companies House only covers UK companies.")
        key = get_settings().companies_house_api_key
        if not key:
            return RegistryResult("unknown", self.name, "COMPANIES_HOUSE_API_KEY is not set.")
        try:
            r = client.get(self.URL, params={"q": company, "items_per_page": 20}, auth=(key, ""))
            r.raise_for_status()
            items = r.json().get("items", [])
        except (httpx.HTTPError, ValueError) as exc:
            return RegistryResult("unknown", self.name, f"Companies House lookup failed: {exc.__class__.__name__}")
        wanted = name_key(company)
        for item in items:
            if name_key(item.get("title", "")) == wanted and item.get("company_status") == "active":
                num = item.get("company_number", "")
                return RegistryResult(
                    "verified", self.name, f'Active company "{item.get("title")}" ({num}).', item,
                    f"https://find-and-update.company-information.service.gov.uk/company/{num}",
                )
        return RegistryResult("not_found", self.name, "No active company with this exact name.")


class ChainRegistry:
    """Try providers in order; first "verified" wins."""

    name = "Registry chain"

    def __init__(self, providers: list[RegistryProvider]):
        self.providers = providers

    def verify(self, company: str, country: str, state: str, client: httpx.Client) -> RegistryResult:
        notes = []
        best = RegistryResult("unknown", self.name, "No registry provider configured.")
        for p in self.providers:
            res = p.verify(company, country, state, client)
            if res.status == "verified":
                return res
            notes.append(f"{p.name}: {res.message}")
            if res.status == "not_found":
                best = res
        best.message = " | ".join(notes) if notes else best.message
        return best


PROVIDERS: dict[str, type] = {
    "edgar": EdgarRegistry,
    "companies_house": CompaniesHouseRegistry,
}


def get_registry() -> RegistryProvider:
    names = get_settings().registries
    return ChainRegistry([PROVIDERS[n]() for n in names if n in PROVIDERS])
