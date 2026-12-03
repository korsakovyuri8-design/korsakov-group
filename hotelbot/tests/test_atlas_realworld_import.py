"""Real-world confirmations through the public import endpoint (POST /demo/import).

Originally supplied as eight unexecuted API tests alongside the parser patch. All eight
were run successfully on the complete Atlas 0.2 backend on 2026-11-23; the integration
review adds key/display matching and real-layout privacy/localization checks below.
The documents are synthetic examples, not genuine traveller confirmations.

Gates: an e-ticket with several flights becomes one booking per flight, pasted or as a
PDF; importing the same ticket again changes nothing; a single flight keeps the one-card
response the frontend already reads; a hotel confirmation becomes a stay; an unknown text
is still refused and changes nothing.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.atlas_web.app import create_app
from app.atlas_web.sessions import SessionStore
from app.db.models import TripSourceRecord
from tests.test_atlas_pdf_import import make_pdf
from tests.test_realworld_parsers import HOTEL_EN, LABELLED_EN, ROUND_TRIP_EN

FIXED_LIVE_NOW = datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def client():  # noqa: ANN201
    clock = Clock()
    store = SessionStore(ttl_seconds=45 * 60, max_sessions=50, clock=clock)
    app = create_app(
        store=store,
        clock=clock,
        utcnow=lambda: FIXED_LIVE_NOW,
    )
    try:
        with TestClient(app) as c:
            c.atlas_store = store
            yield c
    finally:
        store.close()


def body(document: str) -> str:
    """What a person pastes: the text without the neutral header block the tests add."""
    return document.split("\n\n", 1)[1]


def test_a_ticket_with_three_flights_becomes_three_bookings(client):
    out = client.post("/demo/import", json={"text": body(ROUND_TRIP_EN)}).json()
    cards = out["understood"]
    assert isinstance(cards, list) and len(cards) == 3
    assert [c["title"] for c in cards] == ["Flight TK371", "Flight TK1979", "Flight TK1986"]
    assert {c["outcome"] for c in cards} == {"new"} and {c["kind"] for c in cards} == {"flight"}
    assert len(out["trip"]["bookings"]) == 3
    bookings = {booking["key"]: booking for booking in out["trip"]["bookings"]}
    items = {item["key"]: item for item in out["trip"]["items"]}
    assert len(bookings) == 3 and set(bookings) == set(items)
    expected = {
        "TK371": ("Tashkent → Istanbul", "2026-12-12 03:05 → 06:25"),
        "TK1979": ("Istanbul → London", "2026-12-12 08:35 → 09:50"),
        "TK1986": ("London → Istanbul", "2026-12-20 16:40 → 23:35"),
    }
    for key, item in items.items():
        number = item["detail"]["flight_number"]
        route, when = expected[number]
        assert bookings[key]["title"] == f"Flight {number} {route}"
        assert bookings[key]["when"] == when
        assert bookings[key]["reference"] == item["reference"] == "ZQ4T9P"


def test_importing_the_same_ticket_again_changes_nothing(client):
    first = client.post("/demo/import", json={"text": body(ROUND_TRIP_EN)}).json()
    again = client.post("/demo/import", json={"session": first["session"], "text": body(ROUND_TRIP_EN)}).json()
    assert {c["outcome"] for c in again["understood"]} == {"already_known"}
    assert again["trip"] == first["trip"]


def test_a_single_flight_keeps_the_one_card_response(client):
    out = client.post("/demo/import", json={"text": body(LABELLED_EN)}).json()
    card = out["understood"]
    assert isinstance(card, dict)
    assert card["outcome"] == "new" and card["kind"] == "flight" and card["title"] == "Flight HY271"
    assert card["route"] == "Tashkent → Istanbul" and card["status"] == "Confirmed"
    assert len(out["trip"]["bookings"]) == 1


def test_a_hotel_confirmation_becomes_a_stay(client):
    out = client.post("/demo/import", json={"text": body(HOTEL_EN)}).json()
    card = out["understood"]
    assert card["outcome"] == "new" and card["kind"] == "accommodation"
    assert card["title"] == "Hotel Example Samarkand" and card["status"] == "Confirmed"
    assert len(out["trip"]["bookings"]) == 1


def test_a_ticket_and_its_hotel_share_one_trip(client):
    first = client.post("/demo/import", json={"text": body(LABELLED_EN)}).json()
    out = client.post("/demo/import", json={"session": first["session"], "text": body(HOTEL_EN)}).json()
    assert sorted(b["kind"] for b in out["trip"]["bookings"]) == ["accommodation", "flight"]


def test_an_unknown_text_is_still_refused(client):
    first = client.post("/demo/import", json={"text": body(LABELLED_EN)}).json()
    before = client.get(f"/demo/trip/{first['session']}").json()
    out = client.post("/demo/import", json={"session": first["session"],
                                            "text": "Flights from Tashkent (TAS) to Istanbul (IST), fares from "
                                                    "210 USD. Book now!"}).json()
    assert out["understood"]["outcome"] == "unreadable"
    assert client.get(f"/demo/trip/{first['session']}").json() == before


def test_a_pdf_ticket_with_three_flights_becomes_three_bookings(client):
    out = client.post("/demo/import/pdf", content=make_pdf(body(ROUND_TRIP_EN)),
                      headers={"Content-Type": "application/pdf"}).json()
    cards = out["understood"]
    assert isinstance(cards, list) and [c["title"] for c in cards] == ["Flight TK371", "Flight TK1979",
                                                                       "Flight TK1986"]
    assert {c["outcome"] for c in cards} == {"new"} and len(out["trip"]["bookings"]) == 3


def test_the_same_ticket_pasted_after_its_pdf_is_already_known(client):
    first = client.post("/demo/import/pdf", content=make_pdf(body(LABELLED_EN)),
                        headers={"Content-Type": "application/pdf"}).json()
    again = client.post("/demo/import", json={"session": first["session"], "text": body(LABELLED_EN)}).json()
    assert len(again["trip"]["bookings"]) == 1          # one flight, however it arrived


@pytest.mark.parametrize("transport", ["text", "pdf"])
@pytest.mark.parametrize("language", ["en", "ru"])
def test_multiflight_headers_localization_and_raw_document_privacy(client, transport, language, caplog):
    marker = "PRIVATE-MULTIFLIGHT-DOCUMENT-NOTE"
    text = ("From: bookings@example.test\nTo: traveller@example.test\nSubject: Trip confirmation\n\n"
            + body(ROUND_TRIP_EN).replace("Your trip is confirmed", "Your booking is confirmed")
            + f"\nNote: {marker}\n")
    headers = {"X-Atlas-Language": language}
    with caplog.at_level(logging.INFO):
        if transport == "pdf":
            headers["Content-Type"] = "application/pdf"
            response = client.post("/demo/import/pdf", content=make_pdf(text), headers=headers)
        else:
            response = client.post("/demo/import", json={"text": text}, headers=headers)
    assert response.status_code == 200
    assert response.headers["Content-Language"] == language
    assert response.headers["Cache-Control"] == "no-store"
    assert marker not in response.text and marker not in caplog.text
    out = response.json()
    title_prefix = "Рейс" if language == "ru" else "Flight"
    status = "Подтверждено" if language == "ru" else "Confirmed"
    assert [card["title"] for card in out["understood"]] == [f"{title_prefix} {n}" for n in ("TK371", "TK1979", "TK1986")]
    assert {card["status"] for card in out["understood"]} == {status}
    assert len(out["trip"]["bookings"]) == 3
    assert {item["status"] for item in out["trip"]["items"]} == {"confirmed"}
    other = client.get("/demo/trip", headers={"Authorization": f"Bearer {out['session']}",
                                              "X-Atlas-Language": "en" if language == "ru" else "ru"}).json()
    assert other["trip"]["items"] == out["trip"]["items"]
    with client.atlas_store.factory() as db:
        records = list(db.scalars(select(TripSourceRecord)))
        assert len(records) == 3
        assert all(record.raw == "" and len(record.raw_sha256) == 64 for record in records)
