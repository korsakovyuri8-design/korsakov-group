#!/usr/bin/env bash
# READ-ONLY inspection of the existing production Atlas VPS.
# Never prints environment values, credentials, database URL, or booking records.
set -euo pipefail
echo "ATLAS PRODUCTION PREFLIGHT (READ-ONLY)"
if [[ "$(hostname -s)" != "server1" ]]; then
  echo "WARNING: hostname is not server1; confirm before any deployment"
fi
cd /opt/atlas || { echo "FAIL: /opt/atlas not found"; exit 1; }
printf 'BACKEND_REPO_COMMIT='
git rev-parse HEAD
printf 'BACKEND_REPO_BRANCH='
git branch --show-current
if [[ -z "$(git status --porcelain)" ]]; then echo "WORKTREE=CLEAN"
else echo "WORKTREE=DIRTY (paths intentionally hidden)"; fi
for service in atlas atlas-frontend nginx; do
  printf '%s=' "$service"
  systemctl is-active "$service" || true
done
printf 'ACTIVE_FRONTEND_RELEASE='
readlink /opt/atlas-frontend/current || true
if [[ -f /etc/atlas/atlas.env ]]; then
  echo "PRODUCTION_ENV_FILE=PRESENT (contents not inspected)"
else
  echo "PRODUCTION_ENV_FILE=MISSING"
fi
echo "PUBLIC_ENDPOINTS:"
for path in /health /privacy '/privacy?lang=ru' '/.well-known/assetlinks.json'; do
  printf '%s ' "$path"
  curl -L --max-redirs 0 --connect-timeout 5 --max-time 10 \
       --silent --show-error --output /dev/null --write-out 'HTTP=%{http_code}\n' \
       "https://atlas.korsakovgroup.com$path" || echo 'CONNECT_ERROR'
done
echo "DONE. NO RESTART, NO DEPLOY, NO DATABASE CHANGES."
