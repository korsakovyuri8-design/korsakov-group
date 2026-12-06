"""The post-deployment smoke for the newer routes, run against the app in-process."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient

from app.atlas_web.app import create_app
from app.atlas_web.sessions import SessionStore

PATH = Path(__file__).resolve().parents[2] / "scripts" / "ops" / "atlas-features-smoke.py"


def _smoke():
    spec = importlib.util.spec_from_file_location("atlas_features_smoke", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _through(client):
    def request(path, method="GET", data=None, token=None, mimetype="application/json"):
        headers = {"Authorization": "Bearer " + token} if token else {}
        if isinstance(data, dict):
            reply = client.request(method, path, json=data, headers=headers)
        elif data is not None:
            reply = client.request(method, path, content=data, headers={**headers, "Content-Type": mimetype})
        else:
            reply = client.request(method, path, headers=headers)
        try:
            body = reply.json()
        except ValueError:
            body = None
        return reply.status_code, body if isinstance(body, dict) else None
    return request


def test_a_current_backend_passes_and_optional_features_read_as_off():
    store = SessionStore(ttl_seconds=3600)
    lines = []
    with TestClient(create_app(store=store, flight_status=None)) as client:
        results = dict(_smoke().run(_through(client), out=lines.append))
    store.close()
    assert results["sample trip"] == "OK" and results["capabilities"] == "OK"
    assert results["flight status route"] == "OFF"
    assert results["photo import route"] in {"OK", "OFF"}       # OFF where Tesseract is not installed
    assert results["remove booking route"] == "OK"
    assert results["sample trip deleted"] == "OK"
    assert not any("Bearer" in line or "session" in line.lower() for line in lines)


def test_an_older_backend_is_reported_as_missing_routes():
    def old(path, method="GET", data=None, token=None, mimetype="application/json"):
        if path == "/demo/sample":
            return 200, {"session": "t" * 43, "trip": {"items": [{"key": "flight|1", "kind": "flight"}]}}
        if path == "/demo/reset":
            return 200, {"ok": True}
        return 404, None                                         # nginx or the frontend answered in HTML

    results = dict(_smoke().run(old, out=lambda line: None))
    assert results["capabilities"] == "MISSING"
    assert results["photo import route"] == "MISSING"
    assert results["flight status route"] == "MISSING"
    assert results["remove booking route"] == "MISSING"
    assert results["sample trip deleted"] == "OK"
