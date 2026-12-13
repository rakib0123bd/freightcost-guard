"""Reading and writing container records (CSV / JSON) and invoices (JSON)."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Iterable

from .models import Container, Invoice
from .tariffs import REPO_ROOT

SAMPLE_DIR = REPO_ROOT / "data" / "sample"
SAMPLE_CONTAINERS = SAMPLE_DIR / "containers.csv"
SAMPLE_INVOICES = SAMPLE_DIR / "invoices.json"
CONTAINER_COLUMNS = tuple(Container.model_fields)


def containers_from_csv_text(text: str) -> list[Container]:
    """Parse CSV text (header row required). Blank cells become missing values."""
    reader = csv.DictReader(io.StringIO(text))
    return [Container(**{k: v for k, v in row.items() if k in CONTAINER_COLUMNS and v != ""}) for row in reader]


def load_containers(path: str | Path) -> list[Container]:
    """Load container records from a ``.csv`` or ``.json`` file."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        return [Container(**row) for row in json.loads(text)]
    return containers_from_csv_text(text)


def write_containers_csv(containers: Iterable[Container], path: str | Path) -> None:
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CONTAINER_COLUMNS)
        writer.writeheader()
        for container in containers:
            row = container.model_dump(mode="json")
            writer.writerow({k: "" if v is None else v for k, v in row.items()})


def load_invoices(path: str | Path) -> list[Invoice]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = raw["invoices"] if isinstance(raw, dict) else raw
    return [Invoice(**row) for row in rows]
