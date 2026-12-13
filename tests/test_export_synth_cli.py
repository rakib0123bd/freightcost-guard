"""Integration export contract, the synthetic generator and the command-line interface."""

from __future__ import annotations

import json
import re
from datetime import date

import pytest

from freightcostguard import cli, export
from freightcostguard.billing import AMOUNT_TOLERANCE_USD, ISSUANCE_WINDOW_DAYS
from freightcostguard.dataio import SAMPLE_CONTAINERS, SAMPLE_INVOICES, load_containers, load_invoices
from freightcostguard.models import EVENT_FIELDS
from freightcostguard.risk import work_queue
from freightcostguard.synth import (
    CARRIERS,
    DEMO_AS_OF,
    PORTS,
    generate_containers,
    generate_invoice_cases,
    generate_scenarios,
    iso6346_check_digit,
    make_container_id,
)

from conftest import REPO_ROOT

ROW_KEYS = {"container_id", "shipment_id", "carrier", "port_code", "charge_type", "free_time_expires",
            "days_remaining", "risk_level", "accrued_charge_usd", "projected_charge_usd"}
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def assert_contract(document: dict) -> None:
    """The ``freightcostguard.container_risk/v1`` shape consumed by the control-tower project."""
    assert set(document) == {"schema", "generated_at", "as_of", "data_label", "containers"}
    assert document["schema"] == "freightcostguard.container_risk/v1"
    assert ISO_DATE.match(document["as_of"]) and "T" in document["generated_at"]
    assert isinstance(document["containers"], list) and document["containers"]
    for row in document["containers"]:
        assert set(row) == ROW_KEYS
        assert re.match(r"^[A-Z]{4}\d{7}$", row["container_id"]) and re.match(r"^SHP-\d{6}$", row["shipment_id"])
        assert row["charge_type"] in ("demurrage", "detention")
        assert row["risk_level"] in ("low", "moderate", "high", "critical")
        assert ISO_DATE.match(row["free_time_expires"])
        assert isinstance(row["days_remaining"], int)
        assert (row["days_remaining"] < 0) == (row["risk_level"] == "critical")
        assert row["accrued_charge_usd"] >= 0 and row["projected_charge_usd"] >= row["accrued_charge_usd"]
        assert (row["accrued_charge_usd"] > 0) == (row["days_remaining"] < 0) or row["accrued_charge_usd"] == 0


# ---------------------------------------------------------------------- export
def test_export_document_shape_and_ranking(sample_containers, book):
    document = export.build_export(sample_containers, book, DEMO_AS_OF)
    assert_contract(document)
    assert document["data_label"] == "synthetic" and document["as_of"] == "2026-12-01"
    assert len(document["containers"]) == len(work_queue(sample_containers, book, DEMO_AS_OF))
    projected = [row["projected_charge_usd"] for row in document["containers"]]
    assert projected == sorted(projected, reverse=True)
    days_to_expiry = {(date.fromisoformat(r["free_time_expires"]) - DEMO_AS_OF).days >= 0 for r in document["containers"]
                      if r["days_remaining"] >= 0}
    assert days_to_expiry == {True}  # a clock with time left never has a last free day in the past
    json.dumps(document)  # JSON-serialisable as is


def test_export_labels_mixed_sources(sample_containers, book):
    relabelled = [sample_containers[0].model_copy(update={"data_label": "pilot"})] + list(sample_containers[1:])
    assert export.build_export(relabelled, book, DEMO_AS_OF)["data_label"] == "mixed"


def test_committed_example_matches_contract_and_current_code(sample_containers, book):
    committed = json.loads((REPO_ROOT / "examples" / "container_risk.json").read_text(encoding="utf-8"))
    assert_contract(committed)
    fresh = export.build_export(sample_containers, book, DEMO_AS_OF)
    assert committed["containers"] == fresh["containers"]
    assert (committed["as_of"], committed["data_label"]) == (fresh["as_of"], "synthetic")


def test_export_command_writes_file(tmp_path, capsys):
    out = tmp_path / "container_risk.json"
    assert export.main(["--out", str(out)]) == 0
    assert_contract(json.loads(out.read_text(encoding="utf-8")))
    assert "(synthetic)" in capsys.readouterr().out


# ------------------------------------------------------------------- generator
def test_iso6346_check_digit_against_published_example():
    # CSQU3054383 is the worked example in the ISO 6346 literature: check digit 3.
    assert iso6346_check_digit("CSQU305438") == 3
    cid = make_container_id(123456)
    assert cid.startswith("DEMU123456") and len(cid) == 11
    assert int(cid[-1]) == iso6346_check_digit(cid[:10])


def test_generator_is_deterministic_and_seed_sensitive():
    first, again, other = generate_containers(60, 7), generate_containers(60, 7), generate_containers(60, 8)
    assert first == again and first != other
    assert len({c.container_id for c in first}) == 60 and len({c.shipment_id for c in first}) == 60


def test_generated_records_follow_shared_conventions_and_are_fictional():
    for c in generate_containers(200, 3):
        assert int(c.container_id[-1]) == iso6346_check_digit(c.container_id[:10])
        assert re.match(r"^SHP-\d{6}$", c.shipment_id) and re.match(r"^PO-\d{5}$", c.po_number)
        assert c.carrier in CARRIERS and c.carrier.endswith("(illustrative)")
        assert c.port_code in PORTS and c.data_label == "synthetic"
        assert all(d is None or d <= DEMO_AS_OF for d in (getattr(c, f) for f in EVENT_FIELDS))  # no future events


def test_degradation_changes_only_the_observed_record():
    clean = generate_scenarios(400, 11, degrade_rate=0.0)
    degraded = generate_scenarios(400, 11, degrade_rate=0.5)
    assert [s.truth for s in clean] == [s.truth for s in degraded]  # truth is independent of the degrade rate
    assert all(s.issue is None and s.observed == s.truth for s in clean)
    hit = [s for s in degraded if s.issue]
    assert hit and all(s.observed != s.truth for s in hit)
    assert all(s.observed == s.truth for s in degraded if s.issue is None)
    for s in hit:
        dropped = "available_date" if s.issue == "missing_available_date" else "gate_out_date"
        assert getattr(s.observed, dropped) is None and getattr(s.truth, dropped) is not None


def test_invoice_case_labels_agree_with_invoice_fields(book):
    scenarios = generate_scenarios(300, 21)
    cases = generate_invoice_cases(scenarios, book, 22)
    assert cases == generate_invoice_cases(scenarios, book, 22)
    assert len({c.invoice.invoice_id for c in cases}) == len(cases) > 50
    kinds = {c.injected_kind for c in cases}
    assert {"extra_days", "inflated_rate", "short_free_time", "rounding_noise", None} <= kinds
    for case in cases:
        inv = case.invoice
        if case.injected_kind in ("extra_days", "inflated_rate", "short_free_time"):
            assert case.has_discrepancy
        if case.injected_kind == "rounding_noise":  # at most 50 cents: inside the tolerance, not a discrepancy
            assert not case.has_discrepancy and AMOUNT_TOLERANCE_USD >= 0.5
        if inv.invoice_date and inv.charge_end_date:
            assert case.late == ((inv.invoice_date - inv.charge_end_date).days > ISSUANCE_WINDOW_DAYS)
        assert inv.billed_party.endswith("(synthetic)") and inv.data_label == "synthetic"


def test_committed_sample_files_are_what_the_generator_produces():
    assert load_containers(SAMPLE_CONTAINERS) == generate_containers(150, 42)
    invoices = load_invoices(SAMPLE_INVOICES)
    assert len(invoices) == 30 and all(i.data_label == "synthetic" for i in invoices)
    header = json.loads(SAMPLE_INVOICES.read_text(encoding="utf-8"))
    assert header["data_label"] == "synthetic"


# ------------------------------------------------------------------------- CLI
def test_cli_generate_then_risk(tmp_path, capsys):
    out = tmp_path / "containers.csv"
    assert cli.main(["generate", "--n", "25", "--seed", "5", "--out", str(out)]) == 0
    assert "SYNTHETIC" in capsys.readouterr().out
    assert load_containers(out) == generate_containers(25, 5)

    assert cli.main(["risk", "--data", str(out), "--as-of", "2026-12-01", "--top", "5", "--alerts"]) == 0
    printed = capsys.readouterr().out
    assert "Work queue as of 2026-12-01" in printed and "[Demo data - synthetic]" not in printed
    rows = [line for line in printed.splitlines() if line.startswith("DEMU")]
    assert 1 <= len(rows) <= 5


def test_cli_risk_on_bundled_sample_shows_demo_banner(capsys):
    assert cli.main(["risk", "--top", "3"]) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("[Demo data - synthetic]") and "Work queue as of 2026-12-01" in printed


def test_cli_check_invoices_json_and_text(capsys):
    assert cli.main(["check-invoices", "--invoices", str(SAMPLE_INVOICES), "--json"]) == 0
    results = json.loads(capsys.readouterr().out)
    assert len(results) == 30 and {"invoice_id", "complete", "timely", "has_discrepancy", "findings"} <= set(results[0])
    assert any(r["has_discrepancy"] for r in results) and any(not r["complete"] for r in results)

    assert cli.main(["check-invoices", "--invoices", str(SAMPLE_INVOICES)]) == 0
    text = capsys.readouterr().out
    assert "REVIEW" in text and "OK" in text and "not legal advice" in text


def test_cli_export_subcommand(tmp_path):
    out = tmp_path / "risk.json"
    assert cli.main(["export", "--out", str(out), "--as-of", "2026-12-01"]) == 0
    assert_contract(json.loads(out.read_text(encoding="utf-8")))


def test_cli_rejects_unknown_command():
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["no-such-command"])
    assert exit_info.value.code == 2
