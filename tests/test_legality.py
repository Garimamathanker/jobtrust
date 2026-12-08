from datetime import date

import pytest

from app.checks.legality import (
    check_discrimination,
    check_salary,
    check_unpaid_task,
    evaluate_legality,
    find_salary,
    load_rules,
    task_hours,
)

TODAY = date(2026, 12, 8)


# ----------------------------------------------------------------- rules file

def test_rules_file_loads_and_has_sources():
    rules = load_rules()["salary_rules"]
    assert rules
    for r in rules:
        assert r.source.startswith("https://")
        if r.enforceable:
            assert r.verified and r.status == "enacted" and r.last_checked is not None


def test_unverified_rules_are_not_enforced():
    rules = {r.id: r for r in load_rules()["salary_rules"]}
    assert rules["us-ca"].enforceable is False
    assert rules["us-co"].enforceable is True


# ------------------------------------------------------------ discrimination

@pytest.mark.parametrize(
    "text,topic",
    [
        ("Please mention your date of birth and marital status in the CV.", "age"),
        ("Age limit: 21-28 years.", "age"),
        ("Candidates must be below 30 years of age.", "age"),
        ("Are you married? Please answer in the form.", "marital status"),
        ("Unmarried female candidates only.", "marital status"),
        ("Do you have children? This role needs travel.", "children"),
        ("Women who are pregnant should not apply.", "pregnancy"),
        ("Share your medical history with the application.", "health"),
        ("Do you have any disability? Please disclose.", "disability"),
    ],
)
def test_discrimination_flags(text, topic):
    r = check_discrimination(text)
    assert r.status == "flag"
    assert r.deduction == 50
    assert topic in r.reason
    assert r.evidence


@pytest.mark.parametrize(
    "text",
    [
        "We are an equal opportunity employer and hire regardless of age, marital status, pregnancy or disability.",
        "Benefits include health insurance, maternity leave and child care support.",
        "Need 3-5 years of experience in Python.",
        "We offer reasonable accommodation for applicants with disabilities.",
    ],
)
def test_discrimination_safe_text(text):
    assert check_discrimination(text).status == "pass"


def test_discrimination_deducts_once_for_many_hits():
    r = check_discrimination("State your age. State your marital status. Do you have kids?")
    assert r.deduction == 50
    assert len(r.evidence) == 3


# ---------------------------------------------------------------- salary

@pytest.mark.parametrize(
    "text",
    [
        "Salary: $80,000 - $100,000 per year.",
        "Pay range $25 to $32 per hour.",
        "Compensation: 90k-110k USD.",
        "CTC: 6-8 LPA.",
        "Salary ₹40,000 to ₹55,000 per month.",
    ],
)
def test_find_salary_range(text):
    assert find_salary(text)["range"]


def test_years_of_experience_is_not_salary():
    s = find_salary("We need 3-5 years of experience and 2 to 3 days in office.")
    assert s["range"] is None


def test_salary_flag_in_colorado_without_range():
    r = check_salary("Great job, apply now.", "USA", "Colorado", None, today=TODAY)
    assert r.status == "flag"
    assert r.deduction == 30
    assert r.source and "colorado" in r.source


def test_salary_pass_in_colorado_with_range():
    r = check_salary("Salary: $70,000 - $85,000 a year.", "US", "CO", None, today=TODAY)
    assert r.status == "pass"


def test_single_amount_ok_where_fixed_allowed_ny():
    r = check_salary("The salary is $95,000 per year.", "US", "NY", None, today=TODAY)
    assert r.status == "pass"


def test_single_amount_not_enough_where_range_required():
    r = check_salary("The salary is $95,000 per year.", "US", "Colorado", None, today=TODAY)
    assert r.status == "flag"


def test_unverified_state_not_enforced():
    r = check_salary("No pay info.", "US", "California", None, today=TODAY)
    assert r.status == "pass"
    assert "not yet verified" in r.reason


def test_india_has_no_salary_rule():
    assert check_salary("No pay info.", "India", "Karnataka", None, today=TODAY).status == "pass"


def test_missing_country_is_unknown():
    assert check_salary("No pay info.", "", "", None, today=TODAY).status == "unknown"


def test_us_without_state_is_unknown():
    assert check_salary("No pay info.", "US", "", None, today=TODAY).status == "unknown"


def test_rule_not_applied_before_effective_date():
    r = check_salary("No pay.", "US", "Minnesota", date(2024, 6, 1), today=TODAY)
    assert r.status == "pass"


# ------------------------------------------------------------- unpaid task

def test_task_hours_parsing():
    assert task_hours("takes about 6 hours") == 6
    assert task_hours("complete within 2 days") == 16
    assert task_hours("over the weekend") == 16
    assert task_hours("a 2-hour exercise") == 2


def test_unpaid_task_flag():
    text = "Before the first interview, complete an unpaid assignment that takes 8 hours."
    r = check_unpaid_task(text)
    assert r.status == "flag" and r.deduction == 20


def test_task_before_interview_without_pay_mention():
    text = "To be shortlisted you must build a full project in 3 days."
    assert check_unpaid_task(text).status == "flag"


def test_short_task_ok():
    assert check_unpaid_task("Before the interview there is a 1 hour unpaid test.").status == "pass"


def test_paid_task_ok():
    assert check_unpaid_task("Paid take-home assignment of 6 hours before the interview, $200.").status == "pass"


# ------------------------------------------------------------------ pillar

def test_pillar_all_flags_floor_zero():
    text = (
        "Mention your age and marital status. "
        "Before the first interview, do an unpaid task of 2 days."
    )
    p = evaluate_legality(text, "US", "CO", None, today=TODAY)
    assert p.score == 0  # 100 - 50 - 30 - 20


def test_pillar_clean():
    p = evaluate_legality("Python developer. Salary $90,000 - $110,000.", "US", "CO", None, today=TODAY)
    assert p.score == 100
