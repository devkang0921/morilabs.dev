"""Retained MP3 recovery never contacts the provider."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import music_generation as generation


class RecoveryTests(unittest.TestCase):
    def test_missing_and_changed_responses_fail_without_process(self):
        with tempfile.TemporaryDirectory() as folder:
            stage = Path(folder)
            receipt = {'responseSha256': '0' * 64, 'responseBytes': 3}
            with patch.object(generation.subprocess, 'run') as run:
                with self.assertRaises(generation.GenerationError):
                    generation._recover_mp3(stage, 'fixture', receipt)
                (stage / 'unsupported-response.bin').write_bytes(b'ID3')
                with self.assertRaises(generation.GenerationError):
                    generation._recover_mp3(stage, 'fixture', receipt)
                run.assert_not_called()

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'native tools unavailable')
    def test_native_mp3_recovery_and_invalid_payload(self):
        with tempfile.TemporaryDirectory() as folder:
            stage = Path(folder)
            source = stage / 'unsupported-response.bin'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                            'sine=frequency=440:duration=6', '-c:a', 'libmp3lame',
                            '-f', 'mp3', str(source)], check=True)
            data = source.read_bytes()
            receipt = {'responseSha256': hashlib.sha256(data).hexdigest(),
                       'responseBytes': len(data), 'attempts': 1}
            with patch.object(generation, '_request_audio', side_effect=AssertionError('paid call')):
                generation._recover_mp3(stage, 'fixture', receipt)
                self.assertEqual(receipt['state'], 'received')
                self.assertEqual(receipt['attempts'], 1)
                measured = generation._native_verify(stage / 'fixture.wav', stage, {})
                self.assertAlmostEqual(measured['durationSeconds'], 6, places=1)
                source.write_bytes(b'not audio')
                receipt.update(responseSha256=hashlib.sha256(b'not audio').hexdigest(), responseBytes=9)
                with self.assertRaises(generation.GenerationError):
                    generation._recover_mp3(stage, 'bad', receipt)
