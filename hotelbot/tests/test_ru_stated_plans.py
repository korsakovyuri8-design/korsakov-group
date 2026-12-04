"""Regression: Russian travel intentions are plans, never provider bookings."""
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.atlas_web import intake
from app.atlas_web.app import create_app
from app.atlas_web.sessions import SessionStore
from app.journey.parsers import plan


PHRASE = "Поеду в Грузию через неделю. Конкретно в Тбилиси и Батуми"


def test_georgia_with_two_cities_is_stated_not_booked():
    raw = intake.prepare(PHRASE)
    parsed = plan.parse(raw)
    assert parsed is not None and parsed.kind == "plan"
    facts = {field: (value, line) for field, value, line in parsed.observations}
    assert facts["place"] == ("Грузия", "Грузию")
    assert facts["timing_text"] == ("через неделю", "через неделю")
    assert facts["note"] == ("Тбилиси и Батуми", "Тбилиси и Батуми")
    assert "date_text" not in facts
    assert "provider" not in facts and "booking_reference" not in facts
    assert intake.recognise(raw) == "plan_statement"



def test_final_punctuation_on_russian_city_detail_is_not_unreadable():
    # Regression from a real Android import: the smoke sample lacked the final dot.
    for ending in (".", "!", "?"):
        raw = intake.prepare(PHRASE + ending)
        parsed = plan.parse(raw)
        assert parsed is not None and parsed.kind == "plan"
        facts = {field: value for field, value, _ in parsed.observations}
        assert facts["place"] == "Грузия"
        assert facts["timing_text"] == "через неделю"
        assert facts["note"] == "Тбилиси и Батуми"
        assert intake.recognise(raw) == "plan_statement"


def test_russian_plan_with_final_dot_round_trips_through_live_api():
    store = SessionStore(ttl_seconds=3600)
    try:
        with TestClient(create_app(store=store)) as client:
            response = client.post(
                "/demo/import",
                headers={"X-Atlas-Language": "ru"},
                json={"text": PHRASE + ".", "client_timezone": "Asia/Tashkent"},
            )
            assert response.status_code == 200
            body = response.json()
            assert body["understood"]["outcome"] == "new"
            assert body["understood"]["kind"] == "plan"
            assert body["trip"]["bookings"] == []
            plans = [i for i in body["trip"]["items"] if i["kind"] == "plan"]
            assert len(plans) == 1
            assert plans[0]["status"] == "stated"
            detail = plans[0]["detail"]
            assert detail["place"] == "Грузия"
            assert detail["timing_text"] == "через неделю"
            assert detail["note"] == "Тбилиси и Батуми"
    finally:
        store.close()

def test_no_guessed_dates_or_broad_acceptance():
    assert plan.parse(intake.prepare("Завтра поеду в Грузию")) is None
    assert intake.recognise(intake.prepare("Счёт за услуги в Грузии 50 EUR")) is None
    assert intake.recognise(intake.prepare("Еду завтра, пришлите квитанцию")) is None


def test_english_plan_still_recognised():
    parsed = plan.parse(intake.prepare("I'm going to Kotor next week"))
    assert parsed is not None and parsed.kind == "plan"


def test_api_saves_ru_statement_without_a_booking():
    app = create_app(
        store=SessionStore(ttl_seconds=3600),
        utcnow=lambda: datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc),
    )
    with TestClient(app) as client:
        response = client.post("/demo/import", json={"text": PHRASE})
        assert response.status_code == 200
        body = response.json()
        assert body["understood"]["kind"] == "plan"
        assert body["understood"]["status"] == "Stated"
        assert body["trip"]["bookings"] == []
        plans = [item for item in body["trip"]["items"] if item["kind"] == "plan"]
        assert len(plans) == 1
        assert plans[0]["status"] == "stated"
        assert plans[0]["detail"]["place"] == "Грузия"
        assert plans[0]["detail"]["timing_text"] == "через неделю"
        assert plans[0]["detail"]["note"] == "Тбилиси и Батуми"
