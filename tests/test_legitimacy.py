from datetime import date

import httpx
import pytest

from app.checks import registry as registry_mod
from app.checks.domain_age import registrable_domain
from app.checks.legitimacy import check_https, check_link_match, evaluate_legitimacy
from app.checks.registry import ChainRegistry, CompaniesHouseRegistry, EdgarRegistry, RegistryResult, name_key
from app.config import Settings

TODAY = date(2026, 12, 8)


class FakeRegistry:
    name = "Fake"

    def __init__(self, status):
        self.status = status

    def verify(self, company, country, state, client):
        return RegistryResult(self.status, self.name, f"fake {self.status}")


def rdap_transport(reg_dates: dict[str, str]):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "rdap.org":
            domain = request.url.path.rsplit("/", 1)[-1]
            if domain in reg_dates:
                return httpx.Response(200, json={"events": [{"eventAction": "registration", "eventDate": reg_dates[domain]}]})
            return httpx.Response(404)
        return httpx.Response(404)
    return httpx.MockTransport(handler)


OLD = {"acme.com": "2005-03-01T00:00:00Z"}


# --------------------------------------------------------------- helpers

@pytest.mark.parametrize(
    "value,expected",
    [("https://careers.acme.com/jobs/1", "acme.com"), ("www.shop.co.uk", "shop.co.uk"), ("mailto:hr@acme.co.in", "acme.co.in")],
)
def test_registrable_domain(value, expected):
    assert registrable_domain(value) == expected


def test_name_key_ignores_suffixes():
    assert name_key("Apple Inc.") == name_key("APPLE") == "apple"


def test_https_check():
    assert check_https("http://acme.com/apply").status == "flag"
    assert check_https("https://acme.com/apply").status == "pass"
    assert check_https("").status == "unknown"
    assert check_https("mailto:hr@acme.com").status == "unknown"


def test_link_match():
    assert check_link_match("https://acme.com", "https://jobs.acme.com/1").status == "pass"
    assert check_link_match("https://acme.com", "https://boards.greenhouse.io/acme/jobs/1").status == "pass"
    assert check_link_match("https://acme.com", "https://acme-careers.xyz/apply").status == "flag"
    assert check_link_match("https://acme.com", "mailto:hr.acme@gmail.com").status == "flag"


# ---------------------------------------------------------------- pillar

def test_not_https_forces_zero():
    p = evaluate_legitimacy("Acme", "https://acme.com", "http://acme.com/apply", "US", "CO", TODAY,
                            rdap_transport(OLD), FakeRegistry("verified"))
    assert p.score == 0


def test_new_domain_forces_zero():
    t = rdap_transport({"acme-jobs.xyz": "2026-11-20T00:00:00Z"})
    p = evaluate_legitimacy("Acme", "https://acme-jobs.xyz", "https://acme-jobs.xyz/apply", "US", "CO", TODAY,
                            t, FakeRegistry("verified"))
    assert p.score == 0
    dom = next(c for c in p.checks if c.id == "domain_age")
    assert dom.status == "flag" and "acme-jobs.xyz" in dom.evidence[0]


def test_verified_and_matching_is_100():
    p = evaluate_legitimacy("Acme", "https://acme.com", "https://acme.com/careers/1", "US", "CO", TODAY,
                            rdap_transport(OLD), FakeRegistry("verified"))
    assert p.score == 100


def test_verified_and_ats_is_100():
    p = evaluate_legitimacy("Acme", "https://acme.com", "https://jobs.lever.co/acme/123", "US", "CO", TODAY,
                            rdap_transport(OLD), FakeRegistry("verified"))
    assert p.score == 100


def test_verified_but_mismatch_is_70():
    p = evaluate_legitimacy("Acme", "https://acme.com", "https://forms.example-site.net/apply", "US", "CO", TODAY,
                            rdap_transport({**OLD, "example-site.net": "2010-01-01T00:00:00Z"}), FakeRegistry("verified"))
    assert p.score == 70


def test_not_verified_is_unknown():
    p = evaluate_legitimacy("Acme", "https://acme.com", "https://acme.com/careers", "US", "CO", TODAY,
                            rdap_transport(OLD), FakeRegistry("not_found"))
    assert p.score is None
    reg = next(c for c in p.checks if c.id == "registry")
    assert reg.status == "unknown"


def test_offline_is_unknown_not_fail():
    p = evaluate_legitimacy("Acme", "https://acme.com", "https://acme.com/careers", "US", "CO", TODAY,
                            None, FakeRegistry("verified"))
    assert p.score is None
    assert {c.id: c.status for c in p.checks}["domain_age"] == "unknown"


def test_offline_but_http_link_still_zero():
    p = evaluate_legitimacy("Acme", "", "http://acme.com/apply", "US", "", TODAY, None, FakeRegistry("unknown"))
    assert p.score == 0


def test_rdap_failure_is_unknown():
    def boom(request):
        raise httpx.ConnectError("down")
    p = evaluate_legitimacy("Acme", "https://acme.com", "https://acme.com/c", "US", "CO", TODAY,
                            httpx.MockTransport(boom), FakeRegistry("verified"))
    assert {c.id: c.status for c in p.checks}["domain_age"] == "unknown"
    assert p.score == 100  # registry verified + link matches; domain age simply unknown


# -------------------------------------------------------------- registries

@pytest.fixture()
def tmp_settings(tmp_path, monkeypatch):
    s = Settings()
    s.cache_dir = tmp_path
    s.companies_house_api_key = "test-key"
    monkeypatch.setattr(registry_mod, "get_settings", lambda: s)
    return s


def test_edgar_verifies_public_company(tmp_settings):
    def handler(request):
        assert request.url.host == "www.sec.gov"
        return httpx.Response(200, json={"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        res = EdgarRegistry().verify("Apple", "USA", "CA", c)
        assert res.status == "verified" and "0000320193" in res.source
        assert EdgarRegistry().verify("Tiny Startup", "US", "CA", c).status == "not_found"
        assert EdgarRegistry().verify("Apple", "India", "", c).status == "unknown"


def test_companies_house(tmp_settings):
    def handler(request):
        return httpx.Response(200, json={"items": [{"title": "ACME WIDGETS LIMITED", "company_status": "active", "company_number": "01234567"}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        assert CompaniesHouseRegistry().verify("Acme Widgets Ltd", "UK", "", c).status == "verified"


def test_companies_house_without_key_is_unknown(tmp_settings):
    tmp_settings.companies_house_api_key = ""
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))) as c:
        assert CompaniesHouseRegistry().verify("Acme", "UK", "", c).status == "unknown"


def test_chain_first_verified_wins():
    chain = ChainRegistry([FakeRegistry("not_found"), FakeRegistry("verified")])
    assert chain.verify("x", "US", "", None).status == "verified"
    assert ChainRegistry([FakeRegistry("unknown")]).verify("x", "US", "", None).status == "unknown"
