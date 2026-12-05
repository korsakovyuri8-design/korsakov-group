#!/usr/bin/env python3
"""Native Android architecture, manifest, backup and release-source gates.

These static checks do not compile Java or prove phone behavior. The startup-call
check covers ordinary Java methods and deferred listeners, not reflection or an
arbitrary Java control-flow graph. Phone launch remains a separate release gate.
"""
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
ANDROID = '{http://schemas.android.com/apk/res/android}'
PACKAGE = 'com.korsakovgroup.atlas'
MAIN_ACTIVITY = PACKAGE + '.MainActivity'
VERSION_CODE = 17
VERSION_NAME = '0.5.3'
MIN_SDK = 24
TARGET_SDK = 36
# Any picture type is accepted: the app decodes it and uploads a re-encoded JPEG, never the original file.
SHARE_TYPES = ['application/pdf', 'image/*', 'text/plain']
PERMISSIONS = {'android.permission.INTERNET', 'android.permission.POST_NOTIFICATIONS',
               'android.permission.RECEIVE_BOOT_COMPLETED'}
BACKUP_DOMAINS = {'root', 'file', 'database', 'sharedpref', 'external',
                  'device_root', 'device_file', 'device_database', 'device_sharedpref'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_native_manifest(root, compiled=False, debug=False):
    require(root.tag == 'manifest', 'Expected Android manifest')
    app = root.find('application')
    require(app is not None, 'Missing application')
    require(app.get(ANDROID + 'usesCleartextTraffic') == 'false', 'Cleartext traffic must be disabled')
    require(app.get(ANDROID + 'allowBackup') == 'false', 'Native app backup must be disabled')
    for attr, resource in (('dataExtractionRules', '@xml/data_extraction_rules'),
                           ('fullBackupContent', '@xml/backup_rules')):
        value = app.get(ANDROID + attr, '')
        require(value.startswith('@') if compiled else value == resource,
                'Declare explicit native backup resource: ' + attr)
    require(not app.get(ANDROID + 'manageSpaceActivity'), 'Remove browser manage-space activity')
    for metadata in root.iter('meta-data'):
        name = metadata.get(ANDROID + 'name', '')
        require(name != 'asset_statements' and 'customtabs' not in name.lower() and
                'androidbrowserhelper' not in name.lower(), 'Native client must not declare TWA metadata')
    permissions = {node.get(ANDROID + 'name') for node in root
                   if node.tag in ('uses-permission', 'uses-permission-sdk-23')}
    # Notifications and the boot broadcast serve local trip reminders only; the camera is used through
    # the phone's own camera app, so no CAMERA permission is declared.
    require(permissions == PERMISSIONS, 'Review unexpected native Android permissions')
    activities = app.findall('activity')
    require(len(activities) == 1 and not app.findall('activity-alias'), 'Expected only native MainActivity')
    activity = activities[0]
    require(activity.get(ANDROID + 'name') in ('.MainActivity', MAIN_ACTIVITY),
            'Native MainActivity must be the declared launcher')
    require(activity.get(ANDROID + 'exported') == 'true', 'MainActivity receives launcher and explicit shares')
    # Compiled aapt/protobuf manifests store singleTop as ActivityInfo enum 1.
    require(activity.get(ANDROID + 'launchMode') in (('singleTop', '1') if compiled else ('singleTop',)),
            'Keep share delivery through singleTop MainActivity')
    require(not app.findall('service'), 'Review added native services')
    receivers = app.findall('receiver')
    require(len(receivers) == 1 and
            receivers[0].get(ANDROID + 'name') in ('.ReminderReceiver', PACKAGE + '.ReminderReceiver') and
            receivers[0].get(ANDROID + 'exported') == 'false' and
            not receivers[0].get(ANDROID + 'permission'),
            'Only the private trip-reminder receiver is expected')
    received = {x.get(ANDROID + 'name') for f in receivers[0].findall('intent-filter') for x in f.findall('action')}
    require(received == {'android.intent.action.BOOT_COMPLETED'},
            'The reminder receiver listens for the restart broadcast only')
    providers = app.findall('provider')
    require(len(providers) == 1 and
            providers[0].get(ANDROID + 'name') in ('.CaptureProvider', PACKAGE + '.CaptureProvider') and
            providers[0].get(ANDROID + 'exported') == 'false' and
            providers[0].get(ANDROID + 'grantUriPermissions') == 'true',
            'Only the private camera-capture provider is expected')
    authority = providers[0].get(ANDROID + 'authorities', '')
    require(authority.endswith('.capture') if compiled else authority == '${applicationId}.capture',
            'The capture provider authority must follow the application ID')
    launchers = []
    share_types = []
    for intent in activity.findall('intent-filter'):
        actions = {x.get(ANDROID + 'name') for x in intent.findall('action')}
        categories = {x.get(ANDROID + 'name') for x in intent.findall('category')}
        if actions == {'android.intent.action.MAIN'}:
            require(categories == {'android.intent.category.LAUNCHER'} and not intent.findall('data'),
                    'Unexpected main-launch filter')
            launchers.append(intent)
        elif actions == {'android.intent.action.SEND'}:
            require(categories == {'android.intent.category.DEFAULT'}, 'Unexpected sharing categories')
            data = intent.findall('data')
            require(len(data) == 1 and set(data[0].attrib) == {ANDROID + 'mimeType'},
                    'Sharing filter must contain one MIME type only')
            share_types.append(data[0].get(ANDROID + 'mimeType'))
        else:
            raise ValueError('Unexpected native incoming intent filter; review browser/deep-link handling')
    require(len(launchers) == 1, 'Exactly one MAIN/LAUNCHER filter is required')
    require(sorted(share_types) == SHARE_TYPES,
            'Native import accepts exactly text/plain, application/pdf and image/*')
    if compiled:
        require(root.get('package') == PACKAGE + ('.debug' if debug else ''), 'Unexpected compiled package')
        require(root.get(ANDROID + 'versionCode') == str(VERSION_CODE), 'Unexpected compiled versionCode')
        require(root.get(ANDROID + 'versionName') == VERSION_NAME + ('-debug' if debug else ''),
                'Unexpected compiled versionName')
        sdk = root.find('uses-sdk')
        require(sdk is not None and sdk.get(ANDROID + 'minSdkVersion') == str(MIN_SDK) and
                sdk.get(ANDROID + 'targetSdkVersion') == str(TARGET_SDK), 'Unexpected compiled SDK levels')
        require(debug or app.get(ANDROID + 'debuggable', 'false') == 'false', 'Release must not be debuggable')


def check_backup_rules(legacy, extraction):
    require(legacy.tag == 'full-backup-content', 'Unexpected legacy backup root')
    require(extraction.tag == 'data-extraction-rules', 'Unexpected data-extraction root')
    sections = [legacy]
    for name in ('cloud-backup', 'device-transfer'):
        found = extraction.findall(name)
        require(len(found) == 1, 'Missing backup section: ' + name)
        sections.extend(found)
    for section in sections:
        require(not section.findall('include'), 'Private Atlas data must not be included in backups')
        excluded = {x.get('domain') for x in section.findall('exclude') if x.get('path') == '.'}
        require(BACKUP_DOMAINS <= excluded, 'Backup exclusions must cover files, preferences and databases')


def _java_code(text):
    pattern = r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
    return re.sub(pattern, lambda m: ''.join('\n' if c == '\n' else ' ' for c in m[0]), text)


def _closing_brace(code, start):
    depth = 0
    for index in range(start, len(code)):
        if code[index] == '{':
            depth += 1
        elif code[index] == '}':
            depth -= 1
            if depth == 0:
                return index
    raise ValueError('Unclosed Java method/callback; source may be incomplete')


def _without_deferred_callbacks(body):
    chars = list(body)
    for match in re.finditer(r'\bnew\s+[\w.$<>]+\s*\([^{};]*\)\s*\{', body):
        start = body.index('{', match.start())
        end = _closing_brace(body, start)
        chars[start:end + 1] = ' ' * (end + 1 - start)
    body = ''.join(chars)
    chars = list(body)
    for match in re.finditer(r'->\s*', body):
        start = match.end()
        if start >= len(body):
            continue
        if body[start] == '{':
            end = _closing_brace(body, start) + 1
        else:
            depth = 0
            end = start
            while end < len(body):
                char = body[end]
                if depth == 0 and char in ',;)':
                    break
                if char in '([':
                    depth += 1
                elif char in ')]':
                    depth -= 1
                end += 1
        chars[start:end] = ' ' * (end - start)
    return ''.join(chars)


def _java_methods(code):
    pattern = (r'(?m)^[ \t]*(?:@[\w.]+(?:\([^)]*\))?\s*)*'
               r'(?:(?:public|protected|private|static|final|synchronized|abstract)\s+)*'
               r'[\w$.\[\]<>?,]+\s+(\w+)\s*\([^;{}]*\)\s*(?:throws[^{}]+)?\{')
    methods = {}
    for match in re.finditer(pattern, code):
        start = match.end() - 1
        end = _closing_brace(code, start)
        methods.setdefault(match[1], []).append(_without_deferred_callbacks(code[start + 1:end]))
    return methods


def check_native_java(sources, main_name='MainActivity.java'):
    require(main_name in sources, 'Native MainActivity.java has not been implemented')
    code = {name: _java_code(text) for name, text in sources.items()}
    forbidden = r'\b(?:WebView|WebViewClient|WebChromeClient|CustomTabsIntent|TrustedWebActivityIntentBuilder)\b|androidbrowserhelper'
    for name, text in code.items():
        require(not re.search(forbidden, text), 'Browser-rendered UI is forbidden in native source: ' + name)
    main = code[main_name]
    require(re.search(r'\bclass\s+MainActivity\s+extends\s+(?:android\.app\.)?Activity\b', main),
            'MainActivity must be a native Android Activity')
    own = _java_methods(main)
    require('onCreate' in own, 'MainActivity must implement native onCreate')
    methods = {}
    for text in code.values():
        for name, bodies in _java_methods(text).items():
            methods.setdefault(name, []).extend(bodies)
    pending = [name for name in ('onCreate', 'onStart', 'onResume', 'onPostResume', 'onRestart', 'onNewIntent')
               if name in own]
    visited = set()
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        visited.add(name)
        for body in methods.get(name, []):
            require(not re.search(r'\b(?:startActivity|startActivities|startActivityForResult)\s*\(', body),
                    'Native startup must not hand off to another Activity: ' + name)
            pending.extend(call for call in re.findall(r'\b(\w+)\s*\(', body)
                           if call in methods and call not in visited)
    require(any(re.search(r'\bsetContentView\s*\(', body)
                for name in visited for body in methods.get(name, [])),
            'Native startup must attach a native content view')
    return {'startup_methods_checked': sorted(visited), 'java_files_checked': len(sources)}


def check_build_config(build):
    require(not re.search(r'androidbrowserhelper|androidx\.browser|androidx:browser', build),
            'Remove browser-helper dependencies from native client')
    for key, expected in (('compileSdk', TARGET_SDK), ('targetSdk', TARGET_SDK),
                          ('minSdk', MIN_SDK), ('versionCode', VERSION_CODE)):
        require(re.search(r'\b' + key + r'\s+' + str(expected) + r'\b', build), 'Unexpected ' + key)
    require("versionName '" + VERSION_NAME + "'" in build, 'Unexpected native versionName')
    require("applicationId '" + PACKAGE + "'" in build, 'Keep the existing Play application ID')
    require("orElse('false')" in build and 'ATLAS_ANDROID_SIGN_RELEASE' in build,
            'Release signing must require explicit opt-in')
    require('signingConfig = signRelease ? signingConfigs.upload : null' in build,
            'Owner-key signing or an unsigned bundle is required')
    require('keyPath.canonicalFile.toPath().startsWith(checkout)' in build,
            'Signing keys must remain outside the checkout')


def check_project(root=ROOT):
    check_native_manifest(ET.parse(root / 'app/src/main/AndroidManifest.xml').getroot())
    resources = root / 'app/src/main/res'
    check_backup_rules(ET.parse(resources / 'xml/backup_rules.xml').getroot(),
                       ET.parse(resources / 'xml/data_extraction_rules.xml').getroot())
    check_build_config((root / 'app/build.gradle').read_text())
    sources = {}
    for path in (root / 'app/src/main/java').rglob('*.java'):
        key = 'MainActivity.java' if path.name == 'MainActivity.java' else str(path.relative_to(root))
        require(key not in sources, 'Duplicate MainActivity source')
        sources[key] = path.read_text()
    result = check_native_java(sources)
    icon = ET.parse(resources / 'mipmap-anydpi-v26/ic_launcher.xml').getroot()
    require(icon.tag == 'adaptive-icon', 'Adaptive icon is missing')
    require(all(icon.find(layer) is not None for layer in ('foreground', 'background', 'monochrome')),
            'Adaptive icon layers are incomplete')
    for suffix in ('*.keystore', '*.jks', '*.p12', '*.pfx'):
        require(not any(p for p in root.rglob(suffix)
                        if 'build' not in p.relative_to(root).parts and '.gradle' not in p.relative_to(root).parts),
                'Private signing keys must not enter the source tree')
    return result


if __name__ == '__main__':
    try:
        result = check_project()
    except (ValueError, OSError, ET.ParseError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
    print('Native source/manifest/backup/signing gates passed; Android compilation and phone launch not checked')
    print(result)
