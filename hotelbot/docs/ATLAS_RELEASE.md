# Korsakov Atlas — backend release state, 23 November 2026

## Scope and status

The production-facing interface is the separate `atlas-frontend/` application.
`app/atlas_web/static/index.html` and the `/` HTML endpoint remain a historical English demo: their old tab-only session wording and playback UI are not the live release interface.

The current backend includes durable SQL trip sessions, configurable idle retention, per-request English/Russian presentation, header-based trip reads and bounded PDF text extraction. These are source changes tested locally; this document does not claim a server deployment, a real-device test or Google Play publication.

The real-world parser from `atlas_claude_parser_for_v0.2_2026-11-23.zip` is now integrated. Supported English/Russian airline and hotel layouts use the same deterministic path for pasted text and PDF text. A document with several flight segments produces one booking/card per segment. The supplied tests and additional integration regressions use invented confirmations; genuine customer documents remain a separate acceptance gate. This is not a claim that every airline or hotel format is supported. Exact verification results are recorded in `docs/google-play/validation-2026-11-23.md` at the repository root.

The follow-up `atlas_claude_parser_quantities_2026-11-23.zip` corrects numeric false positives: decimal baggage weights and fees no longer invalidate an itinerary day header. Units and currency codes must match whole tokens, so `European` is not `EUR`. `24/7` is ignored as a date only in an explicit service/availability context; `Departure 24/7` and a bare ambiguous `24/7` remain unreadable. All ten supplied quantity/date tests are preserved. Additional parser and public text/PDF tests cover these boundaries without changing the HTTP schema, retention or storage behavior.

## HTTP contract

| Endpoint | Request and result |
|---|---|
| `POST /demo/import` | JSON `{session?, text, client_timezone?}` → `{session, understood, trip}`. Existing sample requests remain compatible for QA. |
| `POST /demo/import/pdf` | Raw PDF bytes, `Content-Type: application/pdf`, optional `Authorization: Bearer <session>` and `X-Atlas-Timezone`; same import response. |
| `GET /demo/trip` | `Authorization: Bearer <session>` → the current trip. Preferred browser route: the token is not in its URL. |
| `GET /demo/trip/{session}` | Compatibility route only; reverse proxy and ASGI access logs must remain disabled. |
| `POST /demo/reset` | JSON `{session}` → `{ok: true}` after revocation/deletion commits. Failure is not acknowledged as success. |
| `GET /demo/sample` | Historical synthetic sample trip for QA. |
| `GET /health` | Liveness only; does not prove deployment readiness. |

`X-Atlas-Language: ru|en` overrides `Accept-Language`; English is the default. Generated import messages, import cards, attention notices and itinerary wording are translated. Structured `trip.items`, status codes, times, places, references and traveller-written facts are unchanged. Responses declare `Content-Language`, `Vary` and `Cache-Control: no-store`.

`understood` remains an object for a single result and becomes an array for a multi-flight document. All segments of one document share a transaction: a later refusal or failure must not leave earlier segments committed. Unreadable documents leave the existing trip intact. Client-supplied `X-Atlas-Segment` selector headers are refused; that marker is internal to deterministic splitting, not a public import option.

Each `trip.bookings` row now includes an additive `key` matching the corresponding `trip.items[].key`. Clients must use this key to pair presentation rows and structured details. A booking reference can be shared by several flights and is not a unique item identifier. Missing provider and unknown status remain explicit missing/unknown facts, not inferred confirmations.

## Durable storage and retention

Trip sessions use the shared database selected by `HOTELBOT_DATABASE_URL`. Only the SHA-256 hash of the random bearer token is stored in SQL. `HOTELBOT_ATLAS_MAX_SESSIONS` (default 200) limits process-local objects only: evicting a cached session does not delete its durable trip. The same token can reopen it after process restart or cache eviction, subject to the configured idle expiry.

After the complete plain-data trip view is materialized, its read transaction is ended before returning the response. This prevents a cached reader for one traveller from blocking another traveller's SQLite write. A failed view rolls back its transaction. This was reproduced with file-backed SQLite and then checked through real HTTP requests to a running Uvicorn server, in addition to the API regression tests; an in-memory test database alone did not expose the lock.

`HOTELBOT_ATLAS_SESSION_TTL_SECONDS` controls idle lifetime. Development keeps the historical 2700-second (45-minute) default. `HOTELBOT_ENV=prod` rejects startup unless both the retention setting and database URL are explicitly configured. A production SQLite URL must identify an absolute file path; deployers must mount that file on persistent storage. PostgreSQL also needs a provisioned durable service.

The publisher has not approved a production retention value. For local evaluation, 90 days is `7776000` seconds. This is a proposal, not an enacted policy. Expiry cleanup currently runs when cached sessions are checked or an expired token is requested; it is not a wall-clock deletion scheduler for every dormant database row. Before publishing a policy promising deletion at a fixed elapsed time, deploy a periodic durable sweep or describe the actual cleanup timing.

Reset physically deletes an ordinary anonymous trip and related synthetic records. If a trip has a real-world provider transaction, it revokes browser access but retains the obligation and audit trail required for reconciliation/cancellation. Reset is not a cancellation request and does not claim all such records are erased.

The new frontend stores the bearer token in `localStorage`, so it survives closing and reopening the browser/app. This is anonymous device access, not account login or cross-device recovery. Deleting browser data removes that device's access. The frontend handles local offline snapshots separately and clears them only as documented in its reset flow.

## PDF import

PDF input never goes to a model, cloud OCR service or external document processor. A short-lived Python process extracts selectable text with pinned `pypdf==7.1.1`; it never writes the file to disk. The extracted text passes through the same HTML/text sanitizer and deterministic intake as pasted text. Stored records use `retain_raw=False`: the full source body and PDF bytes are not persisted. Structured facts, hashes, and observation provenance may remain in SQL.

Limits: 5 MiB input, 20 pages, 150 KiB extracted UTF-8 text, 4 MiB decompression/content stream bounds, 8-second outer timeout, and at most two extraction workers per app process. Linux workers also enforce a 512 MiB address-space ceiling, a 6-second CPU limit and disabled core dumps. Timeout/cancellation terminates the worker. Warnings and parser exceptions are suppressed so document contents do not enter logs.

Encrypted files, image-only scans, malformed PDFs, excessive text/pages and timeouts return fixed errors. No OCR, embedded-file extraction, active content or network fetching is performed. Complex reading order can still prevent recognition. Successful text extraction alone is not proof of a correct booking import.

## Privacy and operational claims

- Raw source documents are not returned by Atlas Web and full bodies/PDF bytes are not stored by this entry point. Parsed facts and provenance are retained according to the trip policy.
- Normal application logging contains outcome/kind/source only. Unhandled endpoint errors log a route template and exception class, never an exception message, token URL or traceback.
- Run Uvicorn with `--no-access-log`. Disable nginx access/error logging on private Atlas paths; audit CDN/load-balancer/service logs separately. Source configuration alone does not prove the live stack is private.
- No LLM fallback is enabled. Connecting a model would require a new owner decision and honest policy/data-safety changes.
- The historical sample world is synthetic and covers Kotor Old Town; the app does not claim a global inventory of activities or live airline monitoring.

## Local run

```bash
python -m pip install -r requirements-dev.txt
python -m uvicorn app.atlas_web.app:create_app --factory --host 127.0.0.1 --port 8091 --no-access-log
```

For persistent evaluation, configure the database on a durable path and explicitly choose the retention value. Production setup is documented in the repository's deployment/release instructions.

`deploy/atlas_cloud_run.sh` is a historical demo script. It does not provision persistent SQL storage and is not the production route for the traveller app. Container restarts/scale-to-zero can lose a database kept only on the container filesystem; one instance or session affinity does not solve that.

## Verification targets

- Entire previous backend test suite, including English view golden responses.
- `test_atlas_durable_sessions.py`: restart/next-day recovery, cache-only eviction, cross-worker deletion/activity.
- `test_atlas_storage_settings.py`: explicit production retention and durable URL requirements.
- `test_atlas_session_cleanup.py`: ordinary/synthetic deletion and conservative retention of real obligations.
- `test_atlas_pdf_import.py`: accepted synthetic text PDFs, existing-trip import, malformed/encrypted/scanned/oversized rejection, true subprocess timeout, no raw retention.
- `test_atlas_localization.py`: language selection, Russian display, unchanged facts, multiple import-card arrays.
- `test_atlas_missing_provider.py`: missing provider and unknown status render without invented confirmation.
- `test_atlas_error_privacy.py`: errors do not expose bearer tokens to application/ASGI logs.
- `test_realworld_parsers.py`: synthetic English/Russian airline/hotel layouts, strict dates and segment boundaries, evidence and existing fixture compatibility.
- `test_atlas_realworld_import.py`: multi-flight text/PDF, duplicate imports, shared trip and refusal behavior.
- Additional document transaction tests: rollback after a later failure/refusal, rejection of public internal selectors and failed splitting. Exact filenames and results are in the validation report.

## Public View API v2 (additive)

v2 adds structured fields inside `trip`. For the default English locale, the original v1 field values remain stable: `tests/golden/atlas_web_v1.json` pins that projection, and `tests/test_atlas_view_v2.py` checks it. The parser integration also adds the matching `key` to each legacy booking row, as described above. The fields are structured data (ISO times, IANA zones, item keys, reason codes); presenting them is the frontend's job. No Journey Graph rule changed. The code is in `app/atlas_web/view_v2.py`.

| Field | What it holds |
|---|---|
| `context.now` | `{utc, local, timezone, clock: "demo"}`. This is the demo clock (18 Oct 2026, 11:00 UTC), in the zone of the planned location. |
| `context.planned_location` | Where the **plan** puts the traveller at `now`. `basis` is always `"planned"`, never an observed position. `status` is one of `arrived`, `at`, `in_transit` or `unknown` (with a `reason`, e.g. `connection_not_proven`). Also: `place`, `locality`, `timezone`, `since`/`until` and the entry it comes from (`by`). |
| `next_item` | The next booked, time-occupying entry after `now`, chosen by the backend in timeline order: `key`, `kind`, `role`, `starts`, `place`, `locality`, `minutes_from_now`. Its `issues` list says when it is at risk. |
| `items` | One detail view per booking, built from resolved TripItems, with a `revision` summary (`current`, `count`, `changed_fields`). Passengers appear only as a count. No evidence, documents, record ids or issue times. |
| `disruption` | `null` until a provider revises a booking. After that, the trip is rebuilt with that booking one revision back, using the same pure timeline. It contains: `cause` (the previous and current values of the changed fields), `issues_added`, `windows_no_longer_provable` (each with a `reason`: `start_anchor_not_proven`, `end_anchor_not_proven` or `gap_no_longer_provable`), `windows_changed` and `windows_still_provable`. |

**Real responses** for the whole sample path, a pasted e-mail and an unreadable one are in `docs/atlas_api/*.json`. Each file holds the request and the unedited response; only the session token is replaced. Regenerate them with `python tools/atlas_api_examples.py`. A frontend adapter should be tested against these files.
