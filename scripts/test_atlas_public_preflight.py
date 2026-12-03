"""Offline failure-mode checks. These tests never contact a public server."""
from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest
from unittest import mock
import urllib.error


SPEC = importlib.util.spec_from_file_location("atlas_public_preflight", Path(__file__).with_name("check-atlas-public.py"))
assert SPEC and SPEC.loader
preflight = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = preflight
SPEC.loader.exec_module(preflight)
BASE = "https://atlas.example.test"
SHA = ":".join(["AB"] * 32)
OTHER_SHA = ":".join(["CD"] * 32)


def resources():
    return {
        "/health": ("application/json", json.dumps({"status": "ok"})),
        "/manifest.webmanifest": ("application/manifest+json", json.dumps({
            "name": "Korsakov Atlas", "display": "standalone", "start_url": "/", "scope": "/",
            "icons": [{"src": "/atlas-icon-192.png", "sizes": "192x192"}],
        })),
        "/sw.js": ("text/javascript", 'self.addEventListener("fetch", event => {});'),
        "/privacy": ("text/html", "<html><title>Privacy policy</title><h1>Privacy policy</h1><p>" +
                     "This is synthetic policy text used only to check accessible document presence. " * 2 + "</p></html>"),
        "/terms": ("text/html", "<html><title>Terms of service</title><h1>Terms of service</h1><p>" +
                   "This is synthetic terms text used only to check accessible document presence. " * 2 + "</p></html>"),
        "/.well-known/assetlinks.json": ("application/json", json.dumps([{
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {"namespace": "android_app", "package_name": preflight.PACKAGE_NAME,
                       "sha256_cert_fingerprints": [SHA]},
        }])),
    }


def response(path, body=None, *, status=200, mime=None, final_url=None, error=None):
    original_mime, original_body = resources()[path]
    value = original_body if body is None else body
    return preflight.Response(BASE + path, final_url or BASE + path, status,
                              original_mime if mime is None else mime,
                              value if isinstance(value, bytes) else value.encode(), error)


def run_with(overrides=None, sha=SHA, *, require_terms=False):
    overrides = overrides or {}
    calls = []
    def fetcher(url, timeout):
        calls.append(url)
        path = url.removeprefix(BASE)
        return overrides.get(path, response(path))
    result = preflight.run(BASE, sha, fetcher=fetcher, require_terms=require_terms)
    return result, calls


def check_named(report, name):
    return next(check for check in report["checks"] if check["name"] == name)


class PublicPreflightTests(unittest.TestCase):
    def test_six_fixed_resources_and_known_play_certificate_pass_only_technical_checks(self):
        report, calls = run_with()
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(set(calls), {BASE + path for _, path in preflight.RESOURCES})
        self.assertEqual(len(calls), 6)
        self.assertEqual(report["http_method"], "GET")
        self.assertEqual(check_named(report, "privacy")["legal_accuracy"], "not_assessed")
        self.assertIn("not release approval", report["scope"])

    def test_missing_play_fingerprint_is_unknown_and_nonzero(self):
        report, _ = run_with(sha=None)
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["exit_code"], 1)
        self.assertEqual(check_named(report, "play_signing_identity")["status"], "unknown")

    def test_upload_certificate_does_not_substitute_for_expected_play_certificate(self):
        report, _ = run_with(sha=OTHER_SHA)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(check_named(report, "play_signing_identity")["reason"], "expected_certificate_missing")

    def test_fingerprint_input_is_strict_and_normalized(self):
        self.assertEqual(preflight.fingerprint("ab" * 32), SHA)
        for value in ["AB:" * 32, "AB" * 31, "GG" * 32, "AB " * 32, "00" * 32, "FF" * 32]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                preflight.fingerprint(value)

    def test_only_https_origin_without_credentials_query_or_path_is_allowed(self):
        for value in ["http://atlas.example.test", "https://user:pass@atlas.example.test", 
                      "https://atlas.example.test/path", "https://atlas.example.test?token=x",
                      "https://atlas.example.test#secret", "https://atlas.example.test:bad",
                      "https://atlas.example.test?", "https://atlas.example.test#", "https://atlas.example.test:0"]:
            with self.subTest(url=value), self.assertRaises(ValueError):
                preflight.run(value, fetcher=lambda *args: self.fail("invalid origin made a request"))

    def test_redirect_is_not_followed_and_cannot_pass(self):
        handler = preflight.NoRedirect()
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "https://other.test/health"))
        report, _ = run_with({"/health": response("/health", status=302)})
        self.assertEqual(check_named(report, "health")["reason"], "redirect_response")
        self.assertEqual(report["exit_code"], 1)

    def test_final_origin_change_or_https_downgrade_fails_even_with_good_json(self):
        for final in ["https://other.test/health", "http://atlas.example.test/health", BASE + "/login"]:
            with self.subTest(final=final):
                report, _ = run_with({"/health": response("/health", final_url=final)})
                self.assertEqual(check_named(report, "health")["reason"], "redirect_or_origin_changed")

    def test_health_html_200_is_not_healthy_even_when_labeled_as_json(self):
        for mime in ["text/html", "application/json"]:
            with self.subTest(mime=mime):
                report, _ = run_with({"/health": response("/health", "<html>Today — Atlas</html>", mime=mime)})
                self.assertEqual(check_named(report, "health")["status"], "failed")
                self.assertEqual(report["exit_code"], 1)

    def test_json_ok_body_with_wrong_mime_or_non_ok_status_fails(self):
        for value in [response("/health", mime="text/plain"), response("/health", '{"status":"maintenance"}')]:
            report, _ = run_with({"/health": value})
            self.assertEqual(check_named(report, "health")["status"], "failed")

    def test_missing_and_network_unknown_are_distinct_and_both_fail_required_gate(self):
        report, _ = run_with({"/privacy": response("/privacy", status=404),
                              "/health": response("/health", status=None, error="URLError")})
        self.assertEqual(check_named(report, "privacy")["status"], "missing")
        self.assertEqual(check_named(report, "health")["status"], "unknown")
        self.assertEqual(report["exit_code"], 1)

    def test_marketing_html_fallback_is_not_a_policy(self):
        html = "<html><title>Today — Atlas</title><h1>Your trip</h1><p>" + "Welcome to Atlas. " * 20 + "</p></html>"
        report, _ = run_with({"/privacy": response("/privacy", html)})
        self.assertEqual(check_named(report, "privacy")["reason"], "policy_page_heading_missing")

    def test_missing_terms_are_advisory_until_operator_requires_them(self):
        missing = {"/terms": response("/terms", status=404)}
        report, _ = run_with(missing)
        self.assertEqual(report["status"], "passed")
        self.assertFalse(check_named(report, "terms")["required"])
        report, _ = run_with(missing, require_terms=True)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(check_named(report, "terms")["required"])

    def test_assetlinks_other_package_or_relation_cannot_bind_atlas(self):
        for old, new in [(preflight.PACKAGE_NAME, "com.example.other"),
                         ("delegate_permission/common.handle_all_urls", "delegate_permission/common.get_login_creds")]:
            body = resources()["/.well-known/assetlinks.json"][1].replace(old, new)
            report, _ = run_with({"/.well-known/assetlinks.json": response("/.well-known/assetlinks.json", body)})
            self.assertEqual(check_named(report, "assetlinks_document")["status"], "failed")

    def test_assetlinks_repeated_character_placeholder_does_not_pass_document_check(self):
        for placeholder in [":".join(["00"] * 32), ":".join(["FF"] * 32)]:
            body = resources()["/.well-known/assetlinks.json"][1].replace(SHA, placeholder)
            report, _ = run_with({"/.well-known/assetlinks.json": response("/.well-known/assetlinks.json", body)})
            self.assertEqual(check_named(report, "assetlinks_document")["status"], "failed")
            self.assertEqual(report["exit_code"], 1)

    def test_manifest_cannot_launch_another_origin(self):
        body = resources()["/manifest.webmanifest"][1].replace('"start_url": "/"', '"start_url": "https://other.test/"')
        report, _ = run_with({"/manifest.webmanifest": response("/manifest.webmanifest", body)})
        self.assertEqual(check_named(report, "manifest")["reason"], "manifest_origin_mismatch")

    def test_worker_html_fallback_and_oversized_response_fail(self):
        report, _ = run_with({"/sw.js": response("/sw.js", "<html>Atlas</html>", mime="text/javascript"),
                              "/privacy": response("/privacy", b"x" * (preflight.MAX_BODY_BYTES + 1))})
        self.assertEqual(check_named(report, "service_worker")["status"], "failed")
        self.assertEqual(check_named(report, "privacy")["reason"], "response_too_large")

    def test_fetch_makes_get_without_credentials_and_does_not_expose_http_error_body(self):
        body = io.BytesIO(b"private server diagnostics")
        error = urllib.error.HTTPError(BASE + "/health", 302, "Found",
                                       {"Content-Type": "text/html", "Location": "https://other.test/?secret=x"}, body)
        opener = mock.Mock()
        opener.open.side_effect = error
        with mock.patch.object(preflight.urllib.request, "build_opener", return_value=opener):
            result = preflight.fetch(BASE + "/health", 1)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)
        self.assertNotIn("Authorization", request.headers)
        self.assertNotIn("Cookie", request.headers)
        self.assertEqual(result.status, 302)
        self.assertEqual(result.body, b"")
        self.assertTrue(body.closed)

    def test_incomplete_network_response_is_unknown_without_exposing_error_details(self):
        opener = mock.Mock()
        opener.open.side_effect = preflight.http.client.IncompleteRead(b"private diagnostics", 400)
        with mock.patch.object(preflight.urllib.request, "build_opener", return_value=opener):
            result = preflight.fetch(BASE + "/health", 1)
        self.assertEqual(result.error, "IncompleteRead")
        self.assertEqual(result.body, b"")
        check = preflight.check_resource("health", result, BASE)
        self.assertEqual(check["status"], "unknown")
        self.assertNotIn("private", json.dumps(check))


if __name__ == "__main__":
    unittest.main()
