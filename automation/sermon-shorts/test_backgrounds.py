"""Cached catalog integrity without network access or optional dependencies."""
import hashlib
import json
import unittest

from ending_slide import BACKGROUND_PATHS, normalize_background


class BackgroundCatalogTests(unittest.TestCase):
    def test_catalog_metadata_and_jpeg_integrity(self):
        root = BACKGROUND_PATHS['sky'].parent
        records = json.loads((root / 'metadata.json').read_text())
        self.assertEqual({record['id'] for record in records}, set(BACKGROUND_PATHS))
        self.assertEqual(len(records), len(BACKGROUND_PATHS))
        for record in records:
            with self.subTest(background=record['id']):
                path = BACKGROUND_PATHS[record['id']]
                data = path.read_bytes()
                self.assertEqual(path.name, record['file'])
                self.assertTrue(data.startswith(b'\xff\xd8\xff'))
                self.assertTrue(data.endswith(b'\xff\xd9'))
                self.assertEqual(len(data), record['bytes'])
                self.assertLess(len(data), 1024 * 1024)
                self.assertEqual(hashlib.sha256(data).hexdigest(), record['sha256'])
                self.assertEqual(record['license'], 'CC0-1.0')
                self.assertTrue(record['author'])
                self.assertTrue(record['sourcePage'].startswith(
                    'https://commons.wikimedia.org/wiki/File:'))
                self.assertTrue(record['licenseUrl'].startswith('https://'))
                self.assertEqual(normalize_background({'backgroundId': record['id']}),
                                 record['id'])


if __name__ == '__main__':
    unittest.main()
