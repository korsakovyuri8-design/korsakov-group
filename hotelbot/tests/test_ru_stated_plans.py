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



def test_native_iso_date_updates_existing_russian_plan_without_creating_booking():
    store = SessionStore(ttl_seconds=3600)
    try:
        with TestClient(create_app(
            store=store,
            utcnow=lambda: datetime(2026, 12, 4, 3, 0, tzinfo=timezone.utc),
        )) as client:
            header = {"X-Atlas-Language": "ru"}
            created = client.post("/demo/import", headers=header, json={"text": PHRASE + "."})
            assert created.status_code == 200
            body = created.json()
            assert body["understood"]["outcome"] == "new"
            token = body["session"]
            key = next(x["key"] for x in body["trip"]["items"] if x["kind"] == "plan")

            saved = client.post("/demo/plan/date", headers=header, json={
                "session": token, "plan_key": key, "value": "2026-12-15",
            })
            assert saved.status_code == 200
            result = saved.json()
            assert result["session"] == token
            assert result["trip"]["bookings"] == []
            plans = [x for x in result["trip"]["items"] if x["kind"] == "plan"]
            assert len(plans) == 1 and plans[0]["key"] == key
            assert plans[0]["detail"]["date_text"] == "15 December 2026"
            assert plans[0]["detail"]["resolved_date"]["start_date"] == "2026-12-15"
            assert "date_unknown" not in {
                x["code"] for x in plans[0]["detail"]["planning"]["needs"]
            }

            invalid = client.post("/demo/plan/date", headers=header, json={
                "session": token, "plan_key": key, "value": "2026-02-30",
            })
            assert invalid.status_code == 400
            assert invalid.json()["code"] == "plan_date_invalid"
            again = client.get("/demo/trip", headers={
                **header, "Authorization": "Bearer " + token,
            })
            assert again.status_code == 200
            unchanged = next(x for x in again.json()["trip"]["items"] if x["kind"] == "plan")
            assert unchanged["detail"]["date_text"] == "15 December 2026"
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


def test_russian_plan_keeps_a_calendar_date_the_guest_wrote():
    cases = {
        "Хочу поехать в Самарканд 16 января 2027": ("Самарканд", "16 January 2027", "16 января 2027"),
        "Лечу в Стамбул 12 февраля 2027 года.": ("Стамбул", "12 February 2027", "12 февраля 2027 года"),
        "Поеду в Грузию с 3 по 9 мая": ("Грузия", "3–9 May", "с 3 по 9 мая"),
    }
    for phrase, (place, date_text, evidence) in cases.items():
        raw = intake.prepare(phrase)
        parsed = plan.parse(raw)
        assert parsed is not None and parsed.kind == "plan", phrase
        facts = {field: (value, line) for field, value, line in parsed.observations}
        assert facts["place"][0] == place
        assert facts["date_text"] == (date_text, evidence)
        assert "provider" not in facts and "booking_reference" not in facts
        assert intake.recognise(raw) == "plan_statement"


def test_russian_plan_does_not_guess_from_loose_numbers():
    for phrase in ("Поеду в Ташкент 2027", "Еду в отель 5 звезд"):
        assert plan.parse(intake.prepare(phrase)) is None


def test_dated_russian_plan_round_trips_through_live_api():
    store = SessionStore(ttl_seconds=3600)
    try:
        with TestClient(create_app(store=store)) as client:
            response = client.post(
                "/demo/import",
                headers={"X-Atlas-Language": "ru"},
                json={"text": "Хочу поехать в Самарканд 16 января 2027", "client_timezone": "Asia/Tashkent"},
            )
            assert response.status_code == 200
            body = response.json()
            assert body["understood"]["kind"] == "plan"
            assert body["trip"]["bookings"] == []
            plans = [i for i in body["trip"]["items"] if i["kind"] == "plan"]
            assert len(plans) == 1 and plans[0]["status"] == "stated"
            assert plans[0]["detail"]["place"] == "Самарканд"
            assert plans[0]["detail"]["date_text"] == "16 January 2027"
    finally:
        store.close()


def test_plan_placeholder_title_is_russian_in_the_import_card():
    store = SessionStore(ttl_seconds=3600)
    try:
        with TestClient(create_app(store=store)) as client:
            body = client.post("/demo/import", headers={"X-Atlas-Language": "ru"},
                               json={"text": "Хочу слетать в Дубай"}).json()
            assert body["understood"]["title"] == "Ваш план"
            assert body["understood"]["when"] == "Даты не указаны"
            assert body["understood"]["route"] == "Дубай"
    finally:
        store.close()


def test_everyday_russian_phrasings_are_plans_with_loose_timing_kept_verbatim():
    cases = {
        "Мы летим в Турцию в июле": {"place": "Турция", "timing_text": "в июле"},
        "Летим в Алматы с 3 по 5 мая": {"place": "Алматы", "date_text": "3–5 May"},
        "Лечу в Стамбул сегодня вечером": {"place": "Стамбул", "timing_text": "сегодня вечером"},
        "Отпуск в Грецию в начале июля": {"place": "Греция", "timing_text": "в начале июля"},
        "Командировка в Москву 12 марта 2027": {"place": "Москва", "date_text": "12 March 2027"},
        "Отпуск в Грецию летом": {"place": "Греция", "timing_text": "летом"},
        "Улетаю в Дубай через 3 дня": {"place": "Дубай", "timing_text": "через 3 дня"},
        "Еду в Сочи в конце августа": {"place": "Сочи", "timing_text": "в конце августа"},
        "Хотим побывать в Самарканде на выходных": {"place": "Самарканде", "timing_text": "на выходных"},
    }
    for phrase, expected in cases.items():
        raw = intake.prepare(phrase)
        parsed = plan.parse(raw)
        assert parsed is not None and parsed.kind == "plan", phrase
        facts = {field: value for field, value, _ in parsed.observations}
        for field, value in expected.items():
            assert facts.get(field) == value, (phrase, field, facts)
        # Loose timing never becomes a calendar date, and nothing claims a provider.
        if "timing_text" in expected:
            assert "date_text" not in facts
        assert "provider" not in facts and "booking_reference" not in facts
        assert intake.recognise(raw) == "plan_statement"


def test_a_time_word_is_not_mistaken_for_a_destination():
    for phrase in ("Отпуск в июле", "Отпуск в начале июля", "Еду на выходные", "Еду на выходные в Ташкент",
                   "Летим в Сочи летом, в июле", "Летим в Стамбул в мая", "Отпуск на неделю"):
        assert plan.parse(intake.prepare(phrase)) is None, phrase


def test_ordinary_sentences_and_document_lines_are_not_plans():
    for phrase in ("Буду в офисе завтра", "Буду на связи", "Буду в восторге", "Поездка на такси",
                   "Будем на рейсе Аэрофлота завтра", "Поездка в Ташкент отменена",
                   "Отпуск в Турции\nОтель Rixos Premium\nБронирование подтверждено",
                   "Командировка в Ташкент\nГостиница Хилтон\nзаезд завтра"):
        raw = intake.prepare(phrase)
        assert plan.parse(raw) is None, phrase
        assert intake.recognise(raw) != "plan_statement", phrase
