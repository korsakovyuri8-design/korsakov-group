#!/usr/bin/env python3
"""Generate immutable build provenance; does not touch production or signing."""
from pathlib import Path
from hashlib import sha256
import json, os, re, subprocess

ROOT = Path(__file__).resolve().parents[2]
def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()
def main():
    gradle = (ROOT / "atlas-android-native/app/build.gradle").read_text()
    version = re.search(r"versionName\s+['\"]([^'\"]+)['\"]", gradle)
    code = re.search(r"versionCode\s+(\d+)", gradle)
    package = re.search(r"applicationId\s+['\"]([^'\"]+)['\"]", gradle)
    assert version and code and package, "Unrecognized Gradle version fields"
    source = git("rev-parse", "HEAD")
    folders = ["hotelbot", "atlas-frontend", "atlas-android-native"]
    manifest = {
        "project": "Korsakov Atlas",
        "git_repository": os.getenv("GITHUB_REPOSITORY", "korsakovyuri8-design/korsakov-group"),
        "source_commit": source,
        "build_run_id": os.getenv("GITHUB_RUN_ID"),
        "component_tree_sha": {folder: git("rev-parse", f"HEAD:{folder}") for folder in folders},
        "android_application_id": package.group(1),
        "android_version": version.group(1),
        "android_version_code": int(code.group(1)),
        "backend_runtime_commit": None,
        "frontend_runtime_release": None,
        "production_verified": False,
        "play_release": False,
        "statement": "This manifest ties Android binaries to source. It does not verify the live server."
    }
    target=ROOT/"artifacts/ATLAS_BUILD_MANIFEST.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n")
    print(target)
    print("Commit",source,"Android",manifest["android_version"],manifest["android_version_code"])
if __name__=="__main__":
    main()
