"""Invoice checks: completeness checklist, issuance timing and billing discrepancies.

The reference container is worked by hand under the illustrative "Carrier B" demurrage
rule (calendar days, clock starts the same day, 4 free days, 40HC rates USD 170/day for
chargeable days 1-3 and USD 260/day for days 4-7):

    available  Tue 2026-11-03  -> free days are 3, 4, 5, 6 Nov -> last free day 2026-11-06
    gate-out   Thu 2026-11-12  -> chargeable days 7..12 Nov = 6 days
    charge     3 x 170 + 3 x 260 = USD 1,290.00
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from freightcostguard.billing import (
    AMOUNT_TOLERANCE_USD,
    ISSUANCE_WINDOW_DAYS,
    REQUIRED_ELEMENTS,
    check_completeness,
    check_invoice,
    missing_elements,
)
from freightcostguard.models import Invoice

CHARGE_END = date(2026, 11, 12)
IMPORT_ELEMENTS = [e for e in REQUIRED_ELEMENTS if e.applies_to in ("all", "import")]


@pytest.fixture()
def container(make_container):
    return make_container(carrier="Carrier B (illustrative)", bl_number="SYNBLB123456",
                          discharge_date=date(2026, 11, 2), available_date=date(2026, 11, 3),
                          gate_out_date=CHARGE_END, empty_return_date=date(2026, 11, 13))


def make_invoice(**overrides) -> Invoice:
    base = dict(
        invoice_id="INV-TEST-000001", charge_type="demurrage", billing_party="Carrier B (illustrative)",
        billed_party="Example Manufacturing Co. (synthetic)", bl_number="SYNBLB123456", container_id="DEMU1234560",
        port_of_discharge="USLAX", liability_basis="Consignee named on the bill of lading (synthetic)",
        invoice_date=date(2026, 11, 20), due_date=date(2026, 12, 20), allowed_free_days=4,
        free_time_start=date(2026, 11, 3), free_time_end=date(2026, 11, 6),
        container_available_date=date(2026, 11, 3), charge_start_date=date(2026, 11, 7), charge_end_date=CHARGE_END,
        billed_days=6, total_amount_usd=1290.00, tariff_rule_reference="Illustrative Tariff, demurrage rule (synthetic)",
        daily_rates_usd=[170.0, 260.0], dispute_contact="disputes@carrier.example",
        dispute_info_link="https://carrier.example/dd-disputes", dispute_request_window_days=30,
        dispute_resolution_window_days=30, cert_consistent_with_fmc_rules=True, cert_billing_party_not_at_fault=True,
    )
    return Invoice(**{**base, **overrides})


def codes(result) -> set[str]:
    return {f.code for f in result.findings}


# ------------------------------------------------------------- the clean case
def test_correct_complete_invoice_raises_nothing(container, book):
    result = check_invoice(make_invoice(), container, book)
    assert result.findings == []
    assert result.complete is True and result.timely is True and result.has_discrepancy is False
    assert result.expected_chargeable_days == 6
    assert result.expected_amount_usd == 1290.00
    assert result.amount_delta_usd == 0.0
    assert result.rule_version == book.rule_version
    assert "not legal advice" in result.disclaimer


# --------------------------------------------------------------- completeness
def test_checklist_has_twenty_uniquely_cited_elements_of_541_6():
    citations = [e.citation for e in REQUIRED_ELEMENTS]
    assert len(citations) == 20 and len(set(citations)) == 20
    assert all(c.startswith("46 CFR 541.6(") for c in citations)
    paragraphs = [c.removeprefix("46 CFR 541.6(")[0] for c in citations]  # "a".."e"
    assert {p: paragraphs.count(p) for p in "abcde"} == {"a": 4, "b": 8, "c": 3, "d": 3, "e": 2}


@pytest.mark.parametrize("element", IMPORT_ELEMENTS, ids=lambda e: e.citation)
def test_each_missing_element_is_reported_with_its_citation(element, container, book):
    blanked = {name: (False if name.startswith("cert_") else None) for name in element.fields}
    invoice = make_invoice(**blanked)
    assert [e.citation for e in missing_elements(invoice)] == [element.citation]
    result = check_invoice(invoice, container, book)
    assert result.complete is False
    finding = next(f for f in result.findings if f.code == "MISSING_REQUIRED_ELEMENT")
    assert finding.citation == element.citation and finding.severity == "error"
    assert set(finding.fields) == set(element.fields)


def test_empty_strings_and_empty_lists_count_as_missing():
    invoice = make_invoice(bl_number="", daily_rates_usd=[])
    assert {e.citation for e in missing_elements(invoice)} == {"46 CFR 541.6(a)(1)", "46 CFR 541.6(c)(3)"}


def test_import_and_export_invoices_require_different_elements():
    imported = make_invoice(earliest_return_date=None)
    assert missing_elements(imported) == []  # earliest return date is an export-only element

    exported = make_invoice(trade_direction="export", port_of_discharge=None, container_available_date=None)
    assert [e.citation for e in missing_elements(exported)] == ["46 CFR 541.6(b)(7)"]
    assert missing_elements(exported.model_copy(update={"earliest_return_date": date(2026, 11, 1)})) == []


def test_partially_present_multi_field_element_lists_only_the_absent_field():
    findings = check_completeness(make_invoice(dispute_resolution_window_days=None))
    assert len(findings) == 1
    assert findings[0].citation == "46 CFR 541.6(d)(3)" and findings[0].fields == ["dispute_resolution_window_days"]


# --------------------------------------------------------------------- timing
def test_issuance_window_boundary_is_thirty_calendar_days(container, book):
    on_time = make_invoice(invoice_date=CHARGE_END + timedelta(days=ISSUANCE_WINDOW_DAYS), due_date=date(2027, 1, 30))
    result = check_invoice(on_time, container, book)
    assert result.timely is True and "LATE_ISSUANCE" not in codes(result)

    late = make_invoice(invoice_date=CHARGE_END + timedelta(days=ISSUANCE_WINDOW_DAYS + 1), due_date=date(2027, 1, 30))
    result = check_invoice(late, container, book)
    assert result.timely is False
    finding = next(f for f in result.findings if f.code == "LATE_ISSUANCE")
    assert finding.citation == "46 CFR 541.7(a)" and "31 calendar days" in finding.message


def test_timeliness_is_unknown_when_a_date_is_missing(container, book):
    assert check_invoice(make_invoice(invoice_date=None), container, book).timely is None
    assert check_invoice(make_invoice(charge_end_date=None), container, book).timely is None


def test_dispute_windows_and_due_date_sanity():
    short = check_completeness(make_invoice(dispute_request_window_days=29))
    assert [(f.code, f.severity, f.citation) for f in short] == [("DISPUTE_WINDOW_TOO_SHORT", "error", "46 CFR 541.8(a)")]

    slow = check_completeness(make_invoice(dispute_resolution_window_days=45))
    assert [(f.code, f.severity) for f in slow] == [("RESOLUTION_WINDOW_OVER_30_DAYS", "warning")]

    backwards = check_completeness(make_invoice(due_date=date(2026, 11, 19)))
    assert [f.code for f in backwards] == ["DUE_DATE_BEFORE_INVOICE_DATE"]


# ---------------------------------------------------------------- discrepancies
def test_extra_billed_days_and_amount_are_flagged(container, book):
    # Two extra days at the tier-2 rate: 1,290 + 2 x 260 = 1,810
    result = check_invoice(make_invoice(billed_days=8, total_amount_usd=1810.00), container, book)
    assert codes(result) == {"BILLED_DAYS_MISMATCH", "AMOUNT_MISMATCH"}
    assert result.has_discrepancy is True
    assert result.expected_chargeable_days == 6 and result.amount_delta_usd == 520.00
    assert "over-billed by USD 520.00" in next(f.message for f in result.findings if f.code == "AMOUNT_MISMATCH")


def test_amount_tolerance_boundary(container, book):
    within = check_invoice(make_invoice(total_amount_usd=1290.00 + AMOUNT_TOLERANCE_USD), container, book)
    assert within.has_discrepancy is False and within.findings == []

    over = check_invoice(make_invoice(total_amount_usd=1291.01), container, book)
    assert codes(over) == {"AMOUNT_MISMATCH"} and over.has_discrepancy is True

    under = check_invoice(make_invoice(total_amount_usd=1000.00), container, book)
    assert "under-billed by USD 290.00" in under.findings[0].message and under.amount_delta_usd == -290.00


def test_shortened_free_time_is_flagged(container, book):
    invoice = make_invoice(free_time_end=date(2026, 11, 5), charge_start_date=date(2026, 11, 6))
    result = check_invoice(invoice, container, book)
    assert codes(result) == {"FREE_TIME_END_MISMATCH", "CHARGED_WITHIN_FREE_TIME"}
    assert result.has_discrepancy is True


def test_bl_mismatch_is_a_warning_but_not_a_charge_discrepancy(container, book):
    result = check_invoice(make_invoice(bl_number="SYNBLB999999"), container, book)
    assert [(f.code, f.severity) for f in result.findings] == [("BL_NUMBER_MISMATCH", "warning")]
    assert result.has_discrepancy is False


def test_without_a_container_record_discrepancy_is_unknown_not_false(book):
    result = check_invoice(make_invoice(), None, book)
    assert result.has_discrepancy is None and result.expected_amount_usd is None
    assert result.complete is True and result.timely is True


def test_container_without_events_cannot_be_recomputed(make_container, book):
    result = check_invoice(make_invoice(), make_container(carrier="Carrier B (illustrative)"), book)
    assert codes(result) == {"CANNOT_RECOMPUTE"}
    assert result.has_discrepancy is None and result.expected_chargeable_days is None


def test_missing_end_event_falls_back_to_invoice_charge_end_date(container, book):
    still_at_terminal = container.model_copy(update={"gate_out_date": None, "empty_return_date": None})
    result = check_invoice(make_invoice(), still_at_terminal, book)
    assert [(f.code, f.severity) for f in result.findings] == [("END_EVENT_NOT_ON_FILE", "info")]
    assert result.expected_chargeable_days == 6 and result.expected_amount_usd == 1290.00
    assert result.has_discrepancy is False
