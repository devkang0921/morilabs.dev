"""No-network finite collection, deletion-reference and cross-worker cache tests."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import collect_music
import music_catalog
import music_maintenance as maintenance
import test_music_processing as fixtures


class CollectorProgressTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_zero_additions_are_explicit_and_transport_failures_can_retry(self):
        sources = [{'slug': 'quiet-piano', 'label': 'Quiet Piano'},
                   {'slug': 'soft-piano', 'label': 'Soft Piano'}]
        progress = []
        def collect(root, source):
            if source['slug'] == 'quiet-piano':
                raise OSError('temporary network outage')
            raise ValueError('Not individually licensed CC0')
        with patch('collect_music.discover', return_value=sources), \
                patch('collect_music.collect_one', side_effect=collect):
            result = collect_music.collect(self.root, target=3, batch=3, progress=progress.append)
            self.assertEqual((result['state'], result['added'], result['attempted']), ('no-additions', 0, 2))
            self.assertEqual(result['addedIds'], [])
            self.assertEqual(result['failed'], 2)
            self.assertEqual(progress[-1]['attempted'], 2)
            rejected = json.loads((self.root / 'rejected.json').read_text())
            self.assertNotIn('quiet-piano', rejected)
            self.assertIn('soft-piano', rejected)
            second = collect_music.collect(self.root, target=3, batch=3)
            self.assertEqual(second['attempted'], 1)

    def test_legacy_network_exclusion_is_not_permanent(self):
        (self.root / 'rejected.json').write_text(json.dumps({'quiet-piano': 'HTTP Error 503: unavailable'}))
        with patch('collect_music.discover', return_value=[{'slug': 'quiet-piano', 'label': 'Quiet Piano'}]), \
                patch('collect_music.collect_one', side_effect=OSError('outage')):
            self.assertEqual(collect_music.collect(self.root, target=3, batch=3)['attempted'], 1)

    def test_invalid_bounds_fail_without_discovery(self):
        for target, batch in [(True, 3), (0, 3), (201, 3), (3, False), (3, 25)]:
            with self.subTest(target=target, batch=batch), \
                    patch('collect_music.discover', side_effect=AssertionError('network forbidden')):
                with self.assertRaises(ValueError):
                    collect_music.collect(self.root, target=target, batch=batch)


class MaintenanceReliabilityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.music, self.refs, self.operation = [self.root / name for name in ('music', 'refs', 'operation')]
        for path in (self.music, self.refs, self.operation):
            path.mkdir()
        audio = b'old-audio'
        self.track = {'id': 'cc0-old', 'file': 'cc0-old.mp3', 'sha256': hashlib.sha256(audio).hexdigest()}
        (self.music / self.track['file']).write_bytes(audio)
        maintenance.write(self.music / 'metadata.json', {'tracks': [self.track]})
        maintenance.write(self.music / 'decode-report.json', {'verified': {'cc0-old': {}}})
        self.published = []

    def collect(self):
        return maintenance.collect_tracks(self.music, self.operation,
                                           lambda: self.published.append(True))

    def test_zero_new_tracks_never_publish_success(self):
        with patch('collect_music.collect', return_value={'added': 0, 'attempted': 0}), \
                patch('verify_music.verify', side_effect=AssertionError('no new decode')):
            with self.assertRaises(maintenance.MaintenanceError):
                self.collect()
        self.assertEqual(self.published, [])
        self.assertFalse((self.operation / 'result.json').exists())
        self.assertTrue((self.music / self.track['file']).is_file())

    def test_transient_discovery_has_useful_failure(self):
        with patch('collect_music.collect', side_effect=OSError('private URL not exposed')):
            with self.assertRaisesRegex(maintenance.MaintenanceError, '공급처 연결'):
                self.collect()
        self.assertEqual(self.published, [])

    def test_unrelated_imports_are_not_misreported_as_operation_recovery(self):
        maintenance.write(self.operation / 'collection.json', {'ids': []})
        current = maintenance.read(self.music / 'metadata.json')
        current['tracks'] += [{'id': 'cc0-other1'}, {'id': 'cc0-other2'}]
        maintenance.write(self.music / 'metadata.json', current)
        with patch('collect_music.collect', return_value={'added': 0, 'attempted': 0}):
            with self.assertRaises(maintenance.MaintenanceError):
                self.collect()
        self.assertEqual(self.published, [])

    def test_exact_committed_partial_operation_recovers_without_new_download(self):
        maintenance.write(self.operation / 'collection.json', {'ids': [], 'addedIds': ['cc0-old']})
        with patch('collect_music.collect', side_effect=AssertionError('replayed download')):
            result = self.collect()
        self.assertEqual((result['added'], result['addedIds'], result['partial']), (1, ['cc0-old'], True))
        self.assertTrue(result['recovered'])
        self.assertEqual(self.published, [True])

    def test_immutable_input_and_final_history_protect_actual_files(self):
        for directory, name in [('telegram-review/preparation', 'input.json'),
                                 ('history/final', 'manifest.json')]:
            path = self.refs / directory
            path.mkdir(parents=True)
            maintenance.write(path / name, {'selection': {'musicId': 'cc0-old'}})
            with self.assertRaises(maintenance.MaintenanceError):
                maintenance.delete_track('cc0-old', self.music, (self.refs,), lambda: None)
            self.assertTrue((self.music / self.track['file']).is_file())
            (path / name).unlink()

    def test_alias_filename_cannot_remove_another_track(self):
        metadata = {'tracks': [self.track, dict(self.track, id='cc0-other')]}
        maintenance.write(self.music / 'metadata.json', metadata)
        with self.assertRaises(maintenance.MaintenanceError):
            maintenance.delete_track('cc0-old', self.music, (self.refs,), lambda: None)
        self.assertTrue((self.music / self.track['file']).is_file())


class WorkerCacheTests(unittest.TestCase):
    setUp = fixtures.CatalogDurationTests.setUp

    def test_metadata_replacement_refreshes_without_worker_restart(self):
        self.assertIn('cc0-test', music_catalog.tracks())
        old_cache = music_catalog._CACHE
        maintenance.write(self.root / 'metadata.json', {'tracks': []})
        self.assertEqual(music_catalog.tracks(), {})
        self.assertIsNot(music_catalog._CACHE, old_cache)
        maintenance.write(self.root / 'metadata.json', {'tracks': [self.row]})
        self.assertIn('cc0-test', music_catalog.tracks())

    def test_new_decode_lufs_refreshes_cached_catalog(self):
        self.assertNotIn('loudnessDb', music_catalog.tracks()['cc0-test'])
        maintenance.write(self.root / 'decode-report.json', {'verified': {'cc0-test': {
            'fileSha256': self.row['sha256'], 'durationSeconds': 60.0, 'loudnessDb': -19.4}}})
        self.assertEqual(music_catalog.tracks()['cc0-test']['loudnessDb'], -19.4)
        self.assertEqual(music_catalog.tracks()['cc0-test']['durationSeconds'], 60.0)


if __name__ == '__main__':
    unittest.main()
