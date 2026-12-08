"""Legitimacy pillar: is the company real, and does the apply link belong to it?

  - domain under 90 days old, or apply link not HTTPS        -> 0
  - registration verified + link matches company or known ATS -> 100
  - registration verified, link does not match               -> 70
  - otherwise                                                -> unknown
"""
from __future__ import annotations

from datetime import date
from urllib.parse import urlparse

import httpx

from app.checks.domain_age import host_of, lookup_domain_age, registrable_domain
from app.checks.registry import RegistryProvider, get_registry
from app.checks.result import CheckResult, PillarResult
from app.net import OfflineError, make_client

NEW_DOMAIN_DAYS = 90

# Applicant tracking systems that real companies use for their apply links.
KNOWN_ATS_DOMAINS = {
    "greenhouse.io", "lever.co", "myworkdayjobs.com", "workday.com", "smartrecruiters.com", "ashbyhq.com",
    "icims.com", "bamboohr.com", "jobvite.com", "taleo.net", "workable.com", "recruitee.com", "breezy.hr",
    "successfactors.com", "successfactors.eu", "oraclecloud.com", "jazzhr.com", "applytojob.com",
    "teamtailor.com", "personio.de", "personio.com", "darwinbox.in", "keka.com", "zohorecruit.com",
    "zohorecruit.in", "freshteam.com", "pinpointhq.com", "rippling-ats.com", "dover.io",
}


def is_known_ats(host: str) -> bool:
    return any(host == d or host.endswith("." + d) for d in KNOWN_ATS_DOMAINS)


def check_https(apply_link: str) -> CheckResult:
    cid, name = "https", "Apply link uses HTTPS"
    link = (apply_link or "").strip()
    if not link:
        return CheckResult(cid, name, "unknown", 0, "No apply link given.")
    if link.lower().startswith("mailto:") or ("@" in link and "//" not in link):
        return CheckResult(cid, name, "unknown", 0, "Apply link is an email address, not a web page.")
    scheme = urlparse(link if "//" in link else "//" + link).scheme.lower()
    if scheme == "https":
        return CheckResult(cid, name, "pass", 0, "Apply link uses HTTPS.", [link])
    return CheckResult(
        cid, name, "flag", 100,
        "Apply link does not use HTTPS, so your personal data would not be encrypted.", [link],
    )


def check_link_match(company_website: str, apply_link: str) -> CheckResult:
    cid, name = "link_match", "Apply link matches company domain or a known job system"
    if not (apply_link or "").strip():
        return CheckResult(cid, name, "unknown", 0, "No apply link given.")
    link_host = host_of(apply_link)
    if not link_host:
        return CheckResult(cid, name, "unknown", 0, "Apply link could not be read.")
    if is_known_ats(link_host):
        return CheckResult(cid, name, "pass", 0, f"{link_host} is a known applicant tracking system.", [apply_link])
    if not (company_website or "").strip():
        return CheckResult(cid, name, "unknown", 0, "No company website given to compare with.")
    company_domain = registrable_domain(company_website)
    if registrable_domain(apply_link) == company_domain:
        return CheckResult(cid, name, "pass", 0, f"Apply link is on the company's own domain ({company_domain}).", [apply_link])
    return CheckResult(
        cid, name, "flag", 30,
        f"Apply link domain ({link_host}) is different from the company website ({company_domain}).",
        [apply_link],
    )


def check_domain_age(client: httpx.Client | None, company_website: str, apply_link: str, today: date) -> CheckResult:
    cid, name = "domain_age", f"Domain older than {NEW_DOMAIN_DAYS} days"
    domains = []
    for value in (company_website, apply_link):
        if not (value or "").strip():
            continue
        if is_known_ats(host_of(value)):
            continue
        d = registrable_domain(value)
        if d and d not in domains:
            domains.append(d)
    if not domains:
        return CheckResult(cid, name, "unknown", 0, "No company domain to check.")
    if client is None:
        return CheckResult(cid, name, "unknown", 0, "Internet lookups are turned off.")
    results = [lookup_domain_age(client, d, today) for d in domains]
    young = [r for r in results if r.status == "ok" and r.age_days is not None and r.age_days < NEW_DOMAIN_DAYS]
    if young:
        return CheckResult(
            cid, name, "flag", 100,
            "Very new domain: scam sites are often registered just before use.",
            [f"{r.domain} registered {r.registered} ({r.age_days} days ago)" for r in young],
            "https://rdap.org",
        )
    known = [r for r in results if r.status == "ok"]
    if not known:
        return CheckResult(cid, name, "unknown", 0, " ".join(r.message for r in results))
    return CheckResult(
        cid, name, "pass", 0, "Domain is older than 90 days.",
        [f"{r.domain} registered {r.registered} ({r.age_days} days ago)" for r in known]
        + [r.message for r in results if r.status != "ok"],
        "https://rdap.org",
    )


def check_registry(
    client: httpx.Client | None, registry: RegistryProvider, company: str, country: str, state: str
) -> CheckResult:
    cid, name = "registry", "Company registration verified"
    if not (company or "").strip():
        return CheckResult(cid, name, "unknown", 0, "No company name given.")
    if client is None:
        return CheckResult(cid, name, "unknown", 0, "Internet lookups are turned off.")
    res = registry.verify(company, country, state, client)
    if res.status == "verified":
        return CheckResult(cid, name, "pass", 0, f"{res.provider}: {res.message}", [], res.source or None)
    # not_found is NOT treated as a failure: most real companies are not in these registries.
    return CheckResult(cid, name, "unknown", 0, f"Could not verify registration. {res.message}".strip())


def evaluate_legitimacy(
    company: str,
    company_website: str,
    apply_link: str,
    country: str = "",
    state: str = "",
    today: date | None = None,
    transport: httpx.BaseTransport | None = None,
    registry: RegistryProvider | None = None,
) -> PillarResult:
    today = today or date.today()
    registry = registry or get_registry()
    try:
        client: httpx.Client | None = make_client(transport)
    except OfflineError:
        client = None
    try:
        https = check_https(apply_link)
        domain = check_domain_age(client, company_website, apply_link, today)
        reg = check_registry(client, registry, company, country, state)
        link = check_link_match(company_website, apply_link)
    finally:
        if client is not None:
            client.close()
    checks = [https, domain, reg, link]

    if https.status == "flag" or domain.status == "flag":
        return PillarResult("Legitimacy", 0.0, checks, "New domain or non-HTTPS apply link sets Legitimacy to 0.")
    if reg.status == "pass":
        if link.status == "pass":
            return PillarResult("Legitimacy", 100.0, checks, "Registration verified and apply link matches.")
        if link.status == "flag":
            return PillarResult("Legitimacy", 70.0, checks, "Registration verified but the apply link does not match.")
        return PillarResult("Legitimacy", None, checks, "Registration verified but the apply link could not be checked.")
    return PillarResult("Legitimacy", None, checks, "Company registration could not be verified, so Legitimacy is unknown.")
