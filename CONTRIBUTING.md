# Contributing to FreightCostGuard

Thanks for your interest. This is an early research prototype; issues and pull
requests are welcome.

## Development setup

```bash
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -e .                # optional; pytest also works without it (pythonpath=src)
pytest
```

## Ground rules

1. **Synthetic data only.** Never commit real shipment, container, customer or invoice
   data. Everything under `data/` must come from the seeded generator
   (`scripts/make_sample_data.py`) and be labelled `synthetic`.
2. **No real tariffs.** `config/tariffs.example.yaml` must stay fictional and
   illustrative. Do not paste real carrier or terminal tariff text or rates.
3. **No fabricated results.** Every number in the README, docs or reports must be
   produced by code in this repository. Regenerate with:
   ```bash
   python scripts/run_validation.py
   python scripts/build_validation_report.py
   ```
   Report failed acceptance criteria as failed. Do not edit acceptance criteria in
   `docs/validation_protocol.md` after seeing results; record any change in its
   "Deviations and amendments" section with the reason.
4. **Golden cases are hand-worked.** When adding a case to
   `tests/fixtures/golden_freetime_cases.json`, derive the expected values by hand from a
   calendar and write the reasoning into the case *before* running the code against it.
5. **Regulatory content.** Changes to the invoice checklist in
   `src/freightcostguard/billing.py` must cite the paragraph of 46 CFR Part 541 they rely
   on and update the verification table in `docs/methodology.md` (source URL and date
   checked). This project does not give legal advice.
6. **Rule changes are versioned.** If calculation behaviour changes, bump the package
   version and/or the tariff config `version` so audit entries remain interpretable.

## Pull request checklist

- [ ] `pytest` passes locally.
- [ ] New behaviour has tests (unit tests and, for date arithmetic, a golden case).
- [ ] Docs updated (`docs/`, `data/data_dictionary.md`, `CHANGELOG.md`).
- [ ] No real data, no real tariff content, no unverifiable claims.

## Reporting problems

Open an issue at `https://github.com/rakib0123bd/freightcost-guard/issues` with a
minimal synthetic example (container events, tariff rule, evaluation date, expected and
actual result).
