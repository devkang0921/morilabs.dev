"""Offline verified-catalog selection; exclusion never destroys saved audio."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import ai_design
import music_catalog as catalog
import music_maintenance
from test_music_processing import CatalogDurationTests


class MusicSelectionTests(unittest.TestCase):
    setUp = CatalogDurationTests.setUp
    duration_report = CatalogDurationTests.duration_report

    def ledger(self, value):
        target = self.root / 'queue' / 'music-maintenance' / 'excluded.json'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(value))
        return target

    def test_exclusion_refreshes_cached_choices_not_saved_asset(self):
        self.duration_report(60)
        queue = self.root / 'queue'
        with patch.object(music_maintenance, 'QUEUE', queue):
            self.assertIn('cc0-test', catalog.eligible_tracks())
            self.ledger({'version': 1, 'excluded': ['cc0-test']})
            self.assertEqual(catalog.eligible_tracks(), {})
            self.assertEqual([row['id'] for row in catalog.catalog()], ['none'])
            self.assertEqual(catalog.normalize_music({'musicId': 'cc0-test'}), 'cc0-test')
            self.assertEqual(catalog.music_path({'musicId': 'cc0-test'}),
                             self.root / self.row['file'])
            self.assertTrue((self.root / self.row['file']).is_file())
            background = self.root / 'background'
            background.mkdir()
            (background / 'sky.jpg').write_bytes(b'fixture asset')
            (background / 'metadata.json').write_text(json.dumps([
                dict(self.row, id='sky', file='sky.jpg')]))
            with patch.object(ai_design, 'BACKGROUND_PATHS', {'sky': background / 'sky.jpg'}):
                self.assertEqual([row['id'] for row in ai_design.catalogs()['music']], ['none'])

    def test_missing_ledger_legacy_and_corrupt_or_unsafe_fail_closed(self):
        queue = self.root / 'queue'
        self.assertEqual(catalog.excluded_ids(queue), set())
        invalid = [None, [], {}, {'version': True, 'excluded': []},
                   {'version': 2, 'excluded': []}, {'version': 1, 'excluded': {}},
                   {'version': 1, 'excluded': ['none']},
                   {'version': 1, 'excluded': ['cc0-z', 'cc0-a']},
                   {'version': 1, 'excluded': ['cc0-a', 'cc0-a']},
                   {'version': 1, 'excluded': ['../audio']},
                   {'version': 1, 'excluded': [False]}]
        for value in invalid:
            with self.subTest(value=value):
                self.ledger(value)
                with self.assertRaises(ValueError):
                    catalog.eligible_tracks(queue)
        target = self.ledger({'version': 1, 'excluded': []})
        target.write_text('{broken')
        with self.assertRaises(ValueError):
            catalog.eligible_tracks(queue)
        target.unlink()
        target.symlink_to(self.root / 'metadata.json')
        with self.assertRaises(OSError):
            catalog.eligible_tracks(queue)

    def test_verified_metadata_required_and_ranked_not_random_or_label_based(self):
        self.duration_report(60)
        available = catalog.tracks()['cc0-test']
        rows = {
            'cc0-neutral': dict(available, description='Peaceful ambient'),
            'cc0-modern': dict(available, description='Modern warm piano'),
            'cc0-jb-curated': dict(available, description='Gentle ambient'),
            'cc0-sad': dict(available, description='Warm piano, sad melancholy'),
            'cc0-fast': dict(available, description='Warm piano 140 BPM'),
            'cc0-unknown': dict(available, description='', label='Modern Warm Piano'),
            'cc0-unverified': dict(available, durationSeconds=None),
        }
        with patch.object(catalog, 'tracks', return_value=rows):
            self.assertEqual(list(catalog.eligible_tracks(self.root / 'queue')),
                             ['cc0-jb-curated', 'cc0-modern', 'cc0-neutral'])
            self.ledger({'version': 1, 'excluded': ['cc0-jb-curated']})
            self.assertEqual(list(catalog.eligible_tracks(self.root / 'queue')),
                             ['cc0-modern', 'cc0-neutral'])

    def test_instrument_singing_bowl_is_not_vocal_singing(self):
        for description in ('Gentle hopeful piano, singing-bowl',
                            'Calming piano with singing bowl'):
            self.assertIsNotNone(catalog.suitability_rank(
                'cc0-jb-track', {'description': description}))
        for description in ('Gentle piano with singing',
                            'Calming piano, singing-bowl and vocals'):
            self.assertIsNone(catalog.suitability_rank(
                'cc0-jb-track', {'description': description}))

    def test_unsuitable_or_unverifiable_metadata_rejected(self):
        for metadata in (
            {}, {'label': 'Warm piano'}, {'description': 'piano'},
            {'description': 'Warm guitar'}, {'description': 'Warm sad piano'},
            {'description': 'Warm ambient choir'}, {'description': 'Warm piano', 'bpm': True},
            {'description': 'Warm piano', 'tempoBpm': float('inf')},
            {'description': 'Warm piano', 'bpm': 121},
        ):
            with self.subTest(metadata=metadata):
                self.assertIsNone(catalog.suitability_rank('cc0-jb-track', metadata))
        self.assertIsNotNone(catalog.suitability_rank('cc0-good',
                             {'description': 'Modern warm gentle piano, 90 bpm'}))


if __name__ == '__main__':
    unittest.main()
