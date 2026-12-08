"""Look up a company's PUBLIC Greenhouse or Lever job board (official free APIs).

Greenhouse: https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true
Lever:      https://api.lever.co/v0/postings/{token}?mode=json

We never scrape LinkedIn, Indeed or Glassdoor.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

GREENHOUSE_HOSTS = {"boards.greenhouse.io", "job-boards.greenhouse.io", "boards.eu.greenhouse.io", "job-boards.eu.greenhouse.io"}
LEVER_HOSTS = {"jobs.lever.co", "jobs.eu.lever.co"}
COMPANY_SUFFIXES = re.compile(
    r"\b(inc|incorporated|llc|ltd|limited|corp|corporation|co|company|plc|gmbh|pvt|private|technologies|technology|labs|group|holdings)\b\.?",
    re.IGNORECASE,
)
TAG_RE = re.compile(r"<[^>]+>")
SIMILARITY_MATCH = 0.5


@dataclass
class BoardJob:
    id: str
    title: str
    url: str
    text: str


@dataclass
class BoardLookup:
    status: str  # "found" | "not_found" | "error"
    provider: str = ""
    token: str = ""
    url: str = ""
    jobs: list[BoardJob] = field(default_factory=list)
    message: str = ""


def _clean_html(raw: str) -> str:
    return re.sub(r"\s+", " ", TAG_RE.sub(" ", html.unescape(html.unescape(raw or "")))).strip()


def candidate_tokens(company_name: str, company_website: str, apply_link: str) -> list[tuple[str, str]]:
    """Return [(provider, token)] to try, most likely first. provider is "greenhouse", "lever" or "any"."""
    out: list[tuple[str, str]] = []
    parsed = urlparse(apply_link or "")
    host = (parsed.hostname or "").lower()
    first_seg = next((p for p in parsed.path.split("/") if p), "")
    if host in GREENHOUSE_HOSTS and first_seg:
        out.append(("greenhouse", first_seg.lower()))
    if host in LEVER_HOSTS and first_seg:
        out.append(("lever", first_seg.lower()))
    if host.endswith("greenhouse.io"):
        m = re.search(r"[?&]for=([\w-]+)", apply_link)
        if m:
            out.append(("greenhouse", m.group(1).lower()))

    guesses: list[str] = []
    site_host = (urlparse(company_website if "//" in (company_website or "") else f"https://{company_website}").hostname or "").lower()
    if site_host:
        parts = site_host.removeprefix("www.").split(".")
        if parts and parts[0]:
            guesses.append(parts[0])
    base = COMPANY_SUFFIXES.sub(" ", (company_name or "").lower())
    words = re.findall(r"[a-z0-9]+", base)
    if words:
        guesses += ["".join(words), "-".join(words)]
    for g in guesses:
        if g and ("any", g) not in out:
            out.append(("any", g))
    return out


def _load_greenhouse(client: httpx.Client, token: str) -> BoardLookup | None:
    url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
    r = client.get(url)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    jobs = [
        BoardJob(str(j.get("id", "")), j.get("title", ""), j.get("absolute_url", ""), _clean_html(j.get("content", "")))
        for j in r.json().get("jobs", [])
    ]
    return BoardLookup("found", "Greenhouse", token, f"https://boards.greenhouse.io/{token}", jobs)


def _load_lever(client: httpx.Client, token: str) -> BoardLookup | None:
    url = f"https://api.lever.co/v0/postings/{token}?mode=json"
    r = client.get(url)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, list):
        return None
    jobs = [
        BoardJob(
            str(j.get("id", "")),
            j.get("text", ""),
            j.get("hostedUrl", ""),
            (j.get("descriptionPlain") or _clean_html(j.get("description", ""))) + " " + (j.get("additionalPlain") or ""),
        )
        for j in data
    ]
    return BoardLookup("found", "Lever", token, f"https://jobs.lever.co/{token}", jobs)


def find_board(client: httpx.Client, company_name: str, company_website: str, apply_link: str) -> BoardLookup:
    errors = []
    tried = []
    for provider, token in candidate_tokens(company_name, company_website, apply_link):
        loaders = []
        if provider in ("greenhouse", "any"):
            loaders.append(_load_greenhouse)
        if provider in ("lever", "any"):
            loaders.append(_load_lever)
        for loader in loaders:
            tried.append(token)
            try:
                result = loader(client, token)
            except (httpx.HTTPError, ValueError) as exc:
                errors.append(f"{token}: {exc.__class__.__name__}")
                continue
            if result is not None:
                return result
    if errors and len(errors) == len(tried):
        return BoardLookup("error", message="Could not reach job board APIs: " + "; ".join(errors[:3]))
    return BoardLookup("not_found", message="No public Greenhouse or Lever board found for: " + ", ".join(sorted(set(tried))))


def match_posting(board: BoardLookup, description: str, apply_link: str) -> tuple[bool, str]:
    """Is this posting on the board? Returns (found, explanation)."""
    link = (apply_link or "").lower()
    for job in board.jobs:
        if job.id and job.id.lower() in link:
            return True, f'Apply link points to board job "{job.title}" (id {job.id}).'
    head = (description or "")[:400].lower()
    for job in board.jobs:
        t = job.title.strip().lower()
        if len(t) >= 6 and t in head:
            return True, f'Job title "{job.title}" found on the board.'
    texts = [j.text for j in board.jobs if j.text.strip()]
    if texts and description.strip():
        vec = TfidfVectorizer(stop_words="english", sublinear_tf=True)
        try:
            m = vec.fit_transform([description] + texts)
        except ValueError:
            return False, "Board loaded but text could not be compared."
        sims = cosine_similarity(m[0:1], m[1:]).ravel()
        best = int(sims.argmax())
        if sims[best] >= SIMILARITY_MATCH:
            job = [j for j in board.jobs if j.text.strip()][best]
            return True, f'Description is {sims[best]:.0%} similar to board job "{job.title}".'
    return False, f"None of the {len(board.jobs)} jobs on the {board.provider} board match this posting."
