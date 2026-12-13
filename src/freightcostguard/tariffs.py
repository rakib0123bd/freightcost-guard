"""Carrier-specific tariff rules loaded from YAML or JSON configuration.

The bundled ``config/tariffs.example.yaml`` contains FICTIONAL, ILLUSTRATIVE
carriers and rates only. Replace it with your own contract / tariff terms.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal

from . import __version__
from .freetime import BusinessCalendar, ClockStart, DayCount, FreeTimeRule

ChargeType = Literal["demurrage", "detention"]
CHARGE_TYPES: tuple[ChargeType, ...] = ("demurrage", "detention")
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TARIFF_PATH = REPO_ROOT / "config" / "tariffs.example.yaml"


class TariffError(ValueError):
    """Raised for invalid tariff configuration or an unknown carrier/type."""


@dataclass(frozen=True)
class Tier:
    """Per-diem rate for chargeable days ``from_day..to_day`` (1-based, inclusive)."""

    from_day: int
    to_day: int | None
    rates: dict[str, float]

    def rate_for(self, container_type: str) -> float:
        if container_type in self.rates:
            return self.rates[container_type]
        if "default" in self.rates:
            return self.rates["default"]
        raise TariffError(f"no rate for container type {container_type!r} in tier {self.from_day}+")


@dataclass(frozen=True)
class ChargeRule:
    """Free-time and tier rules for one carrier and one charge type."""

    free_days: dict[str, int]
    tiers: tuple[Tier, ...]
    day_count: DayCount = "calendar"
    clock_start: ClockStart = "next_day"
    charge_day_count: DayCount = "calendar"
    start_event: str = "available"  # demurrage only: "available" or "discharge"

    def free_days_for(self, container_type: str) -> int:
        if container_type in self.free_days:
            return self.free_days[container_type]
        if "default" in self.free_days:
            return self.free_days["default"]
        raise TariffError(f"no free days configured for container type {container_type!r}")

    def freetime_rule(self, container_type: str) -> FreeTimeRule:
        return FreeTimeRule(
            free_days=self.free_days_for(container_type),
            day_count=self.day_count,
            clock_start=self.clock_start,
            charge_day_count=self.charge_day_count,
        )


@dataclass(frozen=True)
class RiskThresholds:
    """Days-remaining thresholds. Expired (< 0) is always critical."""

    high_max_days: int = 1
    moderate_max_days: int = 3

    def __post_init__(self) -> None:
        if not 0 <= self.high_max_days <= self.moderate_max_days:
            raise TariffError("risk thresholds must satisfy 0 <= high_max_days <= moderate_max_days")


@dataclass(frozen=True)
class TariffBook:
    """All configured carriers plus shared calendar and risk settings."""

    version: str
    carriers: dict[str, dict[str, ChargeRule]]
    calendar: BusinessCalendar = field(default_factory=BusinessCalendar)
    thresholds: RiskThresholds = field(default_factory=RiskThresholds)
    projection_horizon_days: int = 7
    currency: str = "USD"

    @property
    def rule_version(self) -> str:
        """Identifier written to the audit trail with every evaluation."""
        return f"freightcostguard-{__version__}/tariffs-{self.version}"

    def rule(self, carrier: str, charge_type: str) -> ChargeRule:
        try:
            return self.carriers[carrier][charge_type]
        except KeyError as exc:
            raise TariffError(f"no {charge_type} rule configured for carrier {carrier!r}") from exc


def _parse_date(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def _parse_tiers(raw: list[dict[str, Any]], where: str) -> tuple[Tier, ...]:
    if not raw:
        raise TariffError(f"{where}: at least one tier is required")
    tiers: list[Tier] = []
    expected_from = 1
    for i, item in enumerate(raw):
        from_day, to_day = int(item["from_day"]), item.get("to_day")
        if from_day != expected_from:
            raise TariffError(f"{where}: tier {i + 1} must start at day {expected_from}, got {from_day}")
        if to_day is None:
            if i != len(raw) - 1:
                raise TariffError(f"{where}: only the last tier may be open-ended")
        else:
            to_day = int(to_day)
            if to_day < from_day:
                raise TariffError(f"{where}: tier {i + 1} has to_day < from_day")
            expected_from = to_day + 1
        rates_raw = item["rates"] if "rates" in item else {"default": item["rate"]}
        rates = {str(k): float(v) for k, v in rates_raw.items()}
        if any(v < 0 for v in rates.values()):
            raise TariffError(f"{where}: rates must be non-negative")
        tiers.append(Tier(from_day, to_day, rates))
    if tiers[-1].to_day is not None:
        raise TariffError(f"{where}: the last tier must be open-ended (to_day: null)")
    return tuple(tiers)


def _parse_rule(raw: dict[str, Any], where: str) -> ChargeRule:
    free = raw.get("free_days")
    if free is None:
        raise TariffError(f"{where}: free_days is required")
    free_days = {"default": int(free)} if isinstance(free, int) else {str(k): int(v) for k, v in free.items()}
    start_event = str(raw.get("start_event", "available"))
    if start_event not in ("available", "discharge"):
        raise TariffError(f"{where}: start_event must be 'available' or 'discharge'")
    rule = ChargeRule(
        free_days=free_days,
        tiers=_parse_tiers(raw.get("tiers", []), where),
        day_count=raw.get("day_count", "calendar"),
        clock_start=raw.get("clock_start", "next_day"),
        charge_day_count=raw.get("charge_day_count", "calendar"),
        start_event=start_event,
    )
    try:
        for container_type in rule.free_days:
            rule.freetime_rule(container_type)  # validates counting options
    except ValueError as exc:
        raise TariffError(f"{where}: {exc}") from exc
    return rule


def parse_tariffs(raw: dict[str, Any]) -> TariffBook:
    """Validate a raw config mapping and build a :class:`TariffBook`."""
    if "carriers" not in raw or not raw["carriers"]:
        raise TariffError("config must define at least one carrier")
    carriers: dict[str, dict[str, ChargeRule]] = {}
    for name, rules in raw["carriers"].items():
        carriers[str(name)] = {
            charge_type: _parse_rule(rules[charge_type], f"{name}/{charge_type}")
            for charge_type in CHARGE_TYPES
            if charge_type in rules
        }
    thresholds = RiskThresholds(**{k: int(v) for k, v in raw.get("risk_thresholds", {}).items()})
    holidays = frozenset(_parse_date(d) for d in raw.get("holidays", []))
    return TariffBook(
        version=str(raw.get("version", "unversioned")),
        carriers=carriers,
        calendar=BusinessCalendar(holidays=holidays),
        thresholds=thresholds,
        projection_horizon_days=int(raw.get("projection_horizon_days", 7)),
        currency=str(raw.get("currency", "USD")),
    )


def load_tariffs(path: str | Path | None = None) -> TariffBook:
    """Load a tariff book from a ``.yaml``/``.yml`` or ``.json`` file.

    Resolution order: explicit ``path``, the ``FCG_TARIFFS`` environment
    variable, then the bundled illustrative example config.
    """
    resolved = Path(path or os.environ.get("FCG_TARIFFS") or DEFAULT_TARIFF_PATH)
    text = resolved.read_text(encoding="utf-8")
    if resolved.suffix.lower() == ".json":
        raw = json.loads(text)
    else:
        import yaml  # PyYAML; only needed for YAML configs

        raw = yaml.safe_load(text)
    if not isinstance(raw, dict):
        raise TariffError(f"{resolved}: top level of tariff config must be a mapping")
    return parse_tariffs(raw)
