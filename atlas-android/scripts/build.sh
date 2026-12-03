#!/usr/bin/env bash
set -euo pipefail

ATLAS_ANDROID_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
ATLAS_GRADLE_BIN="${ATLAS_GRADLE_BIN:-gradle}"
python3 "$ATLAS_ANDROID_ROOT/scripts/check_project.py"
python3 "$ATLAS_ANDROID_ROOT/scripts/generate_assets.py" --check-only
python3 "$ATLAS_ANDROID_ROOT/scripts/test_release_tools.py"
python3 "$ATLAS_ANDROID_ROOT/scripts/test_launch_manifest.py"
"$ATLAS_GRADLE_BIN" --project-dir "$ATLAS_ANDROID_ROOT" --no-daemon --stacktrace \
  :app:testDebugUnitTest :app:lintDebug :app:lintRelease :app:assembleDebug :app:bundleRelease
