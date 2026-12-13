"""SQLite persistence for container records (plus the audit table schema)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from .models import Container

CONTAINER_COLUMNS = tuple(Container.model_fields)

SCHEMA = """
CREATE TABLE IF NOT EXISTS containers (
    container_id      TEXT PRIMARY KEY,
    shipment_id       TEXT NOT NULL,
    po_number         TEXT,
    bl_number         TEXT,
    carrier           TEXT NOT NULL,
    port_code         TEXT NOT NULL,
    container_type    TEXT NOT NULL,
    discharge_date    TEXT,
    available_date    TEXT,
    gate_out_date     TEXT,
    empty_return_date TEXT,
    data_label        TEXT NOT NULL DEFAULT 'synthetic',
    updated_at        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc       TEXT NOT NULL,
    event_type   TEXT NOT NULL,
    entity_id    TEXT NOT NULL,
    as_of        TEXT,
    inputs_hash  TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    outcome_json TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
"""


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    """Open (and initialise if needed) a FreightCostGuard SQLite database."""
    # The API opens one connection per request; FastAPI may create it in a worker
    # thread and use it from the event-loop thread, so the same-thread check is off.
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def upsert_containers(conn: sqlite3.Connection, containers: Iterable[Container]) -> int:
    """Insert or replace container records; returns the number written."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = [tuple(c.model_dump(mode="json")[col] for col in CONTAINER_COLUMNS) + (now,) for c in containers]
    placeholders = ", ".join("?" for _ in range(len(CONTAINER_COLUMNS) + 1))
    conn.executemany(
        f"INSERT OR REPLACE INTO containers ({', '.join(CONTAINER_COLUMNS)}, updated_at) VALUES ({placeholders})",
        rows,
    )
    conn.commit()
    return len(rows)


def _to_container(row: sqlite3.Row) -> Container:
    return Container(**{col: row[col] for col in CONTAINER_COLUMNS})


def get_container(conn: sqlite3.Connection, container_id: str) -> Optional[Container]:
    row = conn.execute("SELECT * FROM containers WHERE container_id = ?", (container_id,)).fetchone()
    return _to_container(row) if row else None


def list_containers(conn: sqlite3.Connection) -> list[Container]:
    return [_to_container(r) for r in conn.execute("SELECT * FROM containers ORDER BY container_id")]


def delete_container(conn: sqlite3.Connection, container_id: str) -> bool:
    cursor = conn.execute("DELETE FROM containers WHERE container_id = ?", (container_id,))
    conn.commit()
    return cursor.rowcount > 0
