"""Run the live release smoke contract against an isolated in-memory Atlas app.

Regression: Russian JSON localises user-facing understood.status, but the
canonical trip item stays status=stated. A deployment smoke test must not
fail and roll back production solely because a display label was translated.
No network, accounts, real DB or personal tickets are involved here.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient

from app.atlas_web.app import create_app
from app.atlas_web.sessions import SessionStore


SMOKE_PATH = Path(__file__).resolve().parents[2] / "scripts" / "ops" / "atlas-live-api-smoke.py"


def test_live_smoke_supports_russian_localized_status_without_false_rollback(monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("atlas_live_api_smoke_contract", SMOKE_PATH)
    assert spec is not None and spec.loader is not None
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)
    assert smoke.PLAN.endswith(".")  # Real Android report included sentence-final punctuation.

    store = SessionStore(ttl_seconds=3600)
    seen = {"understood_status": None, "machine_status": None, "cleanup_calls": 0}

    try:
        with TestClient(create_app(store=store)) as client:
            def local_request(path, method="GET", data=None, token=None,
                              mimetype="application/json"):
                headers = {"Accept": "application/json", "X-Atlas-Language": "ru"}
                if token:
                    headers["Authorization"] = "Bearer " + token
                if isinstance(data, dict):
                    response = client.request(method, path, headers=headers, json=data)
                elif data is not None:
                    headers["Content-Type"] = mimetype
                    response = client.request(method, path, headers=headers, content=data)
                else:
                    response = client.request(method, path, headers=headers)
                body = response.json()
                if path == "/demo/import" and response.status_code == 200:
                    seen["understood_status"] = body["understood"]["status"]
                    seen["machine_status"] = next(
                        entry["status"] for entry in body["trip"]["items"]
                        if entry["kind"] == "plan"
                    )
                if path == "/demo/reset":
                    seen["cleanup_calls"] += 1
                return response.status_code, body

            monkeypatch.setattr(smoke, "request", local_request)
            assert smoke.smoke() == 0
    finally:
        store.close()

    output = capsys.readouterr().out
    assert "LIVE_API_SMOKE=PASS" in output
    assert "REVOKED_TOKEN=PASS" in output
    assert "ISO_PLAN_DATE=PASS" in output
    assert seen == {
        "understood_status": "Указано вами",
        "machine_status": "stated",
        "cleanup_calls": 1,
    }
