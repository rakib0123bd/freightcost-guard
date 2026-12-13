"""Command-line interface: ``python -m freightcostguard <command>``."""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path
from typing import Optional, Sequence

from . import __version__, export
from .billing import check_invoice
from .dataio import SAMPLE_CONTAINERS, load_containers, load_invoices, write_containers_csv
from .risk import build_alerts, work_queue
from .synth import DEMO_AS_OF, generate_containers
from .tariffs import load_tariffs


def _as_of(value: Optional[str], data: str) -> date:
    if value:
        return date.fromisoformat(value)
    return DEMO_AS_OF if Path(data).resolve() == SAMPLE_CONTAINERS.resolve() else date.today()


def _cmd_generate(args: argparse.Namespace) -> int:
    containers = generate_containers(args.n, args.seed, date.fromisoformat(args.as_of))
    write_containers_csv(containers, args.out)
    print(f"Wrote {len(containers)} SYNTHETIC container records (seed {args.seed}, as of {args.as_of}) to {args.out}")
    return 0


def _cmd_risk(args: argparse.Namespace) -> int:
    book, as_of = load_tariffs(args.tariffs), _as_of(args.as_of, args.data)
    queue = work_queue(load_containers(args.data), book, as_of)[: args.top]
    if Path(args.data).resolve() == SAMPLE_CONTAINERS.resolve():
        print("[Demo data - synthetic]")  # ASCII variant of SYNTHETIC_BANNER for legacy consoles
    print(f"Work queue as of {as_of} (rules {book.rule_version})")
    print(f"{'container':<12} {'type':<5} {'charge':<10} {'LFD':<11} {'left':>4} {'risk':<9} {'accrued':>10} {'projected':>10}")
    for a in queue:
        print(f"{a.container_id:<12} {a.container_type:<5} {a.charge_type:<10} {a.free_time_expires!s:<11} "
              f"{a.days_remaining:>4} {a.risk_level:<9} {a.accrued_charge_usd:>10,.2f} {a.projected_charge_usd:>10,.2f}")
    if args.alerts:
        for alert in build_alerts(queue):
            print(f"ALERT [{alert.severity}] {alert.container_id} {alert.code}: {alert.message}")
    return 0


def _cmd_check_invoices(args: argparse.Namespace) -> int:
    book = load_tariffs(args.tariffs)
    containers = {c.container_id: c for c in load_containers(args.data)}
    results = [check_invoice(inv, containers.get(inv.container_id or ""), book) for inv in load_invoices(args.invoices)]
    if args.json:
        print(json.dumps([r.model_dump(mode="json") for r in results], indent=2))
        return 0
    for r in results:
        status = "OK" if r.complete and r.timely is not False and not r.has_discrepancy else "REVIEW"
        print(f"{r.invoice_id}: {status} (complete={r.complete}, timely={r.timely}, discrepancy={r.has_discrepancy})")
        for f in r.findings:
            print(f"    [{f.severity}] {f.code} {f.citation or ''} {f.message}")
    print("Engineering checklist derived from a reading of 46 CFR Part 541; not legal advice.")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    from .validation import run_validation

    metrics = run_validation(args.tariffs)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    for c in metrics["acceptance_criteria"]:
        print(f"{'PASS' if c['passed'] else 'FAIL'} {c['id']}: {c['criterion']} -> {c['observed']}")
    print(f"Wrote {args.out} (synthetic data; simulation results are not evidence of real-world savings)")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run("freightcostguard.api:app", host=args.host, port=args.port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="freightcostguard", description="Detention & demurrage risk monitoring (prototype).")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--data", default=str(SAMPLE_CONTAINERS), help="container records (.csv/.json); default: SYNTHETIC sample")
        p.add_argument("--tariffs", default=None, help="tariff config (.yaml/.json); default: illustrative example")

    p = sub.add_parser("generate", help="generate SYNTHETIC container records")
    p.add_argument("--n", type=int, default=150)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--as-of", default=DEMO_AS_OF.isoformat())
    p.add_argument("--out", required=True)
    p.set_defaults(func=_cmd_generate)

    p = sub.add_parser("risk", help="print the ranked work queue")
    common(p)
    p.add_argument("--as-of", default=None)
    p.add_argument("--top", type=int, default=20)
    p.add_argument("--alerts", action="store_true", help="also print exception alerts")
    p.set_defaults(func=_cmd_risk)

    p = sub.add_parser("export", help="write the container_risk/v1 integration file")
    common(p)
    p.add_argument("--as-of", default=None)
    p.add_argument("--out", default="container_risk.json")
    p.set_defaults(func=lambda a: export.main(
        ["--out", a.out, "--data", a.data] + (["--tariffs", a.tariffs] if a.tariffs else [])
        + (["--as-of", a.as_of] if a.as_of else [])))

    p = sub.add_parser("check-invoices", help="check invoices (JSON) for completeness and discrepancies")
    common(p)
    p.add_argument("--invoices", required=True)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_check_invoices)

    p = sub.add_parser("validate", help="run the validation protocol on synthetic data")
    p.add_argument("--tariffs", default=None)
    p.add_argument("--out", default="reports/validation_metrics.json")
    p.set_defaults(func=_cmd_validate)

    p = sub.add_parser("serve", help="run the FastAPI service with uvicorn")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=_cmd_serve)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
