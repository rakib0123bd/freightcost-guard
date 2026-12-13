"""Tiered per-diem charge arithmetic and accrued / projected exposure."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Sequence

from .freetime import BusinessCalendar, FreeTimeRule, chargeable_days
from .tariffs import Tier


def tiered_charge(days: int, tiers: Sequence[Tier], container_type: str) -> float:
    """Total charge for ``days`` chargeable days under a tiered per-diem tariff.

    Computed tier-by-tier: (days falling in the tier) x (tier rate).
    """
    if days <= 0:
        return 0.0
    total = 0.0
    for tier in tiers:
        if days < tier.from_day:
            break
        last = days if tier.to_day is None else min(days, tier.to_day)
        total += (last - tier.from_day + 1) * tier.rate_for(container_type)
    return round(total, 2)


@dataclass(frozen=True)
class Exposure:
    """Accrued-to-date and projected charges for one open or closed clock."""

    chargeable_days: int
    accrued_usd: float
    projected_days: int
    projected_usd: float


def estimate_exposure(
    lfd: date,
    through: date,
    rule: FreeTimeRule,
    tiers: Sequence[Tier],
    container_type: str,
    calendar: BusinessCalendar,
    horizon_days: int = 0,
) -> Exposure:
    """Charges accrued through ``through`` and projected ``horizon_days`` further.

    The projection assumes the clock stays open for the whole horizon, i.e. it
    is the exposure *if nobody acts*. For a closed clock pass ``horizon_days=0``.
    """
    days = chargeable_days(lfd, through, rule, calendar)
    projected_days = chargeable_days(lfd, through + timedelta(days=horizon_days), rule, calendar)
    return Exposure(
        chargeable_days=days,
        accrued_usd=tiered_charge(days, tiers, container_type),
        projected_days=projected_days,
        projected_usd=tiered_charge(projected_days, tiers, container_type),
    )
