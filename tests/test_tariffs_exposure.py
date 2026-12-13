"""Tariff config loading/validation and tiered per-diem arithmetic."""

from __future__ import annotations

import json
from datetime import date

import pytest
import yaml

from freightcostguard.exposure import estimate_exposure, tiered_charge
from freightcostguard.freetime import FreeTimeRule
from freightcostguard.tariffs import DEFAULT_TARIFF_PATH, TariffError, Tier, load_tariffs, parse_tariffs

TIERS = (Tier(1, 4, {"default": 100.0, "40RF": 250.0}), Tier(5, 9, {"default": 200.0, "40RF": 400.0}),
         Tier(10, None, {"default": 400.0, "40RF": 700.0}))


@pytest.mark.parametrize("days,expected", [(-2, 0), (0, 0), (1, 100), (4, 400), (5, 600), (9, 1400), (10, 1800), (15, 3800)])
def test_tier_math_at_boundaries(days, expected):
    assert tiered_charge(days, TIERS, "40HC") == expected


def test_rates_differ_by_container_type():
    assert tiered_charge(5, TIERS, "40RF") == 4 * 250 + 400
    with pytest.raises(TariffError):
        tiered_charge(1, (Tier(1, None, {"20DV": 50.0}),), "40HC")


def test_tier_math_matches_per_day_sum():
    for days in range(0, 40):
        per_day = sum(next(t for t in TIERS if t.from_day <= n and (t.to_day is None or n <= t.to_day)).rate_for("40HC")
                      for n in range(1, days + 1))
        assert tiered_charge(days, TIERS, "40HC") == per_day


def test_accrued_and_projected_exposure(book):
    lfd = date(2026, 11, 24)
    exposure = estimate_exposure(lfd, date(2026, 12, 1), FreeTimeRule(4), TIERS, "40HC", book.calendar, horizon_days=7)
    assert (exposure.chargeable_days, exposure.accrued_usd) == (7, 1000.0)
    assert (exposure.projected_days, exposure.projected_usd) == (14, 3400.0)


def test_example_config_loads_and_is_clearly_illustrative(book):
    assert set(book.carriers) == {"Carrier A (illustrative)", "Carrier B (illustrative)", "Carrier C (illustrative)"}
    assert all("illustrative" in name for name in book.carriers)
    assert "ILLUSTRATIVE" in DEFAULT_TARIFF_PATH.read_text(encoding="utf-8")
    rule = book.rule("Carrier A (illustrative)", "demurrage")
    assert rule.free_days_for("40HC") == 5 and rule.free_days_for("40RF") == 3
    assert rule.day_count == "business" and rule.clock_start == "next_day"
    assert date(2026, 11, 26) in book.calendar.holidays
    assert "tariffs-2026.12-illustrative.1" in book.rule_version


def test_json_config_is_equivalent_to_yaml(tmp_path, book):
    raw = yaml.safe_load(DEFAULT_TARIFF_PATH.read_text(encoding="utf-8"))
    path = tmp_path / "tariffs.json"
    path.write_text(json.dumps(raw, default=str), encoding="utf-8")
    assert load_tariffs(path) == book


def test_unknown_carrier_raises(book):
    with pytest.raises(TariffError):
        book.rule("Real Carrier Inc.", "demurrage")


@pytest.mark.parametrize("tiers", [
    [],
    [{"from_day": 2, "to_day": None, "rate": 10}],  # must start at day 1
    [{"from_day": 1, "to_day": 4, "rate": 10}],  # last tier must be open-ended
    [{"from_day": 1, "to_day": 4, "rate": 10}, {"from_day": 6, "to_day": None, "rate": 20}],  # gap
    [{"from_day": 1, "to_day": None, "rate": -5}],  # negative rate
])
def test_invalid_tier_tables_rejected(tiers):
    with pytest.raises(TariffError):
        parse_tariffs({"carriers": {"X (illustrative)": {"demurrage": {"free_days": 3, "tiers": tiers}}}})


def test_invalid_thresholds_and_options_rejected():
    rule = {"free_days": 3, "tiers": [{"from_day": 1, "to_day": None, "rate": 10}]}
    with pytest.raises(TariffError):
        parse_tariffs({"risk_thresholds": {"high_max_days": 5, "moderate_max_days": 2},
                       "carriers": {"X (illustrative)": {"demurrage": rule}}})
    with pytest.raises(TariffError):
        parse_tariffs({"carriers": {"X (illustrative)": {"demurrage": {**rule, "day_count": "lunar"}}}})
    with pytest.raises(TariffError):
        parse_tariffs({"carriers": {}})
