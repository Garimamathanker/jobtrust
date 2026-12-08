import pytest

from app.checks.result import CheckResult, PillarResult
from app.scoring import CAUTION, HIGH, LOW, NOT_ENOUGH, combine, deductions


def P(name, score):
    return PillarResult(name, score, [])


def test_formula_all_known():
    r = combine([P("Authenticity", 100), P("Legality", 100), P("Legitimacy", 100)])
    assert r["trust_score"] == 100 and r["band"] == LOW
    r = combine([P("Authenticity", 80), P("Legality", 50), P("Legitimacy", 70)])
    assert r["trust_score"] == pytest.approx(0.45 * 80 + 0.30 * 50 + 0.25 * 70, abs=0.05)


def test_one_unknown_reweights():
    r = combine([P("Authenticity", 80), P("Legality", 50), P("Legitimacy", None)])
    expected = (0.45 * 80 + 0.30 * 50) / 0.75
    assert r["trust_score"] == pytest.approx(expected, abs=0.05)
    assert r["unknown_pillars"] == ["Legitimacy"]
    assert sum(r["weights_used"].values()) == pytest.approx(1, abs=0.01)


def test_low_risk_needs_all_known():
    r = combine([P("Authenticity", 100), P("Legality", 100), P("Legitimacy", None)])
    assert r["trust_score"] == 100 and r["band"] == CAUTION


def test_two_unknown_not_enough_data():
    r = combine([P("Authenticity", 100), P("Legality", None), P("Legitimacy", None)])
    assert r["band"] == NOT_ENOUGH and r["trust_score"] is None


def test_legitimacy_zero_forces_high_risk():
    r = combine([P("Authenticity", 100), P("Legality", 100), P("Legitimacy", 0)])
    assert r["trust_score"] == 75 and r["band"] == HIGH


@pytest.mark.parametrize("a,band", [(100, LOW), (90, LOW), (89.9, CAUTION), (60, CAUTION), (59.9, HIGH)])
def test_band_edges(a, band):
    assert combine([P("Authenticity", a), P("Legality", a), P("Legitimacy", a)])["band"] == band


def test_deductions_list_has_reason_and_evidence():
    c = CheckResult("x", "X", "flag", 50, "because", ['"text"'])
    d = deductions([PillarResult("Legality", 50, [c, CheckResult("y", "Y", "pass")])])
    assert d == [{"pillar": "Legality", "check": "X", "points": 50, "reason": "because", "evidence": ['"text"'], "source": None}]


def test_disclaimer_never_claims_proof():
    r = combine([P("Authenticity", 0), P("Legality", 0), P("Legitimacy", 0)])
    assert "not prove" in r["disclaimer"]
