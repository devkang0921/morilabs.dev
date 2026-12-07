import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from render import validate


class RenderValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.file = Path(self.temp.name) / 'media'
        self.file.write_bytes(b'fixture')
        self.job = {
            'status': 'ready',
            'upload': {'privacyStatus': 'private', 'autoPublish': False},
            'segments': [
                {'kind': 'title_card', 'image': str(self.file), 'durationSeconds': 1},
                {'kind': 'sermon'},
                {'kind': 'ending_card', 'image': str(self.file), 'durationSeconds': 3},
            ],
            'clip': {'source': str(self.file), 'startSeconds': 5, 'durationSeconds': 31},
        }
        self.info = {'streams': [{'codec_type': 'video'}, {'codec_type': 'audio'}],
                     'format': {'duration': '90'}}

    def check(self, job=None):
        with patch('render.probe', return_value=self.info):
            return validate(self.job if job is None else job)

    def test_normal(self):
        self.assertEqual(self.check(), (self.file.resolve(), 5, 31))

    def test_missing_and_empty_media(self):
        self.file.unlink()
        with self.assertRaises(FileNotFoundError):
            self.check()
        self.file.touch()
        with self.assertRaises(ValueError):
            self.check()

    def test_invalid_numbers(self):
        for field, values in [('startSeconds', [-1, float('nan'), True, '5']),
                              ('durationSeconds', [0, 30, 120.01, float('inf')])]:
            for value in values:
                with self.subTest(field=field, value=value):
                    job = copy.deepcopy(self.job)
                    job['clip'][field] = value
                    with self.assertRaises(ValueError):
                        self.check(job)

    def test_out_of_bounds_and_no_audio(self):
        self.job['clip']['startSeconds'] = 70
        with self.assertRaises(ValueError):
            self.check()
        self.job['clip']['startSeconds'] = 0
        self.info['streams'].pop()
        with self.assertRaises(ValueError):
            self.check()

    def test_reject_public_or_waiting(self):
        self.job['upload']['privacyStatus'] = 'public'
        with self.assertRaises(ValueError):
            self.check()
        self.job['status'] = 'waiting_for_images'
        with self.assertRaises(ValueError):
            self.check()

    def test_invalid_layout(self):
        self.job['segments'][2]['durationSeconds'] = 10
        with self.assertRaises(ValueError):
            self.check()
        self.job['segments'].pop()
        with self.assertRaises(ValueError):
            self.check()


if __name__ == '__main__':
    unittest.main()
