from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.atlas_web.app import create_app
from app.atlas_web.sessions import SessionStore
from app.db.models import TripItem


def test_unknown_status_and_absent_provider_are_rendered_without_inventing_evidence():
    store = SessionStore()
    try:
        with TestClient(create_app(store=store)) as client:
            out = client.get("/demo/sample").json()
            s = store.get(out["session"])
            with s.lock:
                flight = s.db.scalar(select(TripItem).where(TripItem.trip_id == s.trip_id, TripItem.kind == "flight"))
                flight.provider = None
                flight.status = "unknown"
                s.db.commit()
            for lang in ("en", "ru"):
                response = client.get("/demo/trip", headers={"Authorization": f"Bearer {out['session']}", "X-Atlas-Language": lang})
                assert response.status_code == 200
                flight_view = next(item for item in response.json()["trip"]["items"] if item["kind"] == "flight")
                assert flight_view["provider"] is None
                assert flight_view["status"] == "unknown"
    finally:
        store.close()
