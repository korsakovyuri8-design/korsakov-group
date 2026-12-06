#!/usr/bin/env python3
"""Fail-closed smoke of Atlas native client and FastAPI route compatibility."""
from pathlib import Path
import re

from fastapi.routing import APIRoute
from app.atlas_web.app import create_app
from app.atlas_web.sessions import SessionStore

ROOT = Path(__file__).resolve().parents[2]
API = ROOT / "atlas-android-native/app/src/main/java/com/korsakovgroup/atlas/data/AtlasApi.java"
APP = ROOT / "atlas-android-native/app/src/main/java/com/korsakovgroup/atlas/MainActivity.java"

def main():
    client_source = API.read_text(encoding="utf-8")
    native_source = APP.read_text(encoding="utf-8")
    assert 'public static final String ORIGIN = "https://atlas.korsakovgroup.com";' in client_source
    assert "Authorization" in client_source and "Bearer " in client_source
    assert "HttpsURLConnection" in client_source
    assert not any(x in client_source + native_source for x in
                   ("android.webkit.WebView", "TrustedWebActivity", "CustomTabsIntent"))
    declared = set(re.findall(r'"(/demo/[^"]+)"', client_source))
    required = {"/demo/trip", "/demo/sample", "/demo/import", "/demo/import/pdf", "/demo/import/image", "/demo/reset",
                "/demo/flight-status", "/demo/item/remove", "/demo/capabilities",
                "/demo/plan/role", "/demo/plan/date", "/demo/plan/stay-intent",
                "/demo/plan/origin", "/demo/plan/arrival-time",
                "/demo/plan/route", "/demo/plan/mobility"}
    assert declared == required, (declared-required, required-declared)
    app=create_app(store=SessionStore(ttl_seconds=3600))
    routes={(r.path,method) for r in app.routes if isinstance(r, APIRoute)
            for method in r.methods}
    for endpoint in required:
        expected_method="GET" if endpoint in ("/demo/trip", "/demo/sample", "/demo/capabilities") else "POST"
        assert (endpoint,expected_method) in routes, (endpoint, expected_method)
    print(f"PASS: {len(required)} native endpoints exist with matching HTTP methods")
    print("PASS: native HTTPS/auth usage; no WebView/TWA in native client")

if __name__=="__main__":
    main()
