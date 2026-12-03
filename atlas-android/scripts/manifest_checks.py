#!/usr/bin/env python3
"""Validate ABH startup components in source, compiled APK dumps and AABs.

The AAB reader implements only aapt2's XmlNode/XmlElement/XmlAttribute and Item
fields needed here, using the public Resources.proto schema. No protobuf runtime
or bundletool download is needed. Compiled values take precedence over raw text.
This checks the actual bundle manifest; Gradle intermediates may be stale.
"""
import argparse
import json
import pathlib
import re
import xml.etree.ElementTree as ET
import zipfile

ANDROID = '{http://schemas.android.com/apk/res/android}'
MANAGE_ACTIVITY = 'com.google.androidbrowserhelper.trusted.ManageDataLauncherActivity'
LAUNCHER_ACTIVITY = 'com.korsakovgroup.atlas.LauncherActivity'
MANAGE_URL = 'android.support.customtabs.trusted.MANAGE_SPACE_URL'
DEFAULT_URL = 'android.support.customtabs.trusted.DEFAULT_URL'


def check_launch_components(root):
    """Reject the missing-component crash and unsafe replacements for its fix."""
    app = root.find('application')
    if app is None:
        raise ValueError('Missing application')
    activities = app.findall('activity')
    manage = [x for x in activities if x.get(ANDROID + 'name') == MANAGE_ACTIVITY]
    if len(manage) != 1:
        raise ValueError('ABH startup requires exactly one declared ' + MANAGE_ACTIVITY)
    if app.get(ANDROID + 'manageSpaceActivity') != MANAGE_ACTIVITY:
        raise ValueError('Application must use the declared ABH manageSpaceActivity')
    for attr, expected in (('exported', 'false'), ('enabled', 'true'),
                           ('excludeFromRecents', 'true')):
        if manage[0].get(ANDROID + attr) != expected:
            raise ValueError('ManageDataLauncherActivity must set ' + attr + '=' + expected)
    launchers = [x for x in activities
                 if x.get(ANDROID + 'name') in ('.LauncherActivity', LAUNCHER_ACTIVITY)]
    if len(launchers) != 1:
        raise ValueError('Expected exactly one Atlas launcher')

    def metadata_value(activity, name):
        items = [x for x in activity.findall('meta-data') if x.get(ANDROID + 'name') == name]
        if len(items) != 1 or not items[0].get(ANDROID + 'value'):
            raise ValueError('Missing or duplicate URL metadata: ' + name)
        return items[0].get(ANDROID + 'value')

    if metadata_value(manage[0], MANAGE_URL) != metadata_value(launchers[0], DEFAULT_URL):
        raise ValueError('Manage-space URL must match the Atlas launch URL')


def _varint(data, offset):
    value = 0
    for shift in range(0, 70, 7):
        if offset >= len(data):
            raise ValueError('Truncated protobuf varint')
        byte = data[offset]
        offset += 1
        value |= (byte & 0x7f) << shift
        if byte < 0x80:
            return value, offset
    raise ValueError('Oversized protobuf varint')


def _fields(data):
    result = {}
    offset = 0
    while offset < len(data):
        tag, offset = _varint(data, offset)
        field, wire = tag >> 3, tag & 7
        if field == 0:
            raise ValueError('Invalid protobuf field')
        if wire == 0:
            value, offset = _varint(data, offset)
        else:
            if wire == 2:
                length, offset = _varint(data, offset)
            elif wire in (1, 5):
                length = 8 if wire == 1 else 4
            else:
                raise ValueError('Unsupported protobuf wire type')
            if offset + length > len(data):
                raise ValueError('Truncated protobuf field')
            value = data[offset:offset + length]
            offset += length
        result.setdefault(field, []).append(value)
    return result


def _text(fields, number, default=''):
    values = fields.get(number)
    return values[-1].decode('utf-8') if values else default


def _compiled_value(data):
    item = _fields(data)
    if 1 in item:  # Reference; prefer the actual ID over the optional source name.
        ref = _fields(item[1][-1])
        prefix = '?' if ref.get(1, [0])[-1] else '@'
        if 2 in ref:
            return prefix + '0x%08x' % ref[2][-1]
        return prefix + _text(ref, 3)
    for kind in (2, 3, 4):  # String, RawString, StyledString.
        if kind in item:
            return _text(_fields(item[kind][-1]), 1)
    if 7 in item:
        primitive = _fields(item[7][-1])
        if 8 in primitive:
            return 'true' if primitive[8][-1] else 'false'
        for kind in (6, 7):
            if kind in primitive:
                return str(primitive[kind][-1])
    return '<unsupported compiled value>'


def parse_bundle_manifest(data):
    if len(data) > 2 * 1024 * 1024:
        raise ValueError('Unexpectedly large bundle manifest')

    def node(encoded, depth=0):
        if depth > 64:
            raise ValueError('Bundle manifest nesting limit exceeded')
        wrapper = _fields(encoded)
        if 1 not in wrapper:  # Text nodes do not affect the manifest contract.
            return None
        if len(wrapper[1]) != 1:
            raise ValueError('Duplicate protobuf XML element')
        element = _fields(wrapper[1][0])
        name = _text(element, 3)
        if not name:
            raise ValueError('Missing protobuf XML element name')
        result = ET.Element(name)
        for encoded_attr in element.get(4, []):
            attr = _fields(encoded_attr)
            namespace = _text(attr, 1)
            key = ('{' + namespace + '}' if namespace else '') + _text(attr, 2)
            if key in result.attrib:
                raise ValueError('Duplicate protobuf XML attribute')
            value = (_compiled_value(attr[6][-1]) if 6 in attr else _text(attr, 3))
            result.set(key, value)
        for child in element.get(5, []):
            parsed = node(child, depth + 1)
            if parsed is not None:
                result.append(parsed)
        return result

    root = node(data)
    if root is None or root.tag != 'manifest':
        raise ValueError('Not an Android bundle manifest')
    return root


def parse_apk_xmltree(text):
    """Read `aapt dump xmltree APK AndroidManifest.xml`, preserving typed values."""
    root = None
    stack = []
    for line in text.splitlines():
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()
        element = re.fullmatch(r'E: ([\w.-]+)(?: \(line=\d+\))?', stripped)
        if element:
            current = ET.Element(element[1])
            while stack and stack[-1][0] >= indent:
                stack.pop()
            if stack:
                stack[-1][1].append(current)
            elif root is None:
                root = current
            else:
                raise ValueError('Multiple roots in APK XML dump')
            stack.append((indent, current))
            continue
        attribute = re.fullmatch(r'A: ([\w:.-]+)(?:\(0x[0-9a-fA-F]+\))?=(.*)', stripped)
        if not attribute:
            continue
        if not stack:
            raise ValueError('APK attribute without element')
        name, raw = attribute.groups()
        if name.startswith('android:'):
            name = ANDROID + name[len('android:'):]
        if name in stack[-1][1].attrib:
            raise ValueError('Duplicate APK XML attribute')
        if raw.startswith('"'):
            value, _ = json.JSONDecoder().raw_decode(raw)
        elif raw.startswith('@') or raw.startswith('?'):
            value = raw.split()[0]
        else:
            typed = re.match(r'\(type 0x([0-9a-fA-F]+)\)0x([0-9a-fA-F]+)', raw)
            if typed:
                kind, number = (int(x, 16) for x in typed.groups())
                value = ('true' if number else 'false') if kind == 0x12 else str(number)
            else:
                value = raw.split(' (Raw:', 1)[0]
        stack[-1][1].set(name, value)
    if root is None or root.tag != 'manifest':
        raise ValueError('Not an APK manifest XML dump')
    return root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--source', type=pathlib.Path)
    source.add_argument('--aab', type=pathlib.Path)
    source.add_argument('--apk-xmltree', type=pathlib.Path)
    args = parser.parse_args()
    try:
        if args.aab:
            with zipfile.ZipFile(args.aab) as archive:
                root = parse_bundle_manifest(archive.read('base/manifest/AndroidManifest.xml'))
        elif args.apk_xmltree:
            root = parse_apk_xmltree(args.apk_xmltree.read_text())
        else:
            root = ET.parse(args.source).getroot()
        check_launch_components(root)
    except (ValueError, KeyError, ET.ParseError, zipfile.BadZipFile) as error:
        parser.exit(1, str(error) + '\n')
    print('ABH launch component contract passed')


if __name__ == '__main__':
    main()
