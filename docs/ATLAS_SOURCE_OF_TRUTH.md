# Korsakov Atlas — unified source of truth

This branch contains the checksum-verified Atlas 0.2.1 backend/frontend source (795 source files) plus native Android 0.4.0 source (46 files) in `atlas-android-native/`. The RU stated-plan change comes from the previously reviewed branch. No features were silently replaced. Source package checksums are in `docs/ATLAS_INTEGRATION_PROVENANCE_2026-12-03.json`.

The legacy Android TWA under `atlas-android/` remains for historical reference only. The native Android source is the target of new builds.

No deployment to production or submission to Google Play happened in this import. A green isolated integration CI run, real device smoke test, current production commit inspection, schema/retention check and rollback plan are required before deployment.
