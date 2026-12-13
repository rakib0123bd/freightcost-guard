"""Independent reference implementation used ONLY for validation and for pricing
synthetic invoices. It deliberately avoids the production code paths:

* business days use NumPy ``busday_offset`` / ``busday_count`` instead of the
  production day-walking loop in :mod:`freightcostguard.freetime`;
* tier pricing sums one day at a time instead of the production tier-span
  arithmetic in :mod:`freightcostguard.exposure`;
* event selection and risk thresholds are restated here rather than imported.

It reads rule *parameters* (free days, tiers, holidays) from the tariff book but
shares no calculation code with production.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

import numpy as np

from .models import Container
from .tariffs import ChargeRule, TariffBook


def _np_day(day: date) -> np.datetime64:
    return np.datetime64(day.isoformat(), "D")


def _holidays(book: TariffBook) -> np.ndarray:
    return np.array(sorted(d.isoformat() for d in book.calendar.holidays), dtype="datetime64[D]")


def ref_last_free_day(start: date, free_days: int, rule: ChargeRule, holidays: np.ndarray) -> date:
    first = start + timedelta(days=1 if rule.clock_start == "next_day" else 0)
    if free_days == 0:
        return first - timedelta(days=1)
    if rule.day_count == "calendar":
        return first + timedelta(days=free_days - 1)
    last = np.busday_offset(_np_day(first), free_days - 1, roll="forward", holidays=holidays)
    return date.fromisoformat(str(last))


def ref_chargeable_days(lfd: date, through: date, rule: ChargeRule, holidays: np.ndarray) -> int:
    if through <= lfd:
        return 0
    if rule.charge_day_count == "calendar":
        return (through - lfd).days
    one = timedelta(days=1)
    return int(np.busday_count(_np_day(lfd + one), _np_day(through + one), holidays=holidays))


def ref_charge(days: int, rule: ChargeRule, container_type: str) -> float:
    total = 0.0
    for n in range(1, days + 1):
        tier = next(t for t in rule.tiers if t.from_day <= n and (t.to_day is None or n <= t.to_day))
        total += tier.rates[container_type] if container_type in tier.rates else tier.rates["default"]
    return round(total, 2)


@dataclass(frozen=True)
class RefResult:
    charge_type: str
    status: str  # not_started | open | closed
    start: Optional[date] = None
    end: Optional[date] = None
    lfd: Optional[date] = None
    chargeable_days: int = 0
    charge_usd: float = 0.0
    days_remaining: Optional[int] = None
    risk_level: Optional[str] = None


def ref_risk_level(days_remaining: int, book: TariffBook) -> str:
    if days_remaining < 0:
        return "critical"
    if days_remaining <= book.thresholds.high_max_days:
        return "high"
    return "moderate" if days_remaining <= book.thresholds.moderate_max_days else "low"


def ref_assess(container: Container, charge_type: str, book: TariffBook, as_of: date) -> RefResult:
    rule = book.rule(container.carrier, charge_type)
    if charge_type == "detention":
        start, end = container.gate_out_date, container.empty_return_date
    else:
        by_availability = rule.start_event == "available"
        primary = container.available_date if by_availability else container.discharge_date
        fallback = container.discharge_date if by_availability else container.available_date
        start, end = (primary if primary is not None else fallback), container.gate_out_date
    start = start if start is not None and start <= as_of else None
    end = end if end is not None and end <= as_of else None
    if start is None:
        return RefResult(charge_type, "not_started")
    holidays = _holidays(book)
    lfd = ref_last_free_day(start, rule.free_days_for(container.container_type), rule, holidays)
    days = ref_chargeable_days(lfd, end or as_of, rule, holidays)
    charge = ref_charge(days, rule, container.container_type)
    if end is not None:
        return RefResult(charge_type, "closed", start, end, lfd, days, charge)
    remaining = (lfd - as_of).days
    return RefResult(charge_type, "open", start, None, lfd, days, charge, remaining, ref_risk_level(remaining, book))


def ref_active(container: Container, book: TariffBook, as_of: date) -> Optional[RefResult]:
    """The truly running clock for a container, if any."""
    for charge_type in ("demurrage", "detention"):
        result = ref_assess(container, charge_type, book, as_of)
        if result.status == "open":
            return result
    return None
