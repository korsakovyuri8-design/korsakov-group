#!/usr/bin/env python3
"""Generate or check Digital Asset Links using real Play app-signing certificates."""
from __future__ import annotations
import argparse
import copy
import json
import pathlib
import re
import urllib.error
import urllib.request

RELATION = 'delegate_permission/common.handle_all_urls'
PRODUCTION_URL = 'https://atlas.korsakovgroup.com/.well-known/assetlinks.json'


def fingerprint(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError('Certificate fingerprints must be strings')
    normalized = value.strip().replace(':', '').upper()
    if not re.fullmatch(r'[0-9A-F]{64}', normalized) or len(set(normalized)) == 1:
        raise ValueError('Supply the actual 32-byte SHA-256 certificate fingerprint; placeholders are not accepted')
    return ':'.join(normalized[i:i + 2] for i in range(0, 64, 2))


def build_statement(application_id: str, fingerprints: list[str], existing: object = None) -> list:
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+', application_id):
        raise ValueError('application-id must be a valid dotted Android package name')
    if existing is None:
        existing = []
    if not isinstance(existing, list) or not all(isinstance(item, dict) for item in existing):
        raise ValueError('Existing assetlinks must be an array of statement objects')
    result = copy.deepcopy(existing)
    additions = list(dict.fromkeys(fingerprint(value) for value in fingerprints))
    if not additions:
        raise ValueError('At least one certificate is required')
    for statement in result:
        target = statement.get('target', {})
        if (isinstance(target, dict) and target.get('namespace') == 'android_app'
                and target.get('package_name') == application_id
                and RELATION in statement.get('relation', [])):
            old = target.get('sha256_cert_fingerprints', [])
            if not isinstance(old, list):
                raise ValueError('Existing fingerprints must be an array')
            target['sha256_cert_fingerprints'] = list(dict.fromkeys(
                [fingerprint(value) for value in old] + additions))
            return result
    result.append({'relation': [RELATION], 'target': {
        'namespace': 'android_app', 'package_name': application_id,
        'sha256_cert_fingerprints': additions,
    }})
    return result


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_live(application_id: str, fingerprints: list[str]) -> None:
    request = urllib.request.Request(PRODUCTION_URL, headers={'Accept': 'application/json'})
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=15) as response:
        if response.status != 200 or response.headers.get_content_type() != 'application/json':
            raise ValueError('Domain association must return 200 with application/json and no redirect')
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError('Domain association exceeds the 64KiB verification limit')
    statements = json.loads(raw)
    if not isinstance(statements, list):
        raise ValueError('Live association is not an array')
    expected = {fingerprint(value) for value in fingerprints}
    found = set()
    for statement in statements:
        if not isinstance(statement, dict):
            continue
        target = statement.get('target', {})
        if (isinstance(target, dict) and target.get('namespace') == 'android_app'
                and target.get('package_name') == application_id
                and RELATION in statement.get('relation', [])):
            found.update(fingerprint(value) for value in target.get('sha256_cert_fingerprints', []))
    if not expected.issubset(found):
        raise ValueError('Live association does not include the expected Play app-signing certificate(s)')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sha256', required=True, action='append', help='Real Play app-signing certificate SHA-256; repeat for legitimate certificate rotation')
    parser.add_argument('--application-id', default='com.korsakovgroup.atlas')
    parser.add_argument('--merge', type=pathlib.Path, help='Existing reviewed JSON; other associations are preserved')
    parser.add_argument('--check-live', action='store_true', help='Read-only HTTPS check of the Atlas production domain')
    args = parser.parse_args()
    try:
        existing = json.loads(args.merge.read_text()) if args.merge else None
        result = build_statement(args.application_id, args.sha256, existing)
        if args.check_live:
            check_live(args.application_id, args.sha256)
            print('Published association matches the expected Play app-signing certificate(s).')
        else:
            print(json.dumps(result, indent=2))
    except (ValueError, OSError, TypeError, urllib.error.URLError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
