"""The validation harness itself, and the consistency of the committed validation results."""

from __future__ import annotations

import json

import pytest

from freightcostguard import validation as v
from freightcostguard.synth import DEMO_AS_OF, generate_invoice_cases, generate_scenarios

from conftest import REPO_ROOT

METRICS_PATH = REPO_ROOT / "reports" / "validation_metrics.json"


@pytest.fixture(scope="module")
def scenarios():
    return generate_scenarios(300, 99, DEMO_AS_OF, degrade_rate=0.1)


# ---------------------------------------------------------------- metric maths
def test_precision_recall_hand_checked():
    # 8 true positives, 2 false positives, 1 false negative, 5 true negatives
    m = v._prf(8, 2, 1, 5)
    assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (8, 2, 1, 5)
    assert m["recall"] == pytest.approx(8 / 9) and m["precision"] == pytest.approx(0.8)


def test_precision_recall_undefined_when_denominator_is_zero():
    m = v._prf(0, 0, 0, 10)
    assert m["recall"] is None and m["precision"] is None
    assert v._prf(0, 3, 0, 0)["precision"] == 0.0 and v._prf(0, 3, 0, 0)["recall"] is None


# ---------------------------------------------------------------- golden cases
def test_all_golden_cases_match_and_carry_reasoning():
    fixture = v.load_golden()
    cases = fixture["cases"]
    assert len(cases) == 23 and len({c["id"] for c in cases}) == 23
    assert all(len(c.get("reasoning", "")) > 20 for c in cases)  # every expected value is justified in words
    result = v.run_golden()
    assert (result["cases"], result["matched"], result["accuracy"]) == (23, 23, 1.0)
    assert not result["failures"]


# ------------------------------------------------------------ harness sections
def test_production_and_reference_implementations_agree(scenarios, book):
    result = v.run_reference_agreement(scenarios, book, DEMO_AS_OF)
    assert result["pairs"] == 2 * len(scenarios)  # one demurrage and one detention clock per container
    assert result["agree"] == result["pairs"] and result["agreement"] == 1.0
    assert result["disagreement_examples"] == []


def test_risk_detection_counts_are_internally_consistent(scenarios, book):
    clean = v.run_risk_detection(scenarios, book, DEMO_AS_OF, use_observed=False)
    degraded = v.run_risk_detection(scenarios, book, DEMO_AS_OF, use_observed=True)
    for result in (clean, degraded):
        counts = result["at_risk"]
        assert result["scenarios"] == len(scenarios)
        assert counts["tp"] + counts["fp"] + counts["fn"] + counts["tn"] > 0
        assert counts["recall"] is None or 0.0 <= counts["recall"] <= 1.0
    assert clean["at_risk"]["fn"] == 0 and clean["at_risk"]["recall"] == 1.0  # nothing truly at risk is missed
    assert clean["degraded_records"] == 0 or clean["at_risk_degraded_subset"]["fn"] == 0
    assert degraded["degraded_records"] == sum(1 for s in scenarios if s.issue)


def test_billing_detection_on_fresh_cases(scenarios, book):
    cases = generate_invoice_cases(scenarios, book, 100, DEMO_AS_OF)
    result = v.run_billing_detection(cases, scenarios, book)
    assert result["invoices"] == len(cases) > 0 and result["unmatched_invoices"] == 0
    assert result["incomplete"]["recall"] == 1.0 and result["incomplete"]["precision"] == 1.0
    assert result["late_issuance"]["recall"] == 1.0 and result["late_issuance"]["precision"] == 1.0
    assert result["missing_element_exact_match"] == 1.0
    assert result["discrepancy"]["fn"] == 0  # every injected over-billing is caught
    assert result["incomplete"]["tp"] == sum(1 for c in cases if c.missing_citations)
    assert result["late_issuance"]["tp"] == sum(1 for c in cases if c.late)


def test_simulation_is_reproducible_bounded_and_monotone_in_response(scenarios, book):
    none = v.simulate_policy(scenarios, book, 5, 0.0, 1)
    assert none["clocks_acted_on"] == 0 and none["avoided_cost_usd"] == 0.0
    assert none["monitored_cost_usd"] == none["baseline_cost_usd"] > 0  # nobody acts -> nothing is avoided

    some = v.simulate_policy(scenarios, book, 5, 0.6, 1)
    assert some == v.simulate_policy(scenarios, book, 5, 0.6, 1)
    full = v.simulate_policy(scenarios, book, 5, 1.0, 1)
    assert none["baseline_cost_usd"] == some["baseline_cost_usd"] == full["baseline_cost_usd"]
    assert full["monitored_cost_usd"] <= some["monitored_cost_usd"] <= none["monitored_cost_usd"]
    assert 0.0 <= some["avoided_pct"] <= full["avoided_pct"] <= 100.0
    slow = v.simulate_policy(scenarios, book, 5, 1.0, 3)
    assert slow["monitored_cost_usd"] >= full["monitored_cost_usd"]  # reacting later can only cost more


# ------------------------------------------------- committed results are honest
def test_committed_metrics_record_the_failed_criterion():
    metrics = json.loads(METRICS_PATH.read_text(encoding="utf-8"))
    assert metrics["data_label"] == "synthetic" and "not evidence" in metrics["disclaimer"]
    assert metrics["protocol"] == v.PROTOCOL
    outcome = {c["id"]: c["passed"] for c in metrics["acceptance_criteria"]}
    assert outcome == {"AC1": True, "AC2": True, "AC3": False, "AC4": True, "AC5": True, "AC6": True, "AC7": True}
    assert metrics["all_criteria_passed"] is False
    assert "not evidence of real-world savings" in metrics["simulation"]["label"]


def test_readme_reports_the_same_outcome_as_the_metrics_file():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    metrics = json.loads(METRICS_PATH.read_text(encoding="utf-8"))
    assert "6 of 7 criteria passed; AC3 failed" in readme
    for criterion in metrics["acceptance_criteria"]:
        row = next(line for line in readme.splitlines() if line.startswith(f"| {criterion['id']} |"))
        assert ("**PASS**" in row) == criterion["passed"] and ("**FAIL**" in row) == (not criterion["passed"])
    headline = metrics["simulation"]["headline"]
    assert f"{headline['avoided_pct']:.2f}%" in readme and f"{headline['baseline_cost_usd']:,.0f}" in readme


@pytest.mark.slow
def test_full_protocol_run_reproduces_the_committed_metrics():
    """Re-runs the whole protocol (about 15 seconds) and compares every number with the committed file."""
    committed = json.loads(METRICS_PATH.read_text(encoding="utf-8"))
    fresh = json.loads(json.dumps(v.run_validation()))
    committed.pop("generated_at")
    fresh.pop("generated_at")
    assert fresh == committed
