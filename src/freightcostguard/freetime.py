"""Free-time calendar arithmetic.

Definitions used throughout the project (see docs/methodology.md):

* The *start event* is the date that triggers a clock (availability/discharge
  for demurrage, gate-out for detention).
* The *clock start* is the start event itself (``same_day``) or the day after
  (``next_day``).
* Free days are the first ``free_days`` *countable* days on or after the clock
  start. Under ``calendar`` counting every day is countable; under ``business``
  counting weekends and configured holidays are skipped.
* The *last free day* (LFD) is the final free day. Acting on or before the LFD
  incurs no charge.
* Chargeable days are the countable days strictly after the LFD up to and
  including the end event (or the evaluation date while the clock is open).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

DayCount = Literal["calendar", "business"]
ClockStart = Literal["same_day", "next_day"]

ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class BusinessCalendar:
    """Weekend and holiday definition used for business-day counting."""

    holidays: frozenset[date] = frozenset()
    weekend_days: frozenset[int] = frozenset({5, 6})  # Monday=0 ... Sunday=6

    def __post_init__(self) -> None:
        if len(self.weekend_days) >= 7:
            raise ValueError("weekend_days cannot cover the whole week")

    def is_business_day(self, day: date) -> bool:
        return day.weekday() not in self.weekend_days and day not in self.holidays

    def counts(self, day: date, mode: DayCount) -> bool:
        """Whether ``day`` is countable under the given counting mode."""
        return mode == "calendar" or self.is_business_day(day)


@dataclass(frozen=True)
class FreeTimeRule:
    """How free time and chargeable days are counted for one clock."""

    free_days: int
    day_count: DayCount = "calendar"
    clock_start: ClockStart = "next_day"
    charge_day_count: DayCount = "calendar"

    def __post_init__(self) -> None:
        if self.free_days < 0:
            raise ValueError("free_days must be >= 0")
        if self.day_count not in ("calendar", "business"):
            raise ValueError(f"unknown day_count: {self.day_count!r}")
        if self.charge_day_count not in ("calendar", "business"):
            raise ValueError(f"unknown charge_day_count: {self.charge_day_count!r}")
        if self.clock_start not in ("same_day", "next_day"):
            raise ValueError(f"unknown clock_start: {self.clock_start!r}")


def last_free_day(start_event: date, rule: FreeTimeRule, calendar: BusinessCalendar) -> date:
    """Return the last free day for a clock triggered on ``start_event``.

    With ``free_days == 0`` free time is treated as having expired the day
    before the clock start, so the clock-start day itself is chargeable.
    """
    day = start_event + ONE_DAY if rule.clock_start == "next_day" else start_event
    if rule.free_days == 0:
        return day - ONE_DAY
    counted = 0
    while True:
        if calendar.counts(day, rule.day_count):
            counted += 1
            if counted == rule.free_days:
                return day
        day += ONE_DAY


def chargeable_days(lfd: date, through: date, rule: FreeTimeRule, calendar: BusinessCalendar) -> int:
    """Count chargeable days strictly after ``lfd`` up to and including ``through``."""
    if through <= lfd:
        return 0
    if rule.charge_day_count == "calendar":
        return (through - lfd).days
    count = 0
    day = lfd + ONE_DAY
    while day <= through:
        if calendar.is_business_day(day):
            count += 1
        day += ONE_DAY
    return count
