"""Public imports accept a whole document or leave the existing trip unchanged.

Real-layout fixtures are synthetic. Fault injection checks database rollback,
not parser coverage; cancellation ambiguity is exercised through real parsing.
"""

from __future__ import annotations

import logging
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.atlas_web.app import create_app
from app.atlas_web.sessions import SessionStore
from app.db.models import TripItem, TripIssue, TripObservation, TripSourceRecord
from app.journey import ingest
from app.journey.parsers import realworld
from app.trip import atlas_demo
from tests.test_atlas_pdf_import import make_pdf
from tests.test_atlas_realworld_import import Clock, FIXED_LIVE_NOW, body
from tests.test_realworld_parsers import HOTEL_EN, ROUND_TRIP_EN


@pytest.fixture
def api(tmp_path):
    clock = Clock()
    store = SessionStore(database_url=f"sqlite:///{tmp_path / 'atomicity.db'}", clock=clock, max_sessions=2)
    try:
        with TestClient(create_app(store=store, clock=clock, utcnow=lambda: FIXED_LIVE_NOW)) as client:
            yield client, store
    finally:
        store.close()


def import_text(client, transport, text, token=None, *, language="en"):
    headers = {"X-Atlas-Language": language}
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


def initial_trip(client):
    response = import_text(client, "text", body(HOTEL_EN))
    assert response.status_code == 200
    out = response.json()
    assert len(out["trip"]["bookings"]) == 1
    return out


@pytest.mark.parametrize("transport", ["text", "pdf"])
def test_later_segment_exception_rolls_back_whole_document(api, transport, monkeypatch, caplog):
    client, store = api
    before = initial_trip(client)
    token = before["session"]
    rows = stored_rows(store, token)
    real_import = ingest.import_document
    calls = 0
    private_marker = "PRIVATE-SEGMENT-ERROR"

    def failing_import(*args, **kwargs):
        nonlocal calls
        result = real_import(*args, **kwargs)
        calls += 1
        if calls == 2:
            raise RuntimeError(private_marker)
        return result

    monkeypatch.setattr(ingest, "import_document", failing_import)
    with caplog.at_level(logging.ERROR, logger="atlas_web"):
        response = import_text(client, transport, body(ROUND_TRIP_EN), token)
    assert response.status_code == 500 and calls == 2
    assert private_marker not in response.text and private_marker not in caplog.text
    assert stored_rows(store, token) == rows
    assert client.get(f"/demo/trip/{token}").json()["trip"] == before["trip"]

    # A rolled-back ORM session remains usable for the exact same retry.
    monkeypatch.setattr(ingest, "import_document", real_import)
    retried = import_text(client, transport, body(ROUND_TRIP_EN), token).json()
    assert [card["outcome"] for card in retried["understood"]] == ["new"] * 3
    assert len(retried["trip"]["bookings"]) == 4


@pytest.mark.parametrize("transport", ["text", "pdf"])
def test_later_unreadable_segment_does_not_keep_earlier_bookings(api, transport, monkeypatch):
    client, store = api
    before = initial_trip(client)
    token = before["session"]
    rows = stored_rows(store, token)
    extractor, parse = ingest.PARSERS["airline_email"]

    def reject_second_copy(raw):
        return None if re.search(r"(?m)^X-Atlas-Segment:\s*2/3\s*$", raw) else parse(raw)

    monkeypatch.setitem(ingest.PARSERS, "airline_email", (extractor, reject_second_copy))
    response = import_text(client, transport, body(ROUND_TRIP_EN), token)
    assert response.status_code == 200
    assert response.json()["understood"]["outcome"] == "unreadable"
    assert response.json()["trip"] == before["trip"]
    assert stored_rows(store, token) == rows


@pytest.mark.parametrize("transport", ["text", "pdf"])
def test_real_ambiguous_later_segment_rejects_entire_document(api, transport):
    client, store = api
    token = None
    for day in (12, 15):
        text = ("Your booking is confirmed\nReservation code: ZQ4T9P\n"
                "Flight TK 1979\nFrom: Istanbul (IST)\nTo: London Heathrow (LHR)\n"
                f"Departs: {day} Dec 2026 08:35\nArrives: {day} Dec 2026 09:50\n")
        before = import_text(client, "text", text, token).json()
        token = before["session"]
    assert len(before["trip"]["bookings"]) == 2
    rows = stored_rows(store, token)

    # The second flight refers to either of two existing service dates. The
    # first and third would be new items if imported before/after the refusal.
    cancellation = body(ROUND_TRIP_EN).replace("Your trip is confirmed", "Your booking has been cancelled.")
    cancellation = cancellation.replace("12 Dec 2026 08:35", "14 Dec 2026 08:35")
    cancellation = cancellation.replace("12 Dec 2026 09:50", "14 Dec 2026 09:50")
    response = import_text(client, transport, cancellation, token)
    assert response.status_code == 200
    assert response.json()["understood"]["outcome"] == "ambiguous"
    assert response.json()["trip"] == before["trip"]
    assert stored_rows(store, token) == rows


@pytest.mark.parametrize("transport", ["text", "pdf"])
def test_incomplete_later_segment_is_refused_without_storing_source(api, transport):
    client, store = api
    before = initial_trip(client)
    rows = stored_rows(store, before["session"])
    incomplete = body(ROUND_TRIP_EN).replace("Arrives: 12 Dec 2026 09:50\n", "")
    response = import_text(client, transport, incomplete, before["session"])
    assert response.status_code == 200
    assert response.json()["understood"]["outcome"] == "unreadable"
    assert response.json()["trip"] == before["trip"]
    assert stored_rows(store, before["session"]) == rows


@pytest.mark.parametrize("transport", ["text", "pdf"])
def test_public_document_cannot_select_just_one_internal_segment(api, transport):
    client, store = api
    before = initial_trip(client)
    rows = stored_rows(store, before["session"])
    marked = "From: itinerary@example.test\nX-Atlas-Segment: 2/3\n\n" + body(ROUND_TRIP_EN)
    response = import_text(client, transport, marked, before["session"])
    assert response.status_code == 200
    assert response.json()["understood"]["outcome"] == "unreadable"
    assert response.json()["trip"] == before["trip"]
    assert stored_rows(store, before["session"]) == rows


@pytest.mark.parametrize("transport", ["text", "pdf"])
def test_split_failure_never_falls_back_to_the_first_flight(api, transport, monkeypatch):
    client, store = api
    before = initial_trip(client)
    rows = stored_rows(store, before["session"])

    def cannot_split(_raw):
        raise ValueError("document cannot be split")

    monkeypatch.setattr(realworld, "split_flights", cannot_split)
    response = import_text(client, transport, body(ROUND_TRIP_EN), before["session"])
    assert response.status_code == 200
    assert response.json()["understood"]["outcome"] == "unreadable"
    assert response.json()["trip"] == before["trip"]
    assert stored_rows(store, before["session"]) == rows


@pytest.mark.parametrize(("first_transport", "second_transport"), [("text", "pdf"), ("pdf", "text")])
def test_multiflight_reimport_across_transports_is_idempotent(api, first_transport, second_transport):
    client, store = api
    first = import_text(client, first_transport, body(ROUND_TRIP_EN)).json()
    rows = stored_rows(store, first["session"])
    response = import_text(client, second_transport, body(ROUND_TRIP_EN), first["session"])
    assert response.status_code == 200
    again = response.json()
    assert len(again["understood"]) == 3
    assert {card["outcome"] for card in again["understood"]} == {"already_known"}
    assert again["trip"] == first["trip"]
    assert stored_rows(store, first["session"])["TripItem"] == rows["TripItem"]
    assert len(rows["TripItem"]) == 3


@pytest.mark.parametrize("new_document", ["legacy_text", "multiflight_pdf"])
def test_one_trips_read_response_does_not_lock_another_trips_import(api, new_document):
    client, _store = api
    legacy = (atlas_demo.FIX / atlas_demo.DOCS["F1"][1]).read_text(encoding="utf-8")
    first = import_text(client, "text", legacy)
    assert first.status_code == 200
    first_token = first.json()["session"]
    read = client.get("/demo/trip", headers={"Authorization": f"Bearer {first_token}"})
    assert read.status_code == 200
    original = read.json()["trip"]

    if new_document == "legacy_text":
        second = import_text(client, "text", legacy)
        expected_count = 1
    else:
        second = import_text(client, "pdf", body(ROUND_TRIP_EN))
        expected_count = 3
    assert second.status_code == 200
    out = second.json()
    assert out["session"] != first_token
    assert len(out["trip"]["bookings"]) == expected_count
    assert client.get("/demo/trip", headers={"Authorization": f"Bearer {first_token}"}).json()["trip"] == original
    assert client.get("/demo/trip", headers={"Authorization": f"Bearer {out['session']}"}).json()["trip"] == out["trip"]
