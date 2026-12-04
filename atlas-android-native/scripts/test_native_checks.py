#!/usr/bin/env python3
"""Regressions for native release boundaries; these are not Android UI tests."""
import copy
import pathlib
import unittest
import xml.etree.ElementTree as ET

from check_project import (ANDROID, MAIN_ACTIVITY, PACKAGE, ROOT, check_backup_rules,
                           check_build_config, check_native_java, check_native_manifest)
from verify_artifacts import check_native_dex_facts, parse_bundle_manifest


GOOD_JAVA = '''package com.korsakovgroup.atlas;
import android.app.Activity;
import android.content.Intent;
public final class MainActivity extends Activity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        render();
    }
    private void render() {
        setContentView(new LinearLayout(this));
        button.setOnClickListener(v -> openPartner());
    }
    private void openPartner() {
        startActivity(new Intent(Intent.ACTION_VIEW, partnerUri));
    }
}
'''


def native_dex_facts():
    main = 'L' + MAIN_ACTIVITY.replace('.', '/') + ';'
    return {'classes': {main: 'Landroid/app/Activity;'},
            'types': {main, 'Landroid/app/Activity;', 'Landroid/content/Intent;'},
            'implemented_methods': {(main, 'onCreate', '(Landroid/os/Bundle;)V')},
            'method_references': {(main, 'setContentView', '(Landroid/view/View;)V')}}


def _varint(number):
    result = bytearray()
    while number > 127:
        result.append((number & 127) | 128)
        number >>= 7
    return bytes(result + bytes([number]))


def _field(number, value):
    if isinstance(value, int):
        return _varint(number << 3) + _varint(value)
    return _varint((number << 3) | 2) + _varint(len(value)) + value


def bundle_fixture(element, override_backup=None):
    body = _field(3, element.tag.encode())
    for name, value in element.attrib.items():
        namespace = ''
        if name.startswith('{'):
            namespace, name = name[1:].split('}', 1)
        attr = _field(1, namespace.encode()) + _field(2, name.encode()) + _field(3, value.encode())
        if name == 'allowBackup' and override_backup is not None:
            attr += _field(6, _field(7, _field(8, int(override_backup))))
        body += _field(4, attr)
    for child in element:
        body += _field(5, bundle_fixture(child, override_backup))
    return _field(1, body)


class NativeManifestTests(unittest.TestCase):
    def setUp(self):
        self.root = ET.parse(ROOT / 'app/src/main/AndroidManifest.xml').getroot()
        self.app = self.root.find('application')
        self.activity = self.app.find('activity')

    def test_current_native_manifest_passes(self):
        check_native_manifest(self.root)

    def test_old_twa_launcher_name_is_rejected(self):
        self.activity.set(ANDROID + 'name', '.LauncherActivity')
        with self.assertRaisesRegex(ValueError, 'Native MainActivity'):
            check_native_manifest(self.root)

    def test_browser_metadata_cannot_return_under_native_activity_name(self):
        ET.SubElement(self.activity, 'meta-data', {ANDROID + 'name':
                      'android.support.customtabs.trusted.DEFAULT_URL', ANDROID + 'value': 'https://example.invalid'})
        with self.assertRaisesRegex(ValueError, 'TWA metadata'):
            check_native_manifest(self.root)

    def test_cleartext_and_backup_cannot_be_enabled(self):
        for attribute, message in (('usesCleartextTraffic', 'Cleartext'), ('allowBackup', 'backup')):
            with self.subTest(attribute=attribute):
                original = self.app.get(ANDROID + attribute)
                self.app.set(ANDROID + attribute, 'true')
                with self.assertRaisesRegex(ValueError, message):
                    check_native_manifest(self.root)
                self.app.set(ANDROID + attribute, original)

    def test_unbounded_share_types_are_rejected(self):
        self.activity.findall('intent-filter')[1].find('data').set(ANDROID + 'mimeType', '*/*')
        with self.assertRaisesRegex(ValueError, 'exactly text/plain'):
            check_native_manifest(self.root)

    def test_unreviewed_exported_receiver_is_rejected(self):
        ET.SubElement(self.app, 'receiver', {ANDROID + 'name': '.Receiver', ANDROID + 'exported': 'true'})
        with self.assertRaisesRegex(ValueError, 'trip-reminder receiver'):
            check_native_manifest(self.root)

    def test_capture_provider_must_stay_private(self):
        self.app.find('provider').set(ANDROID + 'exported', 'true')
        with self.assertRaisesRegex(ValueError, 'camera-capture provider'):
            check_native_manifest(self.root)

    def test_reminder_receiver_listens_only_for_restart(self):
        intent = ET.SubElement(self.app.find('receiver'), 'intent-filter')
        ET.SubElement(intent, 'action', {ANDROID + 'name': 'android.intent.action.PACKAGE_ADDED'})
        with self.assertRaisesRegex(ValueError, 'restart broadcast'):
            check_native_manifest(self.root)

    def test_camera_permission_is_not_declared(self):
        ET.SubElement(self.root, 'uses-permission', {ANDROID + 'name': 'android.permission.CAMERA'})
        with self.assertRaisesRegex(ValueError, 'permissions'):
            check_native_manifest(self.root)

    def test_storage_permission_is_not_needed_for_content_uri_import(self):
        ET.SubElement(self.root, 'uses-permission', {ANDROID + 'name': 'android.permission.MANAGE_EXTERNAL_STORAGE'})
        with self.assertRaisesRegex(ValueError, 'permissions'):
            check_native_manifest(self.root)

    def test_bundle_compiled_backup_true_overrides_raw_false(self):
        with self.assertRaisesRegex(ValueError, 'backup'):
            check_native_manifest(parse_bundle_manifest(bundle_fixture(self.root, override_backup=True)))

    def test_compiled_version_and_single_top_enum_are_verified(self):
        self.root.set('package', PACKAGE)
        self.root.set(ANDROID + 'versionCode', '11')
        self.root.set(ANDROID + 'versionName', '0.4.4')
        ET.SubElement(self.root, 'uses-sdk', {ANDROID + 'minSdkVersion': '24', ANDROID + 'targetSdkVersion': '36'})
        self.activity.set(ANDROID + 'launchMode', '1')
        check_native_manifest(self.root, compiled=True)
        self.root.set(ANDROID + 'versionCode', '3')
        with self.assertRaisesRegex(ValueError, 'versionCode'):
            check_native_manifest(self.root, compiled=True)

    def test_device_transfer_exclusions_cannot_be_dropped(self):
        resources = ROOT / 'app/src/main/res/xml'
        old = ET.parse(resources / 'backup_rules.xml').getroot()
        new = ET.parse(resources / 'data_extraction_rules.xml').getroot()
        check_backup_rules(old, new)
        new.remove(new.find('device-transfer'))
        with self.assertRaisesRegex(ValueError, 'device-transfer'):
            check_backup_rules(old, new)


class NativeStartupTests(unittest.TestCase):
    def test_user_tapped_partner_browser_is_allowed(self):
        result = check_native_java({'MainActivity.java': GOOD_JAVA})
        self.assertNotIn('openPartner', result['startup_methods_checked'])

    def test_direct_browser_redirect_on_launch_is_rejected(self):
        bad = GOOD_JAVA.replace('render();', 'startActivity(new Intent(Intent.ACTION_VIEW, partnerUri));')
        with self.assertRaisesRegex(ValueError, 'startup must not hand off'):
            check_native_java({'MainActivity.java': bad})

    def test_browser_redirect_hidden_in_startup_helper_is_rejected(self):
        bad = GOOD_JAVA.replace('render();', 'render(); openPartner();')
        with self.assertRaisesRegex(ValueError, 'startup must not hand off'):
            check_native_java({'MainActivity.java': bad})

    def test_anonymous_user_listener_is_allowed(self):
        code = GOOD_JAVA.replace('v -> openPartner()', '''new View.OnClickListener() {
            @Override public void onClick(View v) { openPartner(); }
        }''')
        check_native_java({'MainActivity.java': code})

    def test_block_lambda_user_listener_is_allowed(self):
        code = GOOD_JAVA.replace('v -> openPartner()', 'v -> { openPartner(); }')
        check_native_java({'MainActivity.java': code})

    def test_webview_wrapper_is_rejected(self):
        bad = GOOD_JAVA.replace('new LinearLayout(this)', 'new android.webkit.WebView(this)')
        with self.assertRaisesRegex(ValueError, 'Browser-rendered'):
            check_native_java({'MainActivity.java': bad})

    def test_comments_do_not_make_native_code_look_like_webview(self):
        check_native_java({'MainActivity.java': '// No WebView or androidbrowserhelper here.\n' + GOOD_JAVA})

    def test_empty_native_activity_does_not_pass(self):
        bad = GOOD_JAVA.replace('setContentView(new LinearLayout(this));', '')
        with self.assertRaisesRegex(ValueError, 'attach a native content view'):
            check_native_java({'MainActivity.java': bad})

    def test_twa_dependency_is_rejected(self):
        build = (ROOT / 'app/build.gradle').read_text()
        check_build_config(build)
        with self.assertRaisesRegex(ValueError, 'browser-helper'):
            check_build_config(build + "\nimplementation 'com.google.androidbrowserhelper:androidbrowserhelper:2.7.4'")

    def test_signing_cannot_become_implicit(self):
        build = (ROOT / 'app/build.gradle').read_text().replace("orElse('false')", "orElse('true')")
        with self.assertRaisesRegex(ValueError, 'explicit opt-in'):
            check_build_config(build)


class NativeCompiledCodeTests(unittest.TestCase):
    def test_native_activity_facts_pass(self):
        check_native_dex_facts(native_dex_facts())

    def test_mainactivity_string_without_class_definition_is_rejected(self):
        facts = native_dex_facts()
        facts['classes'] = {'Lcom/korsakovgroup/atlas/LauncherActivity;': 'Landroid/app/Activity;'}
        with self.assertRaisesRegex(ValueError, 'manifest-only relabeling'):
            check_native_dex_facts(facts)

    def test_mainactivity_inheriting_browser_launcher_is_rejected(self):
        facts = native_dex_facts()
        main = next(iter(facts['classes']))
        facts['classes'][main] = 'Lcom/google/androidbrowserhelper/trusted/LauncherActivity;'
        with self.assertRaisesRegex(ValueError, 'extend android.app.Activity'):
            check_native_dex_facts(facts)

    def test_webview_or_abh_in_second_dex_cannot_hide(self):
        for type_name in ('Landroid/webkit/WebView;', 'Lcom/google/androidbrowserhelper/trusted/TwaLauncher;'):
            with self.subTest(type_name=type_name):
                facts = native_dex_facts()
                facts['types'].add(type_name)
                with self.assertRaisesRegex(ValueError, 'Browser UI still exists'):
                    check_native_dex_facts(facts)

    def test_nonbrowser_webkit_mime_utility_is_allowed(self):
        facts = native_dex_facts()
        facts['types'].add('Landroid/webkit/MimeTypeMap;')
        check_native_dex_facts(facts)

    def test_native_class_without_oncreate_implementation_is_rejected(self):
        facts = native_dex_facts()
        facts['implemented_methods'] = set()
        with self.assertRaisesRegex(ValueError, 'implement onCreate'):
            check_native_dex_facts(facts)


if __name__ == '__main__':
    unittest.main()
