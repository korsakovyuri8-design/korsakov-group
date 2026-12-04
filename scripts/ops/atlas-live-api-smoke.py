#!/usr/bin/env python3
"""Post-cutover smoke: synthetic Atlas trip only, no real bookings or credentials.

Run only after approved backend + nginx cutover. Uses HTTPS with TLS verification,
never follows redirects and never prints access keys or source/user content.
Creates one synthetic trip then resets it; checks server-side revocation.
"""
import json
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

ORIGIN = "https://atlas.korsakovgroup.com"
PLAN = "Поеду в Грузию через неделю. Конкретно в Тбилиси и Батуми."
MAX = 2_000_000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


opener = urllib.request.build_opener(
    urllib.request.HTTPSHandler(context=ssl.create_default_context()),
    NoRedirect(),
)


def request(path, method="GET", data=None, token=None, mimetype="application/json"):
    if not path.startswith("/") or "?" in path or "#" in path or "://" in path:
        raise ValueError("invalid_path")
    body = (json.dumps(data, ensure_ascii=False).encode("utf-8") if isinstance(data, dict)
            else data)
    headers = {"Accept": "application/json", "X-Atlas-Language": "ru"}
    if body is not None:
        headers["Content-Type"] = mimetype
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(ORIGIN + path, data=body, headers=headers, method=method)
    try:
        response = opener.open(req, timeout=20)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        code = response.status
        if code in {301, 302, 303, 307, 308}:
            raise ValueError("redirect_not_allowed")
        if "application/json" not in response.headers.get("Content-Type", "").lower():
            raise ValueError("non_json_api_response")
        contents = response.read(MAX + 1)
        if len(contents) > MAX:
            raise ValueError("oversized_api_response")
    return code, json.loads(contents.decode("utf-8"))


def ensure(condition, flag):
    if not condition:
        raise ValueError(flag)


def smoke():
    token = None
    deleted = False
    try:
        status, health = request("/health")
        ensure(status == 200 and health.get("status") == "ok", "health_failed")
        print("HEALTH=PASS")

        # No session or personal data; backend should reject this MIME type.
        status, reply = request("/demo/import/pdf", "POST", b"", mimetype="text/plain")
        ensure(status == 415 and reply.get("code") == "pdf_content_type", "pdf_route_failed")
        print("PDF_ROUTE=PASS")

        status, created = request("/demo/import", "POST", {"text": PLAN})
        ensure(status == 200, "plan_import_http_failed")
        token = created.get("session")
        ensure(isinstance(token, str) and len(token) > 20, "trip_access_token_missing")
        understood = created.get("understood", {})
        # "understood.status" is translated for RU clients (e.g. "Указано вами").
        # Compare machine-stable fields, not display text, for release checks.
        ensure(isinstance(understood, dict) and understood.get("kind") == "plan",
               "plan_not_recognised")
        trip = created.get("trip", {})
        ensure(trip.get("bookings") == [], "synthetic_booking_invented")
        plans = [p for p in trip.get("items", []) if p.get("kind") == "plan"]
        ensure(len(plans) == 1 and plans[0].get("status") == "stated"
               and plans[0]["detail"].get("place") == "Грузия"
               and plans[0]["detail"].get("timing_text") == "через неделю"
               and "Тбилиси" in plans[0]["detail"].get("note", "")
               and "Батуми" in plans[0]["detail"].get("note", ""),
               "plan_fields_missing")
        print("RUSSIAN_PLAN=PASS")
        print("NO_FAKE_BOOKINGS=PASS")

        # Exercise the 0.4.0 native client's ISO date payload before deployment.
        plan_key = plans[0].get("key")
        ensure(isinstance(plan_key, str) and plan_key, "synthetic_plan_key_missing")
        status, dated = request("/demo/plan/date", "POST",
                                {"session": token, "plan_key": plan_key, "value": "2026-12-15"},
                                token=token)
        ensure(status == 200, "iso_date_http_failed")
        dated_plans = [p for p in dated.get("trip", {}).get("items", []) if p.get("kind") == "plan"]
        ensure(len(dated_plans) == 1
               and dated_plans[0].get("key") == plan_key
               and dated_plans[0].get("detail", {}).get("date_text") == "15 December 2026"
               and dated_plans[0].get("detail", {}).get("resolved_date", {}).get("start_date") == "2026-12-15"
               and dated.get("trip", {}).get("bookings") == [],
               "iso_date_fields_missing")
        print("ISO_PLAN_DATE=PASS")

        status, retrieved = request("/demo/trip", "GET", token=token)
        ensure(status == 200 and retrieved.get("session") == token, "bearer_trip_route_failed")
        ensure(retrieved.get("trip", {}).get("bookings") == [], "retrieved_trip_unexpected")
        print("BEARER_GET_TRIP=PASS")

        status, result = request("/demo/reset", "POST", {"session": token})
        ensure(status == 200 and result.get("ok") is True, "reset_failed")
        deleted = True
        print("SYNTHETIC_TRIP_RESET=PASS")

        status, _ = request("/demo/trip", "GET", token=token)
        ensure(status == 404, "revoked_token_still_active")
        print("REVOKED_TOKEN=PASS")
        print("LIVE_API_SMOKE=PASS")
        return 0
    except Exception:
        print("LIVE_API_SMOKE=FAIL")
        # Do not print any exception details, submitted text, user data or token.
        return 1
    finally:
        if token is not None and not deleted:
            try:
                status, response = request("/demo/reset", "POST", {"session": token})
                print("SYNTHETIC_CLEANUP=" + ("PASS" if status == 200 and response.get("ok") is True
                                              else "REQUIRES_REVIEW"))
            except Exception:
                print("SYNTHETIC_CLEANUP=REQUIRES_REVIEW")


def self_test():
    ensure(ORIGIN.startswith("https://"), "insecure_origin")
    ensure("?=" not in PLAN and "Тбилиси" in PLAN, "bad_synthetic_plan")
    ensure(request.__name__ == "request", "request_missing")
    print("LIVE_API_SMOKE_SELFTEST=PASS")
    return 0


if __name__ == "__main__":
    sys.exit(self_test() if sys.argv[1:] == ["--self-test"] else smoke())
