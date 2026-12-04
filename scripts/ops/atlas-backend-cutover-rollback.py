#!/usr/bin/env python3
"""Guarded Atlas backend cutover: immutable staged source, fresh PG backup, rollback.

Only run on the Atlas production VPS as root after the documented release gate.
--check is read-only; --apply creates a fresh pg_dump and a reversible systemd
override. Never modifies /opt/atlas, the saved legacy hotfix, or nginx.
"""
from __future__ import annotations

import argparse
import os
import re
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

OLD_SHA = "be6753366df8fa12a6014dd31a6652ab1ce051e7"
NEW_SHA = "ad7dbaa23e668bad306a7cd76404921ea14c57a3"
OLD = Path("/opt/atlas")
STAGE = Path("/opt/atlas-stage-20261203")
STAGE_PY = Path("/opt/atlas-stage-venv-20261203/bin/python")
STAGE_WORKDIR = STAGE / "hotelbot"
PATCH = Path("/root/atlas-backups/atlas-live-hotfix-before-cutover.patch")
RESTORE_TESTED = Path("/root/atlas-backups/predeploy_u2pwu5fk/atlas_prod.dump")
NEW_UNIT = Path("/etc/systemd/system/atlas.service.d/99-atlas-native-20261204.conf")
ENVFILE = Path("/etc/atlas/atlas.env")
SMOKE = Path("/root/atlas-release-gate/atlas-live-api-smoke.py")
BACKUP_DIR = Path("/root/atlas-backups")
TTL = b"31536000"
UNIT = """[Service]
WorkingDirectory=/opt/atlas-stage-20261203/hotelbot
ExecStart=
ExecStart=/opt/atlas-stage-venv-20261203/bin/python -m uvicorn app.atlas_web.app:create_app --factory --host 127.0.0.1 --port 8091 --workers 1 --no-access-log
"""


def check(value: bool, reason: str) -> None:
    if not value:
        raise RuntimeError(reason)


def run(argv: list[str], *, cwd: Path | None = None, timeout: int = 25,
        capture: bool = True) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(argv, cwd=str(cwd) if cwd else None,
                          stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=timeout, check=False)


def verify_command(argv: list[str], *, cwd: Path | None = None, timeout: int = 25) -> bytes:
    p = run(argv, cwd=cwd, timeout=timeout)
    check(p.returncode == 0, "command_failed")
    return p.stdout


def prop(key: str) -> str:
    return verify_command(["systemctl", "show", "atlas.service", "-p", key, "--value"]
                          ).decode("utf-8", "replace").strip()


def git(*args: str, where: Path = OLD) -> bytes:
    return verify_command(["git", "-C", str(where), *args])


def health(path: str, *, method: str = "GET", content_type: str | None = None) -> tuple[str, str]:
    cmd = ["curl", "--noproxy", "*", "--silent", "--output", "/dev/null",
           "--write-out", "%{http_code}|%{content_type}", "--proto", "=https",
           "--connect-timeout", "3", "--max-time", "9",
           "--resolve", "atlas.korsakovgroup.com:443:127.0.0.1"]
    if method == "POST":
        cmd.extend(["--request", "POST", "--data-binary", ""])
    if content_type:
        cmd.extend(["--header", "Content-Type: " + content_type])
    cmd.append("https://atlas.korsakovgroup.com" + path)
    result = run(cmd, timeout=12)
    if result.returncode != 0:
        return "000", ""
    parts = result.stdout.decode("ascii", "replace").strip().split("|", 1)
    return parts[0], parts[1].lower() if len(parts) == 2 else ""


def current_cwd() -> Path | None:
    main_pid = prop("MainPID")
    if not main_pid.isdigit() or int(main_pid) < 1:
        return None
    try:
        return Path(os.readlink("/proc/" + main_pid + "/cwd")).resolve()
    except OSError:
        return None


def runtime_ttl() -> bytes | None:
    main_pid = prop("MainPID")
    if not main_pid.isdigit() or int(main_pid) < 1:
        return None
    try:
        raw = (Path("/proc") / main_pid / "environ").read_bytes()
    except OSError:
        return None
    found = [x.split(b"=", 1)[1] for x in raw.split(b"\0")
             if x.startswith(b"HOTELBOT_ATLAS_SESSION_TTL_SECONDS=")]
    return found[0] if len(found) == 1 else None


def db_revision() -> str:
    return verify_command(["runuser", "-u", "postgres", "--", "psql", "-d",
                           "atlas_prod", "-Atqc",
                           "SELECT version_num FROM alembic_version"],
                          timeout=12).decode("ascii", "replace").strip()


def preflight() -> None:
    check(os.geteuid() == 0, "not_root")
    check(socket.gethostname().split(".")[0] == "server1", "unexpected_host")
    check(git("rev-parse", "HEAD").decode().strip() == OLD_SHA, "legacy_sha_unexpected")
    check(git("rev-parse", "HEAD", where=STAGE).decode().strip() == NEW_SHA,
          "staged_sha_unexpected")
    check(not git("status", "--porcelain", where=STAGE).strip(),
          "staged_worktree_dirty")
    check(not git("diff", "--cached", "--name-only").strip(), "legacy_has_staged_changes")
    status = git("status", "--porcelain", "--untracked-files=all").decode().splitlines()
    check(status == [" M hotelbot/app/atlas_web/app.py"],
          "legacy_worktree_has_unreviewed_changes")
    actual_patch = git("diff", "HEAD", "--", "hotelbot/app/atlas_web/app.py")
    check(PATCH.is_file() and PATCH.read_bytes() == actual_patch and bool(actual_patch),
          "legacy_hotfix_backup_mismatch")
    check(RESTORE_TESTED.is_file() and RESTORE_TESTED.stat().st_size > 1024,
          "restore_tested_backup_missing")
    check(not NEW_UNIT.exists() and not NEW_UNIT.is_symlink(), "override_already_exists")
    check(prop("ActiveState") == "active", "legacy_service_not_active")
    check(prop("User") == "atlas" and prop("Group") == "atlas",
          "service_user_group_unexpected")
    check(prop("Type") == "simple", "service_type_unexpected")
    check(prop("WorkingDirectory") == "/opt/atlas/hotelbot", "legacy_unit_cwd_unexpected")
    check(current_cwd() == OLD / "hotelbot", "legacy_process_cwd_unexpected")
    cmd = prop("ExecStart")
    check("path=/opt/atlas/hotelbot/.venv/bin/python" in cmd
          and "app.atlas_web.app:create_app" in cmd
          and "--factory" in cmd
          and "--host 127.0.0.1" in cmd
          and "--port 8091" in cmd
          and "--workers 1" in cmd
          and "--no-access-log" in cmd,
          "legacy_exec_unexpected")
    check(str(ENVFILE) in prop("EnvironmentFiles"), "env_file_not_declared")
    check(runtime_ttl() == TTL, "running_retention_mismatch")
    check(db_revision() == "0014_revenue_pageviews", "schema_not_at_head")
    check(STAGE_PY.is_file() and STAGE_WORKDIR.is_dir(), "stage_runtime_missing")
    check(SMOKE.is_file() and SMOKE.stat().st_size > 1000, "smoke_script_missing")
    smoke_code = SMOKE.read_text(encoding="utf-8")
    check("LIVE_API_SMOKE=PASS" in smoke_code and
          "SYNTHETIC_TRIP_RESET=PASS" in smoke_code,
          "smoke_script_unexpected")
    # Import only: never call create_app, open the real database or print env.
    import_check = ("import importlib; "
                    "importlib.import_module('uvicorn'); "
                    "importlib.import_module('pypdf'); "
                    "importlib.import_module('psycopg'); "
                    "importlib.import_module('app.atlas_web.app'); "
                    "from app.db.session import head_revision; "
                    "assert head_revision()=='0014_revenue_pageviews'")
    verify_command(["runuser", "-u", "atlas", "--", str(STAGE_PY), "-c",
                    import_check], cwd=STAGE_WORKDIR, timeout=30)

    for route in ("/health", "/privacy", "/delete-data"):
        status_code, _ = health(route)
        check(status_code == "200", "live_preflight_page_unavailable")
    status_code, mime = health("/demo/plan/role")
    check(status_code == "405" and mime.startswith("application/json"),
          "planner_nginx_api_not_routed")
    status_code, mime = health("/demo/trip")
    check(status_code == "404" and mime.startswith("application/json"),
          "trip_nginx_api_not_routed")
    status_code, mime = health("/demo/import/pdf", method="POST",
                               content_type="text/plain")
    # Old backend may report 404, new backend returns 415. Both JSON prove
    # that the PDF route terminates in API rather than the React frontend.
    check(status_code in {"404", "415"} and mime.startswith("application/json"),
          "pdf_nginx_api_not_routed")
    print("BACKEND_CUTOVER_PREFLIGHT=PASS", flush=True)
    print("LEGACY_HOTFIX_PRESERVED=YES", flush=True)
    print("STAGED_RUNTIME_ACCESSIBLE_TO_ATLAS=YES", flush=True)
    print("CURRENT_SCHEMA=0014_revenue_pageviews", flush=True)


def fresh_backup() -> Path:
    BACKUP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = BACKUP_DIR / ("atlas_prod-before-native-cutover-" + timestamp + ".dump")
    temporary = destination.with_name(destination.name + ".incomplete")
    check(not temporary.exists() and not destination.exists(), "fresh_backup_name_collision")
    old_umask = os.umask(0o077)
    try:
        with temporary.open("xb") as output:
            p = subprocess.run(["runuser", "-u", "postgres", "--",
                                "pg_dump", "--format=custom", "--no-owner",
                                "-d", "atlas_prod"],
                               stdout=output, stderr=subprocess.DEVNULL,
                               check=False, timeout=120)
            output.flush()
            os.fsync(output.fileno())
        check(p.returncode == 0 and temporary.stat().st_size > 1024,
              "fresh_pg_dump_failed")
        verify_command(["pg_restore", "--list", str(temporary)], timeout=20)
        os.replace(temporary, destination)
        os.chmod(destination, 0o600)
    finally:
        os.umask(old_umask)
        if temporary.exists():
            temporary.unlink()
    print("FRESH_DATABASE_BACKUP_VERIFIED=YES", flush=True)
    print("FRESH_BACKUP=" + str(destination), flush=True)
    return destination


def service_ok(expected_cwd: Path) -> bool:
    for attempt in range(12):
        if (prop("ActiveState") == "active" and current_cwd() == expected_cwd
                and runtime_ttl() == TTL
                and health("/health")[0] == "200"):
            return True
        if attempt < 11:
            time.sleep(1)
    return False


def rollback() -> bool:
    print("CUTOVER_ROLLBACK_STARTED=YES", flush=True)
    try:
        NEW_UNIT.unlink(missing_ok=True)
        run(["systemctl", "daemon-reload"], timeout=20)
        run(["systemctl", "restart", "atlas.service"], timeout=30)
        recovered = service_ok(OLD / "hotelbot")
        print("LEGACY_ROLLBACK=" + ("PASS" if recovered else "FAILED"), flush=True)
        return recovered
    except Exception:
        print("LEGACY_ROLLBACK=FAILED", flush=True)
        return False


def apply() -> int:
    preflight()
    fresh_backup()
    stage = "dropin_create"
    # On failure after writing the drop-in, always attempt full rollback.
    try:
        NEW_UNIT.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
        fd = os.open(str(NEW_UNIT), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        with os.fdopen(fd, "wb") as out:
            out.write(UNIT.encode("ascii"))
            out.flush()
            os.fsync(out.fileno())
        stage = "systemd_daemon_reload"
        verify_command(["systemctl", "daemon-reload"], timeout=20)
        stage = "systemd_restart"
        verify_command(["systemctl", "restart", "atlas.service"], timeout=35)
        stage = "new_service_health"
        check(service_ok(STAGE_WORKDIR), "new_service_startup_failed")
        stage = "db_revision"
        check(db_revision() == "0014_revenue_pageviews", "schema_changed_after_cutover")
        stage = "pdf_route"
        pdf_status, pdf_type = health("/demo/import/pdf", method="POST",
                                      content_type="text/plain")
        check(pdf_status == "415" and pdf_type.startswith("application/json"),
              "pdf_api_smoke_failed")
        stage = "bearer_route"
        check(health("/demo/trip")[0] == "404", "bearer_api_smoke_failed")
        stage = "synthetic_api_smoke"
        verify_command([sys.executable, str(SMOKE)], timeout=60)
        stage = "final_health"
        check(service_ok(STAGE_WORKDIR), "new_service_not_healthy_after_smoke")
    except BaseException as exc:
        # Only fixed script-owned step identifiers; never log subprocess output,
        # user data, database URLs, exception arguments or session tokens.
        print("CUTOVER_FAILED_STAGE=" + stage, flush=True)
        print("CUTOVER_FAILED_CLASS=" + type(exc).__name__, flush=True)
        rollback()
        print("CUTOVER_SUCCESS=NO", flush=True)
        return 2
    print("RUNNING_BACKEND_SHA=" + NEW_SHA, flush=True)
    print("BACKEND_CUTOVER_SUCCESS=YES", flush=True)
    print("LEGACY_WORKTREE_UNCHANGED=YES", flush=True)
    print("PRODUCTION_DB_SCHEMA_UNCHANGED=YES", flush=True)
    print("POST_CUTOVER_API_SMOKE=PASS", flush=True)
    print("ROLLBACK_UNIT_PATH=" + str(NEW_UNIT), flush=True)
    return 0


def self_test() -> None:
    assert NEW_SHA != OLD_SHA
    assert UNIT.count("ExecStart=") == 2
    assert ("WorkingDirectory=" + str(STAGE_WORKDIR)) in UNIT
    assert str(STAGE_PY) in UNIT
    assert "--workers 1 --no-access-log" in UNIT
    assert "HOTELBOT_DATABASE_URL" not in UNIT
    assert STAGE_WORKDIR.is_absolute()
    print("BACKEND_CUTOVER_SCRIPT_SELF_TEST=PASS")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="read-only preflight")
    mode.add_argument("--apply", action="store_true", help="backup + switch + smoke + rollback on failure")
    mode.add_argument("--self-test", action="store_true")
    args = p.parse_args()
    try:
        if args.self_test:
            self_test()
        elif args.check:
            preflight()
            print("SERVICE_NOT_RESTARTED=YES")
        else:
            sys.exit(apply())
    except Exception:
        # Only fixed generic error categories are surfaced; private env remains hidden.
        print("BACKEND_CUTOVER_GATE=BLOCKED")
        # A runtime preflight failure is raised only with an explicit fixed
        # code; never echo subprocess output, env values or live records.
        if isinstance(sys.exc_info()[1], RuntimeError):
            print("GATE_REASON=" + str(sys.exc_info()[1]))
        print("SERVICE_NOT_MODIFIED=YES")
        sys.exit(2)
