# Atlas 0.2.1 startup fix

The owner reported a Samsung system dialog stating that Korsakov Atlas closed because the app has a bug after installing the first Play Internal testing release. The exact device stack trace has not yet been obtained.

## Confirmed defect in the uploaded 0.2.0 bundle

The signed version-code-2 AAB has SHA-256 `26eb912ad6fc11fc3272a420cbb34bc1117c89d92ce6fb5c186e1f0eebc6c696`.

Read-only decoding of that exact AAB showed:

- `base/manifest/AndroidManifest.xml` does not declare `com.google.androidbrowserhelper.trusted.ManageDataLauncherActivity`.
- Actual DEX `LauncherActivity.launchTwa` calls `ManageDataLauncherActivity.addSiteSettingsShortcut` (instruction offset `0xa6`).
- Actual DEX `addSiteSettingsShortcut` calls `PackageManager.setComponentEnabledSetting` for this component in both browser-support branches (instruction offsets `0x2b` and `0x34`). This method returns early only below API 25.
- Android's PackageManager rejects an undeclared component for this target SDK with `IllegalArgumentException: Component class ... does not exist in com.korsakovgroup.atlas`.

This establishes a crash-causing defect in the delivered bundle. It does not substitute for the owner's device crash stack or exclude another independent issue.

## Change

Declare the private ManageData activity and `MANAGE_SPACE_URL` using the same resource as the Atlas launcher. Set the application's `manageSpaceActivity` to that component, following Google's Bubblewrap manifest template. The activity is not exported, is enabled initially and excluded from recent apps. Version is 0.2.1 / versionCode 3 so Play can distribute the fix over code 2.

No browser-validation bypass, catch-all exception handler, new permission, dependency upgrade, data reset or signing-identity change is involved. `FocusActivity` is not added: Browser Helper checks for its declaration and skips it when absent. WebView fallback and notification services remain unconfigured.

## Regression coverage

`scripts/manifest_checks.py` validates the required component in source XML, an `aapt` dump of the compiled APK, and the compiled protobuf manifest inside the AAB. The AAB parser uses compiled attribute values when present, so raw text cannot conceal a changed boolean or resource reference. `verify_artifacts.py` checks shipped manifests independently of Gradle intermediate files.

`scripts/test_launch_manifest.py` covers the missing component from 0.2.0, missing application mapping, an exported/disabled component, duplicate declarations, missing or mismatched URLs, actual APK XML-dump syntax, protobuf compilation overrides and truncated data. It runs from `scripts/build.sh` together with existing release tests.

An additional temporary Java harness executed the actual upstream shortcut setup method with a PackageManager stub that implements the Android missing-component check. All 16 API/browser/component combinations behaved as expected: API 25+ fails when absent and returns when declared. This is a JVM simulation, not an Android emulator or phone test.

## Verification still required

Build the debug APK and unsigned release AAB with pinned tooling, run artifact verification and existing Java/lint checks, sign the AAB with the existing upload key, then install code 3 through Internal testing on the affected device. Confirm cold launch, repeat launch, Back, sharing text and return from a partner link. No successful device launch is claimed by the source or manifest tests.

Website deployment and Digital Asset Links remain separate work. A missing domain association normally shows browser controls; it does not resolve this missing-component exception.

## Primary references

- [ABH 2.7.4 LauncherActivity](https://github.com/GoogleChrome/android-browser-helper/blob/android-browser-helper-2.7.4/androidbrowserhelper/src/main/java/com/google/androidbrowserhelper/trusted/LauncherActivity.java)
- [ABH 2.7.4 ManageDataLauncherActivity](https://github.com/GoogleChrome/android-browser-helper/blob/android-browser-helper-2.7.4/androidbrowserhelper/src/main/java/com/google/androidbrowserhelper/trusted/ManageDataLauncherActivity.java)
- [Bubblewrap Android manifest template](https://github.com/GoogleChromeLabs/bubblewrap/blob/main/packages/core/template_project/app/src/main/AndroidManifest.xml)
- [Android PackageManagerService missing-component check](https://github.com/aosp-mirror/platform_frameworks_base/blob/master/services/core/java/com/android/server/pm/PackageManagerService.java)
- [aapt2 Resources.proto](https://github.com/aosp-mirror/platform_frameworks_base/blob/master/tools/aapt2/Resources.proto)
