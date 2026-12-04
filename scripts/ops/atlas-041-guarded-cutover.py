#!/usr/bin/env python3
"""Guarded Atlas 0.4.1 backend-only cutover.

Read-only --check, offline --self-test and --apply on the authorised production
server.  Keep the running backend, original worktree and existing systemd
99-atlas-native-20261204.conf drop-in intact.  No Alembic migrations, no nginx
changes and no Android/Google Play writes.

--apply: verify exact git source and dependencies, stage a *new* worktree, do a
safe parser import, create a fresh pg_dump, install an additive systemd drop-in,
run the actual public API smoke including final punctuation and ISO plan date,
and automatically remove the new drop-in/restart the original service on error.

Never print real tokens, DB connections, private data or exception strings.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path("/opt/atlas")
OLD_STAGE = Path("/opt/atlas-stage-20261203")
OLD_APP = OLD_STAGE / "hotelbot"
OLD_SHA = "ad7dbaa23e668bad306a7cd76404921ea14c57a3"
PYTHON = Path("/opt/atlas-stage-venv-20261203/bin/python")
BRANCH = "atlas/fix-ru-plan-trailing-punctuation-2026-12-04"
REMOTE_REF = "refs/remotes/origin/" + BRANCH
STAGE = Path("/opt/atlas-stage-20261204-041")
NEW_APP = STAGE / "hotelbot"
NEW_DROPIN = Path("/etc/systemd/system/atlas.service.d/zz-atlas-041.conf")
OLD_DROPIN = Path("/etc/systemd/system/atlas.service.d/99-atlas-native-20261204.conf")
BACKUPS = Path("/root/atlas-backups")
SMOKE = STAGE / "scripts/ops/atlas-live-api-smoke.py"
DB_REV = "0014_revenue_pageviews"
HOST = "atlas.korsakovgroup.com"
EXPECTED_TTL = b"31536000"
UNIT = """[Service]
WorkingDirectory=/opt/atlas-stage-20261204-041/hotelbot
ExecStart=
ExecStart=/opt/atlas-stage-venv-20261203/bin/python -m uvicorn app.atlas_web.app:create_app --factory --host 127.0.0.1 --port 8091 --workers 1 --no-access-log
"""


def check(ok: bool, flag: str) -> None:
    if not ok:
        raise RuntimeError(flag)


def cmd(args: list[str], *, cwd: Path | None = None,
        timeout: int = 30) -> subprocess.CompletedProcess[bytes]:
    # Redact stdout/stderr from exceptions and printed logs; callers select safe output.
    return subprocess.run(args, cwd=str(cwd) if cwd else None,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout, check=False)


def verified(args: list[str], *, cwd: Path | None = None,
             timeout: int = 30) -> bytes:
    completed = cmd(args, cwd=cwd, timeout=timeout)
    check(completed.returncode == 0, "COMMAND_FAILED")
    return completed.stdout


def property_(name: str) -> str:
    return verified(["systemctl", "show", "atlas.service", "-p", name, "--value"]
                    ).decode("utf-8", "replace").strip()


def cwd_of_service() -> Path | None:
    pid = property_("MainPID")
    if not pid.isdecimal() or int(pid) < 1:
        return None
    try:
        return Path(os.readlink("/proc/" + pid + "/cwd")).resolve()
    except OSError:
        return None


def service_ttl() -> bytes | None:
    pid = property_("MainPID")
    if not pid.isdecimal() or int(pid) < 1:
        return None
    try:
        data = (Path("/proc") / pid / "environ").read_bytes()
    except OSError:
        return None
    values = [v.split(b"=", 1)[1] for v in data.split(b"\0")
              if v.startswith(b"HOTELBOT_ATLAS_SESSION_TTL_SECONDS=")]
    return values[0] if len(values) == 1 else None


def db_revision() -> str:
    return verified(["runuser", "-u", "postgres", "--",
                     "psql", "-d", "atlas_prod", "-Atqc",
                     "SELECT version_num FROM alembic_version"],
                    timeout=15).decode("ascii", "replace").strip()


def local_health() -> bool:
    result = cmd(["curl", "--noproxy", "*", "--silent",
                  "--proto", "=https", "--connect-timeout", "4",
                  "--max-time", "10", "--output", "/dev/null",
                  "--write-out", "%{http_code}",
                  "--resolve", HOST + ":443:127.0.0.1",
                  "https://" + HOST + "/health"], timeout=13)
    return result.returncode == 0 and result.stdout.strip() == b"200"


def healthy(expected: Path) -> bool:
    for n in range(12):
        if (property_("ActiveState") == "active"
                and cwd_of_service() == expected
                and service_ttl() == EXPECTED_TTL
                and local_health()):
            return True
        if n < 11:
            time.sleep(1)
    return False


def preflight() -> None:
    check(os.geteuid() == 0, "ROOT_REQUIRED")
    check(socket.gethostname().split(".")[0] == "server1", "UNEXPECTED_HOST")
    check(PYTHON.is_file(), "STAGING_VENV_MISSING")
    check(OLD_DROPIN.is_file() and OLD_DROPIN.read_text() == (
        "[Service]\nWorkingDirectory=/opt/atlas-stage-20261203/hotelbot\n"
        "ExecStart=\n"
        "ExecStart=/opt/atlas-stage-venv-20261203/bin/python -m uvicorn "
        "app.atlas_web.app:create_app --factory --host 127.0.0.1 "
        "--port 8091 --workers 1 --no-access-log\n"
    ), "PREVIOUS_DROPIN_MISMATCH")
    check(not NEW_DROPIN.exists() and not NEW_DROPIN.is_symlink(),
          "NEW_OVERRIDE_ALREADY_EXISTS")
    check(not STAGE.exists() and not STAGE.is_symlink(),
          "NEW_STAGE_ALREADY_EXISTS")
    check(verified(["git", "-C", str(OLD_STAGE), "rev-parse", "HEAD"]
                   ).decode().strip() == OLD_SHA, "RUNNING_SOURCE_SHA_CHANGED")
    check(property_("User") == "atlas" and property_("Group") == "atlas",
          "SERVICE_IDENTITY_CHANGED")
    check(property_("WorkingDirectory") == str(OLD_APP), "SERVICE_DIRECTORY_CHANGED")
    check(property_("Type") == "simple", "SERVICE_TYPE_CHANGED")
    check(healthy(OLD_APP), "CURRENT_BACKEND_NOT_HEALTHY")
    check(db_revision() == DB_REV, "DATABASE_SCHEMA_UNEXPECTED")
    print("ATLAS_041_PREFLIGHT=PASS", flush=True)
    print("OLD_SERVICE_UNCHANGED=YES", flush=True)


def stage_source(sha: str) -> None:
    verified(["git", "-C", str(REPO), "fetch", "--no-tags", "origin",
              "refs/heads/" + BRANCH + ":" + REMOTE_REF], timeout=70)
    current = verified(["git", "-C", str(REPO), "rev-parse", REMOTE_REF]
                       ).decode().strip()
    check(current == sha, "REMOTE_SHA_CHANGED")
    check(cmd(["git", "-C", str(REPO), "merge-base",
               "--is-ancestor", OLD_SHA, sha]).returncode == 0,
          "NEW_SOURCE_NOT_DESCENDANT")
    # An already-tested environment may only be reused if production Python
    # requirements and the dependency configuration were not changed.
    requirement_paths = ["hotelbot/requirements.txt", "hotelbot/requirements-dev.txt",
                         "hotelbot/pyproject.toml"]
    check(cmd(["git", "-C", str(REPO), "diff", "--quiet",
               OLD_SHA, sha, "--"] + requirement_paths).returncode == 0,
          "BACKEND_DEPENDENCIES_CHANGED")
    old_umask = os.umask(0o022)
    try:
        verified(["git", "-C", str(REPO), "worktree", "add",
                  "--detach", str(STAGE), sha], timeout=50)
    finally:
        os.umask(old_umask)
    check(verified(["git", "-C", str(STAGE), "rev-parse", "HEAD"]
                   ).decode().strip() == sha, "STAGED_SHA_MISMATCH")
    check(not verified(["git", "-C", str(STAGE), "status", "--porcelain"]).strip(),
          "STAGED_WORKTREE_DIRTY")
    check(SMOKE.is_file(), "NEW_SMOKE_MISSING")
    smoke = SMOKE.read_text(encoding="utf-8")
    check('ISO_PLAN_DATE=PASS' in smoke and 'RUSSIAN_PLAN=PASS' in smoke
          and 'REVOKED_TOKEN=PASS' in smoke
          and 'Конкретно в Тбилиси и Батуми.' in smoke,
          "NEW_SMOKE_UNEXPECTED")
    import_test = (
        "from app.atlas_web import intake; "
        "from app.journey.parsers import plan; "
        "s='Поеду в Грузию через неделю. Конкретно в Тбилиси и Батуми.'; "
        "p=plan.parse(intake.prepare(s)); "
        "assert p is not None and p.kind=='plan'; "
        "assert intake.recognise(intake.prepare(s))=='plan_statement'; "
        "assert any(k=='note' and v=='Тбилиси и Батуми' for k,v,_ in p.observations)"
    )
    verified(["runuser", "-u", "atlas", "--",
              str(PYTHON), "-c", import_test], cwd=NEW_APP, timeout=25)
    print("ATLAS_041_STAGED_SHA=" + sha, flush=True)
    print("ATLAS_041_PARSER=PASS", flush=True)


def fresh_backup() -> Path:
    BACKUPS.mkdir(mode=0o700, exist_ok=True, parents=True)
    label = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = BACKUPS / ("atlas_prod-before-041-" + label + ".dump")
    incomplete = Path(str(target) + ".incomplete")
    check(not target.exists() and not incomplete.exists(), "BACKUP_PATH_EXISTS")
    old_umask = os.umask(0o077)
    try:
        with incomplete.open("xb") as handle:
            p = subprocess.run(
                ["runuser", "-u", "postgres", "--",
                 "pg_dump", "--format=custom", "--no-owner", "-d", "atlas_prod"],
                stdout=handle, stderr=subprocess.DEVNULL, timeout=120)
            handle.flush()
            os.fsync(handle.fileno())
            check(p.returncode == 0 and incomplete.stat().st_size > 1024,
                  "FRESH_BACKUP_FAILED")
        verified(["pg_restore", "--list", str(incomplete)], timeout=25)
        os.replace(incomplete, target)
        os.chmod(target, 0o600)
    finally:
        os.umask(old_umask)
        if incomplete.exists():
            incomplete.unlink()
    print("ATLAS_041_FRESH_BACKUP_VERIFIED=YES", flush=True)
    print("ATLAS_041_FRESH_BACKUP=" + str(target), flush=True)
    return target


def rollback() -> bool:
    print("ATLAS_041_ROLLBACK_STARTED=YES", flush=True)
    try:
        NEW_DROPIN.unlink(missing_ok=True)
        verified(["systemctl", "daemon-reload"], timeout=20)
        verified(["systemctl", "restart", "atlas.service"], timeout=40)
        ok = healthy(OLD_APP)
        print("ATLAS_041_ROLLBACK=" + ("PASS" if ok else "FAIL"), flush=True)
        return ok
    except Exception:
        print("ATLAS_041_ROLLBACK=FAIL", flush=True)
        return False


def require_green_ci(sha: str) -> None:
    """Fail closed before any production mutation unless exact SHA passed CI."""
    url = ("https://api.github.com/repos/korsakovyuri8-design/korsakov-group"
           "/actions/runs?branch=atlas%2Ffix-ru-plan-trailing-punctuation-2026-12-04"
           "&per_page=20")
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "atlas-041-guarded-cutover",
    })
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            data = json.load(response)
    except Exception:
        raise RuntimeError("CI_STATUS_UNAVAILABLE") from None
    matches = [run for run in data.get("workflow_runs", [])
               if run.get("head_sha") == sha
               and run.get("name") == "Atlas unified CI — backend, frontend, native Android"]
    check(bool(matches), "CI_RUN_FOR_TARGET_MISSING")
    latest = max(matches, key=lambda run: run.get("id", 0))
    check(latest.get("status") == "completed" and latest.get("conclusion") == "success",
          "CI_NOT_GREEN")
    print("ATLAS_041_EXACT_SHA_CI=PASS", flush=True)


def apply(sha: str) -> int:
    require_green_ci(sha)
    preflight()
    stage_source(sha)
    fresh_backup()
    phase = "override_write"
    wrote_override = False
    try:
        fd = os.open(str(NEW_DROPIN), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        wrote_override = True
        with os.fdopen(fd, "wb") as out:
            out.write(UNIT.encode("ascii"))
            out.flush()
            os.fsync(out.fileno())
        phase = "daemon_reload"
        verified(["systemctl", "daemon-reload"], timeout=20)
        phase = "restart"
        verified(["systemctl", "restart", "atlas.service"], timeout=40)
        phase = "health"
        check(healthy(NEW_APP), "NEW_SERVICE_HEALTH_FAILED")
        phase = "database_revision"
        check(db_revision() == DB_REV, "DB_SCHEMA_CHANGED")
        phase = "live_smoke"
        run = cmd([str(PYTHON), str(SMOKE)], cwd=NEW_APP, timeout=90)
        result = run.stdout.decode("utf-8", "replace")
        check(run.returncode == 0 and all(flag in result for flag in (
            "LIVE_API_SMOKE=PASS", "ISO_PLAN_DATE=PASS",
            "RUSSIAN_PLAN=PASS", "REVOKED_TOKEN=PASS",
            "PDF_ROUTE=PASS", "SYNTHETIC_TRIP_RESET=PASS")),
            "POST_CUTOVER_API_TEST_FAILED")
        phase = "final_health"
        check(healthy(NEW_APP), "NEW_SERVICE_FINAL_HEALTH_FAILED")
    except BaseException:
        print("ATLAS_041_FAILED_STAGE=" + phase, flush=True)
        if wrote_override:
            rollback()
        else:
            print("ATLAS_041_OLD_SERVICE_NOT_RESTARTED=YES", flush=True)
        print("ATLAS_041_CUTOVER=FAILED", flush=True)
        return 2
    print("ATLAS_041_RUNNING_SHA=" + sha, flush=True)
    print("ATLAS_041_BACKEND_CUTOVER=SUCCESS", flush=True)
    print("ATLAS_041_ISO_PLAN_DATE=PASS", flush=True)
    print("ATLAS_041_RUSSIAN_PLAN=PASS", flush=True)
    print("ATLAS_041_OLD_STAGE_PRESERVED=YES", flush=True)
    print("ATLAS_041_DB_SCHEMA_UNCHANGED=YES", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--target-sha")
    args = parser.parse_args()
    if args.self_test:
        assert str(NEW_DROPIN.name).startswith("zz-")
        assert "WorkingDirectory=" + str(NEW_APP) in UNIT
        assert "ExecStart=" in UNIT
        assert OLD_SHA != ""
        print("ATLAS_041_CUTOVER_SCRIPT_SELF_TEST=PASS")
        return 0
    try:
        if args.check:
            preflight()
            print("ATLAS_041_SERVICE_NOT_RESTARTED=YES", flush=True)
            return 0
        check(bool(args.target_sha and re.fullmatch(r"[0-9a-f]{40}", args.target_sha)),
              "EXACT_SHA_REQUIRED")
        return apply(args.target_sha)
    except Exception:
        print("ATLAS_041_CUTOVER=BLOCKED", flush=True)
        print("ATLAS_041_SERVICE_NOT_MODIFIED_BY_THIS_RUN=YES", flush=True)
        return 2


if __name__ == "__main__":
    sys.exit(main())
