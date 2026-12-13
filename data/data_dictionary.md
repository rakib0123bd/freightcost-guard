# Data dictionary

**Everything under `data/` is synthetic.** It is produced by
`scripts/make_sample_data.py` from the seeded generator in
`src/freightcostguard/synth.py` (seed 42, 150 containers, evaluation date 2026-12-01).
No record describes a real shipment, container, carrier, party or invoice.

## Shared identifier conventions (common to the sibling repositories)

| Identifier | Format | Example | Notes |
|---|---|---|---|
| `shipment_id` | `SHP-` + 6 digits | `SHP-000123` | Shared shipment key |
| `po_number` | `PO-` + 5 digits | `PO-10001` | Purchase order |
| `container_id` | 4 letters + 7 digits (ISO 6346 style) | `DEMU1234560` | Fictional owner prefix `DEMU`; the last digit is a valid ISO 6346 check digit in generated data |
| `port_code` | UN/LOCODE | `USLAX` | One of USLAX, USLGB, USNYC, USSAV, USHOU, USSEA, USTIW, USOAK, USCHS, USORF |
| `carrier` | free text | `Carrier A (illustrative)` | Fictional; must match a carrier in the tariff config |

## `data/sample/containers.csv` - container records

One row per import container, showing only events dated on or before 2026-12-01.

| Column | Type | Required | Description |
|---|---|---|---|
| `container_id` | string | yes | Container number (see conventions) |
| `shipment_id` | string | yes | Shipment key |
| `po_number` | string | no | Purchase order number |
| `bl_number` | string | no | Bill of lading number (synthetic, prefix `SYNBL`) |
| `carrier` | string | yes | Carrier name as configured in the tariff file |
| `port_code` | string | yes | Discharge port UN/LOCODE |
| `container_type` | string | yes | `20DV`, `40DV`, `40HC`, `45HC` or `40RF` (reefer) |
| `discharge_date` | date `YYYY-MM-DD` | no | Vessel discharge date; blank = not yet discharged / unknown |
| `available_date` | date | no | Date the container became available for pickup; blank = not yet available / unknown |
| `gate_out_date` | date | no | Date the loaded container left the terminal; blank = still at terminal |
| `empty_return_date` | date | no | Date the empty container was returned; blank = not yet returned |
| `data_label` | string | yes | Always `synthetic` in this repository |

Constraints enforced on load: `container_id` pattern; event dates, where present, must
be in the order discharge <= available <= gate-out <= empty return.

A blank date cannot distinguish "has not happened yet" from "happened but not
recorded". See `docs/methodology.md` section 2 for how missing start events are
handled and `docs/limitations.md` for the consequence.

## `data/sample/invoices.json` - synthetic D&D invoices

Top-level keys: `data_label` (`synthetic`), `note`, `as_of`, `seed`, `invoices` (list),
`ground_truth` (labels for the deliberately injected issues, keyed by `invoice_id`).

| Invoice field | Type | 46 CFR 541.6 element | Description |
|---|---|---|---|
| `invoice_id` | string | - | `INV-SYN-` + 6 digits |
| `charge_type` | `demurrage` \| `detention` | - | Which clock is billed |
| `trade_direction` | `import` \| `export` | - | Sample data is import only |
| `billing_party`, `billed_party` | string | - | Fictional names |
| `bl_number` | string | (a)(1) | Bill of lading number |
| `container_id` | string | (a)(2) | Container number |
| `port_of_discharge` | string | (a)(3) imports | UN/LOCODE |
| `liability_basis` | string | (a)(4) | Why the billed party is the proper party |
| `invoice_date` | date | (b)(1) | |
| `due_date` | date | (b)(2) | |
| `allowed_free_days` | integer | (b)(3) | |
| `free_time_start` | date | (b)(4) | |
| `free_time_end` | date | (b)(5) | Last free day as stated on the invoice |
| `container_available_date` | date | (b)(6) imports | |
| `earliest_return_date` | date | (b)(7) exports | |
| `charge_start_date`, `charge_end_date` | date | (b)(8) | First and last date charged |
| `billed_days` | integer | - | Number of days billed (used for discrepancy checks) |
| `total_amount_usd` | number | (c)(1) | |
| `tariff_rule_reference` | string | (c)(2) | |
| `daily_rates_usd` | list of numbers | (c)(3) | Distinct per-diem rates applied |
| `dispute_contact` | string | (d)(1) | Fictional `.example` address |
| `dispute_info_link` | string | (d)(2) | Fictional `.example` URL |
| `dispute_request_window_days`, `dispute_resolution_window_days` | integer | (d)(3) | |
| `cert_consistent_with_fmc_rules` | boolean | (e)(1) | Statement present on the invoice |
| `cert_billing_party_not_at_fault` | boolean | (e)(2) | Statement present on the invoice |
| `data_label` | string | - | `synthetic` |

`ground_truth[invoice_id]`: `has_discrepancy` (a stated value conflicts with the
reference recomputation), `injected_kind` (`extra_days`, `inflated_rate`,
`short_free_time`, `rounding_noise` or null), `missing_citations` (elements blanked on
purpose), `late` (issued more than 30 calendar days after the last charge date).

## Derived outputs

* `examples/container_risk.json` - integration export, schema documented in
  `docs/implementation_guide.md` section 7.
* `examples/invoice_check_result.json` - output of the invoice checks for the sample
  invoices.
* `reports/validation_metrics.json` - validation results (schema
  `freightcostguard.validation_metrics/v1`), generated by `scripts/run_validation.py`.
