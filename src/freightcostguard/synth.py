"""Deterministic, seeded generator of SYNTHETIC container records and invoices.

Nothing produced here describes a real shipment, container, carrier or invoice.
"""

from __future__ import annotations

import random
import string
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional, Sequence

from . import SYNTHETIC_LABEL
from .billing import AMOUNT_TOLERANCE_USD, ISSUANCE_WINDOW_DAYS, REQUIRED_ELEMENTS
from .models import EVENT_FIELDS, Container, Invoice
from .reference import ref_assess, ref_charge
from .tariffs import TariffBook

DEMO_AS_OF = date(2026, 12, 1)
OWNER_PREFIX = "DEMU"  # fictional owner prefix shared with sibling repositories
CARRIERS = ("Carrier A (illustrative)", "Carrier B (illustrative)", "Carrier C (illustrative)")
PORTS = ("USLAX", "USLGB", "USNYC", "USSAV", "USHOU", "USSEA", "USTIW", "USOAK", "USCHS", "USORF")
CONTAINER_TYPES = (("20DV", 0.20), ("40DV", 0.20), ("40HC", 0.40), ("45HC", 0.05), ("40RF", 0.15))
DEGRADE_KINDS = ("missing_available_date", "stale_gate_out")


def _letter_values() -> dict[str, int]:
    values, value = {}, 10
    for letter in string.ascii_uppercase:
        if value % 11 == 0:  # ISO 6346 skips multiples of 11
            value += 1
        values[letter] = value
        value += 1
    return values


_LETTERS = _letter_values()


def iso6346_check_digit(first_ten: str) -> int:
    """ISO 6346 check digit for a 4-letter prefix + 6-digit serial."""
    total = sum((_LETTERS[ch] if ch.isalpha() else int(ch)) * 2**i for i, ch in enumerate(first_ten))
    return total % 11 % 10


def make_container_id(serial: int, prefix: str = OWNER_PREFIX) -> str:
    body = f"{prefix}{serial:06d}"
    return f"{body}{iso6346_check_digit(body)}"


@dataclass(frozen=True)
class Scenario:
    """One synthetic container with ground truth and the (possibly degraded) observed record."""

    lifecycle: Container  # full "natural" lifecycle, including events after as_of
    truth: Container  # correct, complete events that have occurred as of as_of
    observed: Container  # what the monitoring system sees as of as_of
    issue: Optional[str]  # injected data issue, if any


def _truncate(container: Container, as_of: date) -> Container:
    future = {f: None for f in EVENT_FIELDS if (d := getattr(container, f)) is not None and d > as_of}
    return container.model_copy(update=future)


def generate_scenarios(n: int, seed: int, as_of: date = DEMO_AS_OF, degrade_rate: float = 0.0) -> list[Scenario]:
    """Generate ``n`` synthetic container scenarios. Truth does not depend on ``degrade_rate``."""
    rng = random.Random(seed)
    types, weights = zip(*CONTAINER_TYPES)
    scenarios: list[Scenario] = []
    for i, serial in enumerate(rng.sample(range(100000, 1000000), n)):
        carrier = rng.choice(CARRIERS)
        discharge = as_of - timedelta(days=rng.randint(-2, 30))
        available = discharge + timedelta(days=rng.choice((0, 0, 1, 1, 2)))
        gate_out = available + timedelta(days=min(1 + int(rng.expovariate(1 / 4.0)), 18))
        empty_return = gate_out + timedelta(days=min(1 + int(rng.expovariate(1 / 5.0)), 24))
        lifecycle = Container(
            container_id=make_container_id(serial),
            shipment_id=f"SHP-{i + 1:06d}",
            po_number=f"PO-{10001 + i}",
            bl_number=f"SYNBL{carrier[8]}{serial:06d}",
            carrier=carrier,
            port_code=rng.choice(PORTS),
            container_type=rng.choices(types, weights)[0],
            discharge_date=discharge,
            available_date=available,
            gate_out_date=gate_out,
            empty_return_date=empty_return,
            data_label=SYNTHETIC_LABEL,
        )
        truth = _truncate(lifecycle, as_of)
        selected, kind = rng.random() < degrade_rate, rng.choice(DEGRADE_KINDS)
        observed, issue = truth, None
        if selected and kind == "missing_available_date" and truth.available_date is not None:
            observed, issue = truth.model_copy(update={"available_date": None}), kind
        elif (selected and kind == "stale_gate_out" and truth.gate_out_date is not None
              and truth.empty_return_date is None):
            observed, issue = truth.model_copy(update={"gate_out_date": None}), kind
        scenarios.append(Scenario(lifecycle, truth, observed, issue))
    return scenarios


def generate_containers(n: int, seed: int, as_of: date = DEMO_AS_OF) -> list[Container]:
    """Clean synthetic container records as of ``as_of``."""
    return [s.truth for s in generate_scenarios(n, seed, as_of)]


@dataclass(frozen=True)
class InvoiceCase:
    """A synthetic invoice plus ground truth about the issues it contains."""

    invoice: Invoice
    has_discrepancy: bool  # a stated value conflicts with the reference recomputation
    injected_kind: Optional[str]
    missing_citations: tuple[str, ...]
    late: bool


def generate_invoice_cases(
    scenarios: Sequence[Scenario], book: TariffBook, seed: int, as_of: date = DEMO_AS_OF
) -> list[InvoiceCase]:
    """One synthetic invoice per closed clock with a non-zero true charge, with injected issues.

    Correct values come from the independent reference implementation applied to
    the TRUE events. Ground-truth labels are derived from the final invoice
    fields versus those reference values (see docs/validation_protocol.md).
    """
    rng = random.Random(seed)
    one = timedelta(days=1)
    import_elements = [e for e in REQUIRED_ELEMENTS if e.applies_to in ("all", "import")]
    cases: list[InvoiceCase] = []
    for scenario in scenarios:
        c = scenario.truth
        for charge_type in ("demurrage", "detention"):
            ref = ref_assess(c, charge_type, book, as_of)
            if ref.status != "closed" or ref.charge_usd <= 0:
                continue
            assert ref.start and ref.end and ref.lfd
            rule = book.rule(c.carrier, charge_type)
            fields: dict[str, object] = dict(
                invoice_id=f"INV-SYN-{len(cases) + 1:06d}",
                charge_type=charge_type,
                billing_party=c.carrier,
                billed_party="Example Manufacturing Co. (synthetic)",
                bl_number=c.bl_number,
                container_id=c.container_id,
                port_of_discharge=c.port_code,
                liability_basis="Consignee named on the bill of lading (synthetic)",
                allowed_free_days=rule.free_days_for(c.container_type),
                free_time_start=ref.start + (one if rule.clock_start == "next_day" else timedelta(0)),
                free_time_end=ref.lfd,
                container_available_date=c.available_date,
                charge_start_date=ref.lfd + one,
                charge_end_date=ref.end,
                billed_days=ref.chargeable_days,
                total_amount_usd=ref.charge_usd,
                tariff_rule_reference=f"Illustrative Tariff {book.version}, {charge_type} rule (synthetic)",
                daily_rates_usd=sorted({ref_charge(n, rule, c.container_type) - ref_charge(n - 1, rule, c.container_type)
                                        for n in range(1, ref.chargeable_days + 1)}),
                dispute_contact="disputes@carrier.example",
                dispute_info_link="https://carrier.example/dd-disputes",
                dispute_request_window_days=30,
                dispute_resolution_window_days=30,
                cert_consistent_with_fmc_rules=True,
                cert_billing_party_not_at_fault=True,
                data_label=SYNTHETIC_LABEL,
            )
            kind: Optional[str] = None
            u = rng.random()
            if u < 0.22:
                kind = rng.choice(("extra_days", "inflated_rate", "short_free_time"))
                extra = rng.randint(1, 3 if kind == "extra_days" else 2)
                if kind == "inflated_rate":
                    fields["total_amount_usd"] = round(ref.charge_usd * rng.choice((1.10, 1.25, 1.50)), 2)
                else:
                    fields["billed_days"] = ref.chargeable_days + extra
                    fields["total_amount_usd"] = ref_charge(ref.chargeable_days + extra, rule, c.container_type)
                    if kind == "short_free_time":
                        fields["free_time_end"] = ref.lfd - timedelta(days=extra)
                        fields["charge_start_date"] = ref.lfd - timedelta(days=extra - 1)
            elif u < 0.30:
                kind = "rounding_noise"
                fields["total_amount_usd"] = round(ref.charge_usd + rng.choice((-0.5, -0.25, 0.25, 0.5)), 2)
            late = rng.random() < 0.10
            age = rng.randint(ISSUANCE_WINDOW_DAYS + 1, 60) if late else rng.randint(1, ISSUANCE_WINDOW_DAYS)
            fields["invoice_date"] = ref.end + timedelta(days=age)
            fields["due_date"] = ref.end + timedelta(days=age + 30)
            missing: list[str] = []
            if rng.random() < 0.20:
                for element in rng.sample(import_elements, rng.randint(1, 2)):
                    missing.append(element.citation)
                    for name in element.fields:
                        fields[name] = False if name.startswith("cert_") else None
            invoice = Invoice(**fields)  # type: ignore[arg-type]
            stated_conflict = (
                (invoice.free_time_end is not None and invoice.free_time_end != ref.lfd)
                or (invoice.charge_start_date is not None and invoice.charge_start_date <= ref.lfd)
                or (invoice.billed_days is not None and invoice.billed_days != ref.chargeable_days)
                or (invoice.total_amount_usd is not None
                    and abs(invoice.total_amount_usd - ref.charge_usd) > AMOUNT_TOLERANCE_USD)
            )
            stated_late = (invoice.invoice_date is not None and invoice.charge_end_date is not None
                           and (invoice.invoice_date - invoice.charge_end_date).days > ISSUANCE_WINDOW_DAYS)
            cases.append(InvoiceCase(invoice, stated_conflict, kind, tuple(sorted(missing)), stated_late))
    return cases
