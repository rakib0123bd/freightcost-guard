"""REST API (FastAPI TestClient) and the append-only audit trail."""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient

from freightcostguard import audit, db
from freightcostguard.api import create_app
from freightcostguard.dataio import SAMPLE_CONTAINERS
from freightcostguard.risk import build_alerts, work_queue

AS_OF = "2026-12-01"

CONTAINER = dict(
    container_id="DEMU1234560", shipment_id="SHP-000123", po_number="PO-10001", bl_number="SYNBLB123456",
    carrier="Carrier B (illustrative)", port_code="USLAX", container_type="40HC",
    discharge_date="2026-11-02", available_date="2026-11-03", gate_out_date="2026-11-12",
    empty_return_date="2026-11-13",
)

# Matches CONTAINER under the illustrative Carrier B demurrage rule; worked by hand in tests/test_billing.py.
INVOICE = dict(
    invoice_id="INV-TEST-000001", charge_type="demurrage", billing_party="Carrier B (illustrative)",
    billed_party="Example Manufacturing Co. (synthetic)", bl_number="SYNBLB123456", container_id="DEMU1234560",
    port_of_discharge="USLAX", liability_basis="Consignee named on the bill of lading (synthetic)",
    invoice_date="2026-11-20", due_date="2026-12-20", allowed_free_days=4, free_time_start="2026-11-03",
    free_time_end="2026-11-06", container_available_date="2026-11-03", charge_start_date="2026-11-07",
    charge_end_date="2026-11-12", billed_days=6, total_amount_usd=1290.00,
    tariff_rule_reference="Illustrative Tariff, demurrage rule (synthetic)", daily_rates_usd=[170.0, 260.0],
    dispute_contact="disputes@carrier.example", dispute_info_link="https://carrier.example/dd-disputes",
    dispute_request_window_days=30, dispute_resolution_window_days=30,
    cert_consistent_with_fmc_rules=True, cert_billing_party_not_at_fault=True,
)


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "fcg_test.db"


@pytest.fixture()
def client(db_path):
    return TestClient(create_app(db_path))


@pytest.fixture()
def loaded(client):
    """Client whose database holds the 150 bundled synthetic sample containers."""
    response = client.post("/containers/import/csv", content=SAMPLE_CONTAINERS.read_bytes(),
                           headers={"Content-Type": "text/csv"})
    assert response.status_code == 200 and response.json() == {"imported": 150}
    return client


# ------------------------------------------------------------------------ CRUD
def test_health_reports_version_and_synthetic_notice(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["rule_version"].startswith("freightcostguard-")
    assert "synthetic" in body["notice"].lower()


def test_container_crud_lifecycle(client):
    assert client.get("/containers").json() == []
    created = client.post("/containers", json=CONTAINER)
    assert created.status_code == 201 and created.json()["container_id"] == "DEMU1234560"
    assert client.post("/containers", json=CONTAINER).status_code == 409

    fetched = client.get("/containers/DEMU1234560").json()
    assert fetched["gate_out_date"] == "2026-11-12" and fetched["data_label"] == "synthetic"
    assert client.get("/containers/DEMU0000000").status_code == 404

    changed = {**CONTAINER, "empty_return_date": "2026-11-16"}
    assert client.put("/containers/DEMU1234560", json=changed).json()["empty_return_date"] == "2026-11-16"
    assert client.put("/containers/DEMU7654321", json=changed).status_code == 422  # path and body differ
    assert client.put("/containers/DEMU7654321", json={**changed, "container_id": "DEMU7654321"}).status_code == 404

    assert client.delete("/containers/DEMU1234560").status_code == 204
    assert client.delete("/containers/DEMU1234560").status_code == 404
    assert client.get("/containers").json() == []


def test_invalid_records_are_rejected(client):
    assert client.post("/containers", json={**CONTAINER, "container_id": "BAD-ID"}).status_code == 422
    out_of_order = {**CONTAINER, "gate_out_date": "2026-11-01"}  # before discharge
    assert client.post("/containers", json=out_of_order).status_code == 422
    assert client.get("/containers").json() == []


def test_json_and_csv_import(client):
    second = {**CONTAINER, "container_id": "DEMU7654321", "shipment_id": "SHP-000124"}
    assert client.post("/containers/import", json=[CONTAINER, second]).json() == {"imported": 2}
    assert client.post("/containers/import", json=[CONTAINER]).json() == {"imported": 1}  # upsert, no duplicate
    assert len(client.get("/containers").json()) == 2

    bad_csv = "container_id,shipment_id,carrier,port_code\nNOT-AN-ID,SHP-000001,Carrier A (illustrative),USLAX\n"
    assert client.post("/containers/import/csv", content=bad_csv, headers={"Content-Type": "text/csv"}).status_code == 422
    assert len(client.get("/containers").json()) == 2


# --------------------------------------------------------- risk, exposure, alerts
def test_risk_queue_matches_library_and_filters_by_level(loaded, sample_containers, book):
    expected = work_queue(sample_containers, book, date(2026, 12, 1))
    body = loaded.get("/risk", params={"as_of": AS_OF}).json()
    assert body["as_of"] == AS_OF and body["count"] == len(expected) > 0
    assert [row["container_id"] for row in body["queue"]] == [a.container_id for a in expected]
    projected = [row["projected_charge_usd"] for row in body["queue"]]
    assert projected == sorted(projected, reverse=True)

    critical = loaded.get("/risk", params={"as_of": AS_OF, "min_level": "critical"}).json()
    assert critical["count"] == sum(a.risk_level == "critical" for a in expected)
    assert all(row["risk_level"] == "critical" and row["days_remaining"] < 0 for row in critical["queue"])
    assert loaded.get("/risk", params={"min_level": "urgent"}).status_code == 422


def test_exposure_totals_are_consistent(loaded, sample_containers, book):
    expected = work_queue(sample_containers, book, date(2026, 12, 1))
    body = loaded.get("/exposure", params={"as_of": AS_OF}).json()
    assert body["open_clocks"] == len(expected)
    assert body["total_accrued_usd"] == round(sum(a.accrued_charge_usd for a in expected), 2)
    assert body["total_projected_usd"] == round(sum(a.projected_charge_usd for a in expected), 2)
    for key in ("by_risk_level", "by_carrier", "by_port", "by_charge_type"):
        assert sum(group["containers"] for group in body[key].values()) == body["open_clocks"]
        assert round(sum(group["projected_usd"] for group in body[key].values()), 2) == body["total_projected_usd"]
    assert set(body["by_charge_type"]) <= {"demurrage", "detention"}


def test_alerts_match_library_and_are_audited(loaded, sample_containers, book):
    expected = build_alerts(work_queue(sample_containers, book, date(2026, 12, 1)))
    alerts = loaded.get("/alerts", params={"as_of": AS_OF}).json()
    assert [(a["container_id"], a["code"]) for a in alerts] == [(a.container_id, a.code) for a in expected]
    assert len(alerts) > 0
    logged = loaded.get("/audit", params={"event_type": "alert", "limit": 1000}).json()
    assert logged["count"] == len(alerts)
    assert {e["outcome"]["code"] for e in logged["entries"]} == {a["code"] for a in alerts}


def test_unknown_carrier_surfaces_as_422_not_a_silent_default(client):
    client.post("/containers", json={**CONTAINER, "carrier": "Unknown Line"})
    assert client.get("/risk", params={"as_of": AS_OF}).status_code == 422


# -------------------------------------------------------------- invoice checks
def test_invoice_check_endpoint_recomputes_and_audits(client):
    client.post("/containers", json=CONTAINER)
    clean = client.post("/invoices/check", json=INVOICE).json()
    assert clean["complete"] is True and clean["timely"] is True and clean["has_discrepancy"] is False
    assert clean["expected_amount_usd"] == 1290.00 and clean["findings"] == []

    padded = client.post("/invoices/check", json={**INVOICE, "invoice_id": "INV-TEST-000002",
                                                    "billed_days": 8, "total_amount_usd": 1810.00}).json()
    assert padded["has_discrepancy"] is True and padded["amount_delta_usd"] == 520.00
    assert {f["code"] for f in padded["findings"]} == {"BILLED_DAYS_MISMATCH", "AMOUNT_MISMATCH"}

    unknown = client.post("/invoices/check", json={**INVOICE, "container_id": "DEMU0000000"}).json()
    assert unknown["has_discrepancy"] is None  # no record on file: unknown, not "no discrepancy"

    entries = client.get("/audit", params={"event_type": "invoice_check"}).json()["entries"]
    assert [e["entity_id"] for e in entries] == ["INV-TEST-000001", "INV-TEST-000002", "INV-TEST-000001"]
    assert entries[1]["outcome"]["amount_delta_usd"] == 520.00


# ----------------------------------------------------------------- audit trail
def test_every_evaluation_is_recorded_with_hash_timestamp_and_rule_version(loaded):
    count = loaded.get("/risk", params={"as_of": AS_OF}).json()["count"]
    log = loaded.get("/audit", params={"limit": 1000}).json()
    assert log["count"] == count
    for entry in log["entries"]:
        assert entry["event_type"] == "risk_evaluation" and entry["as_of"] == AS_OF
        assert len(entry["inputs_hash"]) == 64 and int(entry["inputs_hash"], 16) >= 0
        assert entry["rule_version"].startswith("freightcostguard-") and "tariffs-" in entry["rule_version"]
        assert entry["ts_utc"].endswith("+00:00")
        assert entry["outcome"]["container_id"] == entry["entity_id"]

    loaded.get("/risk", params={"as_of": AS_OF})  # a second evaluation appends, never overwrites
    again = loaded.get("/audit", params={"limit": 1000}).json()
    assert again["count"] == 2 * count
    ids = [e["id"] for e in again["entries"]]
    assert ids == sorted(ids, reverse=True)  # most recent first
    by_entity = {}
    for e in again["entries"]:
        by_entity.setdefault(e["entity_id"], set()).add(e["inputs_hash"])
    assert all(len(hashes) == 1 for hashes in by_entity.values())  # same inputs -> same hash


def test_audit_filters_and_limit(loaded):
    queue = loaded.get("/risk", params={"as_of": AS_OF}).json()["queue"]
    loaded.get("/exposure", params={"as_of": AS_OF})
    target = queue[0]["container_id"]
    mine = loaded.get("/audit", params={"entity_id": target}).json()
    assert {e["event_type"] for e in mine["entries"]} == {"risk_evaluation", "exposure_evaluation"}
    assert all(e["entity_id"] == target for e in mine["entries"])
    assert loaded.get("/audit", params={"limit": 5}).json()["count"] == 5
    assert loaded.get("/audit", params={"limit": 0}).status_code == 422
    assert loaded.get("/audit", params={"limit": 1001}).status_code == 422


def test_audit_log_rejects_update_and_delete_at_the_database_level(loaded, db_path):
    loaded.get("/risk", params={"as_of": AS_OF})
    conn = sqlite3.connect(db_path)
    before = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    assert before > 0
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE audit_log SET rule_version = 'tampered' WHERE id = 1")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("DELETE FROM audit_log WHERE id = 1")
    conn.rollback()
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == before
    assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE rule_version = 'tampered'").fetchone()[0] == 0
    conn.close()


def test_inputs_hash_is_deterministic_and_order_independent(make_container):
    container = make_container(discharge_date=date(2026, 11, 2))
    a = audit.inputs_hash({"container": container, "as_of": date(2026, 12, 1)})
    b = audit.inputs_hash({"as_of": date(2026, 12, 1), "container": container})
    assert a == b and len(a) == 64
    assert audit.inputs_hash({"container": container, "as_of": date(2026, 12, 2)}) != a
    moved = container.model_copy(update={"discharge_date": date(2026, 11, 3)})
    assert audit.inputs_hash({"container": moved, "as_of": date(2026, 12, 1)}) != a


def test_audit_record_and_entries_directly():
    conn = db.connect(":memory:")
    first = audit.record(conn, "risk_evaluation", "DEMU1234560", {"x": 1}, {"risk_level": "high"}, "v-test",
                         as_of=date(2026, 12, 1))
    second = audit.record(conn, "alert", "DEMU1234560", {"x": 2}, {"code": "FREE_TIME_EXPIRED"}, "v-test")
    assert second == first + 1
    rows = audit.entries(conn)
    assert [r["id"] for r in rows] == [second, first]
    assert rows[1]["outcome"] == {"risk_level": "high"} and rows[1]["as_of"] == "2026-12-01"
    assert rows[0]["as_of"] is None
    assert [r["id"] for r in audit.entries(conn, event_type="alert")] == [second]
    assert audit.entries(conn, entity_id="DEMU0000000") == []
    conn.close()
