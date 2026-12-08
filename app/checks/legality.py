"""Legality pillar.

Checks (start 100, minimum 0):
  - asks about age, marital status, pregnancy, children, health or disability: -50
  - salary range missing where a VERIFIED, ENACTED local rule requires it: -30
  - unpaid task over 3 hours before the first interview: -20

We only report risk signals. We never say a posting is illegal.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml

from app.checks.result import CheckResult, PillarResult, score_from_checks
from app.config import get_settings
from app.location import describe, normalize_country, region_tokens
from app.nlp import money_entities, split_sentences

# --------------------------------------------------------------------------- rules


@dataclass
class SalaryRule:
    id: str
    name: str
    country: str
    regions: list[str]
    status: str
    verified: bool
    effective_from: date | None
    requires: str
    employer_threshold: int | None
    source: str
    last_checked: date | None
    notes: str = ""

    @property
    def enforceable(self) -> bool:
        """Only enacted + verified + sourced rules can cause a deduction."""
        return (
            self.status == "enacted"
            and self.verified
            and bool(self.source)
            and self.last_checked is not None
        )

    def matches(self, country: str, state: str) -> bool:
        if normalize_country(country) != self.country.upper():
            return False
        wanted = {r.lower() for r in self.regions}
        return bool(region_tokens(state) & wanted)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "country": self.country,
            "regions": self.regions,
            "status": self.status,
            "verified": self.verified,
            "enforced": self.enforceable,
            "effective_from": self.effective_from.isoformat() if self.effective_from else None,
            "requires": self.requires,
            "employer_threshold": self.employer_threshold,
            "source": self.source,
            "last_checked": self.last_checked.isoformat() if self.last_checked else None,
            "notes": self.notes,
        }


def _as_date(value) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


@lru_cache(maxsize=4)
def load_rules(path: Path | None = None) -> dict:
    path = path or get_settings().rules_file
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    rules = []
    for r in data.get("salary_rules", []):
        rules.append(
            SalaryRule(
                id=r["id"],
                name=r["name"],
                country=str(r["country"]),
                regions=[str(x) for x in r.get("regions", [])],
                status=str(r.get("status", "proposed")).lower(),
                verified=bool(r.get("verified", False)),
                effective_from=_as_date(r.get("effective_from")),
                requires=r.get("requires", "range"),
                employer_threshold=r.get("employer_threshold"),
                source=r.get("source") or "",
                last_checked=_as_date(r.get("last_checked")),
                notes=(r.get("notes") or "").strip(),
            )
        )
    return {
        "salary_rules": rules,
        "discrimination": data.get("discrimination", {}),
        "unpaid_task": data.get("unpaid_task", {}),
    }


# ------------------------------------------------------------ discrimination check

# Each topic -> patterns that look like ASKING about it or SCREENING on it.
PROTECTED_PATTERNS: dict[str, list[str]] = {
    "age": [
        r"\bdate of birth\b",
        r"\bd\.?o\.?b\.?\b",
        r"\bhow old\b",
        r"\b(?:your|candidate'?s|applicant'?s)\s+(?:current\s+)?age\b",
        r"\bage\s*(?:limit|bar|criteria|requirement|between|below|under|above|:|should|must)\b",
        r"\b(?:below|under|over|above|maximum|max\.?|minimum|min\.?|less than|not more than)\s+\d{2}\s*(?:years|yrs)\s*(?:of age|old)\b",
        r"\b\d{2}\s*(?:-|–|to)\s*\d{2}\s*(?:years|yrs)\s*(?:of age|old)\b",
        r"\bage\s+\d{2}\s*(?:-|–|to)\s*\d{2}\b",
    ],
    "marital status": [
        r"\bmarital status\b",
        r"\bare you (?:married|single|engaged)\b",
        r"\b(?:unmarried|single|married)\s+(?:candidates?|women|men|girls|boys|females?|males?|applicants?)\b",
        r"\bspouse'?s?\s+(?:name|occupation|details|job)\b",
        r"\b(?:husband|wife)'?s?\s+(?:name|occupation|details|job)\b",
    ],
    "pregnancy": [
        r"\bpregnan(?:t|cy)\b",
        r"\bplan(?:ning|s)?\s+(?:to\s+)?(?:have|start|for)\s+(?:a\s+)?(?:family|kids|children|baby)\b",
    ],
    "children": [
        r"\b(?:do you have|number of|how many|no\.? of)\s+(?:kids|children|dependents)\b",
        r"\bchild ?care arrangements?\b",
        r"\b(?:candidates?|applicants?|women|mothers?)\s+(?:with|without)\s+(?:young\s+)?(?:kids|children)\b",
    ],
    "health": [
        r"\bmedical (?:history|condition|conditions|records|issues|problems|status)\b",
        r"\bhealth (?:condition|conditions|history|issues|problems|status|details)\b",
        r"\b(?:any|chronic) (?:illness|illnesses|diseases?)\b",
        r"\bhiv\b",
    ],
    "disability": [
        r"\b(?:any|have a|have any|your|disclose)\s+disabilit(?:y|ies)\b",
        r"\b(?:disabled|handicapped)\s+(?:candidates?|persons?|people|applicants?)\s+(?:need not|should not|cannot|can not|are not)\b",
        r"\bno (?:disabled|handicapped)\b",
        r"\bphysically handicapped\b",
    ],
}

# Sentences like "We hire regardless of age, disability..." are GOOD, not risk signals.
SAFE_CONTEXT = re.compile(
    r"regardless of|without regard|irrespective of|equal opportunit|equal employment|"
    r"(?:do|does|will) not discriminate|non-?discriminat|protected (?:by|under|characteristic|class|veteran)|"
    r"reasonable accommodation|accommodations?\b|insurance|benefit|leave|coverage|wellness",
    re.IGNORECASE,
)

COMPILED_PROTECTED = {
    topic: [re.compile(p, re.IGNORECASE) for p in pats] for topic, pats in PROTECTED_PATTERNS.items()
}


def check_discrimination(description: str, sentences: list[str] | None = None) -> CheckResult:
    cfg = load_rules()["discrimination"]
    sentences = sentences if sentences is not None else split_sentences(description)
    hits: list[str] = []
    topics: list[str] = []
    for sent in sentences:
        if SAFE_CONTEXT.search(sent):
            continue
        for topic, patterns in COMPILED_PROTECTED.items():
            m = next((p.search(sent) for p in patterns if p.search(sent)), None)
            if m:
                hits.append(f'[{topic}] "{sent}" (matched: "{m.group(0)}")')
                if topic not in topics:
                    topics.append(topic)
    if not hits:
        return CheckResult(
            "discriminatory_questions",
            "Questions about protected personal details",
            "pass",
            0,
            "No questions about age, marital status, pregnancy, children, health or disability found.",
            source=cfg.get("source"),
        )
    return CheckResult(
        "discriminatory_questions",
        "Questions about protected personal details",
        "flag",
        float(cfg.get("deduction", 50)),
        "The posting seems to ask about or screen on: " + ", ".join(topics)
        + ". This may be unlawful in many places. It is a risk signal, not proof.",
        hits,
        cfg.get("source"),
    )


# ------------------------------------------------------------------- salary check

CURRENCY = r"(?:[$€£₹¥]|usd|inr|eur|gbp|cad|aud|rs\.?|rupees?)"
NUMBER = r"\d{1,3}(?:[,\s]\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?"
UNIT = r"(?:k\b|lpa\b|lakhs?\b|lacs?\b|l\b|cr\b|crores?\b|million\b|mn\b|m\b)"
PAY_WORDS = re.compile(
    r"\b(?:salary|salaries|pay|paid|compensation|ctc|stipend|wage|wages|remuneration|per hour|hourly|per annum|"
    r"annually|per year|a year|/hr|/hour|/year|/yr|base)\b",
    re.IGNORECASE,
)
NOT_MONEY_AFTER = re.compile(r"^\s*\+?\s*(?:years?|yrs?|months?|weeks?|days?|hours?|hrs?|people|employees|%)", re.I)

RANGE_RE = re.compile(
    rf"(?P<c1>{CURRENCY}\s*)?(?P<n1>{NUMBER})\s*(?P<u1>{UNIT})?\s*(?:-|–|—|to|and)\s*"
    rf"(?P<c2>{CURRENCY}\s*)?(?P<n2>{NUMBER})\s*(?P<u2>{UNIT})?",
    re.IGNORECASE,
)
SINGLE_RE = re.compile(rf"(?P<c1>{CURRENCY})\s*(?P<n1>{NUMBER})\s*(?P<u1>{UNIT})?", re.IGNORECASE)


def find_salary(description: str, sentences: list[str] | None = None) -> dict:
    """Return {"range": text|None, "fixed": text|None}."""
    sentences = sentences if sentences is not None else split_sentences(description)
    found_range = None
    found_fixed = None
    for sent in sentences:
        has_pay_word = bool(PAY_WORDS.search(sent))
        for m in RANGE_RE.finditer(sent):
            money_marker = m.group("c1") or m.group("c2") or m.group("u1") or m.group("u2")
            tail = sent[m.end():]
            if NOT_MONEY_AFTER.match(tail):
                continue
            if money_marker or has_pay_word:
                found_range = found_range or m.group(0).strip()
        if not found_fixed and has_pay_word:
            m = SINGLE_RE.search(sent)
            if m and not NOT_MONEY_AFTER.match(sent[m.end():]):
                found_fixed = m.group(0).strip()
    if not found_range and not found_fixed:
        # Last chance: the spaCy model's MONEY entities next to a pay word.
        for sent in sentences:
            if PAY_WORDS.search(sent):
                ents = money_entities(sent)
                if len(ents) >= 2:
                    found_range = " / ".join(ents[:2])
                elif ents:
                    found_fixed = ents[0]
                if found_range or found_fixed:
                    break
    return {"range": found_range, "fixed": found_fixed}


def check_salary(
    description: str,
    country: str,
    state: str,
    posted: date | None,
    sentences: list[str] | None = None,
    today: date | None = None,
) -> CheckResult:
    cid, cname = "salary_disclosure", "Salary range where the law requires it"
    if not (country or "").strip():
        return CheckResult(cid, cname, "unknown", 0, "Country not given, so we cannot tell which pay rules apply.")
    on_date = posted or today or date.today()
    rules = load_rules()["salary_rules"]
    matching = [r for r in rules if r.matches(country, state)]
    enforced = [r for r in matching if r.enforceable and (r.effective_from is None or r.effective_from <= on_date)]
    salary = find_salary(description, sentences)
    if not enforced:
        unverified = [r for r in matching if not r.enforceable]
        reason = f"No verified, enacted pay-transparency rule found for {describe(country, state)}."
        if unverified:
            reason += " Possible rule(s) not yet verified, so not enforced: " + ", ".join(r.name for r in unverified) + "."
        if not (state or "").strip() and normalize_country(country) == "US":
            return CheckResult(cid, cname, "unknown", 0, "US state not given; pay rules differ by state.")
        return CheckResult(cid, cname, "pass", 0, reason)

    rule = enforced[0]
    ok = bool(salary["range"]) or (rule.requires == "range_or_fixed" and bool(salary["fixed"]))
    threshold = f" (applies to employers with {rule.employer_threshold}+ employees; we cannot check employer size)" if rule.employer_threshold else ""
    if ok:
        shown = salary["range"] or salary["fixed"]
        return CheckResult(
            cid, cname, "pass", 0, f"Pay shown as required by {rule.name}.", [f'Found: "{shown}"'], rule.source
        )
    evidence = []
    if salary["fixed"] and rule.requires == "range":
        evidence.append(f'Only a single amount found: "{salary["fixed"]}" (this rule asks for a range)')
    else:
        evidence.append("No salary range found in the description.")
    return CheckResult(
        cid,
        cname,
        "flag",
        30,
        f"{rule.name} appears to require pay in job postings for {describe(country, state)}{threshold}. "
        f"Rule last checked {rule.last_checked}.",
        evidence,
        rule.source,
    )


# --------------------------------------------------------------- unpaid task check

TASK_RE = re.compile(
    r"\b(?:assignment|task|take[- ]home|test project|sample project|project|case study|assessment|trial (?:work|period|task)|"
    r"sample work|work sample|challenge)\b",
    re.IGNORECASE,
)
WORD_NUM = {"one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "eight": 8, "ten": 10, "twelve": 12, "full": 1, "half": 0.5}
NUM = r"(\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|ten|twelve|an?|full|half)"
HOURS_RE = re.compile(rf"\b{NUM}(?:\s*(?:-|–|to)\s*{NUM})?\s*[- ]?(?:hours?|hrs?)\b", re.IGNORECASE)
DAYS_RE = re.compile(rf"\b{NUM}(?:\s*(?:-|–|to)\s*{NUM})?\s*[- ]?(?:days?|weeks?)\b", re.IGNORECASE)
WEEKEND_RE = re.compile(r"\b(?:over the |this |one |a )?weekend\b", re.IGNORECASE)
UNPAID_RE = re.compile(
    r"\bunpaid\b|\bnot (?:be )?paid\b|\bwithout (?:any )?(?:pay|payment|compensation)\b|"
    r"\bno (?:pay|payment|compensation|stipend)\b|\bfree of cost\b|\bfor free\b|\bnon-?paid\b",
    re.IGNORECASE,
)
PAID_RE = re.compile(r"(?<!un)(?<!non-)(?<!non)\b(?:paid|compensated|we will pay|reimbursed|stipend of)\b", re.IGNORECASE)
BEFORE_INTERVIEW_RE = re.compile(
    r"\bbefore (?:the |any |your |an )?(?:first )?(?:interview|call|discussion)\b|\bprior to (?:the |any |an )?interview\b|"
    r"\bto (?:be|get) shortlisted\b|\bshortlist\w*\b|\bfirst (?:round|step|stage)\b|\bscreening\b|"
    r"\bbefore we (?:talk|speak|meet|interview)\b|\bto be considered\b|\bonly (?:those|candidates) who (?:complete|submit)\b",
    re.IGNORECASE,
)


def _num(word: str | None) -> float:
    if not word:
        return 0.0
    w = word.lower()
    return float(WORD_NUM.get(w, w)) if w in WORD_NUM else float(w)


def task_hours(text: str) -> float:
    """Largest work duration mentioned, in hours (1 day = 8 h, 1 week = 40 h, weekend = 16 h)."""
    best = 0.0
    for m in HOURS_RE.finditer(text):
        best = max(best, _num(m.group(1)), _num(m.group(2)))
    for m in DAYS_RE.finditer(text):
        per = 40.0 if "week" in m.group(0).lower() else 8.0
        best = max(best, max(_num(m.group(1)), _num(m.group(2))) * per)
    if WEEKEND_RE.search(text):
        best = max(best, 16.0)
    return best


def check_unpaid_task(description: str, sentences: list[str] | None = None) -> CheckResult:
    cfg = load_rules()["unpaid_task"]
    limit = float(cfg.get("max_hours", 3))
    sentences = sentences if sentences is not None else split_sentences(description)
    hits = []
    for i, sent in enumerate(sentences):
        if not TASK_RE.search(sent):
            continue
        window = " ".join(sentences[i: i + 2])  # this sentence + the next one
        hours = task_hours(window)
        if hours <= limit:
            continue
        if PAID_RE.search(window) and not UNPAID_RE.search(window):
            continue
        if UNPAID_RE.search(window) or BEFORE_INTERVIEW_RE.search(window):
            hits.append(f'"{window}" (about {hours:g} hours of work)')
    if not hits:
        return CheckResult(
            "unpaid_task", "Long unpaid task before interview", "pass", 0,
            f"No unpaid task longer than {limit:g} hours before an interview found.",
        )
    return CheckResult(
        "unpaid_task",
        "Long unpaid task before interview",
        "flag",
        float(cfg.get("deduction", 20)),
        f"The posting seems to ask for more than {limit:g} hours of unpaid work before the first interview.",
        hits,
    )


# ------------------------------------------------------------------------ pillar


def evaluate_legality(
    description: str, country: str = "", state: str = "", posted: date | None = None, today: date | None = None
) -> PillarResult:
    sentences = split_sentences(description)
    checks = [
        check_discrimination(description, sentences),
        check_salary(description, country, state, posted, sentences, today),
        check_unpaid_task(description, sentences),
    ]
    return score_from_checks("Legality", checks)
