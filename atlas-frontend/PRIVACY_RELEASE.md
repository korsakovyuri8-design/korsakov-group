# Privacy page release contract

The `/privacy` route is public server-rendered HTML and does not require a trip or access key. `/privacy?lang=ru` renders the Russian document on the server; `/privacy` and `/privacy?lang=en` render English. Profile links to the selected language. The route is outside the private trip shell.

## Current state: unapproved draft

There is no approved production retention period or hosting declaration in this source tree. `privacy-policy.example.json` deliberately has `publicationApproved: false`, no effective date, no inactivity period and blank hosting/retention facts. The provided operator is IURII KORSAKOV; Korsakov Group is the brand and `yuri@korsakovgroup.com` is the contact. These are not inferred from the app’s display name.

An ordinary `npm run build` remains available for local preview. With no policy file it builds a visibly marked review draft. The HTTP response for that document is **503**, `Cache-Control: no-store`, `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex, nofollow`; the HTML also contains a noindex directive. This is not a policy URL to submit to Google Play. An existing genuine 404/500 response is never turned into success by the privacy wrapper.

No 90-day, 365-day or 12-month value has been chosen by the implementation. An exact number of seconds is rendered as its exact duration; a fixed day count is not labelled as calendar months.

## Public configuration

Copy the example into an operator-controlled file, preferably outside the source checkout. Supply its absolute path through **`ATLAS_PRIVACY_POLICY_FILE`**. The file contains public policy text, not secrets; its allowlisted fields are embedded in both server and browser builds. Unknown fields are rejected instead of being copied into a public bundle. Do not put API keys, database connection strings, upload keys or backend environment files in it.

The operator must review the complete policy wording and fill these facts before setting `publicationApproved` to `true`:

- `effectiveDate`: the chosen real ISO calendar date.
- `inactivityTtlSeconds`: the actual approved positive integer period configured on the running backend.
- `hosting.provider` and `hosting.country`: the actual provider and processing country/countries, including any relevant hosting chain. An IP address or a DNS name does not establish these facts.
- `dataRetention.en` / `.ru`: the verified retention and deletion rules for server records. Cover active/expired trips and evidence, provider obligations, first-party usage events, security entries and any hosting/proxy logs. Trip access expiry is not guaranteed physical erasure at that time. The current code has no periodic all-trip expiry sweep or usage-event retention cleanup; do not promise one exists.
- `backupRetention.en` / `.ru`: actual backup creation, retention and deletion behaviour, or an explicit verified statement that no backups are kept. Do not invent a period.
- `externalServices`: complete deployed-service disclosures in both languages, with `externalServicesReviewed: true` only after verification. OSRM (`id: "osrm"`) is required because the prepared backend has an explicit road-route action. The example also documents the already-observed Kiwitaxi link; it does not enable that integration by itself.
- `publicationApproved`: explicit operator approval of the completed content and verified deployment facts. Setting this field while any required value is missing is a configuration error, not an instruction to publish placeholders.

The text includes the actual import, local-storage, offline-copy, expiry and deletion boundaries. It does not claim that documents contain no personal information, that expiry erases all records instantly, or that no external service ever receives data. An approved file still requires factual review: schema validation cannot establish that an operator’s statement is true.

## CLI and build gate

Preview validation:

```sh
node scripts/check-privacy-policy.mjs --file /absolute/path/policy.json
```

Deployment validation:

```sh
export ATLAS_PRIVACY_POLICY_FILE=/absolute/path/approved-policy.json
# Set this from the verified running backend, not from a guessed frontend default.
export HOTELBOT_ATLAS_SESSION_TTL_SECONDS=<verified-positive-integer>
node scripts/check-privacy-policy.mjs --require-published --check-retention-env
ATLAS_PRIVACY_REQUIRE_PUBLISHED=true npm run build
```

The literal `<verified-positive-integer>` is documentation, not a usable shell value. Deployment tooling obtains the actual backend value; the frontend validator does not modify the backend environment. A missing value or mismatch fails. `ATLAS_PRIVACY_REQUIRE_PUBLISHED=true` repeats the publication and retention check during the Vite build. Supply the same public integration variables to the CLI and build.

The Node-only production CLI refuses `.env`, `.env.local`, `.env.production` or `.env.production.local` in its working directory. The strict Vite build likewise refuses dotenv files for its selected mode. Deployment excludes those files and supplies reviewed variables explicitly. This keeps the pre-install check independent of Vite or dotenv packages. Standalone Vite builds also validate the resolved `import.meta.env` values, so an enabled partner read from a dotenv file cannot bypass its service disclosure merely because it was absent from `process.env`.

For a published configuration, any non-empty integration URL requires the matching service ID:

| Public build variable | Required `externalServices[].id` |
| --- | --- |
| `VITE_ATLAS_AFFILIATE_KIWITAXI_URL`, `_KIWITAXI_MNE_URL`, `_KIWITAXI_UZ_URL` | `kiwitaxi` |
| `VITE_ATLAS_AFFILIATE_DISCOVERCARS_URL` | `discovercars` |
| `VITE_ATLAS_AFFILIATE_VIATOR_URL` | `viator` |
| `VITE_ATLAS_CONCIERGE_URL` | `concierge` |

This is a conservative presence check: even a malformed non-empty URL requires review. It does not make a disabled service active and does not replace checking backend providers, DNS/CDN/proxies, logging or externally injected scripts. Configured descriptive strings are rendered as React text, never as HTML. JSON/file errors do not echo raw configuration contents.

After a successful strict build, verify the actual deployed paths return HTTP **200**, contain the approved EN/RU content and operator contact, and are publicly accessible without authentication. Do not confuse a local synthetic fixture with approval or a deployed result. A draft503 cannot satisfy this check.

## Font and routing disclosures

The existing Instrument Sans, JetBrains Mono and Newsreader fonts are now served from `/fonts/atlas-fonts.css` and local original WOFF2 files. The previous styles, weights, optical-size ranges and unicode subsets are retained. `public/fonts/README.md`, `SOURCES.json` and the three OFL files record the exact official downloads and licenses. No new font provider or family was added. This change applies to the frontend; any separately served legacy backend page needs its own audit.

The existing Calculate route button now explains that start/destination coordinates are sent to OSRM and that ticket/booking text is not sent in that request. This disclosure is not itself a Google Data safety classification or proof that every third-party transfer qualifies for an exception.
