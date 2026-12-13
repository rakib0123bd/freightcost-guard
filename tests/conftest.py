from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from freightcostguard.dataio import SAMPLE_CONTAINERS, load_containers
from freightcostguard.models import Container
from freightcostguard.tariffs import TariffBook, load_tariffs

REPO_ROOT = Path(__file__).resolve().parents[1]
AS_OF = date(2026, 12, 1)


@pytest.fixture(scope="session")
def book() -> TariffBook:
    return load_tariffs(REPO_ROOT / "config" / "tariffs.example.yaml")


@pytest.fixture(scope="session")
def sample_containers() -> list[Container]:
    return load_containers(SAMPLE_CONTAINERS)


@pytest.fixture()
def make_container():
    def _make(**overrides) -> Container:
        base = dict(container_id="DEMU1234560", shipment_id="SHP-000123", po_number="PO-10001",
                    bl_number="SYNBLA123456", carrier="Carrier A (illustrative)", port_code="USLAX",
                    container_type="40HC")
        return Container(**{**base, **overrides})

    return _make
