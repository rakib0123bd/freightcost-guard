# Implementation guide

How to run FreightCostGuard, configure it for your own contracts, and integrate it
with other systems. The bundled sample data is **synthetic** and the bundled tariff
file is **illustrative**; replace both before drawing any operational conclusion.

## 1. Install

```bash
python -m venv .venv && . .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -e .        # optional: installs the `freightcostguard` command
```

Python 3.11 or 3.12. Without `pip install -e .`, set `PYTHONPATH=src` (pytest does this
automatically through `pyproject.toml`).

## 2. Configure tariffs

Copy `config/tariffs.example.yaml` (YAML or JSON are both accepted) and edit it. Point
the software at your file with `--tariffs <path>` or the `FCG_TARIFFS` environment
variable.

```yaml
version: "my-contracts-2027.01"      # written to every audit entry
projection_horizon_days: 7
risk_thresholds: {high_max_days: 1, moderate_max_days: 3}
holidays: [2027-01-01, 2027-01-18]   # your terminal/carrier holiday calendar
carriers:
  "My Carrier":
    demurrage:
      start_event: available         # or: discharge
      clock_start: next_day          # or: same_day
      day_count: business            # how FREE days are counted (or: calendar)
      charge_day_count: calendar     # how CHARGEABLE days are counted
      free_days: {default: 5, 40RF: 3}
      tiers:
        - {from_day: 1, to_day: 4, rates: {default: 0, 40RF: 0}}   # put your rates here
        - {from_day: 5, to_day: null, rates: {default: 0, 40RF: 0}}
    detention:
      clock_start: next_day
      day_count: calendar
      free_days: 4
      tiers:
        - {from_day: 1, to_day: null, rate: 0}
```

Rules enforced on load: tiers start at day 1, are contiguous, and the last tier is
open-ended; rates are non-negative; `0 <= high_max_days <= moderate_max_days`. The
carrier name in container records must match a configured carrier exactly; unknown
carriers raise an error rather than falling back to a default.

Bump `version` whenever you change the file so audit entries stay interpretable.

## 3. Provide container records

CSV with a header row or a JSON list; columns are described in
`data/data_dictionary.md`. Blank cells mean "event not yet known". Example row:

```csv
container_id,shipment_id,po_number,bl_number,carrier,port_code,container_type,discharge_date,available_date,gate_out_date,empty_return_date,data_label
DEMU1234560,SHP-000123,PO-10001,SYNBLA123456,Carrier A (illustrative),USLAX,40HC,2026-11-27,2026-11-28,,,synthetic
```

## 4. Command line

```bash
python -m freightcostguard risk --top 20 --alerts          # ranked work queue (sample data)
python -m freightcostguard risk --data my.csv --tariffs my.yaml --as-of 2027-01-15
python -m freightcostguard check-invoices --invoices data/sample/invoices.json
python -m freightcostguard export --out container_risk.json
python -m freightcostguard generate --n 200 --seed 7 --out synthetic.csv
python -m freightcostguard validate                         # same as scripts/run_validation.py
python -m freightcostguard serve                            # FastAPI on 127.0.0.1:8000
```

With the bundled sample the default evaluation date is 2026-12-01 (the date the sample
was generated for); with your own data it defaults to today.

## 5. REST API

```bash
uvicorn freightcostguard.api:app --reload       # docs at http://127.0.0.1:8000/docs
```

Environment: `FCG_DB` (SQLite file, default `freightcostguard.db`), `FCG_TARIFFS`.

| Method and path | Purpose |
|---|---|
| `GET /health` | Version and rule version |
| `POST /containers` | Create one container record (409 if it exists) |
| `GET /containers`, `GET /containers/{id}` | Read |
| `PUT /containers/{id}` | Replace (e.g. add a gate-out date) |
| `DELETE /containers/{id}` | Delete |
| `POST /containers/import` | Upsert a JSON list of records |
| `POST /containers/import/csv` | Upsert CSV sent as the raw request body |
| `GET /risk?as_of=YYYY-MM-DD&min_level=high` | Ranked work queue of open clocks |
| `GET /exposure?as_of=...` | Accrued/projected totals by risk level, carrier, port, charge type |
| `GET /alerts?as_of=...` | Exception alerts |
| `POST /invoices/check` | Completeness, timing and discrepancy checks for one invoice |
| `GET /audit?limit=&entity_id=&event_type=` | Append-only audit trail, newest first |

```bash
curl -X POST localhost:8000/containers/import/csv -H "Content-Type: text/csv" \
     --data-binary @data/sample/containers.csv
curl "localhost:8000/risk?as_of=2026-12-01&min_level=high"
```

There is no authentication. Do not expose the service beyond a trusted network.

## 6. Dashboard

```bash
streamlit run app/streamlit_app.py
```

Shows the container risk monitoring table (container, free time left, risk), exposure
by risk level, alerts and the sample invoice checks, under a visible
"Demo data — synthetic" banner. The dashboard reads the bundled synthetic sample
directly through the library; it does not need the API.

## 7. Integration contract: `freightcostguard.container_risk/v1`

The sibling control-tower project consumes this file:

```bash
python -m freightcostguard.export --out container_risk.json
# options: --data <csv|json>  --tariffs <yaml|json>  --as-of YYYY-MM-DD
```

```json
{
  "schema": "freightcostguard.container_risk/v1",
  "generated_at": "2026-12-13T03:27:09+00:00",
  "as_of": "2026-12-01",
  "data_label": "synthetic",
  "containers": [
    {
      "container_id": "DEMU9617225",
      "shipment_id": "SHP-000122",
      "carrier": "Carrier B (illustrative)",
      "port_code": "USORF",
      "charge_type": "demurrage",
      "free_time_expires": "2026-11-29",
      "days_remaining": -2,
      "risk_level": "critical",
      "accrued_charge_usd": 560.0,
      "projected_charge_usd": 3720.0
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `schema` | string | Always `freightcostguard.container_risk/v1` |
| `generated_at` | string | ISO 8601 UTC timestamp of file creation |
| `as_of` | string | Evaluation date `YYYY-MM-DD` |
| `data_label` | string | `synthetic` for bundled data; taken from the records' `data_label` (`mixed` if they differ) |
| `containers[]` | array | One row per container **with an open clock**, ranked by `projected_charge_usd` descending |
| `container_id` | string | ISO 6346 style, 4 letters + 7 digits (fictional owner prefix `DEMU` in sample data) |
| `shipment_id` | string | Shared key, `SHP-` + 6 digits |
| `carrier` | string | Carrier name as configured in the tariff file |
| `port_code` | string | UN/LOCODE of the discharge port |
| `charge_type` | string | `demurrage` (container at terminal) or `detention` (gated out, not yet returned) |
| `free_time_expires` | string | Last free day, `YYYY-MM-DD` |
| `days_remaining` | integer | `free_time_expires - as_of` in calendar days; **negative when expired** |
| `risk_level` | string | `low`, `moderate`, `high` or `critical` |
| `accrued_charge_usd` | number | Charges accrued through `as_of` |
| `projected_charge_usd` | number | Charges if not moved for `projection_horizon_days` more days (default 7); always >= accrued |

Containers with no running clock (not yet discharged/available, or already returned
empty) are omitted. A committed example is at `examples/container_risk.json`
(synthetic). Breaking changes to this contract will use a new schema id (`/v2`).

## 8. Regenerating data, validation and the report

```bash
python scripts/make_sample_data.py           # data/sample/* and examples/*
python scripts/run_validation.py             # reports/validation_metrics.json
python scripts/build_validation_report.py    # reports/validation_report.pdf
```

All three are deterministic apart from timestamps.

## 9. Docker (not yet built by the authors)

```bash
docker build -t freightcostguard .
docker run -p 8000:8000 -v fcg-data:/data freightcostguard
```

The Dockerfile is provided as a starting point and has **not** been built or tested.
