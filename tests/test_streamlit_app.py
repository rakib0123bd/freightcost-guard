"""Smoke tests: the Streamlit dashboard runs on the bundled synthetic sample without raising."""

from __future__ import annotations

from datetime import date

import pytest
from streamlit.testing.v1 import AppTest

from freightcostguard.risk import work_queue

from conftest import REPO_ROOT

APP = str(REPO_ROOT / "app" / "streamlit_app.py")


@pytest.fixture()
def app() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    return at


def test_dashboard_shows_synthetic_banner_and_metrics(app, sample_containers, book):
    assert "FreightCostGuard" in app.title[0].value
    assert any("synthetic" in w.value.lower() for w in app.warning)
    queue = work_queue(sample_containers, book, date(2026, 12, 1))
    metrics = {m.label: m.value for m in app.metric}
    assert metrics["Open clocks"] == str(len(queue))
    assert metrics["Critical (expired)"] == str(sum(a.risk_level == "critical" for a in queue))
    assert metrics["High (<= 1 day left)"] == str(sum(a.risk_level == "high" for a in queue))


def test_risk_table_matches_the_work_queue(app, sample_containers, book):
    queue = work_queue(sample_containers, book, date(2026, 12, 1))
    table = app.dataframe[0].value
    assert list(table["Container"]) == [a.container_id for a in queue]
    assert {"Free time left (days)", "Risk", "Projected (USD)"} <= set(table.columns)
    assert list(table["Projected (USD)"]) == sorted(table["Projected (USD)"], reverse=True)
    assert set(table["Risk"]) <= {"low", "moderate", "high", "critical"}


def test_risk_level_filter_narrows_the_table(app):
    risk_filter = next(m for m in app.sidebar.multiselect if m.label == "Risk level")
    risk_filter.set_value(["critical"]).run()
    assert not app.exception, app.exception
    table = app.dataframe[0].value
    assert len(table) > 0 and set(table["Risk"]) == {"critical"}
    assert (table["Free time left (days)"] < 0).all()
    assert {m.label: m.value for m in app.metric}["Open clocks"] == str(len(table))


def test_invoice_check_section_lists_the_sample_invoices(app):
    assert len(app.dataframe) >= 2
    invoices = app.dataframe[-1].value
    assert len(invoices) == 30
