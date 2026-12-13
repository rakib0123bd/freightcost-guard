# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Known gaps (to be closed before a tagged release)
- Validation acceptance criterion AC3 (clean-feed precision = 1.000) failed in the
  protocol run (observed 0.9870); see `docs/validation_protocol.md`.
- No tagged release, archived DOI, independent review, user feedback, screenshots or
  demo video exist yet.

## [0.1.0] - 2026-12-12

Initial prototype.

### Added
- pytest suite (141 tests): free-time golden cases, tariffs and tier math, risk and alerts,
  billing checks, REST API, audit trail, export contract, synthetic generator, validation
  harness and a dashboard smoke test.
- Free-time calculation for demurrage and detention with calendar-day or business-day
  counting, weekend/holiday exclusion and same-day / next-day clock start.
- Tiered per-diem charge calculation; accrued-to-date and projected exposure.
- Carrier-specific tariff rules loaded from YAML or JSON (illustrative example config).
- Last-free-day monitoring, configurable risk levels, ranked work queue, exception alerts.
- Invoice information completeness checklist derived from 46 CFR 541.6, the 30-calendar-day
  issuance window (46 CFR 541.7(a)) and dispute-window checks (46 CFR 541.8).
- Billing discrepancy detection by recomputing charges from events and tariff.
- Append-only SQLite audit trail (timestamp, inputs hash, rule version).
- FastAPI service, command-line interface, Streamlit dashboard.
- `container_risk/v1` integration export (`python -m freightcostguard.export`).
- Seeded synthetic data generator and committed synthetic sample.
- Validation protocol with predefined acceptance criteria, validation harness, generated
  metrics (`reports/validation_metrics.json`) and PDF report.
- 23 hand-worked golden free-time cases; pytest suite for free-time, tariff/tier math and
  risk logic.
