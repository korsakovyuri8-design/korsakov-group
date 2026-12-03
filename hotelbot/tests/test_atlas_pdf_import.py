from __future__ import annotations

import asyncio
import io
import logging

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
from sqlalchemy import select

from app.atlas_web.app import create_app
from app.atlas_web.pdf_import import PDFExtractor, PDFError, MAX_PDF_BYTES
from app.atlas_web.sessions import SessionStore
from app.db.models import TripSourceRecord, Trip
from app.trip import atlas_demo


def make_pdf(text: str = "", *, pages: int = 1, password: str | None = None) -> bytes:
    writer = PdfWriter()
    for index in range(pages):
        page = writer.add_blank_page(width=612, height=792)
        if text and index == 0:
            font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
            page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
            stream = DecodedStreamObject()
            lines = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for line in text.splitlines()]
            stream.set_data(("BT /F1 10 Tf 12 TL 20 750 Td " + " ".join(f"({line}) Tj T*" for line in lines) + " ET").encode("latin-1"))
            page[NameObject("/Contents")] = writer._add_object(stream)
    if password:
        writer.encrypt(password)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.fixture
def client():
    store = SessionStore()
    with TestClient(create_app(store=store)) as client:
        client.atlas_store = store
        yield client
    store.close()


def test_pdf_booking_uses_same_parser_and_does_not_store_raw_bytes(client, caplog):
    raw = (atlas_demo.FIX / atlas_demo.DOCS["F1"][1]).read_text()
    marker = "PRIVATE-DOCUMENT-MARKER"
    content = make_pdf(raw + "\n" + marker)
    with caplog.at_level(logging.INFO):
        response = client.post("/demo/import/pdf", content=content, headers={"Content-Type": "application/pdf"})
    assert response.status_code == 200
    out = response.json()
    assert out["understood"]["kind"] == "flight"
    assert out["understood"]["outcome"] == "new"
    assert marker not in response.text
    assert marker not in caplog.text
    assert "%PDF-" not in caplog.text
    with client.atlas_store.factory() as db:
        records = list(db.scalars(select(TripSourceRecord)))
        assert records
        assert all(row.raw == "" for row in records)


def test_pdf_updates_existing_trip_via_header(client):
    first = client.post("/demo/import", json={"sample": "flight"}).json()
    raw = (atlas_demo.FIX / atlas_demo.DOCS["F2"][1]).read_text()
    response = client.post("/demo/import/pdf", content=make_pdf(raw), headers={"Content-Type": "application/pdf", "Authorization": f"Bearer {first['session']}", "X-Atlas-Language": "ru"})
    assert response.status_code == 200
    assert response.json()["session"] == first["session"]
    assert len(response.json()["trip"]["items"]) == 2
    assert response.headers["Content-Language"] == "ru"


@pytest.mark.parametrize(("content", "code"), [
    (b"not a PDF", "pdf_invalid"),
    (make_pdf(), "pdf_no_text"),
    (make_pdf("secret", password="secret"), "pdf_encrypted"),
    (make_pdf("booking", pages=21), "pdf_too_many_pages"),
    (b"%PDF-" + b"0" * MAX_PDF_BYTES, "pdf_too_large"),
])
def test_pdf_rejections_do_not_create_trips(client, content, code):
    response = client.post("/demo/import/pdf", content=content, headers={"Content-Type": "application/pdf"})
    assert response.status_code in {413, 422}
    assert response.json()["code"] == code
    with client.atlas_store.factory() as db:
        assert list(db.scalars(select(Trip))) == []


def test_pdf_unknown_layout_does_not_create_a_trip(client):
    response = client.post("/demo/import/pdf", content=make_pdf("A text document without a booking"), headers={"Content-Type": "application/pdf"})
    assert response.status_code == 200
    assert response.json()["session"] is None
    assert response.json()["understood"]["outcome"] == "unreadable"


def test_pdf_content_type_is_required(client):
    response = client.post("/demo/import/pdf", content=make_pdf("hello"))
    assert response.status_code == 415


def test_pdf_worker_has_a_real_timeout_and_is_terminated(tmp_path, monkeypatch):
    from app.atlas_web import pdf_import
    worker = tmp_path / "slow_worker.py"
    worker.write_text("import time\ntime.sleep(60)\n")
    monkeypatch.setattr(pdf_import, "WORKER", worker)
    extractor = PDFExtractor(timeout=0.1)
    with pytest.raises(PDFError) as exc:
        asyncio.run(extractor.extract(b"%PDF-test"))
    assert exc.value.code == "pdf_timeout"
    assert extractor._slots._value == 2
