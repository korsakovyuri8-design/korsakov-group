"""Quantity exemptions must not erase a stated but incomplete schedule date."""

import pytest

from app.journey.parsers import realworld
from tests.test_realworld_parsers import CARD, one, pasted


@pytest.mark.parametrize("under", [
    "Departure 24/7\n",
    "Вылет 24/7\n",
    "24/7\n",
    "Arrival 24/7 support\n",
    "Departure 20.12 European time\n",
    "20.12 European time\n",
    "20.12 kgallery\n",
    "upEUR 12.12\n",
    "xUSD 12.12\n",
    "Вылет 20.12 рубежа\n",
])
def test_quantity_exemption_does_not_hide_a_yearless_date(under):
    assert realworld.flights(pasted(CARD.format(under=under))) == []


@pytest.mark.parametrize("under", [
    "Customer service available 24/7\n",
    "24/7 reception\n",
    "Поддержка 24/7\n",
])
def test_explicit_round_the_clock_service_is_not_a_date(under):
    assert one(CARD.format(under=under)) == (
        "FZ1942", "TAS", "2026-12-11T23:40", "DXB", "2026-12-12T02:25",
    )
