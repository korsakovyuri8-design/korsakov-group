#!/usr/bin/env python3
"""Atlas VPS release gate. Read-only; outputs no secrets, user data, URLs or tokens.

Run as root on server1 AFTER verifying exact integration commit & database backup.
This script intentionally does not install, write, restart or modify anything.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

OLD_SHA = "be6753366df8fa12a6014dd31a6652ab1ce051e7"
STAGED_SHA = "ad7dbaa23e668bad306a7cd76404921ea14c57a3"
STAGED_DIR = Path("/opt/atlas-stage-20261203")
STAGED_VENV = Path("/opt/atlas-stage-venv-20261203")
PROD_DIR = Path("/opt/atlas")
ENV_PATH = Path("/etc/atlas/atlas.env")
BACKUP_PATH = Path("/root/atlas-backups/predeploy_u2pwu5fk/atlas_prod.dump")
REQUIRED_TTL = 31536000
TIMEOUT = 8


def cmd(argv: list[str]) -> tuple[int, str]:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT, check=False,
                           env={"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                                "HOME": "/root", "LC_ALL": "C", "SYSTEMD_PAGER": ""})
        return p.returncode, p.stdout
    except (OSError, subprocess.SubprocessError):
        return 255, ""


def get_systemd_value(prop: str) -> str | None:
    rc, out = cmd(["systemctl", "show", "atlas.service", "-p", prop, "--value"])
    return out.strip() if rc == 0 else None


def get_env_value(blob: bytes, key: str) -> bytes | None:
    prefix = key.encode() + b"="
    vals = [entry[len(prefix):] for entry in blob.split(b"\0") if entry.startswith(prefix)]
    return vals[0] if len(vals) == 1 else None


def envfile_field(path: Path, name: str) -> bytes | None:
    """Parse only the named key; never return a whole envfile to stdout."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    expr = re.compile(rb"^\s*(?:export\s+)?" + re.escape(name.encode()) + rb"\s*=\s*(.*)$")
    vals = []
    for line in data.splitlines():
        m = expr.match(line)
        if m:
            vals.append(m.group(1).strip().strip(b'\"\''))
    return vals[0] if len(vals) == 1 else None


def git_sha(path: Path) -> str | None:
    rc, out = cmd(["git", "-C", str(path), "rev-parse", "--verify", "HEAD"])
    value = out.strip()
    return value if rc == 0 and re.fullmatch(r"[0-9a-f]{40}", value) else None


def git_clean(path: Path) -> bool:
    rc, out = cmd(["git", "-C", str(path), "status", "--porcelain"])
    return rc == 0 and not out.strip()


def safe_proc_args(pid: int) -> list[str]:
    try:
        raw = (Path("/proc") / str(pid) / "cmdline").read_bytes()
    except OSError:
        return []
    return [part.decode("utf-8", errors="replace") for part in raw.split(b"\0") if part]


def has_option(argv: list[str], key: str, value: str) -> bool:
    return any((arg == key and i + 1 < len(argv) and argv[i + 1] == value)
               or arg == key + "=" + value for i, arg in enumerate(argv))


def run_preflight() -> int:
    findings: dict[str, str] = {}
    def record(name: str, good: bool, more: str = "") -> None:
        findings[name] = "PASS" if good else ("CHECK_REQUIRED" + (":" + more if more else ""))

    record("RUN_AS_ROOT", os.geteuid() == 0)
    record("CURRENT_CHECKOUT_IS_LEGACY", git_sha(PROD_DIR) == OLD_SHA)
    record("CURRENT_WORKTREE_CLEAN", git_clean(PROD_DIR))
    record("STAGED_SHA_VERIFIED", git_sha(STAGED_DIR) == STAGED_SHA)
    record("STAGED_WORKTREE_CLEAN", git_clean(STAGED_DIR))
    record("STAGED_PYTHON_AVAILABLE", (STAGED_VENV / "bin/python").is_file())
    record("RESTORE_TEST_BACKUP_PRESENT", BACKUP_PATH.is_file() and BACKUP_PATH.stat().st_size > 0
           if BACKUP_PATH.exists() else False)

    state = get_systemd_value("ActiveState")
    pid_text = get_systemd_value("MainPID")
    pid = int(pid_text) if pid_text and pid_text.isdigit() else 0
    record("BACKEND_SERVICE_ACTIVE", state == "active" and pid > 0)

    procdir = Path("/proc") / str(pid)
    try:
        cwd = Path(os.readlink(procdir / "cwd")).resolve() if pid else None
    except OSError:
        cwd = None
    record("CURRENT_SERVICE_CWD_IS_LEGACY", cwd == Path("/opt/atlas/hotelbot"))
    argv = safe_proc_args(pid)
    record("BACKEND_COMMAND_TARGET", "app.atlas_web.app:create_app" in argv)
    record("BACKEND_COMMAND_FACTORY", "--factory" in argv)
    record("BACKEND_COMMAND_LOOPBACK", has_option(argv, "--host", "127.0.0.1"))
    record("BACKEND_COMMAND_PORT", has_option(argv, "--port", "8091"))
    record("SERVICE_EXEC_PATH_KNOWN", bool(argv) and (argv[0].startswith("/") or argv[0] == "uvicorn"))

    unit_exec = get_systemd_value("ExecStart") or ""
    record("UNIT_LAUNCH_TARGET_DECLARED", "app.atlas_web.app:create_app" in unit_exec)
    record("UNIT_HOST_PORT_DECLARED", "--host" in unit_exec and "127.0.0.1" in unit_exec
           and "--port" in unit_exec and "8091" in unit_exec)
    envfiles = get_systemd_value("EnvironmentFiles") or ""
    record("SYSTEMD_ENVFILE_DECLARED", str(ENV_PATH) in envfiles)

    ttl_file = envfile_field(ENV_PATH, "HOTELBOT_ATLAS_SESSION_TTL_SECONDS")
    record("APPROVED_TTL_CONFIGURED", ttl_file == str(REQUIRED_TTL).encode())
    try:
        live_env = (procdir / "environ").read_bytes() if pid else b""
    except OSError:
        live_env = b""
    live_ttl = get_env_value(live_env, "HOTELBOT_ATLAS_SESSION_TTL_SECONDS")
    record("CURRENT_PROCESS_TTL_APPROVED", live_ttl == str(REQUIRED_TTL).encode())
    file_env = envfile_field(ENV_PATH, "HOTELBOT_ENV")
    record("PRODUCTION_MODE_CONFIGURED", file_env == b"prod")
    file_db = envfile_field(ENV_PATH, "HOTELBOT_DATABASE_URL")
    record("POSTGRESQL_URL_SCHEME_CONFIGURED", file_db is not None
           and file_db.startswith((b"postgresql://", b"postgresql+psycopg://",
                                    b"postgresql+psycopg2://")))
    rc, version = cmd(["sudo", "-u", "postgres", "psql", "-d", "atlas_prod", "-Atqc",
                       "SELECT version_num FROM alembic_version"])
    record("DB_SCHEMA_AT_LATEST", rc == 0 and version.strip() == "0014_revenue_pageviews")

    rc, show = cmd(["nginx", "-T"])
    record("NGINX_CONFIGURATION_READABLE", rc == 0)
    if rc == 0:
        for route, marker in (("IMPORT_PDF_ROUTE", "location = /demo/import/pdf"),
                              ("TRIP_BEARER_ROUTE", "location = /demo/trip "),
                              ("PRIVACY_ROUTE", "location = /privacy"),
                              ("DELETE_DATA_ROUTE", "location = /delete-data")):
            # nginx -T may contain snippets; report only whether route is present.
            record("NGINX_" + route, marker in show)
    # The current nginx intentionally uses a broader proxy for /demo/plan/*.
    # Confirm actual API routing rather than requiring one textual nginx syntax.
    rc, reply = cmd(["curl", "--noproxy", "*", "--proto", "=https", "--silent",
                     "--output", "/dev/null", "--write-out", "%{http_code}|%{content_type}",
                     "--connect-timeout", "4", "--max-time", "8",
                     "--resolve", "atlas.korsakovgroup.com:443:127.0.0.1",
                     "https://atlas.korsakovgroup.com/demo/plan/role"])
    parts = reply.strip().split("|", 1)
    record("NGINX_PLANNING_ROUTE", rc == 0 and len(parts) == 2
           and parts[0] == "405" and parts[1].lower().startswith("application/json"))
    for route, url in (("HEALTH", "https://atlas.korsakovgroup.com/health"),
                       ("PRIVACY", "https://atlas.korsakovgroup.com/privacy"),
                       ("DELETE_DATA", "https://atlas.korsakovgroup.com/delete-data")):
        rc, code = cmd(["curl", "--proto", "=https", "--tlsv1.2", "--silent", "--output",
                        "/dev/null", "--write-out", "%{http_code}", "--connect-timeout", "3",
                        "--max-time", "8", url])
        record("PUBLIC_" + route, rc == 0 and code.strip() == "200")

    print("ATLAS_RELEASE_GATE=READ_ONLY")
    print("CHECKOUT_TARGET=" + STAGED_SHA)
    for key, val in sorted(findings.items()):
        print(key + "=" + val)
    critical = (
        "RUN_AS_ROOT", "CURRENT_CHECKOUT_IS_LEGACY", "CURRENT_WORKTREE_CLEAN",
        "STAGED_SHA_VERIFIED", "STAGED_WORKTREE_CLEAN", "STAGED_PYTHON_AVAILABLE",
        "RESTORE_TEST_BACKUP_PRESENT", "BACKEND_SERVICE_ACTIVE",
        "CURRENT_SERVICE_CWD_IS_LEGACY", "BACKEND_COMMAND_TARGET",
        "BACKEND_COMMAND_FACTORY", "BACKEND_COMMAND_LOOPBACK",
        "BACKEND_COMMAND_PORT", "UNIT_LAUNCH_TARGET_DECLARED",
        "UNIT_HOST_PORT_DECLARED", "SYSTEMD_ENVFILE_DECLARED",
        "APPROVED_TTL_CONFIGURED", "CURRENT_PROCESS_TTL_APPROVED", "PRODUCTION_MODE_CONFIGURED",
        "POSTGRESQL_URL_SCHEME_CONFIGURED", "DB_SCHEMA_AT_LATEST",
        "NGINX_CONFIGURATION_READABLE", "NGINX_IMPORT_PDF_ROUTE",
        "NGINX_TRIP_BEARER_ROUTE", "NGINX_PLANNING_ROUTE",
        "PUBLIC_HEALTH", "PUBLIC_PRIVACY",
        "PUBLIC_DELETE_DATA"
    )
    passed = all(findings.get(k) == "PASS" for k in critical)
    print("BACKEND_CUTOVER_GATE=" + ("PASS" if passed else "BLOCKED"))
    print("LIVE_SERVICES_NOT_MODIFIED=YES")
    print("NO_SECRET_VALUES_PRINTED=YES")
    return 0 if passed else 2


def run_self_test() -> int:
    assert has_option(["python", "-m", "uvicorn", "--host", "127.0.0.1",
                       "--port", "8091"], "--port", "8091")
    assert has_option(["--host=127.0.0.1"], "--host", "127.0.0.1")
    assert not has_option(["--host", "0.0.0.0"], "--host", "127.0.0.1")
    assert get_env_value(b"FOO=hello\0HOTELBOT_ATLAS_SESSION_TTL_SECONDS=31536000\0",
                         "HOTELBOT_ATLAS_SESSION_TTL_SECONDS") == b"31536000"
    assert get_env_value(b"FOO=bar", "SECRET") is None
    assert get_env_value(b"X=one\0X=two\0", "X") is None
    assert STAGED_SHA != OLD_SHA
    print("PREFLIGHT_SELF_TEST=PASS")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    try:
        sys.exit(run_self_test() if args.self_test else run_preflight())
    except Exception:
        # Do not print paths, config values, accidental secrets or tracebacks.
        print("ATLAS_RELEASE_GATE=ERROR")
        sys.exit(3)
