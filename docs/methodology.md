# Methodology

This document defines exactly what FreightCostGuard computes. All bundled data is
**synthetic** and all bundled carriers and tariffs are **fictional / illustrative**.
Nothing here is legal advice.

## 1. Terms

| Term | Meaning in this project |
|---|---|
| Demurrage | Charge for a loaded import container remaining at the terminal beyond free time. Clock: from the *start event* (availability date, or discharge date if the rule says so) to **gate-out**. |
| Detention | Charge for keeping the carrier's equipment beyond free time. Clock: from **gate-out** to **empty return**. |
| Free time | The number of free days granted by the tariff/contract for a clock. |
| Last free day (LFD) | The final free day. Acting on or before the LFD incurs no charge. Exported as `free_time_expires`. |
| Chargeable day | A countable day strictly after the LFD, up to and including the end event (or the evaluation date while the clock is still open). |
| `as_of` | The evaluation date. Events dated after `as_of` are treated as not having happened yet. |

Real contracts define these terms in their own ways. The definitions above are this
software's conventions; configure the rules to match your contract or do not rely on
the output.

## 2. Free-time calculation (`freetime.py`)

Inputs per clock: start-event date `E`, `free_days` `N`, `day_count`
(`calendar` | `business`), `clock_start` (`same_day` | `next_day`), a holiday list.

1. **Clock start** `S = E` for `same_day`, `S = E + 1 day` for `next_day`.
2. **Countable days**: every day under `calendar`; under `business`, every day that is
   not a Saturday, not a Sunday and not in the configured holiday list.
3. **LFD** = the `N`-th countable day on or after `S`. If `S` is not countable
   (e.g. a Saturday under business counting) counting simply begins at the next
   countable day.
4. If `N = 0`, the LFD is `S - 1 day` (the clock-start day is already chargeable).

**Chargeable days** between the LFD and a date `T` (`T` = end event, or `as_of` for an
open clock) are the days `d` with `LFD < d <= T` that are countable under
`charge_day_count` (configured separately from `day_count`; many tariffs grant free
time in business days but charge every calendar day afterwards).

### Start-event selection and partial data (`risk.py`)

* Detention always starts at `gate_out_date`.
* Demurrage starts at `available_date` (`start_event: available`) or `discharge_date`
  (`start_event: discharge`).
* If the configured start date is **missing** but the other one is present, the other
  is used and the result carries a flag (`START_ASSUMED_FROM_DISCHARGE` or
  `START_ASSUMED_FROM_AVAILABLE`). This is deliberately conservative for the
  availability case: discharge is never later than availability, so the assumed LFD is
  never later than the true one. The cost is occasional early warnings (measured in
  the validation: see `docs/validation_protocol.md`, AC3).
* If no start event is known the clock is `not_started`: no LFD and no risk level are
  invented. If an end event exists without any start event the flag
  `MISSING_START_EVENT` is raised.

## 3. Tiered per-diem charges (`tariffs.py`, `exposure.py`)

A rule has ordered tiers `(from_day, to_day, rate by container type)` over the
chargeable-day number (1 = first day after the LFD). Tiers must start at day 1, be
contiguous, and end with an open-ended tier; this is validated on load. The charge for
`D` chargeable days is

    sum over tiers of  (number of days of 1..D that fall in the tier) x (tier rate)

* **Accrued-to-date** = charge for chargeable days through `as_of` (open clock) or
  through the end event (closed clock).
* **Projected** = charge if the clock stays open through
  `as_of + projection_horizon_days` (default 7). It is an "if nobody acts" exposure,
  not a forecast of what will happen.

Rates and free days can differ by container type (`20DV`, `40DV`, `40HC`, `45HC`,
`40RF` in the example) with an optional `default`. An unknown carrier or a container
type with no rate raises an error; nothing is silently defaulted.

## 4. Risk levels and the work queue (`risk.py`)

`days_remaining = LFD - as_of` in calendar days (negative when expired).

| Level | Default rule | Config key |
|---|---|---|
| critical | `days_remaining < 0` (free time expired) | fixed |
| high | `0 <= days_remaining <= 1` | `risk_thresholds.high_max_days` |
| moderate | `2 <= days_remaining <= 3` | `risk_thresholds.moderate_max_days` |
| low | `days_remaining > 3` | - |

Each container has at most one *active* (open) clock: demurrage while it is at the
terminal, detention once it has gated out. The work queue lists active clocks ranked
by projected exposure (largest first), then by fewest days remaining.

**Alerts**: `FREE_TIME_EXPIRED` (critical), `LAST_FREE_DAY_IMMINENT` (high) and
`DATA_QUALITY_<flag>` for clocks evaluated with assumed or missing events.

## 5. Invoice checks (`billing.py`)

### 5.1 Information completeness checklist - 46 CFR Part 541

**What this is:** an engineering checklist derived from the project author's reading of
the public text of the U.S. Federal Maritime Commission's *Demurrage and Detention
Billing Requirements* rule, codified at **46 CFR Part 541** (final rule 89 FR 14362,
February 26, 2024; in effect from May 2024), which implements provisions of the
**Ocean Shipping Reform Act of 2022**. **It is not legal advice**, it may be incomplete
or out of date, and it does not determine whether any invoice is lawful or payable.
Consult counsel and the current official text before acting on it.

**How it was verified.** On 2026-12-12 the element list below was compared with two
public renderings of the regulation, fetched without authentication:

* eCFR (U.S. Government Publishing Office), Part 541 via the eCFR renderer:
  `https://www.ecfr.gov/api/renderer/v1/content/enhanced/current/title-46?part=541`
  (human-readable page: `https://www.ecfr.gov/current/title-46/chapter-IV/subchapter-B/part-541`)
* Cornell Legal Information Institute: `https://www.law.cornell.edu/cfr/text/46/541.6`

Both showed the same paragraph structure for § 541.6. The comparison was made on
automatically extracted, paraphrased text, not by a lawyer reading the official text
line by line; the wording in this project is paraphrase, not quotation.

| Citation | Element (paraphrased) | Invoice field(s) | Applies to | Paragraph structure checked against eCFR + LII (2026-12-12) |
|---|---|---|---|---|
| 541.6(a)(1) | Bill of lading number(s) | `bl_number` | all | yes |
| 541.6(a)(2) | Container number(s) | `container_id` | all | yes |
| 541.6(a)(3) | Port(s) of discharge | `port_of_discharge` | imports | yes |
| 541.6(a)(4) | Basis for why the billed party is the proper party and liable | `liability_basis` | all | yes |
| 541.6(b)(1) | Invoice date | `invoice_date` | all | yes |
| 541.6(b)(2) | Invoice due date | `due_date` | all | yes |
| 541.6(b)(3) | Allowed free time in days | `allowed_free_days` | all | yes |
| 541.6(b)(4) | Start date of free time | `free_time_start` | all | yes |
| 541.6(b)(5) | End date of free time | `free_time_end` | all | yes |
| 541.6(b)(6) | Container availability date | `container_available_date` | imports | yes |
| 541.6(b)(7) | Earliest return date | `earliest_return_date` | exports | yes |
| 541.6(b)(8) | Specific date(s) for which the charge was assessed | `charge_start_date`, `charge_end_date` | all | yes |
| 541.6(c)(1) | Total amount due | `total_amount_usd` | all | yes |
| 541.6(c)(2) | Applicable rule (tariff name and rule number, terminal schedule, service contract number and section, or negotiated arrangement) | `tariff_rule_reference` | all | yes |
| 541.6(c)(3) | Specific rate(s) under that rule | `daily_rates_usd` | all | yes |
| 541.6(d)(1) | Contact information for questions and for fee mitigation, refund or waiver requests | `dispute_contact` | all | yes |
| 541.6(d)(2) | Digital means (URL, QR code or digital watermark) linking to a public web page describing the documentation needed for such requests | `dispute_info_link` | all | yes |
| 541.6(d)(3) | Defined timeframes for requesting, and for resolving, fee mitigation, refund or waiver | `dispute_request_window_days`, `dispute_resolution_window_days` | all | yes |
| 541.6(e)(1) | Statement that the charges are consistent with FMC demurrage and detention rules, including Part 541 and 46 CFR 545.5 | `cert_consistent_with_fmc_rules` | all | yes |
| 541.6(e)(2) | Statement that the billing party's performance did not cause or contribute to the charges | `cert_billing_party_not_at_fault` | all | yes |

Timing rules also checked:

| Citation | Rule (paraphrased) | Check | Structure checked (2026-12-12) |
|---|---|---|---|
| 541.7(a) | Invoice must be issued within 30 calendar days from the date the charge was last incurred | `LATE_ISSUANCE` when `invoice_date - charge_end_date > 30` | yes (eCFR) |
| 541.8(a) | Billed party must be allowed at least 30 calendar days from issuance to request mitigation, refund or waiver | `DISPUTE_WINDOW_TOO_SHORT` when the stated window is under 30 | yes (eCFR) |
| 541.8(b) | Billing party must attempt to resolve within 30 calendar days, or a later date both parties agree | warning `RESOLUTION_WINDOW_OVER_30_DAYS` | yes (eCFR) |

**Not verified / not implemented - to be confirmed against 46 CFR 541.6 and the rest of Part 541:**

* The **exact official wording** of every element. Field mappings above reflect a
  paraphrase; each element's precise scope is *to be confirmed against 46 CFR 541.6*.
* Whether a single field such as `charge_start_date`/`charge_end_date` is an adequate
  representation of "specific date(s)" in 541.6(b)(8) when charges cover
  non-contiguous dates - *to be confirmed against 46 CFR 541.6*.
* What counts as sufficient content for 541.6(a)(4), (d)(2), (d)(3) and the two
  statements in (e). The software only checks that *something* is present; it cannot
  judge adequacy - *to be confirmed against 46 CFR 541.6*.
* § 541.2 (scope and applicability) and § 541.3 (definitions) were not analysed. The
  software does not decide whether Part 541 applies to a given invoice or party.
* § 541.4 appeared as "[Reserved]" in the eCFR on the date checked. The reason and
  history were not researched; the software performs no "proper billed party" check.
* § 541.7(b)-(d) (NVOCC pass-through timing and corrected invoices) were seen in the
  eCFR text but are **not implemented**.
* 46 CFR 545.5 (the FMC interpretive rule on demurrage and detention) was not reviewed.
* The precise effective date and any later amendments, court decisions or FMC guidance.
* Export-specific handling beyond requiring `earliest_return_date` is untested; the
  synthetic data covers imports only.

### 5.2 Billing discrepancy detection

For an invoice matched to a container record, the charge is recomputed from the
container's events and the configured tariff, then compared with the invoice:

| Finding | Condition |
|---|---|
| `FREE_TIME_END_MISMATCH` | invoice `free_time_end` differs from the recomputed LFD |
| `CHARGED_WITHIN_FREE_TIME` | invoice `charge_start_date` is on or before the recomputed LFD |
| `BILLED_DAYS_MISMATCH` | invoice `billed_days` differs from recomputed chargeable days |
| `AMOUNT_MISMATCH` | billed total differs from the recomputed total by more than USD 1.00 (over- or under-billing) |
| `BL_NUMBER_MISMATCH` (warning) | invoice BL differs from the BL on file |
| `END_EVENT_NOT_ON_FILE` (info) | the clock's end event is not on file; the invoice's own last charge date was used |
| `CANNOT_RECOMPUTE` (warning) | not enough event data to recompute |

A discrepancy finding means "our records and configured tariff give a different
answer". It can equally indicate that *our* event data or tariff configuration is
wrong. It is a prompt to investigate, not proof of a billing error.

## 6. Audit trail (`audit.py`, `db.py`)

Every risk/exposure evaluation of a clock, every alert and every invoice check made
through the API appends a row to the SQLite table `audit_log`: UTC timestamp, event
type, entity id, `as_of`, SHA-256 hash of the canonical JSON of the exact inputs,
rule version (`freightcostguard-<package version>/tariffs-<config version>`) and the
outcome as JSON. SQLite triggers abort any `UPDATE` or `DELETE` on the table.
This prevents accidental modification through SQL; it is not tamper-proof against
someone with file-system access (no hash chaining or signing yet).

## 7. Validation approach

See `docs/validation_protocol.md` (written before the first run) and the generated
`reports/validation_report.pdf`. In brief: 23 hand-worked golden cases; comparison with
an independently written reference implementation (`reference.py`: NumPy business-day
functions and per-day pricing); seeded scenarios with injected, labelled issues for
detection metrics; and a clearly labelled what-if simulation.
