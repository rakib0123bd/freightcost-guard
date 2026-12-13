"""Integration export consumed by the sibling control-tower project.

Usage::

    python -m freightcostguard.export --out container_risk.json

Schema ``freightcostguard.container_risk/v1`` is documented in
docs/implementation_guide.md. One row is emitted per container with a running
(open) demurrage or detention clock.
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from . import SYNTHETIC_LABEL
from .dataio import SAMPLE_CONTAINERS, load_containers
from .models import Container
from .risk import work_queue
from .synth import DEMO_AS_OF
from .tariffs import TariffBook, load_tariffs

SCHEMA_ID = "freightcostguard.container_risk/v1"


def build_export(containers: Iterable[Container], book: TariffBook, as_of: date) -> dict[str, Any]:
    """Build the ``container_risk/v1`` document, ranked by projected exposure."""
    containers = list(containers)
    labels = {c.data_label for c in containers} or {SYNTHETIC_LABEL}
    rows = [
        {
            "container_id": a.container_id,
            "shipment_id": a.shipment_id,
            "carrier": a.carrier,
            "port_code": a.port_code,
            "charge_type": a.charge_type,
            "free_time_expires": a.free_time_expires.isoformat() if a.free_time_expires else None,
            "days_remaining": a.days_remaining,
            "risk_level": a.risk_level,
            "accrued_charge_usd": a.accrued_charge_usd,
            "projected_charge_usd": a.projected_charge_usd,
        }
        for a in work_queue(containers, book, as_of)
    ]
    return {
        "schema": SCHEMA_ID,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "as_of": as_of.isoformat(),
        "data_label": labels.pop() if len(labels) == 1 else "mixed",
        "containers": rows,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m freightcostguard.export", description=__doc__.split("\n")[0])
    parser.add_argument("--out", default="container_risk.json", help="output JSON path")
    parser.add_argument("--data", default=str(SAMPLE_CONTAINERS),
                        help="container records (.csv or .json); default: bundled SYNTHETIC sample")
    parser.add_argument("--tariffs", default=None, help="tariff config (.yaml/.json); default: illustrative example")
    parser.add_argument("--as-of", default=None,
                        help=f"evaluation date YYYY-MM-DD (default {DEMO_AS_OF} for the bundled sample, else today)")
    args = parser.parse_args(argv)
    if args.as_of:
        as_of = date.fromisoformat(args.as_of)
    else:
        as_of = DEMO_AS_OF if Path(args.data).resolve() == SAMPLE_CONTAINERS.resolve() else date.today()
    document = build_export(load_containers(args.data), load_tariffs(args.tariffs), as_of)
    Path(args.out).write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(document['containers'])} container rows ({document['data_label']}) to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
