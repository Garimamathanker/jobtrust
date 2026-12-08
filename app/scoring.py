"""Combine the three pillars into one Trust Score.

T = 0.45*Authenticity + 0.30*Legality + 0.25*Legitimacy
  - one pillar unknown   -> reweight the other two (weights scaled to sum to 1)
  - two or more unknown  -> "Not enough data"
  - Legitimacy == 0      -> always "High Risk"
  - 90-100 Low Risk (only if all three pillars are known), 60-89 Caution, below 60 High Risk
"""
from __future__ import annotations

from app.checks.result import PillarResult

WEIGHTS = {"Authenticity": 0.45, "Legality": 0.30, "Legitimacy": 0.25}

LOW, CAUTION, HIGH, NOT_ENOUGH = "Low Risk", "Caution", "High Risk", "Not enough data"

DISCLAIMER = (
    "JobTrust shows risk signals, not verdicts. A low score does not prove a job is fake or illegal, "
    "and a high score does not prove it is safe. Always verify with the company directly."
)


def combine(pillars: list[PillarResult]) -> dict:
    by_name = {p.name: p for p in pillars}
    known = {n: p.score for n, p in by_name.items() if p.score is not None}
    unknown = [n for n in WEIGHTS if n not in known]
    notes: list[str] = []

    score: float | None = None
    used_weights: dict[str, float] = {}
    if len(unknown) <= 1:
        total_w = sum(WEIGHTS[n] for n in known)
        used_weights = {n: WEIGHTS[n] / total_w for n in known}
        score = sum(known[n] * used_weights[n] for n in known)
        if unknown:
            notes.append(f"{unknown[0]} is unknown, so the other pillars were reweighted.")

    legit = by_name.get("Legitimacy")
    if legit is not None and legit.score == 0:
        band = HIGH
        notes.append("Legitimacy is 0 (new domain or non-HTTPS apply link), which always means High Risk.")
    elif len(unknown) >= 2:
        band = NOT_ENOUGH
        notes.append(f"{' and '.join(unknown)} could not be checked, so there is not enough data for a score.")
    elif score >= 90:
        if unknown:
            band = CAUTION
            notes.append("Score is 90+, but Low Risk needs all three pillars known.")
        else:
            band = LOW
    elif score >= 60:
        band = CAUTION
    else:
        band = HIGH

    return {
        "trust_score": None if score is None else round(score, 1),
        "band": band,
        "weights_used": {n: round(w, 3) for n, w in used_weights.items()},
        "unknown_pillars": unknown,
        "notes": notes,
        "disclaimer": DISCLAIMER,
    }


def deductions(pillars: list[PillarResult]) -> list[dict]:
    """Every flagged signal, with its reason and the matching text."""
    out = []
    for p in pillars:
        for c in p.checks:
            if c.status == "flag":
                out.append({
                    "pillar": p.name,
                    "check": c.name,
                    "points": c.deduction,
                    "reason": c.reason,
                    "evidence": c.evidence,
                    "source": c.source,
                })
    return out
