#!/usr/bin/env python3
"""Read-only VPS deployment inventory; never import the app or contact a DB.

Run on the Atlas VPS with permission to read the backend's /proc environment.
Only three explicit settings are inspected, in memory. No .env is sourced and
no defaults are inferred. Values describe the running process environment, not
an introspection of the application's Settings object or database contents.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path("/opt/atlas")
FRONTEND = Path("/opt/atlas-frontend")
SERVICES = ("atlas.service", "atlas-frontend.service", "nginx.service")
MAX_ENV_BYTES = 1024 * 1024
MAX_TTL = 2**53 - 1  # Same exact-integer bound as the policy build validator.
KEYS = {b"HOTELBOT_ENV", b"HOTELBOT_ATLAS_SESSION_TTL_SECONDS", b"HOTELBOT_DATABASE_URL"}
STATES = {"active", "reloading", "inactive", "failed", "activating", "deactivating", "maintenance", "refreshing"}
DB_SCHEMES = {
    b"sqlite", b"sqlite+pysqlite", b"sqlite+aiosqlite", b"postgresql",
    b"postgresql+psycopg", b"postgresql+psycopg2", b"postgresql+asyncpg", b"postgresql+pg8000",
}


class ProbeError(Exception):
    """Only fixed, non-sensitive error codes are passed to this class."""


def command(args: list[str]) -> bytes:
    try:
        result = subprocess.run(args, capture_output=True, timeout=5, check=False,
                                env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "SYSTEMD_PAGER": ""})
    except (OSError, subprocess.SubprocessError):
        raise ProbeError("command_unavailable") from None
    if result.returncode != 0 or len(result.stdout) > 65536:
        raise ProbeError("command_failed")
    return result.stdout


def service_state(name: str) -> dict:
    raw = command(["systemctl", "show", name, "--property=ActiveState", "--property=MainPID"])
    fields = {}
    for line in raw.splitlines():
        key, sep, value = line.partition(b"=")
        if sep and key in {b"ActiveState", b"MainPID"}:
            if key in fields:
                raise ProbeError("service_state_invalid")
            fields[key] = value
    state = fields.get(b"ActiveState", b"").decode("ascii", errors="replace")
    pid = fields.get(b"MainPID", b"")
    if state not in STATES or not re.fullmatch(rb"[0-9]{1,10}", pid):
        raise ProbeError("service_state_invalid")
    return {"state": state, "pid": int(pid)}


def read_environment(pid: int) -> bytes:
    try:
        with (Path("/proc") / str(pid) / "environ").open("rb") as stream:
            raw = stream.read(MAX_ENV_BYTES + 1)
    except PermissionError:
        raise ProbeError("backend_environment_permission_denied") from None
    except OSError:
        raise ProbeError("backend_environment_unavailable") from None
    if len(raw) > MAX_ENV_BYTES or (raw and not raw.endswith(b"\0")):
        raise ProbeError("backend_environment_invalid")
    return raw


def selected_settings(raw: bytes) -> dict:
    # Pydantic's environment keys are case-insensitive. Ambiguous duplicates
    # fail rather than silently choosing a value. Unrelated fields are ignored.
    selected = {}
    for item in raw.split(b"\0"):
        key, sep, value = item.partition(b"=")
        key = key.upper()
        if sep and key in KEYS:
            if key in selected:
                raise ProbeError("backend_setting_duplicate")
            selected[key] = value
    mode = selected.get(b"HOTELBOT_ENV")
    if mode not in {b"dev", b"test", b"prod"}:
        raise ProbeError("backend_mode_unknown_or_invalid")
    ttl = selected.get(b"HOTELBOT_ATLAS_SESSION_TTL_SECONDS", b"")
    if not re.fullmatch(rb"[0-9]{1,16}", ttl) or not 60 <= int(ttl) <= MAX_TTL:
        raise ProbeError("backend_ttl_unknown_or_invalid")
    scheme, sep, _ = selected.get(b"HOTELBOT_DATABASE_URL", b"").partition(b"://")
    if not sep or scheme not in DB_SCHEMES:
        raise ProbeError("backend_database_scheme_unknown_or_invalid")
    return {"environment_mode": mode.decode("ascii"), "inactivity_ttl_seconds": int(ttl),
            "database_scheme": scheme.decode("ascii")}


def backend_settings() -> dict:
    before = service_state(SERVICES[0])
    if before["state"] != "active" or before["pid"] <= 0:
        raise ProbeError("backend_not_active")
    settings = selected_settings(read_environment(before["pid"]))
    if service_state(SERVICES[0]) != before:
        raise ProbeError("backend_changed_during_probe")
    return {"service": SERVICES[0], **before, **settings}


def repository_commit() -> str:
    value = command(["git", "-C", str(REPO), "rev-parse", "--verify", "HEAD"]).strip()
    if not re.fullmatch(rb"[0-9a-f]{40}|[0-9a-f]{64}", value):
        raise ProbeError("repository_commit_unknown")
    return value.decode("ascii")


def current_release() -> str:
    try:
        current = FRONTEND / "current"
        if not current.is_symlink():
            raise ProbeError("frontend_release_unknown")
        target = current.resolve(strict=True)
        releases = (FRONTEND / "releases").resolve(strict=True)
    except (OSError, RuntimeError):
        raise ProbeError("frontend_release_unknown") from None
    # Only the atomic deploy's timestamp-and-commit name is emitted, never an
    # arbitrary symlink target or process argument that might contain secrets.
    if (target.parent != releases or not target.is_dir() or
            not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{7,64}", target.name)):
        raise ProbeError("frontend_release_unknown")
    return target.name


def inventory() -> dict:
    report = {"status": "ok", "source": "explicit_running_process_environment",
              "repository_commit_is_checkout_not_running_code_attestation": True,
              "backend": None, "services": {}, "repository_commit": None,
              "frontend_current_release": None, "errors": []}
    for field, operation in (("backend", backend_settings), ("repository_commit", repository_commit),
                             ("frontend_current_release", current_release)):
        try:
            report[field] = operation()
        except ProbeError as error:
            report["errors"].append({"check": field, "reason": str(error)})
    for name in SERVICES:
        try:
            state = service_state(name)
            report["services"][name] = state
            if state["state"] != "active":
                report["errors"].append({"check": name, "reason": "service_not_active"})
        except ProbeError as error:
            report["services"][name] = {"state": "unknown"}
            report["errors"].append({"check": name, "reason": str(error)})
    if report["errors"]:
        report["status"] = "incomplete"
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-ttl-only", action="store_true",
                        help="Print only the validated running production backend TTL; fail if unknown")
    options = parser.parse_args(argv)
    try:
        if options.backend_ttl_only:
            backend = backend_settings()
            if backend["environment_mode"] != "prod":
                raise ProbeError("backend_not_production")
            print(backend["inactivity_ttl_seconds"])
            return 0
        report = inventory()
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if report["status"] == "ok" else 1
    except ProbeError as error:
        print(f"Atlas deployment check: {error}", file=sys.stderr)
        return 1
    except Exception:
        # Never include exception text, repr, traceback, process stderr or env.
        print("Atlas deployment check: unexpected_probe_failure", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
