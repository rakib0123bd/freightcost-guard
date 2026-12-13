"""Clock assessment, risk classification, ranked work queue and alerts."""

from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from .exposure import estimate_exposure
from .freetime import last_free_day
from .models import Alert, Assessment, Container, RiskLevel
from .tariffs import ChargeRule, RiskThresholds, TariffBook

RISK_ORDER: dict[str, int] = {"low": 0, "moderate": 1, "high": 2, "critical": 3}


def classify_risk(days_remaining: int, thresholds: RiskThresholds) -> RiskLevel:
    """Map days of free time remaining to a risk level (expired = critical)."""
    if days_remaining < 0:
        return "critical"
    if days_remaining <= thresholds.high_max_days:
        return "high"
    if days_remaining <= thresholds.moderate_max_days:
        return "moderate"
    return "low"


def _occurred(event: Optional[date], as_of: date) -> Optional[date]:
    """An event dated after ``as_of`` has not happened yet for this evaluation."""
    return event if event is not None and event <= as_of else None


def _clock_events(
    container: Container, charge_type: str, rule: ChargeRule, as_of: date, flags: list[str]
) -> tuple[Optional[date], Optional[date]]:
    """Return (start_event, end_event) for the clock, recording data-quality flags."""
    discharge = _occurred(container.discharge_date, as_of)
    gate_out = _occurred(container.gate_out_date, as_of)
    if charge_type == "detention":
        start, end = gate_out, _occurred(container.empty_return_date, as_of)
    else:
        end = gate_out
        if rule.start_event == "discharge":
            start = discharge
            if start is None and container.discharge_date is None:
                start = _occurred(container.available_date, as_of)
                if start is not None:
                    flags.append("START_ASSUMED_FROM_AVAILABLE")
        else:
            start = _occurred(container.available_date, as_of)
            if start is None and container.available_date is None and discharge is not None:
                start = discharge
                flags.append("START_ASSUMED_FROM_DISCHARGE")
    if start is None and end is not None:
        flags.append("MISSING_START_EVENT")
    return start, end


def assess_charge(container: Container, charge_type: str, book: TariffBook, as_of: date) -> Assessment:
    """Evaluate one clock (demurrage or detention) for a container as of a date."""
    rule = book.rule(container.carrier, charge_type)
    flags: list[str] = []
    start, end = _clock_events(container, charge_type, rule, as_of, flags)
    result = Assessment(
        container_id=container.container_id,
        shipment_id=container.shipment_id,
        carrier=container.carrier,
        port_code=container.port_code,
        container_type=container.container_type,
        charge_type=charge_type,  # type: ignore[arg-type]
        status="not_started",
        as_of=as_of,
        clock_start_event=start,
        clock_end_event=end,
        flags=flags,
    )
    if start is None:
        return result
    ft_rule = rule.freetime_rule(container.container_type)
    lfd = last_free_day(start, ft_rule, book.calendar)
    result.free_days = ft_rule.free_days
    result.free_time_expires = lfd
    is_open = end is None
    exposure = estimate_exposure(
        lfd,
        as_of if is_open else end,  # type: ignore[arg-type]
        ft_rule,
        rule.tiers,
        container.container_type,
        book.calendar,
        horizon_days=book.projection_horizon_days if is_open else 0,
    )
    result.chargeable_days = exposure.chargeable_days
    result.accrued_charge_usd = exposure.accrued_usd
    result.projected_charge_usd = exposure.projected_usd
    if is_open:
        result.status = "open"
        result.days_remaining = (lfd - as_of).days
        result.risk_level = classify_risk(result.days_remaining, book.thresholds)
    else:
        result.status = "closed"
    return result


def assess_container(container: Container, book: TariffBook, as_of: date) -> list[Assessment]:
    """Both clocks (demurrage, detention) for one container."""
    return [assess_charge(container, ct, book, as_of) for ct in ("demurrage", "detention")]


def active_assessment(container: Container, book: TariffBook, as_of: date) -> Optional[Assessment]:
    """The clock that is currently running for the container, if any."""
    for assessment in assess_container(container, book, as_of):
        if assessment.status == "open":
            return assessment
    return None


def work_queue(containers: Iterable[Container], book: TariffBook, as_of: date) -> list[Assessment]:
    """Open clocks ranked by projected exposure (largest first), then urgency."""
    open_clocks = [a for c in containers if (a := active_assessment(c, book, as_of)) is not None]
    return sorted(
        open_clocks,
        key=lambda a: (-a.projected_charge_usd, a.days_remaining if a.days_remaining is not None else 0, a.container_id),
    )


def build_alerts(assessments: Iterable[Assessment]) -> list[Alert]:
    """Exception alerts for expired / expiring free time and data-quality flags."""
    alerts: list[Alert] = []
    for a in assessments:
        common = {"container_id": a.container_id, "shipment_id": a.shipment_id, "as_of": a.as_of}
        if a.risk_level == "critical":
            alerts.append(Alert(
                **common, code="FREE_TIME_EXPIRED", severity="critical",
                message=(f"{a.charge_type} free time expired {a.free_time_expires} "
                         f"({-(a.days_remaining or 0)} day(s) ago); accrued USD {a.accrued_charge_usd:,.2f}."),
            ))
        elif a.risk_level == "high":
            alerts.append(Alert(
                **common, code="LAST_FREE_DAY_IMMINENT", severity="warning",
                message=(f"{a.charge_type} last free day is {a.free_time_expires} "
                         f"({a.days_remaining} day(s) left)."),
            ))
        for flag in a.flags:
            alerts.append(Alert(
                **common, code=f"DATA_QUALITY_{flag}", severity="info",
                message=f"{a.charge_type} clock evaluated with incomplete event data: {flag}.",
            ))
    return alerts
