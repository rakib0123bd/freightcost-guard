"""Run the validation protocol (docs/validation_protocol.md) on SYNTHETIC data.

Writes reports/validation_metrics.json. Exit code is 0 even when acceptance
criteria fail: failures are reported, not hidden. Use ``--strict`` to exit 1 on
any failed criterion.

    python scripts/run_validation.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from freightcostguard.validation import run_validation  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", default=str(ROOT / "reports" / "validation_metrics.json"))
    parser.add_argument("--strict", action="store_true", help="exit 1 if any acceptance criterion fails")
    args = parser.parse_args()
    metrics = run_validation()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    print("Validation on SYNTHETIC data (illustrative tariffs)")
    for c in metrics["acceptance_criteria"]:
        print(f"  {'PASS' if c['passed'] else 'FAIL'}  {c['id']}: {c['criterion']}\n        observed: {c['observed']}")
    h = metrics["simulation"]["headline"]
    print(f"  SIMULATION (not evidence of real savings): p={h['p_response']}, lead={h['lead_days']}d -> "
          f"baseline USD {h['baseline_cost_usd']:,.2f}, monitored USD {h['monitored_cost_usd']:,.2f}, "
          f"avoided {h['avoided_pct']}%")
    print(f"Wrote {out}")
    return 1 if args.strict and not metrics["all_criteria_passed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
