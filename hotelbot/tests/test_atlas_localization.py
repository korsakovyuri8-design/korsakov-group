from __future__ import annotations

from fastapi.testclient import TestClient

from app.atlas_web.app import create_app
from app.atlas_web.localization import choose_language, localized, language
from app.atlas_web.sessions import SessionStore


def test_language_priority_and_weighted_fallback():
    assert choose_language("en", "ru-RU") == "en"
    assert choose_language("ru", "en-US") == "ru"
    assert choose_language(None, "fr-FR, ru;q=0.9, en;q=0.3") == "ru"
    assert choose_language(None, "ru;q=0, en;q=1") == "en"
    assert choose_language(None, "fr-FR") == "en"


def test_russian_import_and_attention_preserve_business_state():
    store = SessionStore()
    try:
        with TestClient(create_app(store=store)) as client:
            english = client.get("/demo/sample").json()
            token = english["session"]
            response = client.get("/demo/trip", headers={"Authorization": f"Bearer {token}", "X-Atlas-Language": "ru"})
            assert response.status_code == 200
            assert response.headers["Content-Language"] == "ru"
            russian = response.json()
            assert russian["trip"]["items"] == english["trip"]["items"]
            assert russian["trip"]["context"] == english["trip"]["context"]
            assert russian["trip"]["next_item"] == english["trip"]["next_item"]
            assert russian["trip"]["attention"][0]["headline"] == "Не хватает транспорта"
            assert russian["trip"]["attention"][0]["lines"][0].startswith("Прилёт в ")
            card = client.post("/demo/import", json={"session": token, "sample": "flight_change"}, headers={"Accept-Language": "ru-RU"}).json()["understood"]
            assert card["title"].startswith("Рейс ")
            assert card["changes"][0].startswith("Вылет:")
            assert card["status"] == "Подтверждено"
            unchanged = client.get("/demo/trip", headers={"Authorization": f"Bearer {token}", "X-Atlas-Language": "en"}).json()
            assert unchanged["trip"]["bookings"][0]["title"].startswith("Flight ")
    finally:
        store.close()


def test_russian_errors_and_unknown_import():
    store = SessionStore()
    try:
        with TestClient(create_app(store=store)) as client:
            out = client.post("/demo/import", json={"text": "unsupported booking format"}, headers={"X-Atlas-Language": "ru"}).json()
            assert out["understood"]["message"].startswith("Atlas пока")
            expired = client.get("/demo/trip", headers={"Authorization": "Bearer nonexistent", "Accept-Language": "ru"})
            assert expired.status_code == 404
            assert expired.json()["message"].startswith("Срок хранения")
    finally:
        store.close()


def test_localization_does_not_change_user_event_names_or_dates():
    content = {"understood": {"kind": "plan", "title": "Flight Conference in May", "when": "20 May", "status": "Stated"},
               "trip": {"items": [{"provider": "Free time", "detail": {"event": "Flight Conference in May"}}]}}
    token = language.set("ru")
    try:
        result = localized(content)
    finally:
        language.reset(token)
    assert result["understood"]["title"] == content["understood"]["title"]
    assert result["understood"]["when"] == content["understood"]["when"]
    assert result["trip"]["items"] == content["trip"]["items"]
    assert content["understood"]["status"] == "Stated"


def test_multiple_understood_cards_are_localized_independently():
    token = language.set("ru")
    try:
        result = localized({"understood": [{"kind": "flight", "title": "Flight AB123", "when": "21 Nov", "status": "Confirmed"}, {"kind": "flight", "title": "Flight AB456", "when": "22 Nov", "status": "Unknown"}]})
    finally:
        language.reset(token)
    assert [c["title"] for c in result["understood"]] == ["Рейс AB123", "Рейс AB456"]
    assert result["understood"][1]["status"] == "Неизвестно"
