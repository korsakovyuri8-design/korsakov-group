#!/usr/bin/env python3
"""Exercise the real nginx template against local synthetic upstreams.

No production host is contacted. Requires nginx with SSL and openssl. Runtime
configuration, a throwaway localhost certificate and evidence use a temp dir.
"""
from __future__ import annotations

import argparse
import http.client
import http.server
import json
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from pathlib import Path


def unused_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Probe(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.respond()

    def do_POST(self):
        self.respond()

    def respond(self):
        # The client sets a length in these probes. Count bytes; never echo or
        # log the body. The token sent below is a synthetic test marker only.
        length = int(self.headers.get("Content-Length", "0"))
        remaining = length
        while remaining:
            data = self.rfile.read(min(remaining, 65536))
            if not data:
                break
            remaining -= len(data)
        result = {
            "upstream": self.server.atlas_label,
            "path": self.path,
            "bytes": length - remaining,
            "authorization": self.headers.get("Authorization"),
            "referer": self.headers.get("Referer"),
            "forwarded_for": self.headers.get("X-Forwarded-For"),
        }
        body = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nginx", default=shutil.which("nginx"))
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if not args.nginx or not shutil.which("openssl"):
        parser.error("nginx with SSL and openssl are required")
    source = Path(__file__).resolve().parents[1] / "atlas-frontend/deploy/nginx-atlas.conf"
    token = "ATLAS_SYNTHETIC_PRIVATE_MARKER_782913"
    servers = []
    process = None
    report = {"status": "not-run", "checks": [], "production_contacted": False}
    with tempfile.TemporaryDirectory(prefix="atlas-proxy-check-") as temp_name:
        temp = Path(temp_name)
        for label in ("api", "frontend"):
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Probe)
            server.atlas_label = label
            threading.Thread(target=server.serve_forever, daemon=True).start()
            servers.append(server)
        api_port, web_port = [s.server_address[1] for s in servers]
        http_port, https_port = unused_port(), unused_port()
        certificate, key = temp / "localhost.crt", temp / "localhost.key"
        try:
            subprocess.run([
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-days", "1", "-subj", "/CN=localhost", "-keyout", str(key),
                "-out", str(certificate),
            ], check=True, capture_output=True)
            template = source.read_text()
            template = template.replace("listen 80;", f"listen 127.0.0.1:{http_port};")
            template = template.replace("listen [::]:80;", "")
            template = template.replace("listen 443 ssl;", f"listen 127.0.0.1:{https_port} ssl;")
            template = template.replace("listen [::]:443 ssl;", "")
            template = template.replace("127.0.0.1:8091", f"127.0.0.1:{api_port}")
            template = template.replace("127.0.0.1:8092", f"127.0.0.1:{web_port}")
            template = template.replace("/etc/letsencrypt/live/atlas.korsakovgroup.com/fullchain.pem", str(certificate))
            template = template.replace("/etc/letsencrypt/live/atlas.korsakovgroup.com/privkey.pem", str(key))
            template = template.replace("/var/lib/atlas-public/assetlinks.json", str(temp / "absent-assetlinks.json"))
            config = temp / "nginx.conf"
            config.write_text(
                f"pid {temp}/nginx.pid;\nerror_log {temp}/master.log;\n"
                "events { worker_connections 128; }\nhttp {\n"
                f"access_log {temp}/inherited-access.log;\n"
                f"client_body_temp_path {temp}/request-bodies;\n"
                f"proxy_temp_path {temp}/proxy-bodies;\n" + template + "\n}\n"
            )
            command = [args.nginx, "-p", str(temp), "-c", str(config)]
            validation = subprocess.run(command + ["-t"], capture_output=True, text=True)
            if validation.returncode:
                raise RuntimeError("nginx configuration validation failed: " + validation.stderr)
            report["checks"].append("nginx -t")
            log = (temp / "process.log").open("wb")
            process = subprocess.Popen(command + ["-g", "daemon off; master_process off;"], stdout=log, stderr=log)
            context = ssl._create_unverified_context()  # Local throwaway certificate only.

            def request(path, method="GET", body=None, headers=None):
                connection = http.client.HTTPSConnection("127.0.0.1", https_port, context=context, timeout=5)
                try:
                    connection.request(method, path, body=body, headers={"Host": "atlas.korsakovgroup.com", **(headers or {})})
                    response = connection.getresponse()
                    return response.status, dict(response.getheaders()), response.read()
                finally:
                    connection.close()

            for _ in range(40):
                try:
                    if request("/health")[0] == 200:
                        break
                except (OSError, http.client.HTTPException):
                    time.sleep(0.05)
            else:
                raise RuntimeError("nginx did not become ready")

            status, headers, body = request("/demo/trip", headers={"Authorization": "Bearer " + token, "Referer": "https://example.invalid/" + token, "X-Forwarded-For": "198.51.100.9"})
            value = json.loads(body)
            assert status == 200 and value["upstream"] == "api"
            assert value["authorization"] == "Bearer " + token
            assert value["referer"] is None and value["forwarded_for"] == "127.0.0.1"
            assert headers.get("Referrer-Policy") == "no-referrer"
            report["checks"].append("header-auth routing, referrer stripping and trusted forwarding for abuse limits")

            for path in ("/demo/trip/" + token, "/demo/plan/date", "/demo/reset"):
                assert json.loads(request(path)[2])["upstream"] == "api"
            for path in ("/demo", "/import?text=" + token):
                assert json.loads(request(path)[2])["upstream"] == "frontend"
            assert request("/import?text=" + token)[1].get("Cache-Control") == "no-store"
            report["checks"].append("legacy, plan, reset and share-target routing")

            pdf = b"%PDF-synthetic-proxy-test\n" + b"a" * (256 * 1024)
            status, _, body = request("/demo/import/pdf", "POST", pdf, {"Content-Type": "application/pdf", "Authorization": "Bearer " + token})
            assert status == 200 and json.loads(body)["bytes"] == len(pdf)
            assert request("/demo/import", "POST", pdf)[0] == 413
            report["checks"].append("PDF body above text limit streams to API; text limit enforced")

            for path in ("/sw.js", "/manifest.webmanifest"):
                status, headers, _ = request(path)
                assert status == 200 and headers.get("Cache-Control") == "no-cache"
                assert headers.get("Referrer-Policy") == "no-referrer"
            assert request("/.well-known/assetlinks.json")[0] == 404
            report["checks"].append("PWA revalidation and no fabricated asset association")

            servers[0].shutdown()
            servers[0].server_close()
            assert request("/demo/trip/" + token)[0] == 502
            report["checks"].append("upstream error with private URL")
            process.terminate()
            process.wait(timeout=5)
            process = None
            log.close()
            for path in temp.glob("*.log"):
                assert token not in path.read_text(errors="replace"), "Private marker reached a log"
            assert not any((temp / "request-bodies").rglob("*"))
            assert not any((temp / "proxy-bodies").rglob("*"))
            report["checks"].append("no private marker in nginx logs and no spooled request/response files")
            report["status"] = "passed"
        finally:
            if process:
                process.terminate()
                process.wait(timeout=5)
            for server in servers:
                server.shutdown()
                server.server_close()
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
