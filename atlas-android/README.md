# Korsakov Atlas for Android

This is a small Java Trusted Web Activity (TWA) launcher for the existing Atlas website. It opens **https://atlas.korsakovgroup.com/**, the planner root, using Android Browser Helper. There is no embedded WebView, JavaScript bridge, native payment implementation, advertising SDK or native `.so` library in this project.

## What the build does

- Release application ID: `com.korsakovgroup.atlas`.
- Debug application ID: `com.korsakovgroup.atlas.debug`.
- Release name: **Korsakov Atlas**; debug name: **Korsakov Atlas (Debug)**.
- Minimum Android version: Android 7.0 / API 24, required by Browser Helper 2.7.4.
- Compile/target SDK: 36. Version: 0.2.1, version code 3.
- Only HTTPS links on `atlas.korsakovgroup.com` are declared as verified app links.
- TWA verification uses Digital Asset Links. Without the website's matching real certificate statement, the browser shows its normal Custom Tab toolbar. This is expected for the first debug build.
- Unsupported TWA browsers use Android Browser Helper's Custom Tabs/browser fallback. The project does not enable the helper's WebView fallback.
- Partner websites remain outside the verified Atlas origin and are shown with browser controls.
- Native app data is excluded from legacy backup, Android cloud backup and device transfer through explicit XML rules. The TWA's web storage belongs to its browser; these rules do not control Chrome's own storage or backup policies.

**The APK connects to the current live website.** Building or installing it does not deploy changes in `atlas-frontend/`. New web UI fixes, the service worker and `offline.html` become available only after the separate web deployment. This shell does not bundle the planner, route guides or an offline planner. Do not advertise offline planning or guaranteed offline first launch.

The launcher now uses code-native vector artwork following Atlas's existing A / rising-arrow identity. It includes a color foreground, limestone background and a dedicated monochrome layer on a 108dp canvas. `store-assets/` contains the 512px Play icon and EN/RU feature graphics at 1024 × 500, with editable SVG sources. No old 192px raster was upscaled. These graphics are listing artwork; actual app screenshots are still a separate release requirement.

## Share text to Atlas

The Android launcher accepts `ACTION_SEND` with `text/plain`. Text and title go to the fixed Atlas `/import` route in an encoded URL **fragment**, not a query string. The frontend consumes `share_title` and `share_text`, removes the fragment immediately and leaves the text for the user to review before importing. Foreign extras, clip data, attachment URIs and URI grants are discarded. Incoming text never selects the destination origin.

The combined native limit is 48,000 UTF-16 characters. Oversized or malformed shares open the importer with an EN/RU message asking the user to paste the booking instead; contents are never silently truncated. A helper task restart preserves the sanitized share. Existing non-share deep links continue through Android Browser Helper's validation. No native PDF attachment share is claimed; PDF selection belongs to the web importer when supported by the deployed version.

The native handoff has JVM tests for origin isolation, encoding, private fragments and oversized input. It still needs an actual phone test from Gmail, a messenger and a browser, both with Atlas closed and already open, after deploying the matching web importer.

## Pinned build inputs

| Component | Version |
| --- | --- |
| Android Gradle Plugin | 8.13.2 |
| Gradle | 8.13 |
| JDK | 17 |
| Android Browser Helper | 2.7.4 |
| Android SDK Platform | 36 |
| SDK Build Tools | 35.0.0 |
| SDK command-line tools | 19.0, Google archive 13114758 |

AGP's compatibility table supports API 36.1, Gradle 8.13 and JDK 17. Browser Helper 2.7.4 is the published Google Maven release with inbound Intent validation and a minimum API of 24. The SDK setup script pins the official Google archive and verifies its SHA-256 before extraction. Its checksum was cross-checked against the archive checksum in Google's repository metadata.

No unverified Gradle wrapper JAR is committed. Install Gradle 8.13 locally, or use the pinned `gradle/actions/setup-gradle` action in CI.

Primary sources checked on 2026-11-21; icon, signing and TWA integration guidance rechecked on 2026-11-23:

- https://developer.android.com/build/releases/agp-8-13-0-release-notes
- https://github.com/GoogleChrome/android-browser-helper/releases/tag/android-browser-helper-2.7.4
- https://dl.google.com/dl/android/maven2/com/google/androidbrowserhelper/androidbrowserhelper/2.7.4/androidbrowserhelper-2.7.4.pom
- https://github.com/GoogleChrome/android-browser-helper/blob/android-browser-helper-2.7.4/androidbrowserhelper/build.gradle
- https://developer.android.com/develop/ui/views/layout/webapps/guide-trusted-web-activities-version2
- https://developer.chrome.com/docs/android/trusted-web-activity/multi-origin
- https://github.com/gradle/actions/releases/tag/v5.0.2
- https://dl.google.com/android/repository/repository2-1.xml
- https://developer.android.com/develop/ui/compose/system/icon_design_adaptive
- https://support.google.com/googleplay/android-developer/answer/9866151
- https://developer.android.com/studio/publish/app-signing
- https://developer.chrome.com/docs/android/trusted-web-activity/integration-guide/
- https://github.com/GoogleChrome/android-browser-helper/blob/android-browser-helper-2.7.4/androidbrowserhelper/src/main/java/com/google/androidbrowserhelper/trusted/LauncherActivity.java

## Local build

Use a JDK 17 installation and Gradle 8.13. Keep the SDK and temporary toolchains outside the source checkout. Set `JAVA_HOME`, put the JDK and Gradle `bin` directories on `PATH`, and set `ANDROID_HOME` and `ANDROID_SDK_ROOT` to the same SDK directory.

From the repository root:

```sh
python3 atlas-android/scripts/setup_sdk.py --sdk-root "$ANDROID_HOME" --accept-licenses
bash atlas-android/scripts/build.sh
python3 atlas-android/scripts/verify_artifacts.py --build-tools "$ANDROID_HOME/build-tools/35.0.0"
```

An already installed SDK with platform 36 and Build Tools 35.0.0 can be used directly; the SDK setup step is optional in that case. To select a Gradle executable outside `PATH`, set `ATLAS_GRADLE_BIN` to its absolute path. The SDK setup script can honor an existing environment HTTP(S) proxy. It never disables TLS verification; enterprise environments must configure their normal trusted CA store for the JDK separately.

The build performs source boundary checks, store asset validation, assetlinks and startup-manifest regressions, four JVM text-sharing tests, debug/release Android lint, debug APK assembly and release bundle assembly. With signing disabled (the default), artifact verification checks the APK identity/SDK/version/launcher/permissions, verifies its debug signature, checks the ABH startup components in the actual compiled APK and AAB manifests, rejects native libraries, confirms the AAB has no JAR signature entries and records SHA-256 checksums. It also checks merged release manifests, but those intermediates do not substitute for inspecting the shipped files.

### Startup fix in 0.2.1

Version 0.2.0 omitted `ManageDataLauncherActivity` from the manifest. Android Browser Helper 2.7.4 changes this component's enabled state during launch on API 25+, so Android rejects the nonexistent component. Version 0.2.1 declares that private activity, its Atlas URL and the application manage-space component. It adds no permission or externally exported component and keeps Browser Helper 2.7.4. See [LAUNCH_FIX_2026-12-03.md](LAUNCH_FIX_2026-12-03.md) for evidence and remaining device verification.

Outputs:

```text
atlas-android/app/build/outputs/apk/debug/app-debug.apk
atlas-android/app/build/outputs/bundle/release/app-release.aab
atlas-android/app/build/reports/atlas/verification.json
atlas-android/app/build/reports/atlas/debug-certificate.txt
atlas-android/app/build/reports/atlas/SHA256SUMS
```

The APK is signed with an ordinary local debug key and can be installed for testing. By default the AAB is unsigned and cannot be submitted to Google Play. Opt-in upload signing is described below. The verification script does not claim that a device smoke test or production domain verification has occurred.

Debug keys belong to their build environment. This 2026-11-23 workspace generated a different debug certificate from the 2026-11-21 test APK, so Android will not accept an in-place update of that older debug installation. Use a clean test device/profile, or deliberately replace the old debug installation after considering its local data. Production releases must retain the established Play signing identity. The public debug certificate is recorded in `debug-certificate.txt`; no production key has been generated.

## GitHub Actions

`.github/workflows/atlas-android.yml` runs for relevant pull requests, pushes to `atlas/google-play-v1`, and manual dispatch. It installs JDK 17, Gradle 8.13 and the pinned SDK tooling, then performs the same build and artifact verification. Actions are pinned to immutable commit SHAs; workflow permissions are `contents: read` and checkout does not persist credentials. It requires no repository signing secrets.

A successful run uploads four artifact groups:

1. `atlas-android-debug-<run number>`: installable debug APK, public certificate details, checksums and verification report.
2. `atlas-android-release-unsigned-<run number>`: unsigned AAB, checksums and verification report.
3. `atlas-android-reports-<run number>`: lint and verification reports, including on failure when available.
4. `atlas-google-play-artwork-<run number>`: SVG sources and validated PNG listing assets.

The workflow builds and uploads artifacts. It does not publish to Google Play, deploy the website, create a production signing key or alter domain association files. A committed workflow is not proof of a successful CI run; check the actual run and its artifacts.

## Real signing and Digital Asset Links

Production signing remains a release gate. The source contains no key, password, fake certificate fingerprint or public placeholder `assetlinks.json`.

The owner creates and stores the real upload key. Keep all `.jks`, `.keystore`, passwords and signing properties outside version control. This project does not create a production key. Signing is available only after setting **all** of these environment variables through an owner's local shell or a protected secret manager:

| Variable | Required value |
| --- | --- |
| `ATLAS_ANDROID_SIGN_RELEASE` | Exactly `true`; the default is `false` |
| `ATLAS_ANDROID_KEYSTORE` | Existing absolute keystore path outside the entire repository checkout |
| `ATLAS_ANDROID_KEYSTORE_PASSWORD` | Keystore password |
| `ATLAS_ANDROID_KEY_ALIAS` | Upload key alias |
| `ATLAS_ANDROID_KEY_PASSWORD` | Upload key password |

No password is passed as a command-line argument or written to a checked-in file. Missing inputs, an invalid opt-in value, or a key inside the checkout cause the build to fail. The ordinary GitHub workflow explicitly keeps signing off and receives no signing secrets.

Once the owner has provided those values, run the same build script. Then verify the bundle with the **upload certificate** fingerprint:

```sh
bash atlas-android/scripts/build.sh
python3 atlas-android/scripts/verify_artifacts.py \
  --build-tools "$ANDROID_HOME/build-tools/35.0.0" \
  --expect-release-signature upload \
  --upload-cert-sha256 "$ATLAS_UPLOAD_CERT_SHA256"
```

The signed path checks the actual AAB JAR signature and signer-certificate SHA-256. This path requires the owner's key and has not been demonstrated merely by building the default unsigned AAB. Store passwords in a protected secret source; do not paste secrets into chat, shell history or build logs. Export the public certificate using an interactive `keytool` command if needed; the public fingerprint is not a private key.

Google Play's **app signing key** certificate and the upload key certificate are different roles. For app installations distributed by Play, copy the SHA-256 certificate fingerprint from **Play Console > App integrity > App signing key certificate**.

Generate the website statement using that actual value:

```sh
python3 atlas-android/scripts/assetlinks.py --sha256 "$PLAY_APP_SIGNING_SHA256"
```

The script requires an explicit, correctly formatted fingerprint and prints JSON for review. It does not write to the website. Use `--merge /absolute/path/current-assetlinks.json` to preserve existing legitimate associations and repeat `--sha256` only for legitimate app-signing certificate rotation. After review, install the resulting statement at `/var/lib/atlas-public/assetlinks.json` on the server configured by this repository's nginx example, exposed as:

```text
https://atlas.korsakovgroup.com/.well-known/assetlinks.json
```

Serve the file directly over HTTPS with a successful response and the correct JSON content type. If other legitimate app associations already exist, merge the required statement instead of replacing the entire file blindly. Do not put a temporary CI/debug fingerprint on the production domain to disguise the debug build as the production app. A separate development origin may be configured later for a complete debug TWA verification flow.

After publishing, the following read-only check requires HTTP 200, JSON, no redirect and the expected Play certificate:

```sh
python3 atlas-android/scripts/assetlinks.py --sha256 "$PLAY_APP_SIGNING_SHA256" --check-live
```

An HTTP check alone does not prove fullscreen launch. Install a Play-distributed build and confirm domain verification and browser behaviour on the phone.

## Device and release checks still required

Use the built APK for the actual Android checks: launcher open, planner interaction, existing trip/session behaviour, Back navigation, incoming Atlas links, partner offer and return, text scaling, rotation and tablet layout. Test a cold launch without a network and recovery after reconnecting. Judge offline behaviour against the deployed web version, including its service worker lifecycle.

Before production: confirm the final application ID and versioning, configure controlled release signing and Play App Signing, publish the real domain statement, test the Play-distributed build, review the included listing artwork, capture real screenshots, and complete the Play Console declarations from the actual website/app data flows. This project does not claim those steps are complete.
