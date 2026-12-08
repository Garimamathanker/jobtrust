"""Domain age via RDAP (the free, official successor of WHOIS). https://rdap.org"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import urlparse

import httpx

# Common two-part public suffixes, so "shop.example.co.uk" -> "example.co.uk".
TWO_PART_SUFFIXES = {
    "co.uk", "org.uk", "ac.uk", "gov.uk", "co.in", "net.in", "org.in", "firm.in", "gen.in", "ind.in",
    "com.au", "net.au", "org.au", "co.nz", "com.br", "com.sg", "com.my", "co.jp", "co.za", "com.mx",
}


def host_of(url_or_domain: str) -> str:
    s = (url_or_domain or "").strip()
    if not s:
        return ""
    if s.lower().startswith("mailto:"):
        return s.split("@")[-1].split("?")[0].lower()
    if "//" not in s:
        s = "https://" + s
    return (urlparse(s).hostname or "").lower().rstrip(".")


def registrable_domain(url_or_domain: str) -> str:
    host = host_of(url_or_domain)
    parts = [p for p in host.split(".") if p]
    if len(parts) < 2:
        return host
    if ".".join(parts[-2:]) in TWO_PART_SUFFIXES and len(parts) >= 3:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


@dataclass
class DomainAge:
    domain: str
    status: str  # "ok" | "unknown"
    registered: date | None = None
    age_days: int | None = None
    message: str = ""


def lookup_domain_age(client: httpx.Client, domain: str, today: date | None = None) -> DomainAge:
    today = today or date.today()
    if not domain or "." not in domain:
        return DomainAge(domain, "unknown", message="No valid domain.")
    try:
        r = client.get(f"https://rdap.org/domain/{domain}", headers={"Accept": "application/rdap+json"})
        if r.status_code == 404:
            return DomainAge(domain, "unknown", message=f"RDAP has no record for {domain}.")
        r.raise_for_status()
        data = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        return DomainAge(domain, "unknown", message=f"RDAP lookup failed for {domain}: {exc.__class__.__name__}")
    for ev in data.get("events", []):
        if ev.get("eventAction") == "registration" and ev.get("eventDate"):
            try:
                reg = datetime.fromisoformat(ev["eventDate"].replace("Z", "+00:00")).date()
            except ValueError:
                continue
            return DomainAge(domain, "ok", reg, (today - reg).days)
    return DomainAge(domain, "unknown", message=f"RDAP record for {domain} has no registration date.")
