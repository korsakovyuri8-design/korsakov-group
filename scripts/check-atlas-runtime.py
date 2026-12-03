#!/usr/bin/env python3
"""Smoke-test compiled SSR and real Uvicorn on loopback with a disposable DB."""
from __future__ import annotations

import argparse
import base64
import http.client
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path


def port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def request(number, path, *, method="GET", data=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", number, timeout=10)
    try:
        is_json = data is not None and not isinstance(data, bytes)
        body = json.dumps(data).encode() if is_json else data
        connection.request(method, path, body=body, headers={
            **({"Content-Type": "application/json"} if is_json else {}),
            **(headers or {}),
        })
        response = connection.getresponse()
        return response.status, {key.lower(): value for key, value in response.getheaders()}, response.read()
    finally:
        connection.close()


def ready(number, path, process):
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError("Local service exited before readiness")
        try:
            if request(number, path)[0] == 200:
                return
        except (OSError, http.client.HTTPException):
            pass
        time.sleep(0.1)
    raise RuntimeError("Local service readiness timed out")


def stop(process):
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def synthetic_tickets(root: Path, python: str) -> dict:
    """Use the same invented tickets and actual PDF writer as the API tests."""
    command = """
import base64, json
from tests.test_atlas_pdf_import import make_pdf
from tests.test_realworld_parsers import CARD, ROUND_TRIP_EN
text = ROUND_TRIP_EN.split("\\n\\n", 1)[1]
quantities = CARD.format(under="Baggage 1 x 23.5 kg\\nSeat fee 12.50 EUR\\nSupport 24/7\\n")
ambiguous = CARD.format(under="Departure 24/7\\n")
print(json.dumps({"text": text, "pdf": base64.b64encode(make_pdf(text)).decode(),
                  "quantity_pdf": base64.b64encode(make_pdf(quantities)).decode(),
                  "ambiguous": ambiguous}))
"""
    result = subprocess.run(
        [python, "-c", command], cwd=root / "hotelbot", check=True,
        capture_output=True, text=True, timeout=30,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
    )
    fixture = json.loads(result.stdout)
    for key in ("pdf", "quantity_pdf"):
        fixture[key] = base64.b64decode(fixture[key])
    return fixture


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--python", required=True, help="Interpreter with hotelbot dependencies")
    args.add_argument("--node", default=shutil.which("node"))
    args.add_argument("--report", type=Path)
    options = args.parse_args()
    root = Path(__file__).resolve().parents[1]
    entry = root / "atlas-frontend/.output/server/index.mjs"
    if not entry.is_file() or not options.node:
        args.error("Build the frontend first and provide Node")
    report = {"status": "not-run", "production_contacted": False,
              "data": "synthetic fixtures only", "retention_seconds": 7776000,
              "retention_is_test_configuration_not_owner_policy": True, "checks": []}
    api = web = None
    with tempfile.TemporaryDirectory(prefix="atlas-runtime-check-") as name:
        temp = Path(name)
        api_log, web_log = temp / "api.log", temp / "web.log"
        api_file, web_file = api_log.open("wb"), web_log.open("wb")
        api_port, web_port = port(), port()
        api_env = dict(os.environ)
        api_env.update({
            "HOTELBOT_ENV": "prod",
            "HOTELBOT_DATABASE_URL": "sqlite:///" + str(temp / "atlas.db"),
            "HOTELBOT_ATLAS_SESSION_TTL_SECONDS": "7776000",
            "HOTELBOT_ATLAS_MAX_SESSIONS": "2",
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        command = [options.python, "-m", "uvicorn", "app.atlas_web.app:create_app",
                   "--factory", "--host", "127.0.0.1", "--port", str(api_port), "--no-access-log"]
        web_env = dict(os.environ, NODE_ENV="production", HOST="127.0.0.1", PORT=str(web_port))
        try:
            api = subprocess.Popen(command, cwd=root / "hotelbot", env=api_env, stdout=api_file, stderr=api_file)
            web = subprocess.Popen([options.node, str(entry)], cwd=root / "atlas-frontend", env=web_env, stdout=web_file, stderr=web_file)
            ready(api_port, "/health", api)
            ready(web_port, "/", web)
            report["checks"].append("real Uvicorn and production SSR startup")

            text = (root / "hotelbot/data/trips/fixtures/F1_airline_lgw_tgd.eml").read_text()
            status, _, body = request(api_port, "/demo/import", method="POST", data={"text": text}, headers={"X-Atlas-Language": "ru"})
            assert status == 200
            imported = json.loads(body)
            token = imported["session"]
            assert imported.get("understood", {}).get("kind") == "flight"
            auth = {"Authorization": "Bearer " + token, "X-Atlas-Language": "ru"}
            status, headers, body = request(api_port, "/demo/trip", headers=auth)
            assert status == 200 and headers.get("content-language") == "ru"
            assert headers.get("cache-control") == "no-store"
            original = json.loads(body)["trip"]["items"]
            assert original
            report["checks"].append("supported synthetic import, header auth and Russian API response")

            tickets = synthetic_tickets(root, options.python)
            ticket_text, ticket_pdf = tickets["text"], tickets["pdf"]
            status, headers, body = request(
                api_port, "/demo/import/pdf", method="POST", data=ticket_pdf,
                headers={"Content-Type": "application/pdf", "X-Atlas-Language": "ru"},
            )
            multiple = json.loads(body)
            assert status == 200 and headers.get("content-language") == "ru", (
                "PDF HTTP result", status, headers.get("content-language"), multiple.get("code"),
            )
            cards = multiple["understood"]
            assert isinstance(cards, list) and len(cards) == 3
            assert {card["outcome"] for card in cards} == {"new"}
            assert [card["title"] for card in cards] == ["Рейс TK371", "Рейс TK1979", "Рейс TK1986"]
            multi_token = multiple["session"]
            multi_auth = {"Authorization": "Bearer " + multi_token, "X-Atlas-Language": "en"}
            multi_original = multiple["trip"]["items"]
            assert len(multi_original) == 3
            assert {item["detail"]["flight_number"] for item in multi_original} == {"TK371", "TK1979", "TK1986"}
            assert {row["key"] for row in multiple["trip"]["bookings"]} == {item["key"] for item in multi_original}
            report["checks"].append("three-flight PDF passes the real bounded pypdf worker and returns three Russian cards with distinct item keys")

            status, headers, body = request(
                api_port, "/demo/import", method="POST",
                data={"session": multi_token, "text": ticket_text},
                headers={"X-Atlas-Language": "en"},
            )
            assert status == 200 and headers.get("content-language") == "en"
            repeated = json.loads(body)
            assert len(repeated["understood"]) == 3
            assert {card["outcome"] for card in repeated["understood"]} == {"already_known"}
            assert repeated["trip"]["items"] == multi_original
            rows = {row["key"]: row for row in repeated["trip"]["bookings"]}
            for item in multi_original:
                assert item["detail"]["flight_number"] in rows[item["key"]]["title"]
            report["checks"].append("same ticket pasted after PDF is already known; English cards retain each flight's title without duplicates")

            status, _, body = request(
                api_port, "/demo/import/pdf", method="POST", data=tickets["quantity_pdf"],
                headers={"Content-Type": "application/pdf", "X-Atlas-Language": "en"},
            )
            assert status == 200
            quantity = json.loads(body)
            assert quantity["understood"]["outcome"] == "new"
            quantity_token = quantity["session"]
            quantity_auth = {"Authorization": "Bearer " + quantity_token}
            quantity_original = quantity["trip"]["items"]
            assert len(quantity_original) == 1
            detail = quantity_original[0]["detail"]
            assert detail["flight_number"] == "FZ1942"
            assert detail["departs"]["local"] == "2026-12-11T23:40"
            assert detail["arrives"]["local"] == "2026-12-12T02:25"
            report["checks"].append("quantity PDF preserves the itinerary date across baggage, EUR fee and Support 24/7 lines")

            status, _, body = request(
                api_port, "/demo/import", method="POST",
                data={"session": quantity_token, "text": tickets["ambiguous"]},
            )
            refused = json.loads(body)
            assert status == 200 and refused["understood"]["outcome"] == "unreadable"
            assert refused["trip"]["items"] == quantity_original
            report["checks"].append("Departure 24/7 remains an unreadable yearless date and leaves the existing trip unchanged")

            stop(api)
            api = subprocess.Popen(command, cwd=root / "hotelbot", env=api_env, stdout=api_file, stderr=api_file)
            ready(api_port, "/health", api)
            status, _, body = request(api_port, "/demo/trip", headers=auth)
            assert status == 200 and json.loads(body)["trip"]["items"] == original
            status, _, body = request(api_port, "/demo/trip", headers=multi_auth)
            assert status == 200 and json.loads(body)["trip"]["items"] == multi_original
            status, _, body = request(api_port, "/demo/trip", headers=quantity_auth)
            assert status == 200 and json.loads(body)["trip"]["items"] == quantity_original
            report["checks"].append("all three trips recovered after cache eviction and actual process restart with explicit retention")

            for session, session_auth in ((token, auth), (multi_token, multi_auth), (quantity_token, quantity_auth)):
                status, _, body = request(api_port, "/demo/reset", method="POST", data={"session": session})
                assert status == 200 and json.loads(body).get("ok") is True
                assert request(api_port, "/demo/trip", headers=session_auth)[0] == 404
            report["checks"].append("server-confirmed reset revokes each imported trip")

            marker = "ATLAS_SYNTHETIC_SHARED_TEXT_934871"
            status, headers, body = request(web_port, "/import?text=" + marker)
            assert status == 200 and headers.get("cache-control") == "no-store"
            assert headers.get("referrer-policy") == "no-referrer"
            assert b"atlas" in body.lower()
            report["checks"].append("compiled private share-target SSR has no-store and no-referrer")
            for route in ("/profile", "/trip", "/offline.html", "/manifest.webmanifest", "/sw.js"):
                assert request(web_port, route)[0] == 200, route
            assert request(web_port, "/demo")[0] == 404
            report["checks"].append("compiled active routes and PWA files load; production demo is unavailable")

            stop(api)
            stop(web)
            api = web = None
            api_file.close()
            web_file.close()
            for log in (api_log, web_log):
                content = log.read_text(errors="replace")
                assert all(value not in content for value in (token, multi_token, quantity_token, marker))
                assert "Demo Air booking confirmation" not in content
                assert "ZQ4T9P" not in content and "Marko Example" not in content
                assert "7HGT2L" not in content
            report["checks"].append("no synthetic token or shared text in actual API/SSR logs")
            report["status"] = "passed"
        finally:
            stop(api)
            stop(web)
            api_file.close()
            web_file.close()
    if options.report:
        options.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
