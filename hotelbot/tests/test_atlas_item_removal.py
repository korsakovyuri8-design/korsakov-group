"""Removing one booking at the traveller's request: a real deletion, scoped to that booking."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.atlas_web.app import create_app
from app.atlas_web.sessions import SessionStore
from app.db.models import TripIssue, TripItem, TripObservation, TripSourceRecord


@pytest.fixture()
def client():
    store = SessionStore(ttl_seconds=3600)
    with TestClient(create_app(store=store)) as c:
        yield c, store
    store.close()


def _keys(trip):
    return [item["key"] for item in trip["items"]]


def _counts(store, token):
    s = store.get(token)
    with s.lock:
        out = tuple(len(list(s.db.scalars(select(model).where(model.trip_id == s.trip_id))))
                    for model in (TripItem, TripObservation, TripSourceRecord, TripIssue))
        s.db.rollback()
    return out


def test_one_booking_goes_and_the_rest_of_the_trip_stays(client):
    c, store = client
    made = c.get("/demo/sample").json()
    token, trip = made["session"], made["trip"]
    flights = [i["key"] for i in trip["items"] if i["kind"] == "flight"]
    others = [k for k in _keys(trip) if k != flights[0]]
    assert flights and others
    items_before, observations_before, records_before, _ = _counts(store, token)

    reply = c.post("/demo/item/remove", json={"session": token, "key": flights[0]})
    assert reply.status_code == 200 and reply.json()["removed"] is True
    after = reply.json()["trip"]
    assert sorted(_keys(after)) == sorted(others)
    assert flights[0] not in [b["key"] for b in after["bookings"]]
    items, observations, records, _ = _counts(store, token)
    assert items == items_before - 1 and observations < observations_before and records <= records_before
    # The same trip read again says the same thing: nothing is merely hidden for one response.
    assert sorted(_keys(c.get("/demo/trip", headers={"Authorization": "Bearer " + token}).json()["trip"])) == sorted(others)
    s = store.get(token)
    with s.lock:
        orphans = [o for o in s.db.scalars(select(TripObservation).where(TripObservation.trip_id == s.trip_id))
                   if s.db.get(TripItem, o.item_id) is None]
        s.db.rollback()
    assert orphans == []

    again = c.post("/demo/item/remove", json={"session": token, "key": flights[0]})
    assert again.status_code == 404 and again.json()["code"] == "item_not_found"


def test_a_removed_booking_returns_when_its_document_is_imported_again(client):
    c, store = client
    from app.trip import atlas_demo
    text = (atlas_demo.FIX / atlas_demo.DOCS["F2"][1]).read_text(encoding="utf-8").split("\n\n", 1)[1]
    first = c.post("/demo/import", json={"text": text}).json()
    token = first["session"]
    keys = _keys(first["trip"])
    assert keys
    gone = c.post("/demo/item/remove", json={"session": token, "key": keys[0]}).json()["trip"]
    assert keys[0] not in _keys(gone)
    back = c.post("/demo/import", json={"text": text, "session": token}).json()
    assert keys[0] in _keys(back["trip"])


def test_plans_foreign_keys_and_other_sessions_are_refused(client):
    c, store = client
    plan = c.post("/demo/import", json={"text": "Я лечу в Ташкент 16 января 2027"}).json()
    token = plan["session"]
    plans = [i["key"] for i in plan["trip"]["items"] if i["kind"] == "plan"] or \
            [b["key"] for b in plan["trip"]["bookings"]]
    assert plans
    refused = c.post("/demo/item/remove", json={"session": token, "key": plans[0]})
    assert refused.status_code == 409 and refused.json()["code"] == "item_not_removable"

    other = c.get("/demo/sample").json()
    foreign = other["trip"]["items"][0]["key"]
    missing = c.post("/demo/item/remove", json={"session": token, "key": foreign})
    assert missing.status_code == 404 and missing.json()["code"] == "item_not_found"
    assert foreign in _keys(c.get("/demo/trip", headers={"Authorization": "Bearer " + other["session"]}).json()["trip"])
    assert c.post("/demo/item/remove", json={"session": "nope", "key": foreign}).status_code == 404
    assert c.post("/demo/item/remove", content=b"{").status_code == 400
