#!/usr/bin/env python3
"""Release-tool regression checks; certificates below are synthetic test values."""
import copy
import hashlib
import unittest

import assetlinks


class AssetLinksTests(unittest.TestCase):
    def setUp(self):
        self.first = hashlib.sha256(b'synthetic old certificate').hexdigest()
        self.second = hashlib.sha256(b'synthetic new certificate').hexdigest()

    def test_merge_keeps_other_apps_and_existing_certificate(self):
        existing = assetlinks.build_statement('com.example.other', [self.first])
        existing = assetlinks.build_statement('com.korsakovgroup.atlas', [self.first], existing)
        original = copy.deepcopy(existing)
        merged = assetlinks.build_statement('com.korsakovgroup.atlas', [self.second], existing)
        self.assertEqual(existing, original)
        self.assertEqual(merged[0], original[0])
        self.assertEqual(merged[1]['target']['sha256_cert_fingerprints'],
                         [assetlinks.fingerprint(self.first), assetlinks.fingerprint(self.second)])

    def test_repeated_merge_is_idempotent(self):
        first = assetlinks.build_statement('com.korsakovgroup.atlas', [self.first])
        self.assertEqual(first, assetlinks.build_statement('com.korsakovgroup.atlas', [self.first], first))

    def test_placeholder_is_rejected(self):
        for bad in ('', '00' * 32, 'YOUR_SHA256', 'ff' * 31):
            with self.assertRaises(ValueError):
                assetlinks.build_statement('com.korsakovgroup.atlas', [bad])

    def test_invalid_existing_structure_is_rejected(self):
        with self.assertRaises(ValueError):
            assetlinks.build_statement('com.korsakovgroup.atlas', [self.first], {'target': 'not-an-array'})

    def test_other_relation_is_preserved(self):
        unrelated = [{'relation': ['other/relation'], 'target': {
            'namespace': 'android_app', 'package_name': 'com.korsakovgroup.atlas',
            'sha256_cert_fingerprints': [self.first]}}]
        result = assetlinks.build_statement('com.korsakovgroup.atlas', [self.second], unrelated)
        self.assertEqual(result[0], unrelated[0])
        self.assertEqual(len(result), 2)


if __name__ == '__main__':
    unittest.main()
