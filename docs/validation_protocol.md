# Validation protocol

**Status of this document:** the acceptance criteria below were written on
2026-12-12 *before* the validation harness (`scripts/run_validation.py`) was
first executed. They are not to be edited after seeing results. Any later
change must be recorded in the "Deviations and amendments" section at the end,
with the reason. Results are reported in `reports/validation_metrics.json` and
`reports/validation_report.pdf`, including any failed criteria.

**Scope warning:** every input is **synthetic**. Carriers and tariffs are
fictional/illustrative. This protocol tests whether the software does what its
methodology says (internal validity). It does **not** measure real-world
performance, and nothing here is evidence of real-world cost savings.

## Fixed parameters

| Parameter | Value |
|---|---|
| Tariff config | `config/tariffs.example.yaml` (illustrative) |
| Evaluation date (`as_of`) | 2026-12-01 |
| Scenario seed | 20261212 |
| Number of synthetic container scenarios | 2,000 |
| Degraded-feed rate (share of records selected for an injected data issue) | 10% |
| Invoice amount tolerance | USD 1.00 |
| Simulation headline assumptions | response probability 0.60, response lead time 1 day |
| Simulation sensitivity grid | response probability {0.25, 0.50, 0.75, 1.00} x lead time {0, 1, 2, 3} days |

## V1 - Deadline calculation accuracy (hand-worked golden cases)

* **Input:** `tests/fixtures/golden_freetime_cases.json` - 23 cases worked by
  hand from a calendar, each with its reasoning recorded. They cover weekends,
  holidays (Veterans Day, Thanksgiving, Christmas, New Year's Day), a year
  boundary, same-day vs next-day clock start, calendar vs business counting,
  tier boundaries (4/5 and 9/10 chargeable days), expired clocks, zero free
  days, detention, and partial data.
* **Metric:** share of cases where *every* expected field matches exactly
  (status, last free day, chargeable days, accrued charge, days remaining,
  risk level, and projected charge / flags where the case specifies them).
* **Acceptance criterion AC1:** 23 / 23 cases match (100%).

## V2 - Agreement with an independent reference implementation

* **Input:** 2,000 seeded synthetic scenarios, complete ("clean") records,
  both clocks per container.
* **Method:** `freightcostguard.reference` re-implements the arithmetic
  differently (NumPy `busday_offset` / `busday_count` for business days and a
  per-day loop for tier pricing) and is compared with the production code
  (day-walking calendar and tier-span pricing).
* **Metric:** share of (container, charge type) pairs where status, last free
  day, chargeable days and accrued charge all agree.
* **Acceptance criterion AC2:** 100% agreement.
* **Caveat:** both implementations were written by the same author from the
  same written definitions, so this detects coding errors, not errors in the
  definitions themselves.

## V3 - Risk detection

* **Ground truth:** for each scenario the generator knows the complete, correct
  event history. The reference implementation labels the truly active clock and
  its true days remaining; a container is "truly at risk" when its true risk
  level is `high` or `critical`. Truth is computed from the full generated
  lifecycle (so a container that is not yet available truly has no running
  clock), whereas the system only ever sees events dated on or before `as_of`.
* **System under test:** the production work queue evaluated on the *observed*
  record.
* **V3a (clean feed):** observed record = true record.
  * **AC3:** at-risk recall = 1.000, precision = 1.000, and four-level risk
    classification accuracy = 100%.
* **V3b (degraded feed):** 10% of records are selected for an injected data
  issue (availability date missing, or gate-out event not yet received); the
  issue is applied when the container's state makes it applicable.
  * **AC4:** over all 2,000 scenarios, at-risk recall >= 0.95 and
    precision >= 0.90. False positives and false negatives are reported as
    counts, overall and for the degraded subset alone.

## V4 - Billing discrepancy detection and invoice completeness

* **Input:** one synthetic invoice per closed clock with a non-zero true
  charge, priced by the reference implementation from the true events.
  Known issues are injected with independent probabilities: an amount/day
  discrepancy (extra billed days, inflated rate, or shortened free time) in
  ~22% of invoices; sub-tolerance rounding noise (<= USD 0.50, which must
  *not* be flagged) in ~8%; one or two missing required information elements
  in ~20%; issuance later than 30 calendar days after the last charge date in
  ~10%.
* **Ground-truth labels ("as stated" rule, fixed before the first run):**
  labels are computed from the *final* invoice after all injections, against
  the reference values. An invoice "has a discrepancy" when at least one value
  it actually states (free-time end, first charge date, billed days, total
  amount beyond tolerance) conflicts with the reference value. An invoice is
  "late" when it states both an invoice date and a last charge date more than
  30 calendar days apart. Consequently, if the missing-element injection
  happens to blank the only conflicting value (for example the total on an
  inflated-rate invoice), that invoice is labelled incomplete but *not*
  discrepant, because there is no stated amount left to dispute.
* **System under test:** `billing.check_invoice` using the *observed*
  (10% degraded) container records.
* **Metrics:** recall, precision and false-positive count for each of:
  discrepancy flag, incomplete-invoice flag, late-issuance flag; plus the share
  of incomplete invoices where the reported missing elements exactly equal the
  injected ones.
* **AC5 (discrepancy):** recall >= 0.98 and precision >= 0.90.
* **AC6 (completeness and timing):** incomplete-invoice recall = 1.000 and
  precision = 1.000; missing-element exact match = 100%; late-issuance
  recall = 1.000 and precision = 1.000.

## V5 - Simulated avoidable cost (simulation, not evidence)

* **What it is:** a what-if simulation over the same 2,000 synthetic container
  lifecycles comparing two policies:
  * **No monitoring:** pickup and empty return happen on the generator's
    "natural" dates.
  * **Act on alerts:** the first day the system rates a clock `high` or
    `critical` it raises an alert. With probability *p* (response probability)
    the team acts and completes the pickup/return *L* days after the alert
    (lead time), unless the natural date is earlier. Street dwell time is
    otherwise preserved. Containers whose gate-out event never reaches the
    system get no detention alert.
* **Assumptions that drive the result:** *p* and *L* are assumed, not
  measured; trucking capacity, appointment availability, terminal congestion
  and the cost of expediting are not modelled; dwell times come from an
  arbitrary synthetic distribution. The avoided-cost percentage is therefore
  largely a restatement of the assumed *p* and *L*.
* **Reported:** baseline cost, monitored cost, avoided cost and percentage for
  the headline assumptions and for the full sensitivity grid.
* **AC7 (sanity only):** monitored cost <= baseline cost in every grid cell,
  and the simulation is reproducible from the seed. There is deliberately **no**
  acceptance threshold on the size of the avoided cost.

## Reporting rules

* Every number in the README, docs and PDF report must come from
  `reports/validation_metrics.json`, which is written by
  `scripts/run_validation.py`.
* Failed criteria are reported as failed. Criteria are not adjusted to fit.
* The PDF report is generated by `scripts/build_validation_report.py` from the
  metrics file and states the data label, generation date and limitations.

## Deviations and amendments

_None at the time of writing (pre-run). Any post-run notes are appended below._

### Post-run notes (2026-12-12, after the first protocol run)

No acceptance criterion, threshold, seed or parameter above was changed after the run.
The following is recorded for transparency.

1. **Pre-run clarifications.** Two clarifying passages were added to this document
   after its first draft but *before* the harness was executed for the first time:
   the sentence in V3 stating that truth is computed from the full lifecycle, and the
   "as stated" ground-truth rule in V4. Neither changes a criterion or threshold. This
   ordering is asserted by the author; the repository has no commit history yet that
   could prove it independently.
2. **AC3 failed.** Observed clean-feed precision 0.9870 (3 false positives, 0 false
   negatives, 2,000 scenarios) against a required 1.000. Root cause: a container that
   has been discharged but is not yet available has no availability date on file; the
   system's conservative fallback starts the demurrage clock at discharge
   (`START_ASSUMED_FROM_DISCHARGE`), and for a rule with 2 free calendar days this
   reaches the `high` threshold before the true clock has started. All three false
   positives were of this kind. The behaviour was left as designed and the criterion
   was left as written; a data-model fix (an explicit "not yet available" status) is on
   the roadmap.
3. **Weak coverage of one injected issue.** The 10% selection rate yielded 99 records
   with an applied feed issue, of which only 11 were "gate-out not received" (that
   issue only applies to containers currently on the street). AC4 passed, but the
   stale-gate-out result (5 false positives, 0 false negatives in 11 records) carries
   little statistical weight. The protocol was not re-run with a different rate.
4. **Golden cases.** All 23 hand-worked cases matched on the first execution; no
   expected value was edited after running the code.
5. **Code changes after the protocol run.** Small changes were made after the metrics
   were first produced, none touching calculation logic: SQLite connections are
   opened with `check_same_thread=False` (API bug found in a smoke run), the CLI
   prints an ASCII banner, and unused imports were removed. The harness was then
   re-run and produced a metrics file identical to the first run apart from its
   timestamp; the committed `reports/validation_metrics.json` is from the re-run.
