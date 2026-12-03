#!/usr/bin/env python3
"""Freeze synthetic parser API responses for frontend contract/render tests.

Run with the backend's Python environment from any working directory. --check
compares a fresh API run with the committed fixture. No session bearer is saved.
These are synthetic confirmations, not evidence of testing genuine travel mail.
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

FRONTEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FRONTEND.parent / "hotelbot"))

from fastapi.testclient import TestClient  # noqa: E402

from app.atlas_web.app import create_app  # noqa: E402
from app.atlas_web.sessions import SessionStore  # noqa: E402
from tests.test_atlas_pdf_import import make_pdf  # noqa: E402
from tests.test_realworld_parsers import ROUND_TRIP_EN  # noqa: E402

FIXED_NOW = datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)
DESTINATION = FRONTEND / "src/lib/atlas/fixtures/api-realworld-multiflight.json"


def generate() -> dict:
    raw = ROUND_TRIP_EN.split("\n\n", 1)[1]
    pdf = make_pdf(raw)
    cases: dict = {}
    for language in ("en", "ru"):
        cases[language] = {}
        for transport in ("text", "pdf"):
            clock = lambda: 1_000_000.0
            store = SessionStore(ttl_seconds=2700, max_sessions=50, clock=clock)
            try:
                app = create_app(store=store, clock=clock, utcnow=lambda: FIXED_NOW)
                with TestClient(app) as client:
                    headers = {"X-Atlas-Language": language}
                    if transport == "pdf":
                        response = client.post("/demo/import/pdf", content=pdf,
                                               headers={**headers, "Content-Type": "application/pdf"})
                    else:
                        response = client.post("/demo/import", json={"text": raw}, headers=headers)
                    assert response.status_code == 200, response.status_code
                    first = response.json()
                    token = first.pop("session")
                    # Re-pasting the PDF text proves deduplication across import paths.
                    response = client.post("/demo/import", json={"text": raw, "session": token},
                                           headers=headers)
                    assert response.status_code == 200, response.status_code
                    repeated = response.json()
                    assert repeated.pop("session") == token
                    assert len(first["understood"]) == len(first["trip"]["bookings"]) == 3
                    assert {card["outcome"] for card in repeated["understood"]} == {"already_known"}
                    assert repeated["trip"] == first["trip"]
                    assert {b["key"] for b in first["trip"]["bookings"]} == {
                        item["key"] for item in first["trip"]["items"] if item["kind"] == "flight"
                    }
                    result = {"first": first, "repeated_as_text": repeated}
                    encoded = json.dumps(result)
                    assert token not in encoded
                    assert "Marko" not in encoded and "Ana" not in encoded
                    assert '"session"' not in encoded
                    cases[language][transport] = result
            finally:
                store.close()
    return {
        "provenance": {
            "source": "hotelbot/tests/test_realworld_parsers.py:ROUND_TRIP_EN",
            "fixed_now": FIXED_NOW.isoformat(),
            "source_kind": "synthetic confirmation and synthetic text PDF",
            "endpoints": ["POST /demo/import", "POST /demo/import/pdf"],
            "response_changes": "Only the top-level session bearer is removed; all travel facts are unchanged.",
            "repeat": "The same text is reimported into the session created by each first import.",
        },
        "source_text": raw,
        "source_pdf_base64": base64.b64encode(pdf).decode("ascii"),
        "cases": cases,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = generate()
    serialized = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if args.check:
        if DESTINATION.read_text(encoding="utf-8") != serialized:
            raise SystemExit("API fixture differs; regenerate after reviewing the backend change.")
        print("Fresh EN/RU text/PDF API responses match the saved session-free fixture.")
    else:
        DESTINATION.write_text(serialized, encoding="utf-8")
        print(f"Saved {DESTINATION.name}: 4 actual API cases, each with an unchanged-trip repeat.")


if __name__ == "__main__":
    main()
