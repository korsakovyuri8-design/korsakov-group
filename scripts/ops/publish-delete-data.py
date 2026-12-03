#!/usr/bin/env python3
"""Publish Korsakov Atlas /delete-data on its existing HTTPS nginx vhost.
No app/DB/Play changes. Fail closed on unexpected layouts; roll back on failure.
"""
import argparse, hashlib, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from datetime import datetime, timezone

DOMAIN = "atlas.korsakovgroup.com"
PAGE = Path("/var/lib/atlas-public/delete-data.html")
SNIPPET = Path("/etc/nginx/snippets/atlas-delete-data.conf")
MARKER = "atlas-delete-data-managed-20261204"
SNIPPET_TEXT = """# atlas-delete-data-managed-20261204
location = /delete-data {
    alias /var/lib/atlas-public/delete-data.html;
    default_type text/html;
    charset utf-8;
    add_header Cache-Control "public, max-age=300" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "no-referrer" always;
    add_header Content-Security-Policy "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" always;
}
"""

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

def https_probe(local, expected_sha):
    """Probe HTTPS without disabling TLS verification or disclosing response content."""
    fd, output=tempfile.mkstemp(prefix=".atlas-delete-check-")
    os.close(fd)
    try:
        args=["curl","--noproxy","*","--proto","=https","--connect-timeout","6",
              "--max-time","20","--silent","--output",output,
              "--write-out","%{http_code}"]
        if local:
            args+=["--resolve", DOMAIN+":443:127.0.0.1"]
        result=run(args+["https://"+DOMAIN+"/delete-data"])
        code=result.stdout.strip()
        if not re.fullmatch(r"[0-9]{3}",code):
            code="000"
        same=(result.returncode==0 and code=="200" and
              hashlib.sha256(Path(output).read_bytes()).hexdigest()==expected_sha)
        return code,result.returncode,same
    finally:
        Path(output).unlink(missing_ok=True)

def wait_for_https(local, expected_sha, attempts=12):
    scope="LOCAL" if local else "PUBLIC"
    for attempt in range(1,attempts+1):
        code,rc,same=https_probe(local,expected_sha)
        if rc==0 and code=="200" and same:
            print(scope+"_TLS_DELETE_DATA=200",flush=True)
            print(scope+"_CONTENT_MATCH=YES",flush=True)
            return True
        print("{}_TLS_ATTEMPT={} HTTP={} CURL_EXIT={} CONTENT_MATCH={}".format(
              scope,attempt,code,rc,"YES" if same else "NO"),flush=True)
        if attempt<attempts:
            time.sleep(1)
    return False


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--page",type=Path,required=True)
    path=p.parse_args().page
    check(os.geteuid()==0,"Must run as root on server1")
    check(path.is_file(),"HTML page not found")
    html=path.read_bytes()
    check(1000<len(html)<150000 and b"Korsakov Atlas" in html
          and b"mailto:yuri@korsakovgroup.com" in html
          and b"data deletion" in html.lower(),"Unexpected page content")
    check(run(["systemctl","is-active","--quiet","nginx"]).returncode==0,"nginx inactive")
    cfg,body,close=find_vhost()
    check("location = /delete-data" not in body or MARKER in body,
          "Existing custom delete-data location; manual review required")
    check(body.count(MARKER)<=1,"Duplicate managed locations")
    new=body if MARKER in body else (
        body[:close]+"    include /etc/nginx/snippets/atlas-delete-data.conf; # "+MARKER+"\n"+body[close:]
    )
    backup_dir=Path("/root/atlas-backups")
    backup_dir.mkdir(mode=0o700,parents=True,exist_ok=True)
    backup=backup_dir/("nginx-before-delete-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+".conf")
    check(not backup.exists(),"Backup collision")
    shutil.copy2(cfg,backup);os.chmod(backup,0o600)
    cfgstat=cfg.stat()
    previous={}
    for f in (PAGE,SNIPPET):
        check(not f.is_symlink(),"Managed file is a symlink: "+str(f))
        previous[f]=f.read_bytes() if f.exists() else None
    print("NGINX_BACKUP="+str(backup))
    print("PAGE_SHA256="+hashlib.sha256(html).hexdigest())
    try:
        atomic(PAGE,html)
        atomic(SNIPPET,SNIPPET_TEXT.encode())
        if new!=body:
            atomic(cfg,new.encode(),cfgstat.st_mode&0o777,(cfgstat.st_uid,cfgstat.st_gid))
        check(run(["nginx","-t"]).returncode==0,"New nginx config test failed")
        check(run(["systemctl","reload","nginx"]).returncode==0,"nginx reload failed")
        check(wait_for_https(True,hashlib.sha256(html).hexdigest()),
              "Local TLS check failed; rolling back")
    except Exception:
        if new!=body:
            atomic(cfg,body.encode(),cfgstat.st_mode&0o777,(cfgstat.st_uid,cfgstat.st_gid))
        for f,value in previous.items():
            if value is None:f.unlink(missing_ok=True)
            else:atomic(f,value)
        run(["nginx","-t"])
        run(["systemctl","reload","nginx"])
        print("NGINX_ROLLBACK=YES",file=sys.stderr)
        raise
    public_ok=wait_for_https(False,hashlib.sha256(html).hexdigest(),attempts=4)
    pub="200" if public_ok else "UNVERIFIED"
    print("ATLAS_BACKEND_UNCHANGED=YES")
    print("ATLAS_FRONTEND_UNCHANGED=YES")
    print("DATABASE_UNCHANGED=YES")
    print("PUBLISHED="+("YES" if public_ok else "PUBLIC_CHECK_REQUIRED"))
    return 0 if public_ok else 2

if __name__=="__main__":
    try:sys.exit(main())
    except Exception as e:
        print("PUBLISH_FAILED="+str(e),file=sys.stderr)
        sys.exit(1)
