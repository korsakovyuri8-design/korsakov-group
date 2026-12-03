#!/usr/bin/env python3
"""Atlas Native 0.3.1: remove roaming plus from common header without losing New Trip."""
from pathlib import Path
import sys

ROOT = Path("atlas-android-native")
MAIN = ROOT / "app/src/main/java/com/korsakovgroup/atlas/MainActivity.java"
GRADLE = ROOT / "app/build.gradle"
CHECKS = ROOT / "scripts/check_project.py"
TESTS = ROOT / "scripts/test_native_checks.py"
README = ROOT / "README.md"

OLD = '''        if (state.loaded) {
            LinearLayout selector = horizontal();
            selector.setPadding(0,dp(12),0,0);
            TripRecord trip = current();
            Button choose = button((trip == null ? tr("Новая поездка", "New trip") : trip.label) + "  ▾", false, this::showTripChooser);
            choose.setTextSize(14);
            choose.setMaxLines(1);
            choose.setEllipsize(android.text.TextUtils.TruncateAt.END);
            selector.addView(choose,new LinearLayout.LayoutParams(0,dp(48),1));
            Button add = button("＋",true,this::newTrip);
            add.setTextSize(23);
            add.setContentDescription(tr("Создать новую поездку", "Create a new trip"));
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(dp(48),dp(48));
            p.setMarginStart(dp(10));
            selector.addView(add,p);
            header.addView(selector);
        }
'''
NEW = '''        // The current-trip selector belongs to Today, Trip and Import, not Settings.
        // "New trip" is already in the selector menu: do not duplicate it globally.
        if (state.loaded && state.tab != SETTINGS) {
            LinearLayout selector = horizontal();
            selector.setPadding(0,dp(12),0,0);
            TripRecord trip = current();
            Button choose = button((trip == null ? tr("Новая поездка", "New trip") : trip.label) + "  ▾", false, this::showTripChooser);
            choose.setTextSize(14);
            choose.setMaxLines(1);
            choose.setEllipsize(android.text.TextUtils.TruncateAt.END);
            selector.addView(choose,new LinearLayout.LayoutParams(-1,dp(48)));
            header.addView(selector);
        }
'''

def count_once(s: str, pattern: str, what: str) -> None:
    if s.count(pattern) != 1:
        raise SystemExit("STOP: expected exactly one " + what)

def verify(s: str, build: str, checks: str, tests: str) -> None:
    header = s[s.index("    private void addHeader() {"):s.index("    private void addNotice() {")]
    assert NEW in header and OLD not in header
    assert 'Button add = button("＋"' not in header
    assert "state.tab != SETTINGS" in header
    assert "selector.addView(choose,new LinearLayout.LayoutParams(-1,dp(48)));" in header
    assert 'names[names.length-1]=tr("＋ Новая поездка","＋ New trip")' in s
    assert 'if (which==records.size()) newTrip();' in s
    assert "versionCode 5" in build and "versionName '0.3.1'" in build
    assert "VERSION_CODE = 5" in checks and "VERSION_NAME = '0.3.1'" in checks
    assert "self.root.set(ANDROID + 'versionCode', '5')" in tests

def main() -> None:
    s = MAIN.read_text(encoding="utf-8")
    build = GRADLE.read_text(encoding="utf-8")
    checks = CHECKS.read_text(encoding="utf-8")
    tests = TESTS.read_text(encoding="utf-8")
    readme = README.read_text(encoding="utf-8")
    if "--check" not in sys.argv:
        count_once(s, OLD, "original global header")
        count_once(build, "versionCode 4", "native version code")
        count_once(build, "versionName '0.3.0'", "native version name")
        count_once(checks, "VERSION_CODE = 4", "source check version code")
        count_once(checks, "VERSION_NAME = '0.3.0'", "source check version name")
        count_once(tests, "self.root.set(ANDROID + 'versionCode', '4')", "test version code")
        count_once(tests, "self.root.set(ANDROID + 'versionName', '0.3.0')", "test version name")
        s = s.replace(OLD, NEW)
        build = build.replace("versionCode 4", "versionCode 5").replace("versionName '0.3.0'", "versionName '0.3.1'")
        checks = checks.replace("VERSION_CODE = 4", "VERSION_CODE = 5").replace("VERSION_NAME = '0.3.0'", "VERSION_NAME = '0.3.1'")
        tests = tests.replace("self.root.set(ANDROID + 'versionCode', '4')", "self.root.set(ANDROID + 'versionCode', '5')")
        tests = tests.replace("self.root.set(ANDROID + 'versionName', '0.3.0')", "self.root.set(ANDROID + 'versionName', '0.3.1')")
        readme = readme.replace("native Android 0.3.0 source", "native Android 0.3.1 source")
        tick = chr(96)
        readme = readme.replace("version " + tick + "0.3.0" + tick + ", versionCode " + tick + "4" + tick, "version " + tick + "0.3.1" + tick + ", versionCode " + tick + "5" + tick)
        MAIN.write_text(s, encoding="utf-8")
        GRADLE.write_text(build, encoding="utf-8")
        CHECKS.write_text(checks, encoding="utf-8")
        TESTS.write_text(tests, encoding="utf-8")
        README.write_text(readme, encoding="utf-8")
    verify(s, build, checks, tests)
    print("PASS: no global +, selector not in Settings, New trip remains in menu, version 0.3.1 (5)")

if __name__ == "__main__":
    main()
