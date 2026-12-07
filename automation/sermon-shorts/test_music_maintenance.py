import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import music_maintenance as m


class MusicMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.music = self.root / 'music'
        self.music.mkdir()
        self.refs = self.root / 'refs'
        self.refs.mkdir()
        self.audio = self.music / 'cc0-sample.mp3'
        self.audio.write_bytes(b'fixture-audio')
        self.track = {'id': 'cc0-sample', 'file': self.audio.name,
                      'sha256': hashlib.sha256(self.audio.read_bytes()).hexdigest()}
        m.write(self.music / 'metadata.json', {'tracks': [self.track]})
        m.write(self.music / 'decode-report.json', {'verified': {'cc0-sample': {}}})
        self.published = []

    def delete(self):
        m.delete_track('cc0-sample', self.music, (self.refs,),
                       lambda: self.published.append(True))

    def test_unused_deletes_actual_file_and_catalog_idempotently(self):
        self.delete()
        self.assertFalse(self.audio.exists())
        self.assertEqual(m.read(self.music / 'metadata.json')['tracks'], [])
        self.assertEqual(self.published, [True])
        self.delete()

    def test_interrupted_withdrawal_retries_physical_delete(self):
        journal = self.root / 'deletion.json'
        with self.assertRaises(RuntimeError):
            m.delete_track('cc0-sample', self.music, (self.refs,),
                           lambda: (_ for _ in ()).throw(RuntimeError('interrupted')),
                           journal=journal)
        self.assertTrue(self.audio.exists())
        self.assertEqual(m.read(self.music / 'metadata.json')['tracks'], [])
        m.delete_track('cc0-sample', self.music, (self.refs,), lambda: None, journal=journal)
        self.assertFalse(self.audio.exists())

    def test_immutable_output_and_new_draft_block_deletion(self):
        for record in ({'design': {'musicId': 'cc0-sample'}},
                       {'history': [{'settings': {'musicId': 'cc0-sample'}}]}):
            m.write(self.refs / 'snapshot.json', record)
            with self.assertRaises(m.MaintenanceError):
                self.delete()
            self.assertTrue(self.audio.is_file())
            self.assertFalse(self.published)

    def test_malformed_missing_symlink_hash_fail_closed(self):
        (self.refs / 'bad.json').write_text('{')
        with self.assertRaises(ValueError):
            self.delete()
        (self.refs / 'bad.json').unlink()
        (self.refs / 'linked').symlink_to(self.music, target_is_directory=True)
        with self.assertRaises(m.MaintenanceError):
            self.delete()
        (self.refs / 'linked').unlink()
        self.audio.write_bytes(b'changed')
        with self.assertRaises(m.MaintenanceError):
            self.delete()
        self.assertTrue(self.audio.exists())

    def test_pending_ai_protects_catalog_and_render_directory_lock(self):
        path = self.refs / 'ai-design' / 'revision'
        path.mkdir(parents=True)
        m.write(path / 'status.json', {'status': 'processing'})
        with self.assertRaises(m.MaintenanceError):
            self.delete()
        with m.lock(self.refs):
            with self.assertRaises(BlockingIOError):
                with m.lock(self.refs):
                    self.fail('render queue lock bypass')

    def test_collection_has_fixed_provider_limit_and_only_verified_new_entries(self):
        operation = self.root / 'operation'
        operation.mkdir()
        m.write(operation / 'collection.json', {'ids': ['cc0-sample']})
        new = {'id': 'cc0-new', 'file': 'cc0-new.mp3', 'licenseEvidence': 'cc0-new.license.html',
               'license': 'CC0-1.0', 'attributionRequired': False,
               'licenseUrl': 'https://creativecommons.org/publicdomain/zero/1.0/',
               'sha256': hashlib.sha256(b'new-audio').hexdigest(),
               'licenseEvidenceSha256': hashlib.sha256(b'CC0 fixture').hexdigest()}

        def collect(destination, target, batch, progress=None):
            self.assertEqual((target, batch), (4, 3))
            (destination / new['file']).write_bytes(b'new-audio')
            (destination / new['licenseEvidence']).write_text('CC0 fixture')
            m.write(destination / 'metadata.json', {'tracks': [self.track, new]})
            if progress:
                progress({'phase': 'collecting', 'attempted': 1, 'added': 1, 'addedIds': ['cc0-new']})
            return {'attempted': 1, 'added': 1, 'addedIds': ['cc0-new']}

        def verify(destination):
            m.write(destination / 'decode-report.json', {'verified': {'cc0-new': {
                'durationSeconds': 20, 'fileSha256': new['sha256'], 'loudnessDb': -20.5}}})

        with patch('collect_music.collect', side_effect=collect), patch('verify_music.verify', side_effect=verify):
            m.collect_tracks(self.music, operation, lambda: self.published.append(True))
        self.assertEqual(len(m.read(self.music / 'metadata.json')['tracks']), 2)
        self.assertTrue((self.music / new['file']).is_file())
        self.assertEqual(self.published, [True])


if __name__ == '__main__':
    unittest.main()
