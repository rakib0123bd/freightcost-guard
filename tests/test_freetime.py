"""Free-time arithmetic: hand-worked golden cases plus focused unit tests."""

from __future__ import annotations

from datetime import date

import pytest

from freightcostguard.freetime import BusinessCalendar, FreeTimeRule, chargeable_days, last_free_day
from freightcostguard.validation import evaluate_golden_case, load_golden

FIXTURE = load_golden()
CAL = BusinessCalendar(holidays=frozenset({date(2026, 11, 26)}))


def test_fixture_is_labelled_synthetic_and_has_reasoning():
    assert FIXTURE["data_label"] == "synthetic"
    assert len(FIXTURE["cases"]) >= 20
    assert all(len(case["reasoning"]) > 30 for case in FIXTURE["cases"])


@pytest.mark.parametrize("case", FIXTURE["cases"], ids=[c["id"] for c in FIXTURE["cases"]])
def test_golden_case(case):
    _, mismatches = evaluate_golden_case(FIXTURE, case)
    assert mismatches == {}, f"{case['id']} {case['title']}: {mismatches}"


def test_weekend_and_holiday_are_not_business_days():
    assert not CAL.is_business_day(date(2026, 11, 28))  # Saturday
    assert not CAL.is_business_day(date(2026, 11, 29))  # Sunday
    assert not CAL.is_business_day(date(2026, 11, 26))  # configured holiday
    assert CAL.is_business_day(date(2026, 11, 27))  # Friday


def test_next_day_shifts_lfd_by_one_calendar_day():
    start = date(2026, 11, 2)
    same = last_free_day(start, FreeTimeRule(3, "calendar", "same_day"), CAL)
    nxt = last_free_day(start, FreeTimeRule(3, "calendar", "next_day"), CAL)
    assert (same, nxt) == (date(2026, 11, 4), date(2026, 11, 5))


def test_business_lfd_never_lands_on_non_business_day():
    rule = FreeTimeRule(4, "business", "next_day")
    for offset in range(60):
        lfd = last_free_day(date.fromordinal(date(2026, 11, 1).toordinal() + offset), rule, CAL)
        assert CAL.is_business_day(lfd)


def test_chargeable_days_calendar_vs_business():
    lfd, through = date(2026, 11, 25), date(2026, 11, 30)  # Wed -> Mon, spanning the holiday and a weekend
    assert chargeable_days(lfd, through, FreeTimeRule(1, charge_day_count="calendar"), CAL) == 5
    assert chargeable_days(lfd, through, FreeTimeRule(1, charge_day_count="business"), CAL) == 2  # Fri 27, Mon 30
    assert chargeable_days(lfd, lfd, FreeTimeRule(1), CAL) == 0


def test_invalid_rules_rejected():
    with pytest.raises(ValueError):
        FreeTimeRule(-1)
    with pytest.raises(ValueError):
        FreeTimeRule(3, day_count="lunar")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        BusinessCalendar(weekend_days=frozenset(range(7)))
