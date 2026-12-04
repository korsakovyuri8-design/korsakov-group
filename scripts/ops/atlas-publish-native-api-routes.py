#!/usr/bin/env python3
"""Minimal, rollback-safe nginx proxy additions for Atlas Native 0.4.0.

Default is read-only (--check). --apply changes only the Atlas HTTPS nginx vhost
by adding exact-match /demo/trip, /demo/import/pdf and /demo/import/image locations,
after a backup. A server that already carries the first two is upgraded in place by --apply.
The backend, frontend, PostgreSQL and other nginx hosts are never modified.
"""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

DOMAIN = "atlas.korsakovgroup.com"
SNIPPET = Path("/etc/nginx/snippets/atlas-native-api-routes.conf")
MARKER = "atlas-native-api-routes-managed-20261204"
SNIPPET_TEXT_V1 = """# atlas-native-api-routes-managed-20261204
# Android client requests only; private session bearer stays in Authorization.
location = /demo/trip {
    proxy_pass http://127.0.0.1:8091;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header Authorization $http_authorization;
    proxy_set_header Cookie "";
    proxy_set_header Referer "";
    proxy_set_header Connection "";
    proxy_buffering off;
    add_header Cache-Control "no-store" always;
}
location = /demo/import/pdf {
    client_max_body_size 5m;
    client_body_buffer_size 5m;
    client_body_timeout 20s;
    proxy_pass http://127.0.0.1:8091;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header Authorization $http_authorization;
    proxy_set_header X-Atlas-Timezone $http_x_atlas_timezone;
    proxy_set_header Cookie "";
    proxy_set_header Referer "";
    proxy_set_header Connection "";
    proxy_request_buffering off;
    proxy_buffering off;
    proxy_read_timeout 60s;
    add_header Cache-Control "no-store" always;
}
"""
# Photo import (Atlas 0.4.2+): a larger body and a longer read, because text is recognised on the server.
IMAGE_ROUTE_TEXT = """location = /demo/import/image {
    client_max_body_size 8m;
    client_body_buffer_size 8m;
    client_body_timeout 30s;
    proxy_pass http://127.0.0.1:8091;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header Authorization $http_authorization;
    proxy_set_header X-Atlas-Timezone $http_x_atlas_timezone;
    proxy_set_header Cookie "";
    proxy_set_header Referer "";
    proxy_set_header Connection "";
    proxy_request_buffering off;
    proxy_buffering off;
    proxy_read_timeout 150s;
    add_header Cache-Control "no-store" always;
}
"""
SNIPPET_TEXT = SNIPPET_TEXT_V1 + IMAGE_ROUTE_TEXT
IMAGE_ROUTE = "location = /demo/import/image"
BACKUPS = Path("/root/atlas-backups")


def photo_route_check():
    """An empty request to the photo route must be refused by the API in JSON, whichever backend
    version is running; an HTML page means the site, not the API, answered it."""
    status, content_type, rc = local_request("/demo/import/image")
    print("PHOTO_ROUTE_STATUS={} JSON={}".format(
        status, "YES" if content_type.lower().startswith("application/json") else "NO"), flush=True)
    return rc == 0 and status.startswith("4") and content_type.lower().startswith("application/json")


def upgrade_snippet():
    """Add the photo route to a snippet this script wrote earlier; restore it if nginx objects."""
    previous = SNIPPET.read_bytes()
    base = BACKUPS
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    backup = base / ("nginx-native-routes-snippet-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + ".conf")
    check(not backup.exists(), "Backup name collision")
    atomic(backup, previous, 0o600)
    print("NGINX_SNIPPET_BACKUP=" + str(backup), flush=True)
    try:
        atomic(SNIPPET, SNIPPET_TEXT.encode("utf-8"))
        check(run(["nginx", "-t"]).returncode == 0, "nginx -t failed")
        check(run(["systemctl", "reload", "nginx"]).returncode == 0, "nginx reload failed")
        check(live_route_check(), "Native API route check failed; rolling back")
        check(photo_route_check(), "Photo route is not answered by the Atlas API; rolling back")
    except BaseException:  # also an interrupted run must not leave a half-applied change
        atomic(SNIPPET, previous)
        run(["nginx", "-t"])
        run(["systemctl", "reload", "nginx"])
        print("NGINX_ROLLBACK=YES", file=sys.stderr)
        raise
    print("NATIVE_PHOTO_ROUTE_PUBLISHED=YES")

def run(args):
    return subprocess.run(args, capture_output=True, text=True, timeout=30)

def check(ok, reason):
    if not ok: raise RuntimeError(reason)

def closing_brace(s, open_at):
    depth=0; quote=None; comment=False; slash=False
    for i in range(open_at,len(s)):
        c=s[i]
        if comment:
            if c=="\n":comment=False
        elif quote:
            if slash:slash=False
            elif c=="\\":slash=True
            elif c==quote:quote=None
        elif c=="#":comment=True
        elif c in "'\"":quote=c
        elif c=="{":depth+=1
        elif c=="}":
            depth-=1
            if depth==0:return i
    raise RuntimeError("Unbalanced nginx braces")

def find_vhost():
    check(run(["nginx","-t"]).returncode==0,"Existing nginx -t failed")
    config=run(["nginx","-T"])
    check(config.returncode==0,"Cannot read nginx configuration")
    parts=re.split(r"(?m)^# configuration file ([^:\r\n]+):\s*$",config.stdout)
    found={}
    for i in range(1,len(parts)-1,2):
        loc=parts[i].strip()
        if not loc.startswith("/etc/nginx/"):continue
        path=Path(loc).resolve(strict=True)
        check(str(path).startswith("/etc/nginx/"),"Unexpected nginx config path")
        body=path.read_text()
        for m in re.finditer(r"(?m)^[ \t]*server[ \t]*\{",body):
            idx=closing_brace(body,body.index("{",m.start()))
            block=body[m.start():idx+1]
            has_port=re.search(r"(?m)^\s*listen\s+(?:\[[^]]+\]:)?443(?:\s+[^;]*)?;",block)
            has_name=re.search(r"(?m)^\s*server_name\s+[^;]*atlas\.korsakovgroup\.com[^;]*;",block)
            if has_port and has_name and "ssl_certificate" in block:
                found[(str(path),idx)]=(path,body,idx)
    check(len(found)==1,f"Expected exactly one Atlas TLS server, found {len(found)}; nothing changed")
    return next(iter(found.values()))

def atomic(path,content,mode=0o644,owner=None):
    path.parent.mkdir(parents=True,exist_ok=True)
    check(not path.is_symlink(),"Refusing to replace symlink: "+str(path))
    fd,name=tempfile.mkstemp(dir=str(path.parent),prefix=".atlas-delete-")
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(content);f.flush();os.fsync(f.fileno())
        os.chmod(name,mode)
        if owner:os.chown(name,*owner)
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def local_request(path):
    """No Authorization, no body and no user data. Return HTTP + content type only."""
    args = ["curl","--noproxy","*","--proto","=https","--connect-timeout","4",
            "--max-time","12","--silent","--output","/dev/null",
            "--write-out","%{http_code}|%{content_type}",
            "--resolve",DOMAIN+":443:127.0.0.1","https://"+DOMAIN+path]
    result = run(args)
    if result.returncode != 0:
        return "000","",result.returncode
    parts=result.stdout.strip().split("|",1)
    return parts[0], parts[1] if len(parts)==2 else "", result.returncode


def live_route_check(attempts=10):
    """Legacy backend returns JSON 404 for /demo/trip (not SSR HTML);
    new backend without bearer returns JSON denial. Both confirm API routing.
    """
    for attempt in range(1,attempts+1):
        health, _, rc1 = local_request("/health")
        privacy, _, rc2 = local_request("/privacy")
        deletion, _, rc3 = local_request("/delete-data")
        trip, content_type, rc4 = local_request("/demo/trip")
        good=(all(rc==0 for rc in [rc1,rc2,rc3,rc4]) and
              health=="200" and privacy=="200" and deletion=="200" and
              trip in {"400","401","403","404"} and
              content_type.lower().startswith("application/json"))
        if good:
            print("ATLAS_EXISTING_ROUTES_HEALTHY=YES",flush=True)
            print("NATIVE_TRIP_API_PROXIED=YES",flush=True)
            return True
        print("ROUTE_CHECK_ATTEMPT={} HEALTH={} PRIVACY={} DELETE={} TRIP={} TRIP_JSON={}".format(
              attempt,health,privacy,deletion,trip,
              "YES" if content_type.lower().startswith("application/json") else "NO"),flush=True)
        if attempt < attempts:
            time.sleep(1)
    return False


def main():
    parser=argparse.ArgumentParser()
    flags=parser.add_mutually_exclusive_group(required=True)
    flags.add_argument("--check",action="store_true",help="Read only")
    flags.add_argument("--apply",action="store_true",help="Create nginx snippet and reload, with rollback")
    args=parser.parse_args()
    check(os.geteuid()==0,"Must run as root on server1")
    check(run(["systemctl","is-active","--quiet","nginx"]).returncode==0,"nginx inactive")
    cfg,body,close=find_vhost()
    raw=run(["nginx","-T"])
    check(raw.returncode==0,"Existing nginx configuration unreadable")
    effective=raw.stdout
    check(len(effective)<4000000,"nginx configuration unusually large")
    already=MARKER in body
    paths=("location = /demo/trip", "location = /demo/import/pdf", IMAGE_ROUTE)
    if already:
        check(body.count(MARKER)==1,"Multiple managed include markers")
        check(SNIPPET.is_file() and not SNIPPET.is_symlink(),"Managed snippet missing")
        current=SNIPPET.read_text()
        if current==SNIPPET_TEXT_V1:
            # The managed snippet predates photo import. Nothing else may already define that route.
            check(effective.count(IMAGE_ROUTE)==0,"Existing custom photo route; manual review required")
            if args.check:
                print("NGINX_NATIVE_API_ROUTES=PHOTO_ROUTE_MISSING")
                print("NGINX_CONFIGURATION_UNCHANGED=YES")
                return 0
            upgrade_snippet()
            return 0
        check(current==SNIPPET_TEXT,"Managed snippet unexpectedly modified")
        print("NGINX_NATIVE_API_ROUTES=ALREADY_MANAGED")
        return 0 if live_route_check(3) else 2
    check(not any(route in effective for route in paths),
          "Existing custom native API location; manual review required")
    if args.check:
        print("NGINX_NATIVE_API_ROUTES=MISSING")
        print("NGINX_CONFIGURATION_UNCHANGED=YES")
        return 0
    new=body[:close]+"    include /etc/nginx/snippets/atlas-native-api-routes.conf; # "+MARKER+"\n"+body[close:]
    base=Path("/root/atlas-backups")
    base.mkdir(parents=True,exist_ok=True,mode=0o700)
    backup=base/("nginx-before-native-routes-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+".conf")
    check(not backup.exists(),"Backup name collision")
    check(not SNIPPET.is_symlink(),"Snippet symlink not accepted")
    previous=SNIPPET.read_bytes() if SNIPPET.exists() else None
    stat=cfg.stat()
    shutil.copy2(cfg,backup)
    os.chmod(backup,0o600)
    print("NGINX_BACKUP="+str(backup),flush=True)
    try:
        atomic(SNIPPET,SNIPPET_TEXT.encode("utf-8"))
        atomic(cfg,new.encode("utf-8"),stat.st_mode&0o777,(stat.st_uid,stat.st_gid))
        check(run(["nginx","-t"]).returncode==0,"nginx -t failed")
        check(run(["systemctl","reload","nginx"]).returncode==0,"nginx reload failed")
        check(live_route_check(),"Native API route check failed; rolling back")
    except Exception:
        atomic(cfg,body.encode("utf-8"),stat.st_mode&0o777,(stat.st_uid,stat.st_gid))
        if previous is None: SNIPPET.unlink(missing_ok=True)
        else: atomic(SNIPPET,previous)
        run(["nginx","-t"])
        run(["systemctl","reload","nginx"])
        print("NGINX_ROLLBACK=YES",file=sys.stderr)
        raise
    print("ATLAS_BACKEND_UNCHANGED=YES")
    print("ATLAS_FRONTEND_UNCHANGED=YES")
    print("PRODUCTION_DATABASE_UNCHANGED=YES")
    print("NATIVE_API_ROUTES_PUBLISHED=YES")
    return 0


if __name__=="__main__":
    try: sys.exit(main())
    except Exception as e:
        # Do not reveal nginx config contents, secrets or private paths in errors.
        message=str(e)
        if any(k in message.lower() for k in ("password","secret","token","key=")):
            message="Unexpected deployment error"
        print("ROUTE_PUBLISH_FAILED="+message,file=sys.stderr)
        sys.exit(1)
