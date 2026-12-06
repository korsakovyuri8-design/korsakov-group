#!/usr/bin/env python3
"""After a deployment: do the newer Atlas routes answer through nginx?

Complements atlas-live-api-smoke.py (which checks the 0.4 baseline). Uses only Atlas's own
fictional sample trip, deletes it at the end, prints no access key and no trip content.
HTTPS with certificate verification; redirects are refused.

Prints one line per check:
  OK        the route reached the backend and answered as this code expects
  OFF       the route works, the optional feature behind it is switched off on the server
  MISSING   nginx or an older backend answered instead (HTML, plain 404/405)
  FAIL      an unexpected answer
Exit code 0 when nothing is MISSING or FAIL.
"""
import json
import ssl
import sys
import urllib.error
import urllib.request

ORIGIN = "https://atlas.korsakovgroup.com"
MAX = 2_000_000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def https_request(path, method="GET", data=None, token=None, mimetype="application/json"):
    """(status, parsed JSON or None when the answer is not JSON)."""
    if not path.startswith("/") or "?" in path or "#" in path or "://" in path:
        raise ValueError("invalid_path")
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if isinstance(data, dict) else data
    headers = {"Accept": "application/json", "X-Atlas-Language": "en"}
    if body is not None:
        headers["Content-Type"] = mimetype
    if token:
        headers["Authorization"] = "Bearer " + token
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ssl.create_default_context()), NoRedirect())
    req = urllib.request.Request(ORIGIN + path, data=body, headers=headers, method=method)
    try:
        response = opener.open(req, timeout=30)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        status = response.status
        if "application/json" not in (response.headers.get("Content-Type") or "").lower():
            return status, None
        contents = response.read(MAX + 1)
    if len(contents) > MAX:
        return status, None
    try:
        parsed = json.loads(contents.decode("utf-8"))
    except ValueError:
        return status, None
    return status, parsed if isinstance(parsed, dict) else None


def run(request, out=print):
    """Run every check with the given request function; returns the list of (name, verdict)."""
    results = []

    def note(name, verdict, hint=""):
        results.append((name, verdict))
        out(f"{verdict:8}{name}" + (f" - {hint}" if hint else ""))

    status, sample = request("/demo/sample")
    token = sample.get("session") if status == 200 and sample else None
    items = ((sample or {}).get("trip") or {}).get("items") or []
    if not isinstance(token, str) or not items:
        note("sample trip", "FAIL", "cannot continue without the fictional sample trip")
        return results
    note("sample trip", "OK")
    try:
        status, caps = request("/demo/capabilities")
        if status == 200 and caps is not None:
            note("capabilities", "OK", ", ".join(f"{k}={'on' if caps.get(k) is True else 'off'}"
                                                 for k in ("ocr", "assist", "flight_status")))
        else:
            caps = {}
            note("capabilities", "MISSING", "GET /demo/capabilities does not reach this backend")

        # A few bytes that are not a picture: a backend with the route refuses them by name.
        status, reply = request("/demo/import/image", "POST", b"not a picture", token, "image/jpeg")
        code = (reply or {}).get("code", "")
        if reply is None:
            note("photo import route", "MISSING", "publish it: scripts/ops/atlas-publish-native-api-routes.py --apply")
        elif code == "ocr_unavailable":
            note("photo import route", "OFF", "install Tesseract on the server (docs/atlas/ASSIST_AND_OCR.md)")
        elif code.startswith("image_") or code.startswith("ocr_"):
            note("photo import route", "OK")
        else:
            note("photo import route", "FAIL", f"HTTP {status}")

        flight = next((i.get("key") for i in items if isinstance(i, dict) and i.get("kind") == "flight"), None)
        status, reply = request("/demo/flight-status", "POST", {"key": flight or ""}, token)
        code = (reply or {}).get("code", "")
        if reply is None or (status in (404, 405) and not code and "status" not in (reply or {})):
            note("flight status route", "MISSING", "POST /demo/flight-status does not reach this backend")
        elif code == "flight_status_unavailable":
            note("flight status route", "OFF", "no data service key configured (docs/atlas/FLIGHT_STATUS.md)")
        elif status == 200 or code.startswith("flight_status_"):
            note("flight status route", "OK", code or "a reading was returned")
        else:
            note("flight status route", "FAIL", f"HTTP {status}")

        victim = next((i.get("key") for i in items if isinstance(i, dict) and i.get("kind") != "plan"), None)
        status, reply = request("/demo/item/remove", "POST", {"session": token, "key": victim or ""})
        left = [i.get("key") for i in (((reply or {}).get("trip") or {}).get("items") or []) if isinstance(i, dict)]
        if reply is None or (status in (404, 405) and not (reply or {}).get("code") and "trip" not in (reply or {})):
            note("remove booking route", "MISSING", "POST /demo/item/remove does not reach this backend")
        elif status == 200 and reply.get("removed") is True and victim not in left:
            note("remove booking route", "OK")
        else:
            note("remove booking route", "FAIL", f"HTTP {status}")
    finally:
        status, reply = request("/demo/reset", "POST", {"session": token})
        note("sample trip deleted", "OK" if status == 200 and (reply or {}).get("ok") is True else "FAIL")
    return results


def main():
    results = run(https_request)
    bad = [name for name, verdict in results if verdict in ("MISSING", "FAIL")]
    print("RESULT: " + ("all newer routes answer" if not bad else "attention needed: " + ", ".join(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
