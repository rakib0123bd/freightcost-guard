"""FastAPI service: containers CRUD/import, risk queue, exposure, invoice checks, audit.

Run locally with::

    uvicorn freightcostguard.api:app --reload

Environment: ``FCG_DB`` (SQLite path, default ``freightcostguard.db``) and
``FCG_TARIFFS`` (tariff config path, default the illustrative example).
"""

from __future__ import annotations

import os
import sqlite3
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Iterator, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import ValidationError

from . import SYNTHETIC_BANNER, __version__, audit, db
from .billing import check_invoice
from .dataio import containers_from_csv_text
from .models import Alert, Assessment, Container, Invoice, InvoiceCheckResult
from .risk import RISK_ORDER, build_alerts, work_queue
from .tariffs import TariffBook, TariffError, load_tariffs


def create_app(db_path: str | Path | None = None, tariffs_path: str | Path | None = None) -> FastAPI:
    """Application factory (tests pass a temporary database path)."""
    database = str(db_path or os.environ.get("FCG_DB", "freightcostguard.db"))
    book: TariffBook = load_tariffs(tariffs_path)
    app = FastAPI(
        title="FreightCostGuard",
        version=__version__,
        description="Detention & demurrage risk monitoring (research prototype). "
                    "Bundled data is synthetic; bundled tariffs are illustrative. Not legal advice.",
    )

    def get_conn() -> Iterator[sqlite3.Connection]:
        conn = db.connect(database)
        try:
            yield conn
        finally:
            conn.close()

    def evaluate(conn: sqlite3.Connection, as_of: Optional[date], event_type: str) -> tuple[date, list[Assessment]]:
        """Build the work queue and append one audit entry per evaluated clock."""
        day = as_of or date.today()
        containers = {c.container_id: c for c in db.list_containers(conn)}
        try:
            queue = work_queue(containers.values(), book, day)
        except TariffError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        for a in queue:
            audit.record(conn, event_type, a.container_id, {"container": containers[a.container_id], "as_of": day},
                         a, book.rule_version, as_of=day, commit=False)
        conn.commit()
        return day, queue

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__, "rule_version": book.rule_version, "notice": SYNTHETIC_BANNER}

    @app.post("/containers", status_code=201, response_model=Container)
    def create_container(container: Container, conn: sqlite3.Connection = Depends(get_conn)) -> Container:
        if db.get_container(conn, container.container_id) is not None:
            raise HTTPException(status_code=409, detail="container already exists")
        db.upsert_containers(conn, [container])
        return container

    @app.get("/containers", response_model=list[Container])
    def read_containers(conn: sqlite3.Connection = Depends(get_conn)) -> list[Container]:
        return db.list_containers(conn)

    @app.post("/containers/import")
    def import_containers(containers: list[Container], conn: sqlite3.Connection = Depends(get_conn)) -> dict[str, int]:
        return {"imported": db.upsert_containers(conn, containers)}

    @app.post("/containers/import/csv")
    async def import_csv(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> dict[str, int]:
        """Import CSV sent as the raw request body (``Content-Type: text/csv``)."""
        try:
            containers = containers_from_csv_text((await request.body()).decode("utf-8-sig"))
        except (ValidationError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"imported": db.upsert_containers(conn, containers)}

    @app.get("/containers/{container_id}", response_model=Container)
    def read_container(container_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> Container:
        container = db.get_container(conn, container_id)
        if container is None:
            raise HTTPException(status_code=404, detail="container not found")
        return container

    @app.put("/containers/{container_id}", response_model=Container)
    def update_container(container_id: str, container: Container, conn: sqlite3.Connection = Depends(get_conn)) -> Container:
        if container.container_id != container_id:
            raise HTTPException(status_code=422, detail="container_id in path and body differ")
        if db.get_container(conn, container_id) is None:
            raise HTTPException(status_code=404, detail="container not found")
        db.upsert_containers(conn, [container])
        return container

    @app.delete("/containers/{container_id}", status_code=204)
    def remove_container(container_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> None:
        if not db.delete_container(conn, container_id):
            raise HTTPException(status_code=404, detail="container not found")

    @app.get("/risk")
    def risk(
        as_of: Optional[date] = None,
        min_level: str = Query("low", pattern="^(low|moderate|high|critical)$"),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        """Ranked work queue of open clocks (highest projected exposure first)."""
        day, queue = evaluate(conn, as_of, "risk_evaluation")
        queue = [a for a in queue if RISK_ORDER[a.risk_level or "low"] >= RISK_ORDER[min_level]]
        return {"as_of": day, "rule_version": book.rule_version, "count": len(queue), "queue": queue}

    @app.get("/exposure")
    def exposure(as_of: Optional[date] = None, conn: sqlite3.Connection = Depends(get_conn)) -> dict[str, Any]:
        """Accrued and projected exposure totals, with breakdowns."""
        day, queue = evaluate(conn, as_of, "exposure_evaluation")

        def breakdown(key: str) -> dict[str, dict[str, float]]:
            groups: dict[str, dict[str, float]] = defaultdict(lambda: {"containers": 0, "accrued_usd": 0.0, "projected_usd": 0.0})
            for a in queue:
                group = groups[str(getattr(a, key))]
                group["containers"] += 1
                group["accrued_usd"] = round(group["accrued_usd"] + a.accrued_charge_usd, 2)
                group["projected_usd"] = round(group["projected_usd"] + a.projected_charge_usd, 2)
            return dict(groups)

        return {
            "as_of": day,
            "rule_version": book.rule_version,
            "projection_horizon_days": book.projection_horizon_days,
            "open_clocks": len(queue),
            "total_accrued_usd": round(sum(a.accrued_charge_usd for a in queue), 2),
            "total_projected_usd": round(sum(a.projected_charge_usd for a in queue), 2),
            "by_risk_level": breakdown("risk_level"),
            "by_carrier": breakdown("carrier"),
            "by_port": breakdown("port_code"),
            "by_charge_type": breakdown("charge_type"),
        }

    @app.get("/alerts", response_model=list[Alert])
    def alerts(as_of: Optional[date] = None, conn: sqlite3.Connection = Depends(get_conn)) -> list[Alert]:
        """Exception alerts; each alert is also written to the audit trail."""
        day, queue = evaluate(conn, as_of, "risk_evaluation")
        raised = build_alerts(queue)
        for alert in raised:
            audit.record(conn, "alert", alert.container_id, {"code": alert.code, "as_of": day}, alert,
                         book.rule_version, as_of=day, commit=False)
        conn.commit()
        return raised

    @app.post("/invoices/check", response_model=InvoiceCheckResult)
    def invoice_check(invoice: Invoice, conn: sqlite3.Connection = Depends(get_conn)) -> InvoiceCheckResult:
        """Completeness (46 CFR 541.6), issuance timing (541.7(a)) and discrepancy checks."""
        container = db.get_container(conn, invoice.container_id) if invoice.container_id else None
        try:
            result = check_invoice(invoice, container, book)
        except TariffError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        audit.record(conn, "invoice_check", invoice.invoice_id, {"invoice": invoice, "container": container},
                     result, book.rule_version)
        return result

    @app.get("/audit")
    def audit_log(
        limit: int = Query(100, ge=1, le=1000),
        entity_id: Optional[str] = None,
        event_type: Optional[str] = None,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        rows = audit.entries(conn, limit=limit, entity_id=entity_id, event_type=event_type)
        return {"count": len(rows), "entries": rows}

    return app


app = create_app()
