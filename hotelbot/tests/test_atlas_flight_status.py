"""Live flight status: off by default, attributed, never stored, never guessed."""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import flightstatus
from app.atlas_web.app import create_app
from app.atlas_web.sessions import SessionStore
from app.db.models import TripItem
from app.flightstatus.aerodatabox import AeroDataBox, neutral

NOW = datetime(2026, 10, 17, 9, 0, tzinfo=timezone.utc)   # the day before the sample flight
KEY = "flight|demo air|DMX7Q2|DM1432|LGW-TGD|2026-10-18"


def candidate(**over):
    base = {"state": "scheduled",
            "departure": {"airport": "LGW", "scheduled": "2026-10-18 09:15+01:00", "expected": None,
                          "terminal": "S", "gate": "101"},
            "arrival": {"airport": "TGD", "scheduled": "2026-10-18 12:55+02:00", "expected": None,
                        "terminal": None, "gate": None, "baggage_belt": "3"}}
    base.update(over)
    return base


class FakeProvider:
    name = "Test data service"

    def __init__(self, answer):
        self.answer, self.calls, self.days = answer, 0, []

    def flights(self, number, day):
        self.calls += 1
        self.days.append(day)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture()
def trip():
    store = SessionStore(ttl_seconds=3600)
    made = []

    def build(provider):
        service = flightstatus.Service(provider) if provider is not None else None
        client = TestClient(create_app(store=store, utcnow=lambda: NOW, flight_status=service))
        client.__enter__()
        made.append(client)
        token = client.get("/demo/sample").json()["session"]
        return client, {"Authorization": "Bearer " + token}, token

    yield build, store
    for client in made:
        client.__exit__(None, None, None)
    store.close()


def test_off_by_default_and_capabilities_say_so(trip, monkeypatch):
    from app.atlas_web import app as atlas_app
    from app.config import Settings

    monkeypatch.setattr(atlas_app, "get_settings", lambda: Settings(_env_file=None))
    assert atlas_app._flight_status_service() is None
    monkeypatch.setattr(atlas_app, "get_settings",
                        lambda: Settings(_env_file=None, atlas_flight_status_enabled=True))
    assert atlas_app._flight_status_service() is None      # enabled without a key is still off
    build, _ = trip
    client, auth, _ = build(None)
    assert client.get("/demo/capabilities").json()["flight_status"] is False
    refused = client.post("/demo/flight-status", headers=auth, json={"key": KEY})
    assert refused.status_code == 503 and refused.json()["code"] == "flight_status_unavailable"


def test_a_matching_flight_is_reported_with_its_source_and_changes_nothing(trip):
    build, store = trip
    provider = FakeProvider([candidate(departure={"airport": "LGW", "scheduled": "2026-10-18 09:15+01:00",
                                                  "expected": "2026-10-18 10:05+01:00", "terminal": "S", "gate": "101"})])
    client, auth, token = build(provider)
    before = client.get("/demo/trip", headers=auth).json()["trip"]
    reply = client.post("/demo/flight-status", headers={**auth, "X-Atlas-Language": "ru"}, json={"key": KEY})
    assert reply.status_code == 200
    status = reply.json()["status"]
    assert status["state"] == "delayed" and status["state_label"] == "Задержан"
    assert status["delay_minutes"] == 50
    assert status["departure"] == {"airport": "LGW", "scheduled": "2026-10-18T09:15",
                                   "expected": "2026-10-18T10:05", "terminal": "S", "gate": "101"}
    assert status["arrival"]["baggage_belt"] == "3"
    assert status["source"] == "Test data service" and status["fetched_at"].startswith("2026-10-17T09:00:00")
    assert "стороннего сервиса" in status["note"]
    assert client.get("/demo/trip", headers=auth).json()["trip"] == before
    s = store.get(token)
    item = s.db.scalar(select(TripItem).where(TripItem.trip_id == s.trip_id, TripItem.identity == KEY))
    assert item.status == "confirmed"                       # the booking's own status is untouched
    # A second question within the cache window does not spend the operator's quota.
    client.post("/demo/flight-status", headers=auth, json={"key": KEY})
    assert provider.calls == 1


def test_another_leg_or_two_candidates_is_no_answer_rather_than_a_guess(trip):
    build, _ = trip
    other_leg = candidate(departure={"airport": "TGD", "scheduled": "2026-10-18 14:00+02:00"},
                          arrival={"airport": "LGW", "scheduled": "2026-10-18 16:00+01:00"})
    client, auth, _ = build(FakeProvider([other_leg]))
    reply = client.post("/demo/flight-status", headers=auth, json={"key": KEY})
    assert reply.status_code == 404 and reply.json()["code"] == "flight_status_not_found"
    assert flightstatus.reading([candidate(), candidate()], flight="DM1432", day="2026-10-18", origin="LGW",
                                destination="TGD", source="x", fetched_at=NOW) is None
    wrong_day = candidate(departure={"airport": "LGW", "scheduled": "2026-10-19 09:15+01:00"})
    assert flightstatus.reading([wrong_day], flight="DM1432", day="2026-10-18", origin="LGW",
                                destination="TGD", source="x", fetched_at=NOW) is None


def test_unrecognised_state_and_odd_fields_degrade_to_unknown_and_empty():
    odd = candidate(state="Teleported", departure={"airport": "LGW", "scheduled": "2026-10-18 09:15",
                                                   "expected": "soon", "terminal": {"x": 1}, "gate": "<b>1</b>"})
    got = flightstatus.reading([odd, "junk", None], flight="DM1432", day="2026-10-18", origin="LGW",
                               destination="TGD", source="x", fetched_at=NOW)
    assert got is not None and got.state == "unknown"
    assert got.departure["expected"] == "" and got.departure["terminal"] == "" and got.departure["gate"] == ""
    assert got.delay_minutes is None


def test_service_failure_far_dates_and_foreign_keys_are_refused(trip):
    build, _ = trip
    client, auth, _ = build(FakeProvider(flightstatus.StatusError("http_429")))
    failed = client.post("/demo/flight-status", headers=auth, json={"key": KEY})
    assert failed.status_code == 502 and failed.json()["code"] == "flight_status_failed"
    missing = client.post("/demo/flight-status", headers=auth, json={"key": "flight|someone else"})
    assert missing.status_code == 404 and missing.json()["code"] == "flight_status_no_flight"
    assert client.post("/demo/flight-status", json={"key": KEY}).status_code == 404   # no session
    # One day wider than promised on each side, because "today" is UTC and the flight's date is local.
    assert flightstatus.in_window("2026-10-20", NOW.date()) and flightstatus.in_window("2026-10-15", NOW.date())
    assert not flightstatus.in_window("2026-10-21", NOW.date())
    assert not flightstatus.in_window("2026-10-14", NOW.date())
    assert not flightstatus.in_window("soon", NOW.date())


def test_window_is_enforced_before_any_outside_call(trip):
    build, store = trip
    provider = FakeProvider([candidate()])
    service = flightstatus.Service(provider)
    late = datetime(2026, 11, 1, tzinfo=timezone.utc)
    with TestClient(create_app(store=store, utcnow=lambda: late, flight_status=service)) as client:
        token = client.get("/demo/sample").json()["session"]
        reply = client.post("/demo/flight-status", headers={"Authorization": "Bearer " + token}, json={"key": KEY})
    assert reply.status_code == 409 and reply.json()["code"] == "flight_status_window"
    assert provider.calls == 0


def test_aerodatabox_adapter_maps_the_described_shape_and_sends_the_key_only_as_a_header():
    payload = [{"number": "DM 1432", "status": "Delayed",
                "departure": {"airport": {"iata": "LGW"}, "scheduledTime": {"utc": "2026-10-18 08:15Z", "local": "2026-10-18 09:15+01:00"},
                              "revisedTime": {"utc": "2026-10-18 09:05Z", "local": "2026-10-18 10:05+01:00"},
                              "terminal": "S", "gate": "101"},
                "arrival": {"airport": {"iata": "TGD"}, "scheduledTime": {"local": "2026-10-18 12:55+02:00"},
                            "baggageBelt": "3"}}]
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["key"] = str(request.url), request.headers.get("x-rapidapi-key")
        return httpx.Response(200, json=payload)

    adapter = AeroDataBox(api_key="secret-key", base_url="https://example.invalid/", host="example.invalid",
                          client=httpx.Client(transport=httpx.MockTransport(handler)))
    flights = adapter.flights("DM1432", "2026-10-18")
    assert seen == {"url": "https://example.invalid/flights/number/DM1432/2026-10-18", "key": "secret-key"}
    got = flightstatus.reading(flights, flight="DM1432", day="2026-10-18", origin="LGW", destination="TGD",
                               source=adapter.name, fetched_at=NOW)
    assert got is not None and got.state == "delayed" and got.delay_minutes == 50
    assert got.arrival["baggage_belt"] == "3"
    assert neutral({"message": "nope"}) == [] and neutral([{"status": 5}])[0]["state"] == "unknown"

    empty = AeroDataBox(api_key="k", base_url="https://example.invalid", host="h",
                        client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(204))))
    assert empty.flights("DM1432", "2026-10-18") == []
    limited = AeroDataBox(api_key="k", base_url="https://example.invalid", host="h",
                          client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429))))
    with pytest.raises(flightstatus.StatusError):
        limited.flights("DM1432", "2026-10-18")


def test_quota_is_protected_from_other_airports_failures_and_a_daily_budget():
    provider = FakeProvider([candidate()])
    service = flightstatus.Service(provider, daily_budget=2)
    ask = dict(flight="DM1432", day="2026-10-18", now=NOW)
    assert service.lookup(origin="LGW", destination="TGD", **ask) is not None
    assert service.lookup(origin="XXX", destination="YYY", **ask) is None      # same answer, no new call
    assert provider.calls == 1
    failing = FakeProvider(flightstatus.StatusError("http_429"))
    broken = flightstatus.Service(failing)
    for _ in range(3):
        with pytest.raises(flightstatus.StatusError):
            broken.lookup(origin="LGW", destination="TGD", **ask)
    assert failing.calls == 1                                                # the failure is remembered briefly
    service.lookup(flight="DM1", day="2026-10-18", origin="LGW", destination="TGD", now=NOW)
    with pytest.raises(flightstatus.StatusError, match="daily_budget"):
        service.lookup(flight="DM2", day="2026-10-18", origin="LGW", destination="TGD", now=NOW)
    assert provider.calls == 2
    tomorrow = NOW.replace(day=NOW.day + 1)
    service.lookup(flight="DM2", day="2026-10-18", origin="LGW", destination="TGD", now=tomorrow)
    assert provider.calls == 3                                               # a new day, a new budget


def test_impossible_times_and_padded_numbers_never_break_the_answer():
    odd = candidate(departure={"airport": "LGW", "scheduled": "2026-10-18 09:15", "expected": "2026-13-45 99:99"})
    found = flightstatus.Service(FakeProvider([odd])).lookup(
        flight="DM1432", day="2026-10-18", origin="LGW", destination="TGD", now=NOW)
    assert found is not None and found.departure["expected"] == "" and found.delay_minutes is None
    assert not flightstatus.valid_flight("DM1432\n") and flightstatus.valid_flight("DM1432")


def test_a_moved_flight_is_asked_about_on_its_new_date(trip):
    build, store = trip
    moved = candidate(departure={"airport": "LGW", "scheduled": "2026-10-19 07:00"},
                      arrival={"airport": "TGD", "scheduled": "2026-10-19 10:40"})
    provider = FakeProvider([moved])
    client, auth, token = build(provider)
    s = store.get(token)
    with s.lock:
        item = s.db.scalar(select(TripItem).where(TripItem.trip_id == s.trip_id, TripItem.identity == KEY))
        times = dict(item.times)
        times["departs"] = {**times["departs"], "local": "2026-10-19T07:00"}
        item.times = times
        s.db.commit()
    reply = client.post("/demo/flight-status", headers=auth, json={"key": KEY})
    assert reply.status_code == 200 and provider.days == ["2026-10-19"]
    assert reply.json()["status"]["date"] == "2026-10-19"
