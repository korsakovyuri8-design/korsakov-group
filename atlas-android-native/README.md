# Korsakov Atlas — native Android 0.4.1 source

**Status: native client source, not an installable release. No new APK/AAB has been built.**
Package `com.korsakovgroup.atlas`, proposed version `0.4.1`, versionCode `8`.
This client uses platform Android Views and a direct HTTPS API client. The startup
path does not use TWA, Custom Tabs, WebView, or a remote HTML application.

The earlier 0.2.1 release is a TWA wrapper. Correcting Digital Asset Links would
remove its URL bar, but would not make it this native application. This source
requires a fresh Android build; it cannot be produced by patching the old manifest.

## Implemented in source

- Native Today, Trip, Import and Settings screens, Android navigation and insets.
- Local list of independent server trips; labels belong to this phone.
- Bookings, supported details, itinerary, server attention messages and next item.
- Text and PDF import through the existing parser; PDF selection and Android Share.
- A share prepares an import draft. Network upload happens only after confirmation.
- RU/EN interface and server language headers.
- Encrypted saved trip snapshots with Android Keystore AES-GCM and atomic writes.
- Saved data remains readable offline and is visibly labelled with its saved time.
- Explicit refresh; restore using an already-known access key; confirmed deletion.
- An in-memory successful response is retained if local saving fails; retrying the
  save does not resubmit the document. In-flight work survives Activity rotation.
- No original PDF/text is stored in the trip vault; import drafts are process memory.
- No advertising, analytics, tracking SDK, new payment flow, or location permission.

These are source implementations, not claims of device-tested functionality.

## API and data boundaries

The client uses the already existing backend, not browser cookies:

| Operation | Request |
| --- | --- |
| Refresh / restore | GET `/demo/trip`, `Authorization: Bearer <session>` |
| Text import | POST `/demo/import`, JSON `{text,session?,client_timezone?}` |
| PDF import | POST `/demo/import/pdf`, raw PDF, optional Bearer and `X-Atlas-Timezone` |
| Delete/revoke trip | POST `/demo/reset`, JSON `{session}` |

All requests use `https://atlas.korsakovgroup.com`; tokens never enter URLs.
`X-Atlas-Language` selects `ru` or `en`. Redirects are rejected rather than forwarding
authorisation. Import success checks every `understood` object/array entry; HTTP 200
alone is not success. Unknown or malformed outcomes are not silently accepted.

Limits: text 150 KiB UTF-8; PDF 5 MiB / server maximum 20 pages; response 2 MiB;
local encrypted vault 8 MiB / 100 trip handles. PDF recognition requires a text
layer and the server. Photos, scanned PDFs and password-protected PDFs are not OCR.

The backend owns booking status, dates, conflicts and itinerary logic. The client
only presents received fields. It does not invent missing travel facts.
There is no server account/login/list-trips endpoint. Native multi-trip support is
an encrypted local list of separate access tokens, not account synchronisation.

A server-confirmed reset removes local access and the saved phone copy. It does
not cancel provider bookings. Provider transaction records may be retained where
present; revenue event records have their own lifecycle. No blanket promise of
complete destruction of every server record is made.

## Explicit gaps and release blockers

1. No fresh Gradle compilation, Android lint, resource compilation, DEX build,
   bundletool validation, Android emulator test or phone launch has run here.
2. This first native source implements the core trip/import flow. The web client's
   Discover/map screens, detailed planning-answer workflows, route calculation,
   mobility quotes/transactions and cancellation workflows are not yet ported.
   Do not describe it as complete feature parity with the web client.
3. The actual production backend revision is not verified by this source change.
   The prepared server and frontend remain separate, undeployed release work.
4. Browser/TWA storage cannot be read by this native process. Automatic migration
   of a web trip is not implemented. Restore requires an access key already known
   to the owner; the current public web profile does not provide a handoff UI.
5. No automatic flight-status monitoring, notification service or offline parsing
   is implemented. Saved snapshots can be stale; refresh is explicit.
6. An HTTP reply lost during the first import can also lose the newly created token.
   The existing backend lacks an idempotency/recovery endpoint. The UI warns about
   an uncertain result and never retries a POST automatically.
7. The public privacy URL was not published as part of this change; its configuration,
   server retention, hosting details and provider disclosures still need completion.
   The Settings link is the intended public URL, not proof it is currently available.
8. This source does not include upload keys, passwords, real tickets or signed builds.

## Build in an authorised Android environment

Required: JDK 17, Gradle 8.13, Android SDK platform 36 and Build Tools 35.0.0.
AGP is pinned to 8.13.2. The project has no runtime Maven dependencies; JUnit is a
build-time test dependency. These versions preserve the existing build baseline.

From this directory, with the Android SDK configured:

```sh
bash scripts/build.sh
python3 scripts/verify_artifacts.py --build-tools "$ANDROID_HOME/build-tools/35.0.0"
```

`build.sh` checks the source, assets and regression gates, runs JVM tests and Android
lint, and builds a debug APK plus release AAB. The debug package has the `.debug`
suffix and does not overwrite the Play-installed app. The release AAB is unsigned
unless the existing owner signing configuration is explicitly enabled.

An optional pinned SDK installer is `scripts/setup_sdk.py`. Review and accept the
Android SDK licence in that build environment, or use an existing SDK installation.
The repository workflow `.github/workflows/atlas-android-native.yml` runs the same
build and exports APK/AAB/reports. It has been prepared, not pushed or executed.

For signing, keep the existing owner's keystore outside this source checkout and
provide the existing `ATLAS_ANDROID_*` signing environment variables documented in
`app/build.gradle`. Verify a signed bundle with `verify_artifacts.py` using
`--expect-release-signature upload --upload-cert-sha256 <existing-upload-certificate-SHA256>`
in addition to `--build-tools`. Do not generate a replacement upload key or commit secrets.

## Checks possible without Android SDK

```sh
python3 scripts/check_project.py
python3 scripts/test_native_checks.py
python3 scripts/parse_java.py
python3 scripts/check_wire_rules.py
```

The Java parser verifies syntax only. The standalone Java tests execute input and
response policy on a JVM. Neither verifies Android API availability, actual Keystore
behaviour, resources, device rendering or compiled app startup. A missing native
APK/AAB makes the artifact verifier fail; it must never be replaced by an old TWA
artifact with a new version label.

## Before promoting any new binary

Obtain a real fresh build and check launch on the owner's phone. Verify a real
redacted confirmation through text and PDF, multi-flight handling, empty/offline
launch, refresh, rotation during import, sharing, saving failure and confirmed
trip deletion. Complete privacy/deployment and feature decisions before wider tests.

## First-run welcome and language (v0.3.2)
- Shows the Atlas vector logo and a bilingual welcome screen at first launch.
- Uses Russian when Android's initial device locale is Russian, English otherwise.
- Previously saved RU or EN choice overrides the device language.
- Choosing a language on welcome or in Settings synchronously persists it.
- Completing onboarding persists the welcome-completed flag; it stays completed on
  ordinary restarts and compatible in-place updates.
- Uninstalling or clearing app data resets this no-backup app's preferences.
- Incoming Android shares are deferred until welcome setup is completed.

## Native feature transfer v0.4.0
- Added an Explore tab with server-derived route overview, local journey sketch, and explicit addresses for hand-off to an external map app after a tap.
- Added server-derived free-window and discovery results with clear demo/not-live disclaimers. Changes that invalidate windows hide suggestions.
- Added explicit plan clarification actions for date, place role, overnight intent, origin and arrival time; responses are stored on the backend, then on the phone.
- Added optional estimated road route and a read-only transport-mode comparison. Neither is a booking, a live-traffic estimate or a provider availability guarantee.
- Mutation failure is treated as uncertain; the next operation requires a refresh to avoid blind repeated mutations.
- The complete geographic map, live discover inventory and real transfer bookings remain server/provider integration work; native UI does not fabricate missing data.
- Release AAB still requires the existing owner's upload keystore. Never publish an unsigned AAB to Google Play or generate a replacement upload key without coordinating the registered key.

## Atlas 0.4.1 — simpler Trip and native date picker

- The Trip page removes duplicate Route / Free time buttons (both remain in Explore).
- Stated plans show the destination rather than a generic title and prefer an explicit chosen date over stale relative timing.
- The date action uses Android's native calendar, and remains available to edit a date.
- A rejected date has an actionable date-specific error instead of the old PDF/import error message.
- Production backend must first accept the 0.4.0 ISO date contract (YYYY-MM-DD). The old installed app is not repaired until the updated backend is deployed.
- New Google Play binary requires code 8 signed using the **existing** upload key. CI artifacts are unsigned; do not submit those to Play.
- No actual Play release or server deployment is implied by this source change.

## After 0.4.1 — photos, scans and assisted reading (source only)

- Import accepts photos and screenshots (any format the phone can decode, including HEIC where supported), from the file
  picker and from Android Share, next to text and PDF.
  A photo is downscaled, turned upright and re-encoded as JPEG on the phone, so EXIF data such as location is not uploaded.
- New request: POST `/demo/import/image`, raw picture, optional Bearer, `X-Atlas-Timezone` and `X-Atlas-Assist`.
  Text recognition runs on the Atlas server; scanned PDFs use the existing PDF request.
- When the server cannot read a document and reports `assist_available`, the Import screen offers "Read with AI".
  Nothing is sent to a model without that tap and a confirmation dialog; the consent applies to one upload.
- Results read from pixels or with AI are labelled, and the traveller is asked to check dates, times and codes.
- Import requests wait up to 150 seconds. Still no new permission, service, receiver or runtime dependency.
- Statements above that photos and scans are not recognised describe the released 0.4.1 binary, not this source.
- Not built or run on a device here. Details and open decisions: `docs/atlas/ASSIST_AND_OCR.md`.


## Atlas 0.4.2 — closed-test polish (source only)

- Version `0.4.2`, versionCode `9`.
- Today empty state offers a fictional sample trip (`GET /demo/sample`) behind a confirmation dialog.
- Settings → "Report a problem" opens an email draft prefilled with app version, Android version, device model and language; nothing is sent automatically.
- Refusal messages distinguish an unreadable document from one that needs clarification.
- Backend: Russian stated plans keep a calendar date the guest wrote ("16 января 2027", "с 3 по 9 мая").
- Verified samples for testers: `docs/atlas/TESTER_SAMPLES.md`.

## Atlas 0.4.3 — reminders and hand-offs to other apps (source only)

- Version `0.4.3`, versionCode `10`.
- **Trip reminders** (Settings, off by default): a day and 3 hours before a flight, 09:00 on a check-in day, 1 hour before a transfer, 2 hours before a restaurant. Computed on the phone from saved trips by `ui/TripActions.reminders`; scheduled as inexact alarms by `Reminders`; shown and restored after a restart by `ReminderReceiver`. They do not know about delays.
- New manifest entries, enforced by `scripts/check_project.py`: `POST_NOTIFICATIONS`, `RECEIVE_BOOT_COMPLETED`, the non-exported `ReminderReceiver`, and the non-exported `CaptureProvider`. No `CAMERA` permission: the photo is taken by the phone's camera app into one private cache file that is deleted after import.
- Booking details: open on the map, directions, flight-status web search, add to calendar. Each opens another app with only that entry's address, flight number or time.
- Trip: share a short text itinerary (no booking references or names).
- Import: take a photo, add a plan manually (sent as the traveller's own statement, stays "stated"), and a hint on sharing an email into Atlas.
- Settings → "Open on another phone": shows/sends `ATLAS-KEY:<access key>`; sharing that line into Atlas or pasting it into Restore opens the same trip. Not an account and not automatic sync.
- The open trip is refreshed silently when Atlas comes to the front (at most every 5 minutes, no progress bar, offline changes nothing), so a second phone sees the same trip without a manual refresh.
- Russian display of plan dates ("16 января 2027"); the server now localises its plan placeholders.
- Type-checked against the Android framework and unit-tested here; built and linted in CI. Not run on a device.

## Atlas 0.4.4 — countdown, rename, safer key sharing (source only)

- Version `0.4.4`, versionCode `11`.
- Today shows the time left until the nearest flight, transfer or table whose time the server placed on the clock (`TripActions.countdown`); it is derived from the saved booking and labelled as such.
- Settings → Rename: the trip name is local to the phone.
- A trip key shared from another app must be the whole message, and the restore dialog says where it came from.
- A copied key is cleared from the clipboard after a minute; calendar entries are offered only for times with a known zone; reminders top themselves up after one fires and are not touched before trips are read.

## Atlas 0.4.5 — easier first try (source only)

- Version `0.4.5`, versionCode `12`.
- Import → "Paste a sample ticket" fills a fictional confirmation dated a week ahead (`TripActions.sampleConfirmation`), so text import, the countdown and reminders can be tried without copying anything.
- A "What's new" dialog is shown once after an update (preference `seen_version`); a first-time user sees the welcome screen instead.
- Backend: everyday Russian plan phrasings ("Мы летим в Турцию в июле", "Командировка в Москву 12 марта 2027", "Улетаю в Дубай через 3 дня"); a month or season stays loose timing, and a time word is never taken for a destination.

## Atlas 0.4.6 — checklist and destination time (source only)

- Version `0.4.6`, versionCode `13`.
- Trip → "Before you go": a to-do list per trip with a starter set, own items, ticks and removal (`data/Checklist`). Stored in the private preference file `atlas_checklists` on the phone, removed with the trip, never sent to the server and excluded from backups like all app data.
- Today shows the current local time where the next flight lands and the difference from the phone (`TripActions.destinationClock`), only when the server supplied that airport's time zone.
- Not added on purpose: removing a single booking from a trip. Trip evidence on the server is append-only; a removal needs a design decision, not a client-side hide.

## Atlas 0.5.0 — live flight status through the server (source only)

- Version `0.5.0`, versionCode `14`.
- Details of a flight → "Check flight status" now asks the Atlas server (`POST /demo/flight-status`, `AtlasApi.flightStatus`) and shows the reading in a dialog: state, scheduled and expected times, terminal, gate, baggage belt, source and fetch time (`TripActions.liveStatus`). The reading is shown, never saved; the booking's own status still comes only from the provider's document.
- The server has the service off by default. When it answers `flight_status_unavailable`, the app opens the previous web search and stops asking until the process ends. Other refusals (outside the two-days-before to day-after window, flight not identified, no single match, service did not answer) are shown with a "Search the web" button.
- What leaves the phone: only the trip key and the booking's identity. The server sends the flight number and date to the data service; see `docs/atlas/FLIGHT_STATUS.md`.
- Not verified: the AeroDataBox adapter was written without access to its documentation and has not been run against the live service. Verify with a real key before enabling it for testers.

## Atlas 0.5.1 — flight status one tap from Today (source only)

- Version `0.5.1`, versionCode `15`.
- Today shows a "Flight status <number>" button when a saved, not cancelled flight departs within the next two days or left less than a day ago (`TripActions.liveFlight`). It runs the same on-tap request as the button in Details; nothing is asked in the background.

## Atlas 0.5.2 — notes and check-out reminder (source only)

- Version `0.5.2`, versionCode `16`.
- Trip → "Notes": free text per trip (up to 2000 characters), saved as you type in the private preference file `atlas_notes`, removed with the trip, never sent to the server and not part of the shared summary.
- Reminders gain "Hotel check-out today" at 08:00 phone time on the check-out date, with the check-out hour when the booking states one.

## Atlas 0.5.3 — dark appearance (source only)

- Version `0.5.3`, versionCode `17`.
- Settings → Appearance: Auto (follows the phone), Light, Dark. The choice is kept in `atlas_native_ui` under `theme`.
- The screen palette in `MainActivity` is a set of roles (ink, surface, line…) filled in `palette()` before any view is built; `AtlasNativeThemeDark` styles the window, system bars and dialogs, and `values-night` makes the launch theme dark on a dark phone.
- Not verified on a device: colours were chosen for contrast by calculation only. Check every screen and the dialogs in the dark setting before release.

## Atlas 0.5.4 — flight status fixes after review (source only)

- Version `0.5.4`, versionCode `18`.
- Server: the lookup uses the flight's current departure date, so a flight moved by a schedule-change document is asked about on its new day. The window is one day wider on each side (server "today" is UTC, the flight's date is local).
- Server: the data service's answer is cached per flight number and day, failures are remembered for a minute, and a process-wide daily limit (`HOTELBOT_ATLAS_FLIGHT_STATUS_DAILY_LIMIT`, default 300) caps paid lookups. An answer with impossible times no longer produces a 500.
- App: against a server without the route (plain 404/405) the button opens the web search as before; any other failure is shown with a "Search the web" button.
- App: a quiet background refresh no longer rebuilds the screen while a text field has focus. The Notes hint says plainly that notes are not encrypted.

## Atlas 0.5.5 — trip overview and checklist sets (source only)

- Version `0.5.5`, versionCode `19`.
- Trip shows a one-line overview under the title, e.g. "2 flights · 1 hotel · 3 nights" (`TripActions.overview`): counted from the trip's own bookings, cancelled ones left out, nights only from stays with both dates.
- "Before you go" offers ready-made sets (beach, winter, business, with a child); a set adds only items not yet listed (`Checklist.addSet`).

## Atlas 0.5.6 — a finished trip steps aside (source only)

- Version `0.5.6`, versionCode `20`.
- Today says "This trip is over" once everything in it ended more than twelve hours ago (`TripActions.finished`, from the last arrival, pickup, table or the end of the check-out day) and offers the saved trip that ends soonest among those not yet over, or "Start a new trip". A trip without timed bookings is never called finished. Nothing is deleted or hidden.

## Atlas 0.6.0 — remove a booking, whole-trip calendar file, reminder time (source only)

- Version `0.6.0`, versionCode `21`.
- Details → "Remove from trip" (`AtlasApi.removeItem`, `POST /demo/item/remove`). This is a real deletion on the server (`hotelbot/app/journey/removal.py`): the item, its observations, issues about it and each source record that described nothing else. It does not cancel anything with the provider. Importing the same document again brings the entry back, unless that document also described another booking that is still in the trip. Stated plans and bookings Atlas placed itself are not removable this way.
- Trip → "Whole trip to calendar": an `.ics` file (`TripActions.calendar`) with one event per timed, not cancelled booking — titles, times, places, no references or names. It is written to the private cache and lent read-only through `CaptureProvider` to the app the person picks; the file is cleared on the next fresh start.
- Settings → Reminders: the second flight reminder can come 2, 3, 4 or 6 hours before departure (`Reminders.flightLead`).
- Not verified on a device: which calendar apps accept the file through "open" rather than "share".

## Atlas 0.6.1 — fixes after review of 0.6.0 (source only)

- Version `0.6.1`, versionCode `22`.
- Calendar file: an event's UID comes from the booking's key alone, so exporting again after a schedule change updates the event instead of adding a second one. The file is cleared when its trip is deleted or a booking removed, and an app lent an earlier export loses that access before a new file is written.
- "This trip is over" is not shown while the trip holds anything Atlas cannot place on the clock: a stated plan, a stay without a check-out date, a time without a zone. A plan-only trip can be offered as the next one.
- The removal dialog says that later change or cancellation notices are erased with the entry and must be imported again to restore it.

## Atlas 0.6.2 — ask the server what is switched on (source only)

- Version `0.6.2`, versionCode `23`.
- Settings → "What the server can do now" (`AtlasApi.capabilities`, `GET /demo/capabilities`): shows whether photo/scan recognition, assisted reading and live flight status are on. An older server or an unpublished address is reported as such. Useful after a deployment and when a tester says "photo import does not work".
- Changing the flight reminder time says that a departure closer than the chosen lead gets no second reminder.
- A ready-made checklist set is not added twice after the language was switched.
