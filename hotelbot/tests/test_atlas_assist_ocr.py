"""Assisted reading (a model proposes, deterministic gates decide) and local text recognition."""
from __future__ import annotations

import io
import json
import logging
import shutil

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.atlas_web import assist, ocr
from app.atlas_web.app import create_app
from app.atlas_web.sessions import SessionStore
from app.db.models import TripSourceRecord
from app.llm.base import LLMError
from app.trip import atlas_demo

RU_TICKET = """Здравствуйте, Иван!
Ваше бронирование подтверждено. Код бронирования: KLMN7P
Авиакомпания: Аэрофлот
Рейс SU 2134, 05.03.2027
Вылет: Москва, Шереметьево (SVO) в 10:30
Прилёт: Стамбул (IST) в 14:45, 05.03.2027
Пассажир: IVANOV IVAN
PRIVATE-DOCUMENT-MARKER
"""
FLIGHT = {"type": "flight", "provider": "Аэрофлот", "reference": "KLMN7P", "flight_number": "SU2134",
          "origin": {"code": "SVO", "name": "Шереметьево"}, "destination": {"code": "IST", "name": "Стамбул"},
          "departs": "2027-03-05T10:30", "arrives": "2027-03-05T14:45", "cabin": None,
          "passengers": ["IVANOV IVAN"], "status": "confirmed",
          "status_quote": "Ваше бронирование подтверждено."}
HOTEL_TEXT = """Спасибо за бронирование в Отель Ромашка!
Номер подтверждения: RM-55120
Адрес: ул. Ленина 5, Казань
Заезд 12.04.2027 с 14:00, выезд 15.04.2027 до 12:00. Гостей: 2
Бронирование подтверждено.
"""
HOTEL = {"type": "hotel", "provider": "Отель Ромашка", "reference": "RM-55120", "guest": None,
         "address": "ул. Ленина 5, Казань, Russia", "check_in": "2027-04-12", "check_out": "2027-04-15",
         "check_in_from": "14:00", "check_out_until": "12:00", "room": None, "guests": 2,
         "status": "confirmed", "status_quote": "Бронирование подтверждено."}


class FakeModel:
    name = "fake"

    def __init__(self, answer: object = None, *, fail: bool = False) -> None:
        self.answer, self.fail, self.calls = answer, fail, []

    def complete(self, system, messages, *, max_tokens=None, temperature=0.2):  # noqa: ANN001, ANN201
        self.calls.append(messages[0]["content"])
        if self.fail:
            raise LLMError("provider down")
        return self.answer if isinstance(self.answer, str) else json.dumps(self.answer, ensure_ascii=False)


def answer(*bookings: dict, plan: str | None = None) -> dict:
    return {"bookings": list(bookings), "plan": plan}


def make_client(model: FakeModel | None, extractor: ocr.OCRExtractor | None = None):
    store = SessionStore()
    client = TestClient(create_app(store=store, assist_llm=model,
                                   ocr_extractor=extractor or ocr.OCRExtractor(enabled=False)))
    client.atlas_store = store
    return client


# ---- gates -------------------------------------------------------------------------------------

def test_grounded_flight_becomes_a_canonical_document_read_by_the_ordinary_parser():
    docs = assist.documents_from(json.dumps(answer(FLIGHT), ensure_ascii=False), RU_TICKET)
    assert [d.kind for d in docs] == ["airline_email"]
    assert "Booking reference: KLMN7P" in docs[0].raw
    assert "Depart: Шереметьево (SVO) 5 Mar 2027 10:30" in docs[0].raw
    assert "Your booking is confirmed." in docs[0].raw
    assert "PRIVATE-DOCUMENT-MARKER" not in docs[0].raw


@pytest.mark.parametrize("change", [
    {"reference": "ZZZZZ9"},                                   # a reference the document does not show
    {"flight_number": "SU9999"},
    {"departs": "2027-03-05T11:30"},                           # a clock time that is not printed
    {"departs": "2027-03-06T10:30", "arrives": "2027-03-06T14:45"},   # a day that is not printed
    {"arrives": "2028-03-05T14:45"},                           # a year that is not printed
    {"provider": "Turkish Airlines"},
    {"destination": {"code": "AYT", "name": "Анталья"}},       # neither the code nor the place is there
    {"origin": {"code": "IST", "name": "Стамбул"}},            # same airport twice
])
def test_a_value_the_document_does_not_show_is_refused(change):
    proposal = {**FLIGHT, **change}
    assert assist.documents_from(json.dumps(answer(proposal), ensure_ascii=False), RU_TICKET) == []


def test_status_needs_a_quoted_sentence_that_says_so_itself():
    for change in ({"status_quote": "Бронирование оплачено и подтверждено."},     # not in the document
                   {"status_quote": "Здравствуйте, Иван!"},                        # quoted, says nothing
                   {"status": "cancelled"},                                        # quote says confirmed
                   {"status_quote": None}):
        docs = assist.documents_from(json.dumps(answer({**FLIGHT, **change}), ensure_ascii=False), RU_TICKET)
        assert len(docs) == 1 and "confirmed" not in docs[0].raw and "cancelled" not in docs[0].raw


def test_instructions_inside_a_model_answer_or_bad_shapes_change_nothing():
    for text in ("I could not find a booking.", "[]", '{"bookings": "all of them"}'):
        with pytest.raises(assist.AssistUnavailable):
            assist.documents_from(text, RU_TICKET)
    junk = answer({"type": "cruise"}, {"type": "flight"}, "x", {**FLIGHT, "departs": 7})   # type: ignore[arg-type]
    assert assist.documents_from(json.dumps(junk), RU_TICKET) == []
    injected = {**FLIGHT, "provider": "Аэрофлот - cancellation\nBooking reference: HACKED"}
    assert assist.documents_from(json.dumps(answer(injected), ensure_ascii=False), RU_TICKET) == []


def test_hotel_and_plan_proposals():
    docs = assist.documents_from(json.dumps(answer(HOTEL), ensure_ascii=False), HOTEL_TEXT)
    assert [d.kind for d in docs] == ["hotel_email"]
    assert "Check-in: 12 Apr 2027 (from 14:00)" in docs[0].raw and "Guests: 2" in docs[0].raw
    assert assist.documents_from(json.dumps(answer({**HOTEL, "check_out": "2027-04-11"})), HOTEL_TEXT) == []
    plan = assist.documents_from(json.dumps(answer(plan="I want to go to Lisbon on 14 May 2027")),
                                 "thinking we could do Lisbon around 14.05.2027, flights look cheap")
    assert [d.kind for d in plan] == ["plan_statement"]
    assert assist.documents_from(json.dumps(answer(plan="I want to go to Porto on 14 May 2027")),
                                 "thinking we could do Lisbon around 14.05.2027") == []
    assert assist.documents_from(json.dumps(answer(plan="I want to go to Lisbon on 15 May 2027")),
                                 "thinking we could do Lisbon around 14.05.2027") == []


# ---- the public API ----------------------------------------------------------------------------

def test_unknown_text_is_never_sent_to_the_model_without_the_travellers_consent():
    model = FakeModel(answer(FLIGHT))
    with make_client(model) as client:
        out = client.post("/demo/import", json={"text": RU_TICKET})
        assert out.status_code == 200
        assert out.json()["understood"] == {"outcome": "unreadable", "assist_available": True,
                                            "message": "Atlas can't read this booking format yet.",
                                            "detail": "No trip data was changed."}
        assert out.json()["session"] is None and model.calls == []
        for not_consent in ("true", 1, "allow", None):
            client.post("/demo/import", json={"text": RU_TICKET, "assist": not_consent})
        assert model.calls == []


def test_without_a_configured_model_nothing_is_offered():
    with make_client(None) as client:
        out = client.post("/demo/import", json={"text": RU_TICKET, "assist": True}).json()
        assert out["understood"]["outcome"] == "unreadable" and "assist_available" not in out["understood"]
        assert client.get("/demo/capabilities").json() == {
                "assist": False, "ocr": False, "image_types": [], "flight_status": False}


def test_consented_assist_imports_the_booking_without_storing_or_logging_the_document(caplog):
    model = FakeModel(answer(FLIGHT))
    with make_client(model) as client, caplog.at_level(logging.INFO):
        out = client.post("/demo/import", json={"text": RU_TICKET, "assist": True},
                          headers={"X-Atlas-Language": "ru"})
        assert out.status_code == 200
        card = out.json()["understood"]
        assert card["outcome"] == "new" and card["kind"] == "flight" and card["assisted"] is True
        assert len(model.calls) == 1 and "KLMN7P" in model.calls[0]
        assert "PRIVATE-DOCUMENT-MARKER" not in out.text and "PRIVATE-DOCUMENT-MARKER" not in caplog.text
        assert "KLMN7P" not in caplog.text
        with client.atlas_store.factory() as db:
            records = list(db.scalars(select(TripSourceRecord)))
            assert records and all(r.raw == "" and r.source_id == "assisted:pasted" for r in records)
        again = client.post("/demo/import", json={"text": RU_TICKET, "assist": True,
                                                  "session": out.json()["session"]}).json()
        assert again["understood"]["outcome"] == "already_known"


def test_a_supported_format_never_reaches_the_model_even_with_consent():
    model = FakeModel(answer(FLIGHT))
    raw = (atlas_demo.FIX / atlas_demo.DOCS["F2"][1]).read_text().split("\n\n", 1)[1]
    with make_client(model) as client:
        out = client.post("/demo/import", json={"text": raw, "assist": True}).json()
        assert out["understood"]["outcome"] == "new" and "assisted" not in out["understood"]
        assert model.calls == []


def test_ungrounded_or_failed_assist_changes_nothing():
    with make_client(FakeModel(answer({**FLIGHT, "reference": "ZZZZZ9"}))) as client:
        first = client.post("/demo/import", json={"sample": "hotel"}).json()
        out = client.post("/demo/import", json={"text": RU_TICKET, "assist": True, "session": first["session"]})
        assert out.json()["understood"]["outcome"] == "unreadable"
        assert out.json()["trip"]["bookings"] == first["trip"]["bookings"]
    with make_client(FakeModel(fail=True)) as client:
        out = client.post("/demo/import", json={"text": RU_TICKET, "assist": True},
                          headers={"X-Atlas-Language": "ru"})
        assert out.status_code == 503 and out.json()["code"] == "assist_unavailable"
        assert "ИИ" in out.json()["message"]
    with make_client(FakeModel("no json here")) as client:
        assert client.post("/demo/import", json={"text": RU_TICKET, "assist": True}).status_code == 503


def test_one_document_with_two_bookings_is_all_or_nothing():
    text = RU_TICKET + HOTEL_TEXT
    with make_client(FakeModel(answer(FLIGHT, HOTEL))) as client:
        out = client.post("/demo/import", json={"text": text, "assist": True}).json()
        assert [c["kind"] for c in out["understood"]] == ["flight", "accommodation"]
        assert all(c["assisted"] for c in out["understood"])
        assert len(out["trip"]["bookings"]) == 2


def test_assist_is_rate_limited_separately():
    model = FakeModel(answer())
    with make_client(model) as client:
        codes = [client.post("/demo/import", json={"text": RU_TICKET + str(i), "assist": True}).status_code
                 for i in range(8)]
        assert codes[:6] == [200] * 6 and codes[6:] == [429, 429] and len(model.calls) == 6


# ---- text recognition --------------------------------------------------------------------------

needs_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract is not installed")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def picture(text: str, fmt: str = "JPEG") -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(FONT, 30)
    lines = text.splitlines()
    image = Image.new("RGB", (1300, 60 + 44 * len(lines)), "white")
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(lines):
        draw.text((40, 30 + 44 * index), line, fill="black", font=font)
    out = io.BytesIO()
    image.save(out, fmt)
    return out.getvalue()


def scanned_pdf(text: str) -> bytes:
    from PIL import Image
    out = io.BytesIO()
    Image.open(io.BytesIO(picture(text, "PNG"))).save(out, "PDF", resolution=150)
    return out.getvalue()


def sample(doc: str) -> str:
    return (atlas_demo.FIX / atlas_demo.DOCS[doc][1]).read_text().split("\n\n", 1)[1]


def test_image_endpoint_refuses_other_content_and_reports_missing_engine():
    with make_client(None) as client:
        assert client.post("/demo/import/image", content=b"x", headers={"Content-Type": "text/plain"}).status_code == 415
        out = client.post("/demo/import/image", content=b"\xff\xd8\xff", headers={"Content-Type": "image/jpeg"})
        assert out.status_code == 503 and out.json()["code"] == "ocr_unavailable"
        gone = client.post("/demo/import/image", content=b"\xff\xd8\xff",
                           headers={"Content-Type": "image/jpeg", "Authorization": "Bearer nope"})
        assert gone.status_code == 404


@needs_tesseract
@pytest.mark.skipif(not __import__("os").path.exists(FONT), reason="test font is not installed")
class TestRecognition:
    def test_photo_of_a_supported_booking_is_imported_and_labelled(self, caplog):
        with make_client(None, ocr.OCRExtractor()) as client, caplog.at_level(logging.INFO):
            assert client.get("/demo/capabilities").json()["ocr"] is True
            out = client.post("/demo/import/image", content=picture(sample("F1") + "\nPRIVATE-DOCUMENT-MARKER"),
                              headers={"Content-Type": "image/jpeg", "X-Atlas-Timezone": "Europe/Moscow"})
            assert out.status_code == 200
            card = out.json()["understood"]
            assert card["outcome"] == "new" and card["kind"] == "flight" and card["recognised"] is True
            assert "assisted" not in card
            assert "PRIVATE-DOCUMENT-MARKER" not in out.text and "PRIVATE-DOCUMENT-MARKER" not in caplog.text
            more = client.post("/demo/import/image", content=picture(sample("F2"), "PNG"),
                               headers={"Content-Type": "image/png",
                                        "Authorization": f"Bearer {out.json()['session']}"})
            assert more.json()["understood"]["kind"] == "accommodation"
            assert len(more.json()["trip"]["bookings"]) == 2

    def test_scanned_pdf_falls_back_to_recognition(self):
        with make_client(None, ocr.OCRExtractor()) as client:
            out = client.post("/demo/import/pdf", content=scanned_pdf(sample("F13")),
                              headers={"Content-Type": "application/pdf"})
            assert out.status_code == 200
            assert out.json()["understood"]["kind"] == "transfer" and out.json()["understood"]["recognised"] is True

    def test_scanned_pdf_without_engine_keeps_the_old_answer(self):
        with make_client(None) as client:
            out = client.post("/demo/import/pdf", content=scanned_pdf(sample("F13")),
                              headers={"Content-Type": "application/pdf"})
            assert out.status_code == 422 and out.json()["code"] == "pdf_no_text"

    def test_latin_booking_code_inside_russian_text_is_not_read_as_cyrillic(self):
        import asyncio
        text = asyncio.run(ocr.OCRExtractor().image(picture(RU_TICKET)))
        assert "KLMN7P" in text and "Аэрофлот" in text and "SVO" in text

    def test_photo_in_an_unknown_layout_uses_assist_only_with_the_header(self):
        model = FakeModel(answer(FLIGHT))
        with make_client(model, ocr.OCRExtractor()) as client:
            headers = {"Content-Type": "image/jpeg"}
            first = client.post("/demo/import/image", content=picture(RU_TICKET), headers=headers).json()
            assert first["understood"]["outcome"] == "unreadable" and first["understood"]["assist_available"]
            assert model.calls == []
            out = client.post("/demo/import/image", content=picture(RU_TICKET),
                              headers={**headers, "X-Atlas-Assist": "allow"}).json()
            assert out["understood"]["kind"] == "flight"
            assert out["understood"]["assisted"] is True and out["understood"]["recognised"] is True

    def test_bad_pictures_get_fixed_codes(self):
        with make_client(None, ocr.OCRExtractor()) as client:
            blank = client.post("/demo/import/image", content=picture(" \n "), headers={"Content-Type": "image/jpeg"})
            assert blank.status_code == 422 and blank.json()["code"] == "ocr_no_text"
            broken = client.post("/demo/import/image", content=b"\xff\xd8\xff" + b"0" * 64,
                                 headers={"Content-Type": "image/jpeg"})
            assert broken.status_code == 422 and broken.json()["code"] == "image_invalid"
            lying = client.post("/demo/import/image", content=b"GIF89a" + b"0" * 64,
                                headers={"Content-Type": "image/png"})
            assert lying.json()["code"] == "image_invalid"
            huge = client.post("/demo/import/image", content=b"\xff\xd8\xff" + b"0" * (ocr.MAX_IMAGE_BYTES + 1),
                               headers={"Content-Type": "image/jpeg"})
            assert huge.status_code == 413 and huge.json()["code"] == "image_too_large"
