#!/usr/bin/env python3
"""Regressions for the startup crash and checks against compiled manifests."""
import copy
import pathlib
import unittest
import xml.etree.ElementTree as ET

from manifest_checks import (ANDROID, DEFAULT_URL, LAUNCHER_ACTIVITY, MANAGE_ACTIVITY,
                             MANAGE_URL, check_launch_components,
                             parse_apk_xmltree, parse_bundle_manifest)

MANIFEST = pathlib.Path(__file__).resolve().parents[1] / 'app/src/main/AndroidManifest.xml'


def varint(number):
    encoded = bytearray()
    while number > 127:
        encoded.append((number & 127) | 128)
        number >>= 7
    return bytes(encoded + bytes([number]))


def field(number, value):
    if isinstance(value, int):
        return varint(number << 3) + varint(value)
    return varint((number << 3) | 2) + varint(len(value)) + value


def bundle_node(element, compiled_exported=None):
    """Small aapt2 Resources.proto fixture, including a compiled boolean override."""
    body = field(3, element.tag.encode())
    for name, value in element.attrib.items():
        namespace = ''
        if name.startswith('{'):
            namespace, name = name[1:].split('}', 1)
        attr = field(1, namespace.encode()) + field(2, name.encode()) + field(3, value.encode())
        if (compiled_exported is not None and name == 'exported'
                and element.get(ANDROID + 'name') == MANAGE_ACTIVITY):
            attr += field(6, field(7, field(8, int(compiled_exported))))
        body += field(4, attr)
    for child in element:
        body += field(5, bundle_node(child, compiled_exported))
    return field(1, body)


APK_XMLTREE = '''N: android=http://schemas.android.com/apk/res/android
  E: manifest (line=2)
    A: package="com.korsakovgroup.atlas.debug" (Raw: "com.korsakovgroup.atlas.debug")
    E: application (line=10)
      A: android:manageSpaceActivity(0x01010004)="com.google.androidbrowserhelper.trusted.ManageDataLauncherActivity" (Raw: "com.google.androidbrowserhelper.trusted.ManageDataLauncherActivity")
      E: activity (line=20)
        A: android:name(0x01010003)="com.google.androidbrowserhelper.trusted.ManageDataLauncherActivity" (Raw: "com.google.androidbrowserhelper.trusted.ManageDataLauncherActivity")
        A: android:exported(0x01010010)=(type 0x12)0x0
        A: android:enabled(0x0101000e)=(type 0x12)0xffffffff
        A: android:excludeFromRecents(0x01010017)=(type 0x12)0xffffffff
        E: meta-data (line=24)
          A: android:name(0x01010003)="android.support.customtabs.trusted.MANAGE_SPACE_URL"
          A: android:value(0x01010024)=@0x7f0f0010
      E: activity (line=30)
        A: android:name(0x01010003)="com.korsakovgroup.atlas.LauncherActivity"
        E: meta-data (line=32)
          A: android:name(0x01010003)="android.support.customtabs.trusted.DEFAULT_URL"
          A: android:value(0x01010024)=@0x7f0f0010
'''


class LaunchManifestTests(unittest.TestCase):
    def setUp(self):
        self.root = ET.parse(MANIFEST).getroot()
        self.app = self.root.find('application')
        self.manage = next(x for x in self.app.findall('activity')
                           if x.get(ANDROID + 'name') == MANAGE_ACTIVITY)

    def test_corrected_source_manifest_passes(self):
        check_launch_components(self.root)

    def test_v020_missing_component_is_rejected(self):
        self.app.remove(self.manage)
        self.app.attrib.pop(ANDROID + 'manageSpaceActivity')
        with self.assertRaisesRegex(ValueError, 'requires exactly one declared'):
            check_launch_components(self.root)

    def test_class_in_application_attribute_alone_is_insufficient(self):
        self.app.remove(self.manage)
        with self.assertRaisesRegex(ValueError, 'requires exactly one declared'):
            check_launch_components(self.root)

    def test_missing_manage_space_attribute_is_rejected(self):
        self.app.attrib.pop(ANDROID + 'manageSpaceActivity')
        with self.assertRaisesRegex(ValueError, 'manageSpaceActivity'):
            check_launch_components(self.root)

    def test_manage_component_must_remain_private_enabled_and_transient(self):
        for attribute, invalid in (('exported', 'true'), ('enabled', 'false'),
                                   ('excludeFromRecents', 'false')):
            with self.subTest(attribute=attribute):
                original = self.manage.get(ANDROID + attribute)
                self.manage.set(ANDROID + attribute, invalid)
                with self.assertRaisesRegex(ValueError, attribute):
                    check_launch_components(self.root)
                self.manage.set(ANDROID + attribute, original)

    def test_duplicate_component_is_rejected(self):
        self.app.append(copy.deepcopy(self.manage))
        with self.assertRaisesRegex(ValueError, 'requires exactly one declared'):
            check_launch_components(self.root)

    def test_manage_space_cannot_point_at_another_origin(self):
        self.manage.find('meta-data').set(ANDROID + 'value', 'https://example.invalid/')
        with self.assertRaisesRegex(ValueError, 'must match'):
            check_launch_components(self.root)

    def test_missing_manage_url_is_rejected(self):
        self.manage.remove(self.manage.find('meta-data'))
        with self.assertRaisesRegex(ValueError, 'URL metadata'):
            check_launch_components(self.root)

    def test_actual_bundle_format_is_checked(self):
        check_launch_components(parse_bundle_manifest(bundle_node(self.root)))

    def test_bundle_missing_component_cannot_hide_behind_good_source(self):
        self.app.remove(self.manage)
        with self.assertRaisesRegex(ValueError, 'requires exactly one declared'):
            check_launch_components(parse_bundle_manifest(bundle_node(self.root)))

    def test_bundle_compiled_boolean_takes_precedence_over_raw_false(self):
        with self.assertRaisesRegex(ValueError, 'exported=false'):
            check_launch_components(parse_bundle_manifest(bundle_node(self.root, compiled_exported=True)))

    def test_truncated_bundle_manifest_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Truncated'):
            parse_bundle_manifest(bundle_node(self.root)[:-1])

    def test_compiled_apk_resource_ids_and_booleans_are_checked(self):
        check_launch_components(parse_apk_xmltree(APK_XMLTREE))

    def test_compiled_apk_missing_component_is_rejected(self):
        tree = parse_apk_xmltree(APK_XMLTREE)
        app = tree.find('application')
        app.remove(next(x for x in app.findall('activity')
                        if x.get(ANDROID + 'name') == MANAGE_ACTIVITY))
        with self.assertRaisesRegex(ValueError, 'requires exactly one declared'):
            check_launch_components(tree)

    def test_compiled_apk_exported_component_is_rejected(self):
        changed = APK_XMLTREE.replace('android:exported(0x01010010)=(type 0x12)0x0',
                                      'android:exported(0x01010010)=(type 0x12)0xffffffff')
        with self.assertRaisesRegex(ValueError, 'exported=false'):
            check_launch_components(parse_apk_xmltree(changed))

    def test_compiled_apk_different_url_resource_is_rejected(self):
        changed = APK_XMLTREE.replace('@0x7f0f0010', '@0x7f0f0020', 1)
        with self.assertRaisesRegex(ValueError, 'must match'):
            check_launch_components(parse_apk_xmltree(changed))


if __name__ == '__main__':
    unittest.main()
