"""Risk classification, deadline monitoring, work queue ranking and alerts."""

from __future__ import annotations

from datetime import date

import pytest

from freightcostguard.models import Container
from freightcostguard.risk import active_assessment, assess_charge, assess_container, build_alerts, classify_risk, work_queue
from freightcostguard.tariffs import RiskThresholds

AS_OF = date(2026, 12, 1)


@pytest.mark.parametrize("days,level", [(-5, "critical"), (-1, "critical"), (0, "high"), (1, "high"),
                                        (2, "moderate"), (3, "moderate"), (4, "low"), (30, "low")])
def test_default_thresholds(days, level):
    assert classify_risk(days, RiskThresholds()) == level


def test_thresholds_are_configurable():
    wide = RiskThresholds(high_max_days=2, moderate_max_days=5)
    assert classify_risk(2, wide) == "high"
    assert classify_risk(5, wide) == "moderate"
    assert classify_risk(6, wide) == "low"


def test_demurrage_then_detention_clock(book, make_container):
    # Carrier B: demurrage calendar/same-day/4 free days; detention business/same-day/5 free days.
    at_terminal = make_container(carrier="Carrier B (illustrative)", discharge_date=date(2026, 11, 27),
                                 available_date=date(2026, 11, 28))
    a = active_assessment(at_terminal, book, AS_OF)
    assert a.charge_type == "demurrage" and a.free_time_expires == date(2026, 12, 1)
    assert a.days_remaining == 0 and a.risk_level == "high"

    out = at_terminal.model_copy(update={"gate_out_date": date(2026, 11, 30)})
    a = active_assessment(out, book, AS_OF)
    assert a.charge_type == "detention" and a.free_time_expires == date(2026, 12, 4)  # Mon..Fri
    assert a.days_remaining == 3 and a.risk_level == "moderate"

    returned = out.model_copy(update={"empty_return_date": date(2026, 12, 1)})
    assert active_assessment(returned, book, AS_OF) is None
    assert [x.status for x in assess_container(returned, book, AS_OF)] == ["closed", "closed"]


def test_no_events_means_no_clock_and_no_invented_deadline(book, make_container):
    assessments = assess_container(make_container(), book, AS_OF)
    assert all(a.status == "not_started" and a.free_time_expires is None and a.risk_level is None for a in assessments)


def test_work_queue_ranked_by_projected_exposure(book, sample_containers):
    queue = work_queue(sample_containers, book, AS_OF)
    assert len(queue) > 10
    assert all(a.status == "open" and a.risk_level is not None for a in queue)
    projected = [a.projected_charge_usd for a in queue]
    assert projected == sorted(projected, reverse=True)
    assert all(a.projected_charge_usd >= a.accrued_charge_usd for a in queue)
    assert all((a.days_remaining < 0) == (a.risk_level == "critical") for a in queue)
    assert len({a.container_id for a in queue}) == len(queue)  # one active clock per container


def test_alerts_for_expired_imminent_and_data_quality(book, make_container):
    expired = make_container(container_id="DEMU0000011", discharge_date=date(2026, 11, 10), available_date=date(2026, 11, 10))
    imminent = make_container(container_id="DEMU0000022", carrier="Carrier B (illustrative)",
                              discharge_date=date(2026, 11, 28), available_date=date(2026, 11, 28))
    partial = make_container(container_id="DEMU0000033", discharge_date=date(2026, 11, 30))
    safe = make_container(container_id="DEMU0000044", discharge_date=date(2026, 12, 1), available_date=date(2026, 12, 1))
    alerts = build_alerts(work_queue([expired, imminent, partial, safe], book, AS_OF))
    by_container = {a.container_id: a for a in alerts}
    assert by_container["DEMU0000011"].code == "FREE_TIME_EXPIRED" and by_container["DEMU0000011"].severity == "critical"
    assert by_container["DEMU0000022"].code == "LAST_FREE_DAY_IMMINENT"
    assert by_container["DEMU0000033"].code == "DATA_QUALITY_START_ASSUMED_FROM_DISCHARGE"
    assert "DEMU0000044" not in by_container


def test_container_model_rejects_bad_ids_and_out_of_order_events():
    base = dict(shipment_id="SHP-000001", carrier="Carrier A (illustrative)", port_code="USLAX")
    with pytest.raises(ValueError):
        Container(container_id="BAD-ID", **base)
    with pytest.raises(ValueError):
        Container(container_id="DEMU1234560", discharge_date=date(2026, 11, 10), gate_out_date=date(2026, 11, 5), **base)


def test_unknown_carrier_is_an_error_not_a_silent_default(book, make_container):
    from freightcostguard.tariffs import TariffError

    with pytest.raises(TariffError):
        assess_charge(make_container(carrier="Unknown Line"), "demurrage", book, AS_OF)
