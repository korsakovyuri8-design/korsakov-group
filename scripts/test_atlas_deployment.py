"""Offline deployment gates. No SSH, backend imports, real service or DB access."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("atlas_deployment", Path(__file__).with_name("check-atlas-deployment.py"))
assert SPEC and SPEC.loader
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)
SECRET = "fixture-password-NEVER-OUTPUT"
ACTIVE = {"state": "active", "pid": 123}
ENV = (b"HOTELBOT_ENV=prod\0HOTELBOT_ATLAS_SESSION_TTL_SECONDS=7776000\0"
       b"HOTELBOT_DATABASE_URL=postgresql+psycopg://user:" + SECRET.encode() +
       b"@private-db/atlas\0OPENAI_API_KEY=" + SECRET.encode() + b"\0")


def cli(args, raw=ENV, states=None):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(probe, "read_environment", return_value=raw), \
            mock.patch.object(probe, "service_state", side_effect=states, return_value=ACTIVE), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = probe.main(args)
    return code, out.getvalue(), err.getvalue()


class ProbeTests(unittest.TestCase):
    def test_ttl_only_outputs_one_validated_integer_without_env_or_dsn(self):
        self.assertEqual(cli(["--backend-ttl-only"]), (0, "7776000\n", ""))
        self.assertEqual(probe.selected_settings(ENV), {
            "environment_mode": "prod", "inactivity_ttl_seconds": 7776000,
            "database_scheme": "postgresql+psycopg",
        })

    def test_missing_invalid_or_duplicate_values_fail_without_echoing_them(self):
        cases = [
            ENV.replace(b"7776000", SECRET.encode()),
            ENV.replace(b"7776000", b"59"), ENV.replace(b"7776000", b"9007199254740992"),
            ENV.replace(b"7776000", b"1e6"), ENV.replace(b"7776000", b"-1"),
            ENV.replace(b"HOTELBOT_ATLAS_SESSION_TTL_SECONDS=7776000\0", b""),
            ENV.replace(b"HOTELBOT_ENV=prod", b"HOTELBOT_ENV=" + SECRET.encode()),
            ENV.replace(b"postgresql+psycopg://", SECRET.encode() + b"://"),
            ENV + b"hotelbot_atlas_session_ttl_seconds=60\0",
        ]
        for raw in cases:
            with self.subTest(raw_length=len(raw)):
                code, out, err = cli(["--backend-ttl-only"], raw)
                self.assertEqual(code, 1)
                self.assertEqual(out, "")
                self.assertNotIn(SECRET, err)
                self.assertNotIn("private-db", err)

    def test_nonproduction_inactive_and_restart_are_not_deployable(self):
        for raw, states in [
            (ENV.replace(b"HOTELBOT_ENV=prod", b"HOTELBOT_ENV=dev"), None),
            (ENV, [{"state": "inactive", "pid": 0}]),
            (ENV, [ACTIVE, {"state": "active", "pid": 456}]),
        ]:
            code, out, _ = cli(["--backend-ttl-only"], raw, states)
            self.assertEqual((code, out), (1, ""))

    def test_environment_permission_error_is_sanitized(self):
        with mock.patch.object(Path, "open", side_effect=PermissionError(SECRET)):
            with self.assertRaisesRegex(probe.ProbeError, "^backend_environment_permission_denied$"):
                probe.read_environment(123)

    def test_command_stderr_and_exception_do_not_reach_errors(self):
        failed = subprocess.CompletedProcess([], 1, b"", SECRET.encode())
        for result, error in [(failed, None), (None, OSError(SECRET)),
                              (None, subprocess.TimeoutExpired("systemctl", 5, output=SECRET.encode()))]:
            with mock.patch.object(probe.subprocess, "run", return_value=result, side_effect=error):
                with self.assertRaises(probe.ProbeError) as caught:
                    probe.command(["systemctl", "show", "atlas.service"])
                self.assertNotIn(SECRET, str(caught.exception))

    def test_invalid_systemctl_values_do_not_echo_secret(self):
        for raw in [b"ActiveState=" + SECRET.encode() + b"\nMainPID=123\n",
                    b"ActiveState=active\nMainPID=" + SECRET.encode() + b"\n"]:
            with mock.patch.object(probe, "command", return_value=raw):
                with self.assertRaisesRegex(probe.ProbeError, "^service_state_invalid$"):
                    probe.service_state("atlas.service")

    def test_inventory_reports_only_sanitized_whitelisted_facts(self):
        with mock.patch.object(probe, "repository_commit", return_value="a" * 40), \
                mock.patch.object(probe, "current_release", return_value="20261202T120000Z-abcdef012345"):
            code, out, err = cli([])
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["backend"]["database_scheme"], "postgresql+psycopg")
        self.assertNotIn(SECRET, out + err)
        self.assertNotIn("private-db", out + err)
        self.assertNotIn("OPENAI", out + err)
        self.assertTrue(report["repository_commit_is_checkout_not_running_code_attestation"])

    def test_unexpected_error_never_prints_exception_or_traceback(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(probe, "backend_settings", side_effect=RuntimeError(SECRET)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(probe.main(["--backend-ttl-only"]), 1)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "Atlas deployment check: unexpected_probe_failure\n")

    def test_current_release_rejects_unexpected_target_names(self):
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(probe, "FRONTEND", Path(temp)):
            target = Path(temp) / "releases" / "20261202T120000Z-abcdef012345"
            target.mkdir(parents=True)
            current = Path(temp) / "current"
            current.symlink_to(target)
            self.assertEqual(probe.current_release(), target.name)
            current.unlink()
            wrong = Path(temp) / SECRET
            wrong.mkdir()
            current.symlink_to(wrong)
            with self.assertRaisesRegex(probe.ProbeError, "^frontend_release_unknown$"):
                probe.current_release()


# Executed in an isolated temp directory with mocked operating-system commands.
# The real policy validator runs; the app, network and services do not.
FAKE_COMMAND = r'''#!/usr/bin/env python3
import json, os, pathlib, shutil, sys
name = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ["ATLAS_TEST_LOG"], "a") as out:
    out.write(json.dumps({"command": name, "args": args,
        "ttl": os.environ.get("HOTELBOT_ATLAS_SESSION_TTL_SECONDS"),
        "require_published": os.environ.get("ATLAS_PRIVACY_REQUIRE_PUBLISHED"),
        "database_secret_received": "HOTELBOT_DATABASE_URL" in os.environ}) + "\n")
if name == "git":
    if args[0] == "rev-parse": print("abcdef012345")
elif name == "rsync":
    shutil.copytree(args[-2], args[-1], dirs_exist_ok=True)
elif name == "bun" and args == ["run", "build"]:
    path = pathlib.Path(".output/server/index.mjs")
    path.parent.mkdir(parents=True)
    path.write_text("setInterval(() => {}, 1000);")
elif name == "curl" and "-w" in args:
    url = args[-1]
    fail_origin = os.environ.get("ATLAS_TEST_FAIL_ORIGIN", "")
    fail_lang = os.environ.get("ATLAS_TEST_FAIL_LANG", "")
    fail = fail_origin and url.startswith(fail_origin) and (not fail_lang or url.endswith(fail_lang))
    print(os.environ.get("ATLAS_TEST_FAIL_STATUS", "503") if fail else "200", end="")
elif name == "systemctl" and args[0] == "show":
    print("123")
'''


class DeploymentGateTests(unittest.TestCase):
    def run_deploy(self, *, approved=True, policy_ttl=7776000, fail_origin="", fail_lang="", fail_status="503", changed_ttl=False):
        with tempfile.TemporaryDirectory(prefix="atlas-ops-test-") as temp:
            work = Path(temp)
            repo, base, bin_dir = work / "repo", work / "frontend", work / "bin"
            source = repo / "atlas-frontend"
            for directory in [source / "scripts", source / "src/lib/privacy", repo / "scripts", bin_dir]:
                directory.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / "atlas-frontend/scripts/check-privacy-policy.mjs", source / "scripts")
            for item in (ROOT / "atlas-frontend/src/lib/privacy").glob("*.mjs"):
                shutil.copy2(item, source / "src/lib/privacy")
            # This stub is only a process-boundary stand-in; parsing/leakage is
            # covered above with credential-bearing synthetic /proc bytes.
            (repo / "scripts/check-atlas-deployment.py").write_text(
                "from pathlib import Path\n"
                "p = Path(__file__).with_suffix('.count')\n"
                "n = int(p.read_text()) if p.exists() else 0\np.write_text(str(n + 1))\n"
                + ("print(7776000 if n == 0 else 8888000)\n" if changed_ttl else "print(7776000)\n"))
            old = base / "releases/20261201T120000Z-111111111111"
            old.mkdir(parents=True)
            (base / "current").symlink_to(old)
            for name in ["git", "rsync", "bun", "curl", "systemctl", "ss", "chown", "sleep"]:
                path = bin_dir / name
                path.write_text(FAKE_COMMAND)
                path.chmod(0o755)
            policy = work / "policy.json"
            policy.write_text(json.dumps({
                "schemaVersion": 1, "publicationApproved": approved, "effectiveDate": "2026-12-02",
                "inactivityTtlSeconds": policy_ttl, "hosting": {"provider": "Synthetic host", "country": "Test country"},
                "dataRetention": {"en": "Synthetic retention fixture.", "ru": "Тестовые данные."},
                "backupRetention": {"en": "Synthetic backup fixture.", "ru": "Тестовые данные."},
                "externalServicesReviewed": True,
                "externalServices": [{"id": "osrm", "name": "OSRM", "description": {"en": "Test route service", "ru": "Тестовый сервис"}}],
            }))
            script = (ROOT / "atlas-frontend/deploy/deploy-atomic.sh").read_text()
            script = script.replace("BASE=/opt/atlas-frontend", f"BASE={base}", 1).replace("REPO=/opt/atlas", f"REPO={repo}", 1)
            path = work / "deploy.sh"
            path.write_text(script)
            log = work / "commands.jsonl"
            environment = {"PATH": str(bin_dir) + ":" + os.environ["PATH"], "HOME": str(work),
                           "ATLAS_PRIVACY_POLICY_FILE": str(policy), "ATLAS_TEST_LOG": str(log),
                           "ATLAS_TEST_FAIL_ORIGIN": fail_origin, "ATLAS_TEST_FAIL_LANG": fail_lang,
                           "ATLAS_TEST_FAIL_STATUS": fail_status}
            result = subprocess.run(["bash", str(path)], env=environment, capture_output=True, text=True, timeout=25)
            events = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
            switched = (base / "current").resolve() != old
            return result, events, switched

    def test_draft_and_mismatching_ttl_stop_before_install_and_live_switch(self):
        for values in [{"approved": False}, {"policy_ttl": 60}]:
            result, events, switched = self.run_deploy(**values)
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse(switched)
            self.assertFalse(any(row["command"] in {"bun", "systemctl"} for row in events))

    def test_build_requires_published_policy_and_receives_only_backend_ttl(self):
        result, events, switched = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(switched)
        build = next(row for row in events if row["command"] == "bun" and row["args"] == ["run", "build"])
        self.assertEqual(build["ttl"], "7776000")
        self.assertEqual(build["require_published"], "true")
        self.assertFalse(any(row["database_secret_received"] for row in events))
        urls = {row["args"][-1] for row in events if row["command"] == "curl"}
        for origin in ["http://127.0.0.1:18092", "http://127.0.0.1:8092", "https://atlas.korsakovgroup.com"]:
            self.assertIn(origin + "/privacy", urls)
            self.assertIn(origin + "/privacy?lang=ru", urls)

    def test_russian_draft_and_redirect_stop_before_switch(self):
        for status in ["503", "302"]:
            result, events, switched = self.run_deploy(fail_origin="http://127.0.0.1:18092", fail_lang="?lang=ru", fail_status=status)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(switched)
            self.assertFalse(any(row["command"] == "systemctl" for row in events))

    def test_backend_retention_changed_during_build_stops_switch(self):
        result, events, switched = self.run_deploy(changed_ttl=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("backend retention changed", result.stderr)
        self.assertFalse(switched)
        self.assertFalse(any(row["command"] == "systemctl" for row in events))

    def test_live_and_public_privacy_failure_use_existing_rollback(self):
        for origin in ["http://127.0.0.1:8092", "https://atlas.korsakovgroup.com"]:
            result, events, switched = self.run_deploy(fail_origin=origin, fail_lang="?lang=ru")
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(switched)
            restarts = [row for row in events if row["command"] == "systemctl" and row["args"][0] == "restart"]
            self.assertEqual(len(restarts), 2)


if __name__ == "__main__":
    unittest.main()
