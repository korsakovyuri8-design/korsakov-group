"""Quantity-shaped numbers must not corrupt the public ticket import.

All documents/PDFs here are invented fixtures. These tests cover the public
text/PDF pipeline and stored trip invariants, not genuine supplier coverage.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.atlas_web.app import create_app
from app.atlas_web.sessions import SessionStore
from app.db.models import TripItem, TripIssue, TripObservation, TripSourceRecord
from tests.test_atlas_pdf_import import make_pdf
from tests.test_atlas_realworld_import import Clock, FIXED_LIVE_NOW
from tests.test_realworld_parsers import CARD


@pytest.fixture
def api(tmp_path):
    clock = Clock()
    store = SessionStore(database_url=f"sqlite:///{tmp_path / 'quantities.db'}", clock=clock)
    try:
        with TestClient(create_app(store=store, clock=clock, utcnow=lambda: FIXED_LIVE_NOW)) as client:
            yield client, store
    finally:
        store.close()


def import_document(client, transport, text, token=None):
    headers = {"X-Atlas-Language": "en"}
    if transport == "pdf":
        headers["Content-Type"] = "application/pdf"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return client.post("/demo/import/pdf", content=make_pdf(text), headers=headers)
    return client.post("/demo/import", json={"text": text, "session": token}, headers=headers)


def stored_rows(store, token):
    session = store.get(token)
    assert session is not None
    with store.factory() as db:
        return {model.__name__: set(db.scalars(select(model.id).where(model.trip_id == session.trip_id)))
                for model in (TripItem, TripSourceRecord, TripObservation, TripIssue)}


@pytest.mark.parametrize("transport", ["text", "pdf"])
@pytest.mark.parametrize("note", [
    "Economy, baggage 1 x 23.5 kg\n",
    "Seat fee 12.50 EUR\n",
    "Support 24/7\n",
])
def test_quantity_notes_import_one_correct_flight_without_duplicates(api, transport, note):
    client, store = api
    document = CARD.format(under=note)
    response = import_document(client, transport, document)
    assert response.status_code == 200
    assert response.headers["Content-Language"] == "en"
    assert response.headers["Cache-Control"] == "no-store"
    first = response.json()
    assert first["understood"]["outcome"] == "new"
    assert first["understood"]["title"] == "Flight FZ1942"
    assert len(first["trip"]["items"]) == len(first["trip"]["bookings"]) == 1
    item = first["trip"]["items"][0]
    detail = item["detail"]
    assert item["reference"] == "7HGT2L"
    assert item["provider"] is None and item["status"] == "unknown"
    assert detail["flight_number"] == "FZ1942"
    assert detail["origin"]["code"] == "TAS" and detail["destination"]["code"] == "DXB"
    assert detail["departs"] == {
        "local": "2026-12-11T23:40", "utc": "2026-12-11T18:40:00+00:00", "timezone": "Asia/Tashkent",
    }
    assert detail["arrives"] == {
        "local": "2026-12-12T02:25", "utc": "2026-12-11T22:25:00+00:00", "timezone": "Asia/Dubai",
    }
    assert detail["duration_minutes"] == 225
    assert first["trip"]["bookings"][0]["key"] == item["key"]

    # Adding harmless fare/baggage/support text must not change the underlying
    # booking facts or create a second booking when another source is imported.
    other_transport = "pdf" if transport == "text" else "text"
    again = import_document(client, other_transport, CARD.format(under=""), first["session"])
    assert again.status_code == 200
    assert again.json()["understood"]["outcome"] == "already_known"
    assert again.json()["trip"] == first["trip"]
    repeated = import_document(client, transport, document, first["session"])
    assert repeated.status_code == 200
    assert repeated.json()["understood"]["outcome"] == "already_known"
    assert repeated.json()["trip"] == first["trip"]
    with store.factory() as db:
        records = list(db.scalars(select(TripSourceRecord)))
        assert records and all(record.raw == "" for record in records)
        assert len(list(db.scalars(select(TripItem)))) == 1


@pytest.mark.parametrize("transport", ["text", "pdf"])
@pytest.mark.parametrize("date_line", ["Departure 20/12\n", "Departure 24/7\n", "12.12\n"])
def test_yearless_schedule_date_still_refuses_the_document_and_preserves_trip(api, transport, date_line):
    client, store = api
    first_response = import_document(client, "text", CARD.format(under=""))
    assert first_response.status_code == 200
    first = first_response.json()
    before_rows = stored_rows(store, first["session"])
    response = import_document(client, transport, CARD.format(under=date_line), first["session"])
    assert response.status_code == 200
    assert response.json()["understood"]["outcome"] == "unreadable"
    assert response.json()["trip"] == first["trip"]
    assert stored_rows(store, first["session"]) == before_rows
    read = client.get("/demo/trip", headers={"Authorization": f"Bearer {first['session']}"})
    assert read.status_code == 200 and read.json()["trip"] == first["trip"]
