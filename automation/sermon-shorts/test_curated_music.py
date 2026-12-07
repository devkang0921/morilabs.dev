import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import curated_music as c
from collect_music import atomic


class CreatorShortlistTests(unittest.TestCase):
    def test_license_and_fixed_shortlist(self):
        records = [dict(title='On A Breeze', url_slug='on-a-breeze', lictype='CC0'),
                   dict(title='Wrong license', url_slug='winter-rain', lictype='CC-BY'),
                   dict(title='Not selected', url_slug='random', lictype='CC0')]
        self.assertEqual(list(c.records_from_script(json.dumps(records))), ['on-a-breeze'])

    def test_discovery_import_and_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = b'{"title":"On A Breeze","url_slug":"on-a-breeze","lictype":"CC0"}'
            def fetch(url):
                if url == c.PAGE:
                    return b'<script src="/_next/static/chunks/app/music/page-abc123.js"></script>'
                if url.endswith('.js'):
                    return script
                self.assertEqual(url, c.AUDIO + 'on-a-breeze-master.mp3')
                return b'ID3' + b'0' * 100001
            from unittest.mock import patch
            import collect_music
            with patch('curated_music.fetch_creator', side_effect=fetch):
                sources = collect_music.discover(root)
                row = collect_music.collect_one(root, sources[0])
            self.assertEqual(row['id'], 'cc0-jb-on-a-breeze')
            self.assertFalse(row['attributionRequired'])
            self.assertEqual(hashlib.sha256((root / row['licenseEvidence']).read_bytes()).hexdigest(),
                             row['licenseEvidenceSha256'])
            self.assertEqual(hashlib.sha256((root / row['file']).read_bytes()).hexdigest(), row['sha256'])
            import music_catalog
            atomic(root / 'metadata.json', {'tracks': [row]})
            with patch.object(music_catalog, 'ROOT', root), patch.object(music_catalog, '_CACHE', None):
                self.assertIn(row['id'], music_catalog.tracks())
            sources[0]['creatorRecord']['lictype'] = 'CC-BY'
            with self.assertRaises(ValueError):
                c.collect_one(root, sources[0], fetch, atomic)

    def test_missing_metadata_and_foreign_script_fail_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            for page in [b'', b'<script src="https://foreign.invalid/page-abc.js"></script>']:
                with self.assertRaises(OSError):
                    c.discover(Path(folder), lambda url: page)


if __name__ == '__main__':
    unittest.main()
