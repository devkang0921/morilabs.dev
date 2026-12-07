import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from migrate_media import migrate
import music_catalog
from collect_music import collect_one


class PrivateMediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def test_migration_preserves_bytes_and_quarantines_old_music(self):
        source, destination = self.root / 'source', self.root / 'external'
        for path, data in ((source/'assets/backgrounds/sky.jpg', b'photo'),
                           (source/'assets/music/old.mp3', b'CC-BY quarantined'),
                           (source/'media-staging/music/new.ogg', b'CC0 active')):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        with patch('migrate_media.WORKSPACE', source), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(migrate(destination), 3)
            self.assertFalse(destination.exists())
            self.assertEqual(migrate(destination, apply=True), 3)
            self.assertEqual(migrate(destination, apply=True), 0)
        self.assertEqual((destination/'backgrounds/sky.jpg').read_bytes(), b'photo')
        self.assertEqual((destination/'quarantine/cc-by-incompetech/old.mp3').read_bytes(), b'CC-BY quarantined')
        self.assertEqual((destination/'music/new.ogg').read_bytes(), b'CC0 active')
        self.assertFalse((source/'assets/backgrounds').exists())

    def test_migration_refuses_htdocs_symlinks_and_conflicts(self):
        source, destination = self.root / 'source', self.root / 'external'
        directory = source / 'assets/backgrounds'
        directory.mkdir(parents=True)
        original = directory/'sky.jpg'
        original.write_bytes(b'preserve')
        with patch('migrate_media.WORKSPACE', source):
            with self.assertRaises(ValueError):
                migrate(self.root/'htdocs/media', apply=True)
            destination.mkdir()
            (destination/'backgrounds').mkdir()
            (destination/'backgrounds/sky.jpg').write_bytes(b'conflict')
            with self.assertRaises(ValueError):
                migrate(destination, apply=True)
            self.assertEqual(original.read_bytes(), b'preserve')
            (directory/'evil.jpg').symlink_to(original)
            with self.assertRaises(ValueError):
                migrate(self.root/'safe', apply=True)

    def test_cc_by_never_enters_active_catalog_and_evidence_is_required(self):
        root = self.root / 'music'
        root.mkdir()
        identity = 'cc0-safe-piano'
        data, evidence = b'ID3test-audio', b'CC0 source declaration'
        (root/(identity+'.mp3')).write_bytes(data)
        (root/(identity+'.license.html')).write_bytes(evidence)
        valid = {'id': identity, 'label': 'Safe piano', 'file': identity+'.mp3',
                 'license': 'CC0-1.0', 'licenseUrl': 'https://creativecommons.org/publicdomain/zero/1.0/',
                 'attributionRequired': False, 'sha256': hashlib.sha256(data).hexdigest(),
                 'licenseEvidence': identity+'.license.html',
                 'licenseEvidenceSha256': hashlib.sha256(evidence).hexdigest()}
        for row, expected in ((valid, True), (dict(valid, license='CC-BY-4.0'), False),
                              (dict(valid, attributionRequired=True), False),
                              (dict(valid, licenseEvidenceSha256='bad'), False),
                              (dict(valid, file='../private.mp3'), False)):
            (root/'metadata.json').write_text(json.dumps({'tracks': [row]}))
            with patch('music_catalog.ROOT', root), patch('music_catalog._CACHE', None):
                self.assertEqual(identity in music_catalog.tracks(), expected)

    def test_collector_rejects_loud_theme_and_missing_cc0(self):
        with self.assertRaisesRegex(ValueError, 'title'):
            collect_one(self.root, {'slug': 'heavy-piano', 'label': 'Heavy piano'})
        page = (b'field-name-field-art-licenses <span>CC-BY</span>'
                b'field-name-collect field-name-field-art-files')
        with patch('collect_music.fetch', return_value=page):
            with self.assertRaisesRegex(ValueError, 'CC0'):
                collect_one(self.root, {'slug': 'calm-piano', 'label': 'Calm piano'})


if __name__ == '__main__':
    unittest.main()
