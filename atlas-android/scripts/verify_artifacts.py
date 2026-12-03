#!/usr/bin/env python3
"""Inspect built APK/AAB files, merged manifests, signature and native payloads."""
import argparse
import hashlib
import json
import pathlib
import re
import ssl
import subprocess
import xml.etree.ElementTree as ET
import zipfile

from manifest_checks import check_launch_components, parse_apk_xmltree, parse_bundle_manifest

ROOT = pathlib.Path(__file__).resolve().parents[1]
ANDROID = '{http://schemas.android.com/apk/res/android}'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--build-tools', required=True, type=pathlib.Path)
parser.add_argument('--expect-release-signature', choices=['unsigned', 'upload'], default='unsigned')
parser.add_argument('--upload-cert-sha256', help='Expected upload certificate SHA-256; required for a signed bundle')
args = parser.parse_args()
expected_upload_cert = None
if args.expect_release_signature == 'upload':
    expected_upload_cert = (args.upload_cert_sha256 or '').replace(':', '').strip().upper()
    if not re.fullmatch(r'[0-9A-F]{64}', expected_upload_cert):
        parser.error('Signed bundle verification requires --upload-cert-sha256')
elif args.upload_cert_sha256:
    parser.error('--upload-cert-sha256 is only valid with --expect-release-signature upload')
output = ROOT / 'app/build/reports/atlas'
output.mkdir(parents=True, exist_ok=True)
apk = ROOT / 'app/build/outputs/apk/debug/app-debug.apk'
aab = ROOT / 'app/build/outputs/bundle/release/app-release.aab'

def require(condition, message):
    if not condition:
        raise SystemExit(message)

def command(*parts):
    return subprocess.check_output([str(part) for part in parts], text=True, stderr=subprocess.STDOUT)

artifacts = []
compiled_manifest_checks = []
for path in (apk, aab):
    require(path.is_file(), f'Missing artifact: {path.name}')
    with zipfile.ZipFile(path) as archive:
        require(archive.testzip() is None, f'Corrupt ZIP member in {path.name}')
        names = archive.namelist()
        require(not any(name.endswith('.so') for name in names), f'Unexpected native libraries in {path.name}')
        require(any(re.search(r'(^|/)classes\d*\.dex$', name) for name in names), f'Missing DEX in {path.name}')
        if path == aab:
            require('BundleConfig.pb' in names and 'base/manifest/AndroidManifest.xml' in names, 'Not an Android App Bundle')
            signed = any(re.match(r'^META-INF/.*\.(RSA|DSA|EC)$', name, re.I) for name in names)
            require(signed == (args.expect_release_signature == 'upload'), 'Unexpected release signing state')
            try:
                bundle_manifest = parse_bundle_manifest(archive.read('base/manifest/AndroidManifest.xml'))
                check_launch_components(bundle_manifest)
            except ValueError as error:
                raise SystemExit('Compiled AAB launch check failed: ' + str(error))
            require(bundle_manifest.get('package') == 'com.korsakovgroup.atlas', 'Incorrect AAB application ID')
            require(bundle_manifest.get(ANDROID + 'versionCode') == '3' and
                    bundle_manifest.get(ANDROID + 'versionName') == '0.2.1', 'Unexpected compiled AAB version')
            bundle_app = bundle_manifest.find('application')
            require(bundle_app.get(ANDROID + 'debuggable', 'false') != 'true', 'Compiled AAB must not be debuggable')
            require(bundle_app.get(ANDROID + 'usesCleartextTraffic') == 'false', 'Compiled AAB permits cleartext traffic')
            compiled_manifest_checks.append('AAB base/manifest/AndroidManifest.xml: ABH startup components')
    artifacts.append({'file': str(path.relative_to(ROOT)), 'bytes': path.stat().st_size, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})

badging = command(args.build_tools / 'aapt', 'dump', 'badging', apk)
require("package: name='com.korsakovgroup.atlas.debug'" in badging, 'Incorrect debug application ID')
require("sdkVersion:'24'" in badging and "targetSdkVersion:'36'" in badging, 'Incorrect min/target SDK in compiled APK')
require("versionCode='3'" in badging and "versionName='0.2.1-debug'" in badging, 'Unexpected APK version')
require("launchable-activity: name='com.korsakovgroup.atlas.LauncherActivity'" in badging, 'Missing launcher in compiled APK')
compiled_permissions = set(re.findall(r"uses-permission(?:-sdk-\d+)?: name='([^']+)'", badging))
require(compiled_permissions <= {'android.permission.INTERNET', 'com.korsakovgroup.atlas.debug.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION'}, 'Unexpected permission in merged APK: ' + str(compiled_permissions))
apk_xmltree = command(args.build_tools / 'aapt', 'dump', 'xmltree', apk, 'AndroidManifest.xml')
try:
    check_launch_components(parse_apk_xmltree(apk_xmltree))
except ValueError as error:
    raise SystemExit('Compiled APK launch check failed: ' + str(error))
(output / 'debug-manifest.txt').write_text(apk_xmltree)
compiled_manifest_checks.append('APK AndroidManifest.xml: ABH startup components')
signature = command(args.build_tools / 'apksigner', 'verify', '--verbose', '--print-certs', apk)
(output / 'debug-certificate.txt').write_text(signature)
(output / 'debug-badging.txt').write_text(badging)
release_manifests = []
for path in (ROOT / 'app/build/intermediates').rglob('AndroidManifest.xml'):
    if 'release' not in path.parts:
        continue
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, UnicodeDecodeError):
        continue
    if root.get('package') != 'com.korsakovgroup.atlas':
        continue
    app = root.find('application')
    require(app is not None, 'Missing release application')
    require(app.get(ANDROID + 'debuggable', 'false') != 'true', 'Release must not be debuggable')
    require(app.get(ANDROID + 'usesCleartextTraffic') == 'false', 'Release permits cleartext traffic')
    try:
        check_launch_components(root)
    except ValueError as error:
        raise SystemExit('Merged release launch check failed: ' + str(error))
    release_manifests.append(str(path.relative_to(ROOT)))
require(release_manifests, 'No compiled release manifest was available for inspection')
upload_certificate_sha256 = None
if args.expect_release_signature == 'upload':
    jar_verification = command('jarsigner', '-J-Duser.language=en', '-J-Duser.country=US', '-verify', '-verbose', '-certs', aab)
    require('jar verified.' in jar_verification.lower() and
            'unsigned entries' not in jar_verification.lower(), 'AAB JAR signature verification failed')
    certificate_output = command('keytool', '-printcert', '-rfc', '-jarfile', aab)
    certificates = re.findall(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----', certificate_output, re.S)
    require(certificates, 'No upload signer certificate found in bundle')
    upload_certificate_sha256 = hashlib.sha256(ssl.PEM_cert_to_DER_cert(certificates[0])).hexdigest().upper()
    require(upload_certificate_sha256 == expected_upload_cert, 'Bundle upload signer does not match the expected certificate')
    (output / 'release-signature.txt').write_text(jar_verification)
report = {
    'application_id': 'com.korsakovgroup.atlas',
    'debug_application_id': 'com.korsakovgroup.atlas.debug',
    'min_sdk': 24,
    'target_sdk': 36,
    'version_name': '0.2.1',
    'version_code': 3,
    'release_signed': args.expect_release_signature == 'upload',
    'upload_certificate_sha256': upload_certificate_sha256,
    'native_libraries': [],
    'launch_url': 'https://atlas.korsakovgroup.com/',
    'device_smoke_test': 'not performed by this script',
    'release_manifests': release_manifests,
    'compiled_manifest_checks': compiled_manifest_checks,
    'artifacts': artifacts,
}
(output / 'verification.json').write_text(json.dumps(report, indent=2) + '\n')
(output / 'SHA256SUMS').write_text(''.join(item['sha256'] + '  ' + pathlib.Path(item['file']).name + '\n' for item in artifacts))
print(json.dumps(report, indent=2))
