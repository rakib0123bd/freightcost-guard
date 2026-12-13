"""Validation harness: golden cases, reference agreement, detection metrics and
the avoidable-cost SIMULATION. All inputs are synthetic.

See docs/validation_protocol.md for the predefined acceptance criteria. This
module only measures; it never adjusts criteria.
"""

from __future__ import annotations

import json
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional, Sequence

from . import __version__
from .billing import check_invoice
from .models import Assessment, Container
from .reference import ref_active, ref_assess
from .risk import active_assessment, assess_charge
from .synth import DEMO_AS_OF, InvoiceCase, Scenario, generate_invoice_cases, generate_scenarios
from .tariffs import REPO_ROOT, TariffBook, load_tariffs, parse_tariffs

GOLDEN_PATH = REPO_ROOT / "tests" / "fixtures" / "golden_freetime_cases.json"
PROTOCOL = {
    "as_of": DEMO_AS_OF.isoformat(),
    "seed": 20261212,
    "n_scenarios": 2000,
    "degrade_rate": 0.10,
    "headline_response_probability": 0.60,
    "headline_lead_days": 1,
    "grid_response_probability": [0.25, 0.50, 0.75, 1.00],
    "grid_lead_days": [0, 1, 2, 3],
}
AT_RISK = ("high", "critical")
GOLDEN_CARRIER = "Golden Carrier (illustrative)"


# --------------------------------------------------------------------------- V1
def load_golden(path: Path = GOLDEN_PATH) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def evaluate_golden_case(fixture: dict[str, Any], case: dict[str, Any]) -> tuple[Assessment, dict[str, Any]]:
    """Run one golden case; returns the assessment and a dict of mismatching fields."""
    tiers = [{"from_day": t["from_day"], "to_day": t["to_day"], "rate": t["rate"]} for t in fixture["tiers"]]
    rule = {**case["rule"], "tiers": tiers}
    book = parse_tariffs({
        "version": "golden",
        "holidays": fixture["holidays"],
        "risk_thresholds": fixture["risk_thresholds"],
        "projection_horizon_days": fixture["projection_horizon_days"],
        "carriers": {GOLDEN_CARRIER: {case["charge_type"]: rule}},
    })
    container = Container(container_id="DEMU0000017", shipment_id="SHP-000000", carrier=GOLDEN_CARRIER,
                          port_code="USLAX", container_type="40HC", **case["events"])
    actual = assess_charge(container, case["charge_type"], book, date.fromisoformat(case["as_of"]))
    got = actual.model_dump(mode="json")
    mismatches = {k: {"expected": v, "actual": got[k]} for k, v in case["expected"].items() if got[k] != v}
    return actual, mismatches


def run_golden(path: Path = GOLDEN_PATH) -> dict[str, Any]:
    fixture = load_golden(path)
    failures = {}
    for case in fixture["cases"]:
        _, mismatches = evaluate_golden_case(fixture, case)
        if mismatches:
            failures[case["id"]] = mismatches
    total = len(fixture["cases"])
    return {"cases": total, "matched": total - len(failures), "accuracy": (total - len(failures)) / total,
            "failures": failures}


# --------------------------------------------------------------------------- V2
def run_reference_agreement(scenarios: Sequence[Scenario], book: TariffBook, as_of: date) -> dict[str, Any]:
    pairs = agree = 0
    examples: list[str] = []
    for s in scenarios:
        for charge_type in ("demurrage", "detention"):
            prod, ref = assess_charge(s.truth, charge_type, book, as_of), ref_assess(s.truth, charge_type, book, as_of)
            same = (prod.status == ref.status and prod.free_time_expires == ref.lfd
                    and prod.chargeable_days == ref.chargeable_days
                    and abs(prod.accrued_charge_usd - ref.charge_usd) < 0.005
                    and prod.days_remaining == ref.days_remaining and prod.risk_level == ref.risk_level)
            pairs += 1
            agree += same
            if not same and len(examples) < 10:
                examples.append(f"{s.truth.container_id}/{charge_type}")
    return {"pairs": pairs, "agree": agree, "agreement": agree / pairs, "disagreement_examples": examples}


# --------------------------------------------------------------------------- V3
def _prf(tp: int, fp: int, fn: int, tn: int) -> dict[str, Any]:
    return {
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "recall": tp / (tp + fn) if tp + fn else None,
        "precision": tp / (tp + fp) if tp + fp else None,
    }


def run_risk_detection(scenarios: Sequence[Scenario], book: TariffBook, as_of: date, use_observed: bool) -> dict[str, Any]:
    """Compare system risk on the (observed or true) record with reference truth."""
    counts = {"all": [0, 0, 0, 0], "degraded": [0, 0, 0, 0]}
    level_total = level_exact = 0
    by_issue: dict[str, dict[str, int]] = {}
    for s in scenarios:
        truth = ref_active(s.lifecycle, book, as_of)  # reference ignores events dated after as_of
        system = active_assessment(s.observed if use_observed else s.truth, book, as_of)
        true_level = truth.risk_level if truth else None
        system_level = system.risk_level if system else None
        truly, flagged = true_level in AT_RISK, system_level in AT_RISK
        index = 0 if truly and flagged else 1 if flagged else 2 if truly else 3
        counts["all"][index] += 1
        degraded = use_observed and s.issue is not None
        if degraded:
            counts["degraded"][index] += 1
            bucket = by_issue.setdefault(str(s.issue), {"records": 0, "fp": 0, "fn": 0})
            bucket["records"] += 1
            bucket["fp"] += index == 1
            bucket["fn"] += index == 2
        if truth is not None:
            level_total += 1
            level_exact += system_level == true_level
    return {
        "scenarios": len(scenarios),
        "open_clocks_truth": level_total,
        "at_risk": _prf(*counts["all"]),
        "at_risk_degraded_subset": _prf(*counts["degraded"]),
        "degraded_records": sum(counts["degraded"]),
        "by_issue": by_issue,
        "level_accuracy": level_exact / level_total if level_total else None,
    }


# --------------------------------------------------------------------------- V4
def run_billing_detection(cases: Sequence[InvoiceCase], scenarios: Sequence[Scenario], book: TariffBook) -> dict[str, Any]:
    """Check every synthetic invoice against the OBSERVED container record."""
    by_container = {s.observed.container_id: s for s in scenarios}
    by_bl = {s.observed.bl_number: s for s in scenarios}
    disc, incomplete, late = [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]
    element_exact = element_total = unmatched = disc_fp_degraded = 0
    kinds: dict[str, dict[str, int]] = {}

    def tally(box: list[int], truth: bool, flagged: bool) -> int:
        index = 0 if truth and flagged else 1 if flagged else 2 if truth else 3
        box[index] += 1
        return index

    for case in cases:
        invoice = case.invoice
        # Match the way a user would: by container number, else by bill of lading.
        scenario = by_container.get(invoice.container_id or "") or by_bl.get(invoice.bl_number)
        unmatched += scenario is None
        result = check_invoice(invoice, scenario.observed if scenario else None, book)
        flagged = bool(result.has_discrepancy)
        index = tally(disc, case.has_discrepancy, flagged)
        disc_fp_degraded += index == 1 and scenario is not None and scenario.issue is not None
        bucket = kinds.setdefault(case.injected_kind or "none", {"invoices": 0, "labelled_discrepant": 0, "flagged": 0})
        bucket["invoices"] += 1
        bucket["labelled_discrepant"] += case.has_discrepancy
        bucket["flagged"] += flagged
        tally(incomplete, bool(case.missing_citations), not result.complete)
        tally(late, case.late, result.timely is False)
        if case.missing_citations:
            reported = tuple(sorted(f.citation or "" for f in result.findings if f.code == "MISSING_REQUIRED_ELEMENT"))
            element_total += 1
            element_exact += reported == case.missing_citations
    return {
        "invoices": len(cases),
        "unmatched_invoices": unmatched,
        "discrepancy": _prf(*disc),
        "discrepancy_false_positives_on_degraded_records": disc_fp_degraded,
        "discrepancy_by_injected_kind": kinds,
        "incomplete": _prf(*incomplete),
        "invoices_with_missing_elements": element_total,
        "missing_element_exact_match": element_exact / element_total if element_total else None,
        "late_issuance": _prf(*late),
    }


# --------------------------------------------------------------------------- V5
def first_alert_day(container: Container, charge_type: str, book: TariffBook, horizon: date) -> Optional[date]:
    """First day the system would rate this (never-closed) clock high/critical.

    Closed form of evaluating the clock day by day up to ``horizon``; the
    equivalence is checked in tests/test_validation.py.
    """
    assessment = assess_charge(container, charge_type, book, horizon)
    if assessment.status != "open" or assessment.free_time_expires is None or assessment.clock_start_event is None:
        return None
    alert_threshold = assessment.free_time_expires - timedelta(days=book.thresholds.high_max_days)
    return max(assessment.clock_start_event, alert_threshold)


def _lifecycle_cost(container: Container, book: TariffBook) -> float:
    """Total D&D for a complete lifecycle, priced by the reference implementation."""
    assert container.empty_return_date is not None
    return sum(ref_assess(container, ct, book, container.empty_return_date).charge_usd
               for ct in ("demurrage", "detention"))


def simulate_policy(scenarios: Sequence[Scenario], book: TariffBook, seed: int, p_response: float, lead_days: int) -> dict[str, Any]:
    """SIMULATION: compare 'no monitoring' with 'act on alerts' over full synthetic lifecycles."""
    rng = random.Random(seed)
    lead = timedelta(days=lead_days)
    baseline = monitored = 0.0
    acted_clocks = 0
    for s in scenarios:
        life = s.lifecycle
        assert life.available_date and life.gate_out_date and life.empty_return_date
        horizon = life.empty_return_date
        u_dem, u_det = rng.random(), rng.random()  # common random numbers across grid cells
        baseline += _lifecycle_cost(life, book)
        # What the system sees while the container sits at the terminal (never told about gate-out here).
        at_terminal = life.model_copy(update={
            "available_date": None if s.issue == "missing_available_date" else life.available_date,
            "gate_out_date": None, "empty_return_date": None})
        gate_out = life.gate_out_date
        alert = first_alert_day(at_terminal, "demurrage", book, horizon)
        if alert is not None and u_dem < p_response:
            acted = min(gate_out, max(alert + lead, life.available_date))
            acted_clocks += acted < gate_out
            gate_out = acted
        empty_return = gate_out + (life.empty_return_date - life.gate_out_date)  # street dwell preserved
        if s.issue != "stale_gate_out":  # otherwise the system never learns the detention clock started
            on_street = life.model_copy(update={"gate_out_date": gate_out, "empty_return_date": None})
            alert = first_alert_day(on_street, "detention", book, max(horizon, empty_return))
            if alert is not None and u_det < p_response:
                acted = min(empty_return, max(alert + lead, gate_out))
                acted_clocks += acted < empty_return
                empty_return = acted
        monitored += _lifecycle_cost(
            life.model_copy(update={"gate_out_date": gate_out, "empty_return_date": empty_return}), book)
    avoided = baseline - monitored
    return {
        "p_response": p_response, "lead_days": lead_days,
        "baseline_cost_usd": round(baseline, 2), "monitored_cost_usd": round(monitored, 2),
        "avoided_cost_usd": round(avoided, 2),
        "avoided_pct": round(100 * avoided / baseline, 2) if baseline else 0.0,
        "clocks_acted_on": acted_clocks,
    }


# ----------------------------------------------------------------------- driver
def _criterion(name: str, description: str, passed: bool, observed: str) -> dict[str, Any]:
    return {"id": name, "criterion": description, "observed": observed, "passed": bool(passed)}


def run_validation(tariffs_path: Optional[Path] = None, golden_path: Path = GOLDEN_PATH) -> dict[str, Any]:
    """Run the full protocol and return a JSON-serialisable metrics document."""
    from datetime import datetime, timezone

    book = load_tariffs(tariffs_path)
    as_of, seed, n = DEMO_AS_OF, PROTOCOL["seed"], PROTOCOL["n_scenarios"]
    scenarios = generate_scenarios(n, seed, as_of, PROTOCOL["degrade_rate"])
    golden = run_golden(golden_path)
    agreement = run_reference_agreement(scenarios, book, as_of)
    risk_clean = run_risk_detection(scenarios, book, as_of, use_observed=False)
    risk_degraded = run_risk_detection(scenarios, book, as_of, use_observed=True)
    cases = generate_invoice_cases(scenarios, book, seed + 1, as_of)
    billing = run_billing_detection(cases, scenarios, book)
    headline = simulate_policy(scenarios, book, seed + 2, PROTOCOL["headline_response_probability"],
                               PROTOCOL["headline_lead_days"])
    grid = [simulate_policy(scenarios, book, seed + 2, p, lead)
            for p in PROTOCOL["grid_response_probability"] for lead in PROTOCOL["grid_lead_days"]]
    repeat = simulate_policy(scenarios, book, seed + 2, PROTOCOL["headline_response_probability"],
                             PROTOCOL["headline_lead_days"])

    def fmt(value: Optional[float]) -> str:
        return "n/a" if value is None else f"{value:.4f}"

    rc, rd, bd = risk_clean["at_risk"], risk_degraded["at_risk"], billing["discrepancy"]
    bi, bl = billing["incomplete"], billing["late_issuance"]
    criteria = [
        _criterion("AC1", "Golden cases: 100% exact match", golden["accuracy"] == 1.0,
                   f"{golden['matched']}/{golden['cases']} matched"),
        _criterion("AC2", "Production vs reference agreement = 100%", agreement["agreement"] == 1.0,
                   f"{agreement['agree']}/{agreement['pairs']} pairs agree"),
        _criterion("AC3", "Clean feed: at-risk recall = 1, precision = 1, level accuracy = 100%",
                   rc["recall"] == 1.0 and rc["precision"] == 1.0 and risk_clean["level_accuracy"] == 1.0,
                   f"recall {fmt(rc['recall'])}, precision {fmt(rc['precision'])}, "
                   f"level accuracy {fmt(risk_clean['level_accuracy'])}"),
        _criterion("AC4", "Degraded feed: at-risk recall >= 0.95 and precision >= 0.90",
                   (rd["recall"] or 0) >= 0.95 and (rd["precision"] or 0) >= 0.90,
                   f"recall {fmt(rd['recall'])}, precision {fmt(rd['precision'])} (FP {rd['fp']}, FN {rd['fn']})"),
        _criterion("AC5", "Billing discrepancy: recall >= 0.98 and precision >= 0.90",
                   (bd["recall"] or 0) >= 0.98 and (bd["precision"] or 0) >= 0.90,
                   f"recall {fmt(bd['recall'])}, precision {fmt(bd['precision'])} (FP {bd['fp']}, FN {bd['fn']})"),
        _criterion("AC6", "Completeness and late issuance: recall = 1, precision = 1; element exact match = 100%",
                   bi["recall"] == 1.0 and bi["precision"] == 1.0 and billing["missing_element_exact_match"] == 1.0
                   and bl["recall"] == 1.0 and bl["precision"] == 1.0,
                   f"incomplete recall {fmt(bi['recall'])} / precision {fmt(bi['precision'])}; element exact match "
                   f"{fmt(billing['missing_element_exact_match'])}; late recall {fmt(bl['recall'])} / "
                   f"precision {fmt(bl['precision'])}"),
        _criterion("AC7", "Simulation sanity: monitored <= baseline in every grid cell; reproducible from seed",
                   all(g["monitored_cost_usd"] <= g["baseline_cost_usd"] for g in grid) and repeat == headline,
                   f"{sum(g['monitored_cost_usd'] <= g['baseline_cost_usd'] for g in grid)}/{len(grid)} cells OK; "
                   f"repeat run identical: {repeat == headline}"),
    ]
    return {
        "schema": "freightcostguard.validation_metrics/v1",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "package_version": __version__,
        "rule_version": book.rule_version,
        "data_label": "synthetic",
        "disclaimer": ("All inputs are synthetic and all tariffs are illustrative. These metrics describe software "
                       "behaviour on generated data; they are not evidence of real-world accuracy or savings."),
        "protocol": PROTOCOL,
        "deadline_accuracy_golden": golden,
        "reference_agreement": agreement,
        "risk_detection_clean": risk_clean,
        "risk_detection_degraded": risk_degraded,
        "billing": billing,
        "simulation": {
            "label": "SIMULATION on synthetic data - not evidence of real-world savings",
            "assumptions": [
                "No monitoring: pickup and empty return occur on the generator's natural dates.",
                "Act on alerts: on the first high/critical day an alert is raised; with probability p the team "
                "completes the move lead_days after the alert unless the natural date is earlier.",
                "Street dwell time is preserved when pickup moves earlier.",
                "No detention alert when the gate-out event never reaches the system (injected feed issue).",
                "No trucking capacity, appointment, congestion or expediting-cost model.",
                "p and lead_days are assumed, not measured; the avoided percentage mostly restates them.",
            ],
            "headline": headline,
            "grid": grid,
        },
        "acceptance_criteria": criteria,
        "all_criteria_passed": all(c["passed"] for c in criteria),
    }
