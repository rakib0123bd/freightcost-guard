"""Pydantic data models shared by the library, API, CLI and dashboard."""

from __future__ import annotations

import re
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from . import SYNTHETIC_LABEL

ChargeType = Literal["demurrage", "detention"]
RiskLevel = Literal["low", "moderate", "high", "critical"]
ClockStatus = Literal["not_started", "open", "closed"]

CONTAINER_ID_RE = re.compile(r"^[A-Z]{4}\d{7}$")  # ISO 6346 style: owner prefix + 6 digits + check digit
EVENT_FIELDS = ("discharge_date", "available_date", "gate_out_date", "empty_return_date")


class Container(BaseModel):
    """One import container and the events observed so far."""

    container_id: str = Field(description="ISO 6346 style container number, e.g. DEMU1234567")
    shipment_id: str = Field(description="Shared shipment key, e.g. SHP-000123")
    po_number: Optional[str] = None
    bl_number: Optional[str] = None
    carrier: str
    port_code: str = Field(description="UN/LOCODE of the discharge port, e.g. USLAX")
    container_type: str = "40HC"
    discharge_date: Optional[date] = None
    available_date: Optional[date] = None
    gate_out_date: Optional[date] = None
    empty_return_date: Optional[date] = None
    data_label: str = SYNTHETIC_LABEL

    @field_validator("container_id")
    @classmethod
    def _check_container_id(cls, value: str) -> str:
        value = value.strip().upper()
        if not CONTAINER_ID_RE.match(value):
            raise ValueError("container_id must be 4 letters followed by 7 digits (ISO 6346 style)")
        return value

    @field_validator(*EVENT_FIELDS, "po_number", "bl_number", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def _check_event_order(self) -> "Container":
        present = [(name, getattr(self, name)) for name in EVENT_FIELDS if getattr(self, name) is not None]
        for (name_a, a), (name_b, b) in zip(present, present[1:]):
            if b < a:
                raise ValueError(f"{name_b} ({b}) is earlier than {name_a} ({a})")
        return self


class Assessment(BaseModel):
    """Result of evaluating one clock (demurrage or detention) for one container."""

    container_id: str
    shipment_id: str
    carrier: str
    port_code: str
    container_type: str
    charge_type: ChargeType
    status: ClockStatus
    as_of: date
    clock_start_event: Optional[date] = None
    clock_end_event: Optional[date] = None
    free_days: Optional[int] = None
    free_time_expires: Optional[date] = None  # last free day
    days_remaining: Optional[int] = None  # negative when expired; None unless open
    risk_level: Optional[RiskLevel] = None
    chargeable_days: int = 0
    accrued_charge_usd: float = 0.0
    projected_charge_usd: float = 0.0
    flags: list[str] = Field(default_factory=list)


class Alert(BaseModel):
    """Exception alert raised for a container needing attention."""

    container_id: str
    shipment_id: str
    code: str
    severity: Literal["info", "warning", "critical"]
    message: str
    as_of: date


class Invoice(BaseModel):
    """A detention/demurrage invoice record to be checked.

    Field names map to the minimum invoice information elements listed in
    46 CFR 541.6 (see docs/methodology.md). Every field is optional so that
    incomplete invoices can be represented and reported on.
    """

    invoice_id: str
    charge_type: ChargeType
    trade_direction: Literal["import", "export"] = "import"
    billing_party: Optional[str] = None
    billed_party: Optional[str] = None
    bl_number: Optional[str] = None
    container_id: Optional[str] = None
    port_of_discharge: Optional[str] = None
    liability_basis: Optional[str] = None
    invoice_date: Optional[date] = None
    due_date: Optional[date] = None
    allowed_free_days: Optional[int] = None
    free_time_start: Optional[date] = None
    free_time_end: Optional[date] = None
    container_available_date: Optional[date] = None
    earliest_return_date: Optional[date] = None
    charge_start_date: Optional[date] = None
    charge_end_date: Optional[date] = None
    billed_days: Optional[int] = None
    total_amount_usd: Optional[float] = None
    tariff_rule_reference: Optional[str] = None
    daily_rates_usd: Optional[list[float]] = None
    dispute_contact: Optional[str] = None
    dispute_info_link: Optional[str] = None
    dispute_request_window_days: Optional[int] = None
    dispute_resolution_window_days: Optional[int] = None
    cert_consistent_with_fmc_rules: bool = False
    cert_billing_party_not_at_fault: bool = False
    data_label: str = SYNTHETIC_LABEL


class Finding(BaseModel):
    """One issue found on an invoice."""

    code: str
    severity: Literal["info", "warning", "error"]
    message: str
    citation: Optional[str] = None
    fields: list[str] = Field(default_factory=list)


class InvoiceCheckResult(BaseModel):
    """Outcome of the completeness, timing and discrepancy checks for one invoice."""

    invoice_id: str
    complete: bool
    timely: Optional[bool] = None
    has_discrepancy: Optional[bool] = None  # None when no container record was available
    expected_chargeable_days: Optional[int] = None
    expected_amount_usd: Optional[float] = None
    billed_amount_usd: Optional[float] = None
    amount_delta_usd: Optional[float] = None
    findings: list[Finding] = Field(default_factory=list)
    rule_version: str
    disclaimer: str = (
        "Engineering checklist derived from a reading of 46 CFR Part 541; not legal advice."
    )
