# Limitations

FreightCostGuard 0.1.0 is an early research prototype. Read this before relying on
any output.

## Data

* **All bundled data is synthetic.** Containers, shipments, events and invoices come
  from a seeded generator (`src/freightcostguard/synth.py`). No real shipment, carrier,
  terminal, customer or invoice data has been used at any point.
* Dwell-time distributions in the generator are arbitrary (exponential-shaped with
  caps). They were not fitted to any port, carrier or period.
* Only **import** flows are generated. Export handling is limited to one checklist
  element and is untested.
* One container per shipment; no multi-container bills of lading, split shipments,
  transshipment, rail ramps, chassis charges or per-diem on other equipment.

## Tariffs and calculation rules

* **All bundled carriers and tariffs are fictional and illustrative.** The numbers were
  invented to exercise the software and do not describe any real tariff.
* The model covers: free days by container type, calendar vs business-day counting, a
  single weekend definition (Saturday/Sunday), one shared holiday list, same-day or
  next-day clock start, and tiered per-diem rates.
* **Not modelled:** per-port or per-terminal rules, terminal closures and "clock stops"
  (holds, inspections, vessel or terminal delays, lack of appointments), combined
  demurrage-and-detention free time, merchant-haulage vs carrier-haulage differences,
  free-time extensions, currency other than USD, taxes, and contract-specific terms.
* Risk level uses calendar days to the last free day and ignores time of day, cut-off
  times and time zones. Dates only; no timestamps.
* The demurrage fallback from a missing availability date to the discharge date is
  conservative and produces early warnings in some cases (this is why acceptance
  criterion AC3 failed; see below).

## Regulatory checklist

* The invoice checklist is an **engineering reading of 46 CFR Part 541, not legal
  advice**. See `docs/methodology.md` section 5.1 for exactly what was and was not
  verified. In particular: wording is paraphrased; adequacy of content is not judged
  (only presence); applicability (§ 541.2), definitions (§ 541.3), the reserved § 541.4,
  NVOCC provisions (§ 541.7(b)-(d)) and 46 CFR 545.5 are not implemented.
* A finding of "incomplete" or "late" says nothing about the legal consequence for a
  particular invoice.
* Regulations change. The check date was 2026-12-12.

## Validation

* Validation is on synthetic data only and measures internal consistency of the
  software with its own written definitions. It is **not** evidence of real-world
  accuracy.
* **One of seven predefined acceptance criteria failed** in the protocol run: AC3
  (clean-feed at-risk precision must equal 1.000; observed 0.9870, 3 false positives in
  2,000 scenarios). Cause: discharged-but-not-yet-available containers have no
  availability date on file, so the conservative fallback starts the clock at discharge.
  The criterion has not been changed and the behaviour has not been "fixed" to make it
  pass.
* The golden cases, production code and reference implementation share one author and
  one set of written definitions. A misunderstanding of how free time works in practice
  would be reproduced in all three.
* The degraded-feed test injects only two simple issue types, and only 11 of 2,000
  records actually received the "gate-out not received" issue, so that result has very
  little statistical weight.
* Detection metrics for injected billing errors are near-perfect largely by
  construction (deterministic detector, deterministic injected errors).
* The avoidable-cost numbers are a **simulation**. They are dominated by the assumed
  response probability and lead time and ignore trucking capacity, appointments,
  congestion and the cost of expediting. **They are not evidence of real-world savings.**

## Software engineering

* **Automated tests exist for every component, but coverage has not been measured.** The
  pytest suite (141 tests) covers free-time arithmetic (including the 23 golden cases),
  tariffs and tier math, risk / work queue / alerts, billing checks, the FastAPI service,
  the audit trail, the integration export, the synthetic generator, the validation
  harness and a Streamlit smoke test. No line- or branch-coverage figure has been
  produced, export-direction invoices are tested only for which elements are required,
  and the `serve` and `validate` CLI commands are not exercised by the suite. All tests
  run on synthetic data.
* The Dockerfile has been written but never built. `pip install -e .` has not been
  verified in a clean environment. The CI workflow first ran on 2026-12-13 (UTC) and passed on
  Ubuntu with Python 3.11 and 3.12; it does not build the Docker image.
* The notebook is committed unexecuted.
* The API has no authentication, authorisation, rate limiting or multi-tenancy and uses
  a single SQLite file. It is not production-ready.
* The audit table rejects UPDATE/DELETE through SQL triggers but is not cryptographically
  tamper-evident.
* Every `/risk`, `/exposure` and `/alerts` call appends one audit row per open clock;
  there is no retention or compaction policy.
* No independent technical review, user feedback, tagged release, DOI, screenshots or
  demo video exist yet (see `docs/reviews/README.md`).
