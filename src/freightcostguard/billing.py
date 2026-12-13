"""Invoice checks: information completeness, issuance timing and discrepancies.

The completeness checklist is an ENGINEERING CHECKLIST derived from the
author's reading of the public text of 46 CFR Part 541 (U.S. Federal Maritime
Commission, "Demurrage and Detention Billing Requirements", 89 FR 14362,
Feb. 26, 2024). It is NOT legal advice and may be incomplete or out of date.
See docs/methodology.md for what was verified, when, and against which source.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from .models import EVENT_FIELDS, Container, Finding, Invoice, InvoiceCheckResult
from .risk import assess_charge
from .tariffs import TariffBook

ISSUANCE_WINDOW_DAYS = 30  # 46 CFR 541.7(a): calendar days from the date the charge was last incurred
MIN_DISPUTE_REQUEST_DAYS = 30  # 46 CFR 541.8(a)
RESOLUTION_TARGET_DAYS = 30  # 46 CFR 541.8(b)
AMOUNT_TOLERANCE_USD = 1.00


@dataclass(frozen=True)
class RequiredElement:
    """One minimum invoice information element and the record fields that carry it."""

    citation: str
    label: str
    fields: tuple[str, ...]
    applies_to: str = "all"  # "all", "import" or "export"


REQUIRED_ELEMENTS: tuple[RequiredElement, ...] = (
    RequiredElement("46 CFR 541.6(a)(1)", "Bill of lading number(s)", ("bl_number",)),
    RequiredElement("46 CFR 541.6(a)(2)", "Container number(s)", ("container_id",)),
    RequiredElement("46 CFR 541.6(a)(3)", "Port(s) of discharge (imports)", ("port_of_discharge",), "import"),
    RequiredElement("46 CFR 541.6(a)(4)", "Basis for why the billed party is the proper party and liable",
                    ("liability_basis",)),
    RequiredElement("46 CFR 541.6(b)(1)", "Invoice date", ("invoice_date",)),
    RequiredElement("46 CFR 541.6(b)(2)", "Invoice due date", ("due_date",)),
    RequiredElement("46 CFR 541.6(b)(3)", "Allowed free time in days", ("allowed_free_days",)),
    RequiredElement("46 CFR 541.6(b)(4)", "Start date of free time", ("free_time_start",)),
    RequiredElement("46 CFR 541.6(b)(5)", "End date of free time", ("free_time_end",)),
    RequiredElement("46 CFR 541.6(b)(6)", "Container availability date (imports)",
                    ("container_available_date",), "import"),
    RequiredElement("46 CFR 541.6(b)(7)", "Earliest return date (exports)", ("earliest_return_date",), "export"),
    RequiredElement("46 CFR 541.6(b)(8)", "Specific date(s) for which the charge was assessed",
                    ("charge_start_date", "charge_end_date")),
    RequiredElement("46 CFR 541.6(c)(1)", "Total amount due", ("total_amount_usd",)),
    RequiredElement("46 CFR 541.6(c)(2)", "Applicable detention/demurrage rule (tariff, schedule or contract reference)",
                    ("tariff_rule_reference",)),
    RequiredElement("46 CFR 541.6(c)(3)", "Specific rate(s) under that rule", ("daily_rates_usd",)),
    RequiredElement("46 CFR 541.6(d)(1)", "Contact information for questions and fee mitigation/refund/waiver requests",
                    ("dispute_contact",)),
    RequiredElement("46 CFR 541.6(d)(2)", "Digital link (URL, QR code or digital watermark) to the dispute documentation page",
                    ("dispute_info_link",)),
    RequiredElement("46 CFR 541.6(d)(3)", "Defined timeframes to request and to resolve fee mitigation/refund/waiver",
                    ("dispute_request_window_days", "dispute_resolution_window_days")),
    RequiredElement("46 CFR 541.6(e)(1)", "Statement that charges are consistent with FMC D&D rules (incl. 46 CFR 545.5)",
                    ("cert_consistent_with_fmc_rules",)),
    RequiredElement("46 CFR 541.6(e)(2)", "Statement that the billing party's performance did not cause or contribute to the charges",
                    ("cert_billing_party_not_at_fault",)),
)


def _is_missing(value: object) -> bool:
    return value is None or value is False or (isinstance(value, (str, list)) and len(value) == 0)


def missing_elements(invoice: Invoice) -> list[RequiredElement]:
    """Required elements whose fields are absent or empty on the invoice."""
    return [
        element
        for element in REQUIRED_ELEMENTS
        if element.applies_to in ("all", invoice.trade_direction)
        and any(_is_missing(getattr(invoice, name)) for name in element.fields)
    ]


def check_completeness(invoice: Invoice) -> list[Finding]:
    """Findings for missing minimum information elements and timing rules."""
    findings = [
        Finding(
            code="MISSING_REQUIRED_ELEMENT", severity="error", citation=element.citation,
            fields=[n for n in element.fields if _is_missing(getattr(invoice, n))],
            message=f"Missing: {element.label}.",
        )
        for element in missing_elements(invoice)
    ]
    if invoice.invoice_date and invoice.charge_end_date:
        age = (invoice.invoice_date - invoice.charge_end_date).days
        if age > ISSUANCE_WINDOW_DAYS:
            findings.append(Finding(
                code="LATE_ISSUANCE", severity="error", citation="46 CFR 541.7(a)",
                fields=["invoice_date", "charge_end_date"],
                message=(f"Invoice dated {age} calendar days after the charge was last incurred "
                         f"(window: {ISSUANCE_WINDOW_DAYS} calendar days)."),
            ))
    if (invoice.dispute_request_window_days is not None
            and invoice.dispute_request_window_days < MIN_DISPUTE_REQUEST_DAYS):
        findings.append(Finding(
            code="DISPUTE_WINDOW_TOO_SHORT", severity="error", citation="46 CFR 541.8(a)",
            fields=["dispute_request_window_days"],
            message=(f"Dispute request window is {invoice.dispute_request_window_days} days; "
                     f"at least {MIN_DISPUTE_REQUEST_DAYS} calendar days from issuance must be allowed."),
        ))
    if (invoice.dispute_resolution_window_days is not None
            and invoice.dispute_resolution_window_days > RESOLUTION_TARGET_DAYS):
        findings.append(Finding(
            code="RESOLUTION_WINDOW_OVER_30_DAYS", severity="warning", citation="46 CFR 541.8(b)",
            fields=["dispute_resolution_window_days"],
            message="Stated resolution timeframe exceeds 30 calendar days (permitted only if both parties agree).",
        ))
    if invoice.invoice_date and invoice.due_date and invoice.due_date < invoice.invoice_date:
        findings.append(Finding(code="DUE_DATE_BEFORE_INVOICE_DATE", severity="warning",
                                fields=["due_date"], message="Due date is earlier than the invoice date."))
    return findings


def check_discrepancy(
    invoice: Invoice, container: Container, book: TariffBook, tolerance_usd: float = AMOUNT_TOLERANCE_USD
) -> tuple[list[Finding], Optional[int], Optional[float]]:
    """Recompute the charge from container events + tariff and compare with the invoice.

    Returns (findings, expected_chargeable_days, expected_amount_usd). When the
    end event is not on file, the invoice's own charge end date is used as the
    end of the clock and an informational finding records that assumption.
    """
    findings: list[Finding] = []
    event_dates = [d for name in EVENT_FIELDS if (d := getattr(container, name)) is not None]
    if not event_dates:
        return [Finding(code="CANNOT_RECOMPUTE", severity="warning",
                        message="No container events on file; cannot recompute this charge.")], None, None
    latest_event: date = max(event_dates)  # evaluating here treats every recorded event as having occurred
    assessment = assess_charge(container, invoice.charge_type, book, latest_event)
    if assessment.status == "open" and invoice.charge_end_date is not None:
        assessment = assess_charge(container, invoice.charge_type, book, invoice.charge_end_date)
        findings.append(Finding(code="END_EVENT_NOT_ON_FILE", severity="info",
                                message="Clock end event not on file; recomputed through the invoice's charge end date."))
    if assessment.free_time_expires is None or (assessment.status == "open" and invoice.charge_end_date is None):
        findings.append(Finding(code="CANNOT_RECOMPUTE", severity="warning",
                                message="Not enough event data on file to recompute this charge."))
        return findings, None, None
    days, amount, lfd = assessment.chargeable_days, assessment.accrued_charge_usd, assessment.free_time_expires
    if invoice.bl_number and container.bl_number and invoice.bl_number != container.bl_number:
        findings.append(Finding(code="BL_NUMBER_MISMATCH", severity="warning", fields=["bl_number"],
                                message=f"Invoice BL {invoice.bl_number} differs from BL on file {container.bl_number}."))
    if invoice.free_time_end is not None and invoice.free_time_end != lfd:
        findings.append(Finding(code="FREE_TIME_END_MISMATCH", severity="error", fields=["free_time_end"],
                                message=f"Invoice free time ends {invoice.free_time_end}; recomputed last free day is {lfd}."))
    if invoice.charge_start_date is not None and invoice.charge_start_date <= lfd:
        findings.append(Finding(code="CHARGED_WITHIN_FREE_TIME", severity="error", fields=["charge_start_date"],
                                message=f"Charges start {invoice.charge_start_date}, on or before the recomputed last free day {lfd}."))
    if invoice.billed_days is not None and invoice.billed_days != days:
        findings.append(Finding(code="BILLED_DAYS_MISMATCH", severity="error", fields=["billed_days"],
                                message=f"Billed {invoice.billed_days} day(s); recomputed {days} chargeable day(s)."))
    if invoice.total_amount_usd is not None and abs(invoice.total_amount_usd - amount) > tolerance_usd:
        direction = "over" if invoice.total_amount_usd > amount else "under"
        findings.append(Finding(code="AMOUNT_MISMATCH", severity="error", fields=["total_amount_usd"],
                                message=(f"Billed USD {invoice.total_amount_usd:,.2f} vs recomputed USD {amount:,.2f} "
                                         f"({direction}-billed by USD {abs(invoice.total_amount_usd - amount):,.2f}).")))
    return findings, days, amount


DISCREPANCY_CODES = frozenset(
    {"FREE_TIME_END_MISMATCH", "CHARGED_WITHIN_FREE_TIME", "BILLED_DAYS_MISMATCH", "AMOUNT_MISMATCH"}
)


def check_invoice(invoice: Invoice, container: Optional[Container], book: TariffBook) -> InvoiceCheckResult:
    """Run every invoice check and summarise the outcome."""
    findings = check_completeness(invoice)
    codes = {f.code for f in findings}
    result = InvoiceCheckResult(
        invoice_id=invoice.invoice_id,
        complete="MISSING_REQUIRED_ELEMENT" not in codes,
        timely=None if not (invoice.invoice_date and invoice.charge_end_date) else "LATE_ISSUANCE" not in codes,
        billed_amount_usd=invoice.total_amount_usd,
        rule_version=book.rule_version,
    )
    if container is not None:
        extra, days, amount = check_discrepancy(invoice, container, book)
        findings.extend(extra)
        result.expected_chargeable_days, result.expected_amount_usd = days, amount
        if amount is not None:
            result.has_discrepancy = any(f.code in DISCREPANCY_CODES for f in extra)
            if invoice.total_amount_usd is not None:
                result.amount_delta_usd = round(invoice.total_amount_usd - amount, 2)
    result.findings = findings
    return result
