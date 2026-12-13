"""Append-only audit trail stored in SQLite.

Every evaluation and alert is recorded with a UTC timestamp, a SHA-256 hash of
the exact inputs, and the rule version (package version + tariff config
version). Database triggers reject UPDATE and DELETE on the table.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import date, datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel


def _canonical(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _canonical(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(v) for v in value]
    return value


def inputs_hash(inputs: Any) -> str:
    """Deterministic SHA-256 over a canonical JSON rendering of ``inputs``."""
    payload = json.dumps(_canonical(inputs), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def record(
    conn: sqlite3.Connection,
    event_type: str,
    entity_id: str,
    inputs: Any,
    outcome: Any,
    rule_version: str,
    as_of: Optional[date] = None,
    commit: bool = True,
) -> int:
    """Append one audit entry and return its id."""
    cursor = conn.execute(
        "INSERT INTO audit_log (ts_utc, event_type, entity_id, as_of, inputs_hash, rule_version, outcome_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            event_type,
            entity_id,
            as_of.isoformat() if as_of else None,
            inputs_hash(inputs),
            rule_version,
            json.dumps(_canonical(outcome), sort_keys=True),
        ),
    )
    if commit:
        conn.commit()
    return int(cursor.lastrowid or 0)


def entries(
    conn: sqlite3.Connection,
    limit: int = 100,
    entity_id: Optional[str] = None,
    event_type: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Most recent audit entries first, optionally filtered."""
    clauses, params = [], []
    if entity_id:
        clauses.append("entity_id = ?")
        params.append(entity_id)
    if event_type:
        clauses.append("event_type = ?")
        params.append(event_type)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(f"SELECT * FROM audit_log {where} ORDER BY id DESC LIMIT ?", (*params, limit)).fetchall()
    return [{**dict(r), "outcome": json.loads(r["outcome_json"])} for r in rows]
