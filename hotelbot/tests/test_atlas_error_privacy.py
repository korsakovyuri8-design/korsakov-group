from __future__ import annotations

import asyncio
import logging

from fastapi import Request
from fastapi.testclient import TestClient

from app.atlas_web.app import create_app
from app.atlas_web.sessions import SessionStore


def test_unhandled_trip_error_does_not_log_bearer_token(monkeypatch, caplog):
    marker = "secret-bearer-token-not-for-logs"
    store = SessionStore()

    def failed_lookup(_token):
        raise RuntimeError(f"Lookup failed for {marker}")

    monkeypatch.setattr(store, "get", failed_lookup)
    try:
        app = create_app(store=store)
        with TestClient(app, raise_server_exceptions=False) as client:
            with caplog.at_level(logging.ERROR, logger="atlas_web"):
                response = client.get(f"/demo/trip/{marker}")

        assert response.status_code == 500
        assert marker not in response.text
        assert "could not be confirmed" in response.json()["message"]
        logs = [record.getMessage() for record in caplog.records if record.name == "atlas_web"]
        assert logs
        assert all(marker not in message for message in logs)
        assert any("route=/demo/trip/{token}" in message for message in logs)
    finally:
        store.close()


def test_unhandled_error_without_route_does_not_fall_back_to_raw_url(caplog):
    marker = "private-path-not-for-logs"
    store = SessionStore()
    try:
        app = create_app(store=store)
        request = Request({
            "type": "http",
            "method": "GET",
            "path": f"/unknown/{marker}",
            "query_string": f"session={marker}".encode(),
        })
        handler = app.exception_handlers[Exception]
        with caplog.at_level(logging.ERROR, logger="atlas_web"):
            response = asyncio.run(handler(request, RuntimeError(marker)))

        assert response.status_code == 500
        logs = [record.getMessage() for record in caplog.records if record.name == "atlas_web"]
        assert logs
        assert all(marker not in message for message in logs)
        assert any("route=unmatched" in message for message in logs)
    finally:
        store.close()


def test_endpoint_exception_is_sanitized_before_reaching_asgi(monkeypatch):
    marker = "private-endpoint-error-not-for-asgi-logs"
    store = SessionStore()

    def failed_lookup(_token):
        raise RuntimeError(marker)

    monkeypatch.setattr(store, "get", failed_lookup)
    try:
        # If the exception reaches ServerErrorMiddleware, TestClient re-raises
        # it here just as an ASGI server would receive it for traceback logging.
        with TestClient(create_app(store=store), raise_server_exceptions=True) as client:
            response = client.get(f"/demo/trip/{marker}")

        assert response.status_code == 500
        assert marker not in response.text
        assert "could not be confirmed" in response.json()["message"]
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Referrer-Policy"] == "no-referrer"
    finally:
        store.close()
