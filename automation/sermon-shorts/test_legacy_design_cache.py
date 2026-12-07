"""Legacy source caches remain usable without another paid transcription."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from source_analysis import restore_cached_transcript


class LegacyDesignCacheTests(unittest.TestCase):
    def test_chunks_reconstruct_once_and_preserve_original_files(self):
        with tempfile.TemporaryDirectory() as directory:
            job = Path(directory)
            first = {'segments': [{'start': 0, 'end': 4, 'text': '첫 문장이다.'}]}
            last = {'segments': [{'start': 0, 'end': 30, 'text': '마지막 문장이다.'}]}
            for index, value in enumerate((first, last)):
                (job / f'transcript-{index:03d}.json').write_text(json.dumps(value))
            original = (job / 'transcript-000.json').read_bytes()
            fd = os.open(job, os.O_RDONLY | os.O_DIRECTORY)
            try:
                with patch('ai_provider.request', side_effect=AssertionError('No paid calls')):
                    result = restore_cached_transcript(job, fd, 620)
                    self.assertEqual(result[-1]['start'], 600)
                    self.assertEqual(result[-1]['end'], 620)
                    self.assertEqual(restore_cached_transcript(job, fd), result)
                    self.assertEqual((job / 'transcript-000.json').read_bytes(), original)
            finally:
                os.close(fd)

    def test_missing_or_invalid_chunks_do_not_publish_partial_transcript(self):
        with tempfile.TemporaryDirectory() as directory:
            job = Path(directory)
            fd = os.open(job, os.O_RDONLY | os.O_DIRECTORY)
            try:
                for value in (None, {'segments': [{'start': 620, 'end': 625, 'text': '범위 밖'}]}):
                    if value is not None:
                        (job / 'transcript-000.json').write_text(json.dumps(value))
                    with self.assertRaises((FileNotFoundError, ValueError)):
                        restore_cached_transcript(job, fd, 620)
                    self.assertFalse((job / 'transcript.source.json').exists())
                for duration in (float('nan'), 0, 15000):
                    with self.assertRaises(ValueError):
                        restore_cached_transcript(job, fd, duration)
            finally:
                os.close(fd)
