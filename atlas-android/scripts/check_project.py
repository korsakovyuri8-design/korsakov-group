#!/usr/bin/env python3
"""Check the TWA's domain boundary, launcher resources and signing policy."""
import json
import pathlib
import re
import xml.etree.ElementTree as ET

from manifest_checks import MANAGE_ACTIVITY, check_launch_components

ROOT = pathlib.Path(__file__).resolve().parents[1]
ANDROID = '{http://schemas.android.com/apk/res/android}'
ORIGIN = 'https://atlas.korsakovgroup.com'

def require(condition, message):
    if not condition:
        raise SystemExit(message)

manifest = ET.parse(ROOT / 'app/src/main/AndroidManifest.xml').getroot()
application = manifest.find('application')
require(application is not None, 'Missing application')
require(application.get(ANDROID + 'usesCleartextTraffic') == 'false', 'Cleartext traffic must be disabled')
require(application.get(ANDROID + 'allowBackup') == 'false', 'App backup must be disabled')
require(application.get(ANDROID + 'dataExtractionRules') == '@xml/data_extraction_rules',
        'Declare explicit native app data extraction rules')
require(application.get(ANDROID + 'fullBackupContent') == '@xml/backup_rules',
        'Declare explicit legacy native backup rules')
permissions = {item.get(ANDROID + 'name') for item in manifest.findall('uses-permission')}
require(permissions == {'android.permission.INTERNET'}, 'Review unexpected Android permissions')
activities = application.findall('activity')
try:
    check_launch_components(manifest)
except ValueError as error:
    raise SystemExit(str(error))
require({item.get(ANDROID + 'name') for item in activities} ==
        {'.LauncherActivity', MANAGE_ACTIVITY} and len(activities) == 2,
        'Review added activities')
launcher = next(item for item in activities if item.get(ANDROID + 'name') == '.LauncherActivity')
require(launcher.get(ANDROID + 'name') == '.LauncherActivity', 'Unexpected launcher')
require(launcher.get(ANDROID + 'exported') == 'true', 'Launcher must receive verified links')
metadata = {item.get(ANDROID + 'name'): item for item in launcher.findall('meta-data')}
fallback = metadata.get('android.support.customtabs.trusted.FALLBACK_STRATEGY')
require(fallback is not None and fallback.get(ANDROID + 'value') == 'customtabs', 'Use browser fallback, not WebView')
require('android.support.customtabs.trusted.ADDITIONAL_TRUSTED_ORIGINS' not in metadata, 'Review extra trusted origins')
links = [item for item in launcher.findall('intent-filter') if any(
    action.get(ANDROID + 'name') == 'android.intent.action.VIEW'
    for action in item.findall('action'))]
require(len(links) == 1, 'Expected one domain link filter')
require(links[0].get(ANDROID + 'autoVerify') == 'true', 'Domain links must request verification')
data = links[0].findall('data')
require(len(data) == 1, 'Review additional link filters')
require(data[0].get(ANDROID + 'scheme') == 'https', 'App links must use HTTPS')
require(data[0].get(ANDROID + 'host') == 'atlas.korsakovgroup.com', 'Only the Atlas domain may open fullscreen')
shares = [item for item in launcher.findall('intent-filter') if any(
    action.get(ANDROID + 'name') == 'android.intent.action.SEND'
    for action in item.findall('action'))]
require(len(shares) == 1 and len(shares[0].findall('data')) == 1,
        'Expected one explicit text-sharing filter')
require(shares[0].find('data').get(ANDROID + 'mimeType') == 'text/plain',
        'Native sharing accepts plain text only')
strings = {item.get('name'): item.text for item in ET.parse(ROOT / 'app/src/main/res/values/strings.xml').getroot()}
require(strings['launch_url'] == ORIGIN + '/', 'Launch must open the production planner root')
require(metadata['android.support.customtabs.trusted.DEFAULT_URL'].get(ANDROID + 'value') == '@string/launch_url', 'Unexpected launch URL source')
statements = json.loads(strings['asset_statements'].replace('\\"', '"'))
require(statements == [{'relation': ['delegate_permission/common.handle_all_urls'], 'target': {'namespace': 'web', 'site': ORIGIN}}], 'Unexpected app-to-web trust statement')
build = (ROOT / 'app/build.gradle').read_text()
require(re.search(r'\btargetSdk\s+36\b', build), 'Expected target SDK 36')
require(re.search(r'\bminSdk\s+24\b', build), 'ABH 2.7.4 requires API 24 or later')
require("orElse('false')" in build and 'ATLAS_ANDROID_SIGN_RELEASE' in build,
        'Release signing must require explicit opt-in')
require('signingConfig = signRelease ? signingConfigs.upload : null' in build,
        'Only explicit owner-key signing or an unsigned bundle is permitted')
require('keyPath.canonicalFile.toPath().startsWith(checkout)' in build,
        'Signing keys must remain outside the source checkout')
require(re.search(r'\bversionCode\s+3\b', build) and "versionName '0.2.1'" in build,
        'Expected Android 0.2.1, version code 3')
icon = ET.parse(ROOT / 'app/src/main/res/mipmap-anydpi-v26/ic_launcher.xml').getroot()
require(icon.tag == 'adaptive-icon', 'Adaptive launcher icon is missing')
for layer in ('foreground', 'background', 'monochrome'):
    require(icon.find(layer) is not None, 'Missing adaptive icon layer: ' + layer)
for resource in ('atlas_foreground.xml', 'atlas_monochrome.xml'):
    vector = ET.parse(ROOT / 'app/src/main/res/drawable' / resource).getroot()
    require(vector.tag == 'vector', 'Launcher layer must remain vector artwork')
    require(vector.get(ANDROID + 'viewportWidth') == '108' and
            vector.get(ANDROID + 'viewportHeight') == '108', 'Expected 108dp adaptive canvas')
for suffix in ('*.keystore', '*.jks'):
    require(not any(p for p in ROOT.rglob(suffix) if 'build' not in p.relative_to(ROOT).parts and '.gradle' not in p.relative_to(ROOT).parts), 'Do not place signing keys in the source tree')
print('TWA startup components, domain, permissions, browser fallback, adaptive icon and opt-in signing checks passed')
