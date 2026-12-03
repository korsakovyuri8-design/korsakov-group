#!/usr/bin/env python3
"""Inspect a freshly compiled native APK/AAB, not a relabeled TWA bundle.

Actual APK and AAB manifests and DEX class definitions must agree with the native
architecture. This script cannot attest a phone launch or infer build provenance
from ZIP metadata; successful Gradle/Android tests remain separately required.
"""
import argparse
import hashlib
import json
import pathlib
import re
import ssl
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

from check_project import (ANDROID, MAIN_ACTIVITY, PACKAGE, ROOT, VERSION_CODE,
                           VERSION_NAME, MIN_SDK, TARGET_SDK, check_native_manifest,
                           check_project, require)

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



def inspect_dex(data):
    """Read real DEX class_def, superclass, method and type references."""
    require(len(data) >= 112 and data[:8] in
            (b'dex\n035\0', b'dex\n037\0', b'dex\n038\0', b'dex\n039\0', b'dex\n040\0'),
            'Unsupported or invalid DEX header')
    u32 = lambda offset: struct.unpack_from('<I', data, offset)[0]
    u16 = lambda offset: struct.unpack_from('<H', data, offset)[0]
    require(u32(32) == len(data) and u32(36) == 112 and u32(40) == 0x12345678,
            'Invalid DEX size/header/endianness')
    require(hashlib.sha1(data[32:]).digest() == data[12:32], 'DEX content signature mismatch')

    def table(count_at, offset_at, width):
        count, offset = u32(count_at), u32(offset_at)
        require(count <= 1_000_000 and offset + count * width <= len(data), 'DEX table out of bounds')
        return count, offset

    def uleb(offset):
        value = 0
        for shift in range(0, 35, 7):
            require(offset < len(data), 'Truncated DEX ULEB128')
            byte = data[offset]
            offset += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value, offset
        raise ValueError('Invalid DEX ULEB128')

    count, offset = table(0x38, 0x3c, 4)
    strings = []
    for index in range(count):
        start = u32(offset + 4 * index)
        _, start = uleb(start)
        end = data.index(0, start)
        # Class names are ASCII. Other MUTF8 strings are not used as content.
        strings.append(data[start:end].decode('utf-8', errors='replace'))
    count, offset = table(0x40, 0x44, 4)
    types = [strings[u32(offset + 4 * index)] for index in range(count)]
    count, offset = table(0x48, 0x4c, 12)
    protos = []
    for index in range(count):
        at = offset + index * 12
        result = types[u32(at + 4)]
        params_at = u32(at + 8)
        parameters = []
        if params_at:
            require(params_at + 4 <= len(data), 'DEX parameters out of bounds')
            size = u32(params_at)
            require(params_at + 4 + size * 2 <= len(data), 'DEX parameters out of bounds')
            parameters = [types[u16(params_at + 4 + 2 * i)] for i in range(size)]
        protos.append('(' + ''.join(parameters) + ')' + result)
    count, offset = table(0x58, 0x5c, 8)
    methods = []
    for index in range(count):
        at = offset + 8 * index
        methods.append((types[u16(at)], strings[u32(at + 4)], protos[u16(at + 2)]))
    count, offset = table(0x60, 0x64, 32)
    classes = {}
    implemented_methods = set()
    for index in range(count):
        at = offset + index * 32
        descriptor = types[u32(at)]
        parent_index = u32(at + 8)
        require(descriptor not in classes, 'Duplicate DEX class definition')
        classes[descriptor] = None if parent_index == 0xffffffff else types[parent_index]
        pos = u32(at + 24)
        if not pos:
            continue
        counts = []
        for _ in range(4):
            n, pos = uleb(pos)
            counts.append(n)
        for _ in range(counts[0] + counts[1]):
            _, pos = uleb(pos)
            _, pos = uleb(pos)
        for method_count in counts[2:]:
            method_index = 0
            for _ in range(method_count):
                delta, pos = uleb(pos)
                method_index += delta
                _, pos = uleb(pos)  # access flags
                code_offset, pos = uleb(pos)
                require(method_index < len(methods), 'DEX method out of bounds')
                if code_offset:
                    require(code_offset + 16 <= len(data) and
                            code_offset + 16 + u32(code_offset + 12) * 2 <= len(data),
                            'DEX method code out of bounds')
                    implemented_methods.add(methods[method_index])
    return {'classes': classes, 'types': set(types), 'implemented_methods': implemented_methods,
            'method_references': set(methods)}


def check_native_dex_facts(facts):
    main = 'L' + MAIN_ACTIVITY.replace('.', '/') + ';'
    require(main in facts['classes'], 'Compiled DEX must define native MainActivity; manifest-only relabeling is rejected')
    require(facts['classes'][main] == 'Landroid/app/Activity;', 'Compiled MainActivity must extend android.app.Activity')
    require((main, 'onCreate', '(Landroid/os/Bundle;)V') in facts['implemented_methods'],
            'Compiled MainActivity must implement onCreate(Bundle)')
    forbidden = sorted(t for t in facts['types']
                       if t.startswith(('Lcom/google/androidbrowserhelper/', 'Landroidx/browser/')) or
                       t in ('Landroid/webkit/WebView;', 'Landroid/webkit/WebViewClient;',
                             'Landroid/webkit/WebChromeClient;'))
    require(not forbidden, 'Browser UI still exists in native DEX: ' + ', '.join(forbidden[:5]))
    require(any(name == 'setContentView' for _, name, _ in facts['method_references']),
            'Compiled native app must attach content through setContentView')


def inspect_native_dex_members(members):
    facts = {'classes': {}, 'types': set(), 'implemented_methods': set(), 'method_references': set()}
    dex_names = sorted(name for name in members if re.fullmatch(r'(?:base/dex/)?classes\d*\.dex', name))
    require(dex_names, 'Missing compiled DEX')
    for name in dex_names:
        part = inspect_dex(members[name])
        require(not (facts['classes'].keys() & part['classes'].keys()), 'Class defined in multiple DEX files')
        facts['classes'].update(part['classes'])
        for kind in ('types', 'implemented_methods', 'method_references'):
            facts[kind].update(part[kind])
    check_native_dex_facts(facts)
    return {'dex_files': dex_names, 'defined_classes': len(facts['classes']),
            'main_activity_superclass': 'android.app.Activity', 'browser_types_present': False,
            'dex_sha256': {name: hashlib.sha256(members[name]).hexdigest() for name in dex_names}}


def command(*parts):
    return subprocess.check_output([str(part) for part in parts], text=True, stderr=subprocess.STDOUT)


def verify(args):
    source_result = check_project(ROOT)
    apk = ROOT / 'app/build/outputs/apk/debug/app-debug.apk'
    aab = ROOT / 'app/build/outputs/bundle/release/app-release.aab'
    for path in (apk, aab):
        require(path.is_file(), 'Missing freshly compiled native artifact: ' + str(path))
    require((args.build_tools / 'aapt').is_file() and (args.build_tools / 'apksigner').is_file(),
            'Android Build Tools aapt/apksigner are required; no Android verification was performed')
    expected_upload_cert = None
    if args.expect_release_signature == 'upload':
        expected_upload_cert = (args.upload_cert_sha256 or '').replace(':', '').strip().upper()
        require(re.fullmatch(r'[0-9A-F]{64}', expected_upload_cert),
                'Signed verification requires the expected upload certificate SHA-256')
    else:
        require(not args.upload_cert_sha256, 'Upload certificate is only applicable to a signed bundle')
    artifacts = []
    dex_checks = {}
    for path in (apk, aab):
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            require(len(names) == len(set(names)), 'Duplicate ZIP entry')
            require(archive.testzip() is None, 'Corrupt artifact ZIP')
            require(not any(name.endswith('.so') for name in names), 'Review added NDK/native libraries')
            members = {name: archive.read(name) for name in names}
            dex_checks[path.name] = inspect_native_dex_members(members)
            if path == aab:
                require('BundleConfig.pb' in members and 'base/manifest/AndroidManifest.xml' in members,
                        'Not an Android App Bundle')
                signed = any(re.match(r'^META-INF/.*\.(RSA|DSA|EC)$', name, re.I) for name in names)
                require(signed == (args.expect_release_signature == 'upload'), 'Unexpected AAB signing state')
                check_native_manifest(parse_bundle_manifest(members['base/manifest/AndroidManifest.xml']),
                                      compiled=True, debug=False)
        artifacts.append({'file': str(path.relative_to(ROOT)), 'bytes': path.stat().st_size,
                          'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
    apk_xmltree = command(args.build_tools / 'aapt', 'dump', 'xmltree', apk, 'AndroidManifest.xml')
    check_native_manifest(parse_apk_xmltree(apk_xmltree), compiled=True, debug=True)
    badging = command(args.build_tools / 'aapt', 'dump', 'badging', apk)
    require("launchable-activity: name='" + MAIN_ACTIVITY + "'" in badging, 'APK launch entry is not MainActivity')
    signature = command(args.build_tools / 'apksigner', 'verify', '--verbose', '--print-certs', apk)
    release_manifests = []
    for path in (ROOT / 'app/build/intermediates').rglob('AndroidManifest.xml'):
        if 'release' not in path.parts:
            continue
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, UnicodeDecodeError):
            continue
        if root.get('package') != PACKAGE:
            continue
        check_native_manifest(root, compiled=True, debug=False)
        release_manifests.append(str(path.relative_to(ROOT)))
    require(release_manifests, 'Missing merged release manifest from native build')
    upload_certificate_sha256 = None
    jar_verification = None
    if args.expect_release_signature == 'upload':
        jar_verification = command('jarsigner', '-J-Duser.language=en', '-J-Duser.country=US',
                                   '-verify', '-verbose', '-certs', aab)
        require('jar verified.' in jar_verification.lower() and
                'unsigned entries' not in jar_verification.lower(), 'AAB signature verification failed')
        certs = command('keytool', '-printcert', '-rfc', '-jarfile', aab)
        certificates = re.findall(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----', certs, re.S)
        require(certificates, 'Missing AAB signer certificate')
        upload_certificate_sha256 = hashlib.sha256(ssl.PEM_cert_to_DER_cert(certificates[0])).hexdigest().upper()
        require(upload_certificate_sha256 == expected_upload_cert, 'Unexpected AAB upload signer')
    report = {
        'architecture': 'native Android Activity and platform views; no TWA/WebView',
        'application_id': PACKAGE, 'debug_application_id': PACKAGE + '.debug',
        'version_code': VERSION_CODE, 'version_name': VERSION_NAME, 'min_sdk': MIN_SDK, 'target_sdk': TARGET_SDK,
        'release_signed': args.expect_release_signature == 'upload',
        'upload_certificate_sha256': upload_certificate_sha256,
        'main_activity': MAIN_ACTIVITY, 'source_checks': source_result,
        'compiled_manifest_checks': ['actual debug APK', 'actual release AAB', 'release intermediates'],
        'compiled_dex_checks': dex_checks, 'release_manifests': release_manifests, 'artifacts': artifacts,
        'device_smoke_test': 'not performed by this script',
        'build_provenance': 'Require the matching Gradle build log; static artifact inspection is not a build attestation',
    }
    output = ROOT / 'app/build/reports/atlas'
    output.mkdir(parents=True, exist_ok=True)
    (output / 'debug-manifest.txt').write_text(apk_xmltree)
    (output / 'debug-badging.txt').write_text(badging)
    (output / 'debug-certificate.txt').write_text(signature)
    if jar_verification:
        (output / 'release-signature.txt').write_text(jar_verification)
    (output / 'verification.json').write_text(json.dumps(report, indent=2) + '\n')
    (output / 'SHA256SUMS').write_text(''.join(x['sha256'] + '  ' + pathlib.Path(x['file']).name + '\n'
                                                for x in artifacts))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-tools', required=True, type=pathlib.Path)
    parser.add_argument('--expect-release-signature', choices=['unsigned', 'upload'], default='unsigned')
    parser.add_argument('--upload-cert-sha256')
    args = parser.parse_args()
    try:
        result = verify(args)
    except (ValueError, OSError, ET.ParseError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        parser.exit(1, str(error) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
