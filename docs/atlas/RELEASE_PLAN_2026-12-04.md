# Korsakov Atlas — единый план выпуска по проверенным фактам

Дата: 2026-12-04. Ответственный: IURII KORSAKOV / Korsakov Group.
Этот документ не подтверждает выкладку, пока не получены результаты с VPS.

## Подтверждено

- **Alpha Google Play**: активен закрытый трек `7 (0.4.0)` (package `com.korsakovgroup.atlas`); на последних скриншотах Production inactive, opted-in 0/12. Установленная через Play версия существует; её SHA сборки по Play Console пока не аттестован.
- **Unified source**: ветка `atlas/integration-2026-12-03`, commit `ad7dbaa23e668bad306a7cd76404921ea14c57a3`, CI 4/4 jobs passed (backend + PostgreSQL + frontend + native Android).
- **Server last attested**: `/opt/atlas` old `be6753366df8fa12a6014dd31a6652ab1ce051e7`, `atlas.service` from `/opt/atlas/hotelbot`, services healthy, DB `atlas_prod` at Alembic `0014_revenue_pageviews`.
- **Staged source**: separate worktree `/opt/atlas-stage-20261203` exactly `ad7dbaa...`, with test venv `/opt/atlas-stage-venv-20261203`.
- **Backup**: `/root/atlas-backups/predeploy_u2pwu5fk/atlas_prod.dump`; pg_restore to a disposable database returned 0 and migration 0014, test DB dropped. This backup captures a point in time, not any later writes.
- **Staging smoke** on isolated temporary SQLite: `STAGING_HEALTH=PASS`, `RUSSIAN_PLAN=PASS`, `BOOKINGS_NOT_INVENTED=PASS`. No real production DB changes during the smoke.
- **TTL decision**: `31536000` seconds / 365 days configured in `/etc/atlas/atlas.env`, but no service restart was performed and current process reported TTL unset.
- **Static pages live** (server reported matching content and HTTP 200): `/privacy`, `/delete-data`, served separately by nginx. They do not prove the main frontend has been upgraded.

## Blockers / release gates

1. **Read-only production cutover preflight**: run `scripts/ops/atlas-production-cutover-gate.py` under root; obtain only sanitized checks. Confirm actual systemd command, nginx routes, config source and exact revisions.
2. **Backend cutover**: only after checks, use systemd override to point service to staged worktree/venv while retaining original unit, rollback drop-in and verified backup. Never overwrite `/opt/atlas` or drop `atlas_prod`. Confirm service env `HOTELBOT_ENV=prod`, approved TTL, DB scheme and health.
3. **Nginx API contract**: ensure exact paths `/demo/trip`, `/demo/import/pdf`, `/demo/plan/*` proxy to `127.0.0.1:8091`, with 5 MB body on PDF. Must retain static privacy and deletion routes and never send bearer tokens into URL/logging.
4. **Post-switch smoke**: verify `/health`, synthetic RU plan and PDF without real PII, GET trip Bearer, delete test trip, no new 500s, saved data intact, DB schema remains at 0014. On any regression, revert systemd unit and nginx config from backups.
5. **Frontend atomic deployment**: only after backend stable. Existing deployment script requires approved privacy JSON matching *running* TTL. Hosting provider/country, external services and backup-retention/deletion need actual confirmation; do not invent/approve values. Keep static `/privacy` available during switch.
6. **Android signed release and Play**: verify the uploaded AAB package/version/signing identity and source provenance, install from Closed Alpha on real phone, test fresh install/relaunch/import/offline and deletion.
7. **Data safety review**: existing Play card shows only 2 data categories on screenshots, but imported tickets may contain names, contact details and other PII; check actual collected fields and Google taxonomy. Fix omissions before production.
8. **Testers**: recruiting 15–20 real consenting volunteers; ≥12 continuously opted in for ≥14 days, not 12 addresses. Must join Alpha through official opt-in link and give substantive feedback.

## Guardrails

- No direct SSH credentials are connected to ChatGPT in this session. User must run reviewed commands as `root@server1`; ChatGPT verifies returned outputs without requesting passwords/secrets.
- Never merge/write to corporate `main` or modify release track automatically.
- No automatic background monitoring unless an actual scheduled automation has been created.
- Changes to retention, personal data handling and live financial transactions require source-grounded review.
