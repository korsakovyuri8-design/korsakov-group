#!/usr/bin/env python3
"""Read-only HTTPS preflight for Atlas public release prerequisites.

Only six fixed GET requests are made. No imports, tokens, cookies or trips are
created. A technical pass is not a release approval or a legal policy review.
Without an expected Play app-signing SHA-256, identity remains unverified and
the command exits non-zero even if all public resources are present. Terms
presence is advisory unless the operator supplies --require-terms.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import http.client
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from typing import Callable
import urllib.error
import urllib.parse
import urllib.request


PACKAGE_NAME = "com.korsakovgroup.atlas"
MAX_BODY_BYTES = 1024 * 1024
RESOURCES = (
    ("health", "/health"),
    ("manifest", "/manifest.webmanifest"),
    ("service_worker", "/sw.js"),
    ("privacy", "/privacy"),
    ("terms", "/terms"),
    ("assetlinks_document", "/.well-known/assetlinks.json"),
)


def origin(url: str) -> tuple[str, str, int]:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("HTTPS with a host is required")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs must not contain credentials")
    port = parsed.port if parsed.port is not None else 443
    if port == 0:
        raise ValueError("URL port must be between 1 and 65535")
    return parsed.scheme, parsed.hostname.lower(), port


def base_origin(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    origin(value)
    if parsed.path not in ("", "/") or "?" in value or "#" in value:
        raise ValueError("base URL must be an origin, without a path, query or fragment")
    return value.rstrip("/")


def fingerprint(value: str) -> str:
    value = value.strip()
    if not re.fullmatch(r"(?:[0-9A-Fa-f]{64}|[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){31})", value):
        raise ValueError("SHA-256 must be 64 hexadecimal digits or 32 colon-separated bytes")
    compact = value.replace(":", "").upper()
    if len(set(compact)) == 1:
        raise ValueError("SHA-256 must not be a repeated-character placeholder")
    return ":".join(compact[i:i + 2] for i in range(0, 64, 2))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Digital Asset Links requires a direct response; a login/HTTPS/domain
        # redirect must not become a false positive for the other paths either.
        return None


@dataclass(frozen=True)
class Response:
    requested_url: str
    final_url: str
    status: int | None
    content_type: str
    body: bytes = b""
    error: str | None = None


def fetch(url: str, timeout: float) -> Response:
    request = urllib.request.Request(
        url, method="GET", headers={"User-Agent": "AtlasPublicPreflight/1", "Accept": "*/*"},
    )
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as result:
            body = result.read(MAX_BODY_BYTES + 1)
            return Response(url, result.geturl(), result.status,
                            result.headers.get("Content-Type", ""), body)
    except urllib.error.HTTPError as exc:
        # Do not record server error bodies or redirect URLs, which can contain
        # diagnostics or parameters. A non-200 response already fails the gate.
        status, content_type = exc.code, exc.headers.get("Content-Type", "")
        exc.close()
        return Response(url, url, status, content_type)
    except (OSError, urllib.error.URLError, http.client.HTTPException, ValueError) as exc:
        # Only a class name is retained, never credentials from proxy errors.
        return Response(url, url, None, "", error=type(exc).__name__)


class DocumentText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ignored = 0
        self.title_depth = 0
        self.heading_depth = 0
        self.labels: list[str] = []
        self.visible: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.ignored += 1
        if tag == "title":
            self.title_depth += 1
        if tag in {"h1", "h2"}:
            self.heading_depth += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.ignored = max(0, self.ignored - 1)
        if tag == "title":
            self.title_depth = max(0, self.title_depth - 1)
        if tag in {"h1", "h2"}:
            self.heading_depth = max(0, self.heading_depth - 1)

    def handle_data(self, data):
        if self.ignored:
            return
        if self.title_depth or self.heading_depth:
            self.labels.append(data)
        if not self.title_depth:
            self.visible.append(data)


def check_resource(name: str, response: Response, base: str) -> dict:
    check = {"name": name, "path": urllib.parse.urlsplit(response.requested_url).path,
             "status": "failed", "http_status": response.status,
             "content_type": response.content_type.split(";", 1)[0].strip().lower()}
    if response.error:
        return check | {"status": "unknown", "reason": "request_error", "error_class": response.error}
    try:
        same_origin = origin(response.final_url) == origin(base)
    except ValueError:
        same_origin = False
    if not same_origin or response.final_url != response.requested_url:
        return check | {"reason": "redirect_or_origin_changed"}
    if response.status in (404, 410):
        return check | {"status": "missing", "reason": "resource_missing"}
    if response.status != 200:
        return check | {"reason": "redirect_response" if response.status and 300 <= response.status < 400 else "http_status"}
    if len(response.body) > MAX_BODY_BYTES:
        return check | {"reason": "response_too_large"}
    check["bytes"] = len(response.body)
    check["sha256"] = hashlib.sha256(response.body).hexdigest()
    mime = check["content_type"]
    try:
        text = response.body.decode("utf-8-sig")
        if name in {"health", "manifest", "assetlinks_document"}:
            allowed = {"application/json"}
            if name == "manifest":
                allowed.add("application/manifest+json")
            if mime not in allowed:
                return check | {"reason": "expected_json_content_type"}
            data = json.loads(text)
            if name == "health":
                if not isinstance(data, dict) or data.get("status") != "ok":
                    return check | {"reason": "health_body_not_ok"}
                check["deployment_version"] = "not_verified_by_health_response"
            elif name == "manifest":
                if not isinstance(data, dict) or data.get("name") != "Korsakov Atlas":
                    return check | {"reason": "unexpected_manifest_identity"}
                if data.get("display") not in {"standalone", "fullscreen"}:
                    return check | {"reason": "manifest_display"}
                for key in ("start_url", "scope"):
                    value = data.get(key)
                    if not isinstance(value, str) or not value:
                        return check | {"reason": "missing_manifest_" + key}
                    resolved = urllib.parse.urljoin(base + "/", value)
                    if origin(resolved) != origin(base):
                        return check | {"reason": "manifest_origin_mismatch"}
                if not isinstance(data.get("icons"), list) or not data["icons"]:
                    return check | {"reason": "manifest_icons_missing"}
                check["icons_fetched"] = False
            else:
                if not isinstance(data, list):
                    return check | {"reason": "assetlinks_not_array"}
                matching = [entry for entry in data if isinstance(entry, dict)
                            and isinstance(entry.get("target"), dict)
                            and entry["target"].get("namespace") == "android_app"
                            and entry["target"].get("package_name") == PACKAGE_NAME
                            and isinstance(entry.get("relation"), list)
                            and "delegate_permission/common.handle_all_urls" in entry["relation"]]
                certs: set[str] = set()
                for entry in matching:
                    values = entry["target"].get("sha256_cert_fingerprints")
                    if not isinstance(values, list) or not values:
                        return check | {"reason": "assetlinks_certificates_missing"}
                    for value in values:
                        if not isinstance(value, str):
                            return check | {"reason": "invalid_assetlinks_fingerprint"}
                        certs.add(fingerprint(value))
                if not certs:
                    return check | {"reason": "assetlinks_package_or_relation_missing"}
                check["package_name"] = PACKAGE_NAME
                check["sha256_cert_fingerprints"] = sorted(certs)
        elif name == "service_worker":
            if mime not in {"text/javascript", "application/javascript", "application/x-javascript"}:
                return check | {"reason": "expected_javascript_content_type"}
            if text.lstrip().lower().startswith(("<!doctype", "<html")) or "self.addEventListener" not in text:
                return check | {"reason": "service_worker_source_missing"}
            check["browser_activation"] = "not_tested"
        else:
            if mime not in {"text/html", "application/xhtml+xml"}:
                return check | {"reason": "expected_html_content_type"}
            document = DocumentText()
            document.feed(text)
            labels = " ".join(document.labels).casefold()
            markers = ("privacy", "конфиденциальност") if name == "privacy" else ("terms", "условия", "пользовательское соглашение")
            if not any(marker in labels for marker in markers):
                return check | {"reason": "policy_page_heading_missing"}
            if len(" ".join(document.visible).strip()) < 80:
                return check | {"reason": "policy_page_text_missing"}
            check["publisher_approval"] = "not_assessed"
            check["legal_accuracy"] = "not_assessed"
    except (ValueError, TypeError, UnicodeError):
        return check | {"reason": "invalid_content"}
    return check | {"status": "passed", "reason": "resource_present_and_validated"}


def run(base: str, expected_fingerprint: str | None = None, *, timeout: float = 12,
        require_terms: bool = False,
        fetcher: Callable[[str, float], Response] = fetch) -> dict:
    base = base_origin(base)
    expected = fingerprint(expected_fingerprint) if expected_fingerprint else None
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda resource: fetcher(base + resource[1], timeout), RESOURCES))
    checks = [check_resource(name, response, base) for (name, _), response in zip(RESOURCES, responses)]
    for check in checks:
        check["required"] = check["name"] != "terms" or require_terms
    document = next(check for check in checks if check["name"] == "assetlinks_document")
    identity = {"name": "play_signing_identity", "path": "/.well-known/assetlinks.json",
                "package_name": PACKAGE_NAME, "status": "unknown", "required": True}
    if expected is None:
        identity["reason"] = "expected_play_app_signing_fingerprint_not_supplied"
    elif document["status"] != "passed":
        identity["reason"] = "assetlinks_document_not_verified"
    else:
        matches = expected in document["sha256_cert_fingerprints"]
        identity.update(status="passed" if matches else "failed",
                        reason="expected_certificate_present" if matches else "expected_certificate_missing",
                        expected_sha256=expected)
    checks.append(identity)
    counts = {status: sum(check["status"] == status for check in checks)
              for status in ("passed", "missing", "failed", "unknown")}
    required_counts = {status: sum(check["status"] == status and check["required"] for check in checks)
                       for status in counts}
    status = "failed" if required_counts["missing"] or required_counts["failed"] else "incomplete" if required_counts["unknown"] else "passed"
    return {"checked_at_utc": datetime.now(timezone.utc).isoformat(), "base_url": base,
            "status": status, "exit_code": 0 if status == "passed" else 1,
            "read_only": True, "http_method": "GET", "request_count": len(RESOURCES),
            "redirects_followed": False, "counts": counts, "required_counts": required_counts,
            "terms_requirement": "required_by_operator" if require_terms else "advisory_status_not_determined",
            "checks": checks,
            "scope": "Public technical prerequisites only; not release approval",
            "not_checked": ["publisher approval and legal accuracy of privacy/terms",
                            "installed Play-signed application and TWA verification",
                            "actual deployment revision, storage durability and retention",
                            "trip import, deletion, offline behaviour and device UI"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="https://atlas.korsakovgroup.com")
    parser.add_argument("--play-sha256", help="Public Play APP SIGNING certificate SHA-256, not the upload key")
    parser.add_argument("--require-terms", action="store_true", help="Make terms presence a required technical check when applicable to this release")
    parser.add_argument("--timeout", type=float, default=12)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if not 0 < args.timeout <= 60:
        parser.error("timeout must be greater than 0 and at most 60 seconds")
    try:
        report = run(args.base_url, args.play_sha256, timeout=args.timeout, require_terms=args.require_terms)
    except ValueError as exc:
        parser.error(str(exc))
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.report:
        args.report.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
