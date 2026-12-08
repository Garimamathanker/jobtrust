"""Shared result types for every check."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

Status = Literal["pass", "flag", "unknown"]


@dataclass
class CheckResult:
    """One check.

    status:
      - "pass": the check ran and found nothing to deduct
      - "flag": the check ran and found a risk signal (deduction > 0)
      - "unknown": the check could not run (missing input, network error...)
    """

    id: str
    name: str
    status: Status
    deduction: float = 0.0
    reason: str = ""
    evidence: list[str] = field(default_factory=list)
    source: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PillarResult:
    name: str
    score: float | None  # None means unknown
    checks: list[CheckResult]
    note: str = ""

    @property
    def known(self) -> bool:
        return self.score is not None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "score": None if self.score is None else round(self.score, 1),
            "known": self.known,
            "note": self.note,
            "checks": [c.to_dict() for c in self.checks],
        }


def score_from_checks(name: str, checks: list[CheckResult], start: float = 100.0) -> PillarResult:
    """Start at 100, subtract every flagged deduction, never go below 0.
    If no check could run, the pillar is unknown."""
    if all(c.status == "unknown" for c in checks):
        return PillarResult(name, None, checks, "No check in this pillar could run.")
    total = sum(c.deduction for c in checks if c.status == "flag")
    return PillarResult(name, max(0.0, start - total), checks)
