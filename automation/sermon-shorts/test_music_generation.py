"""No-network/no-paid-call generation contract, receipt and catalog regressions."""
import base64
import copy
import hashlib
import io
import json
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import wave

import music_catalog as catalog
import music_generation as generation
import music_maintenance as maintenance
from music_license import licensed


def wav_bytes(seconds=6):
    # Locally synthesized test signal only; never published as generated music.
    target = io.BytesIO()
    with wave.open(target, 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(struct.pack('<hh', 3000, -3000) * (8000 * seconds))
    return target.getvalue()


def stream(events, done=True):
    body = b''.join(b'data: ' + json.dumps(event).encode() + b'\r\n\r\n' for event in events)
    return io.BytesIO(body + (b'data: [DONE]\n\n' if done else b''))


def audio_event(data):
    return {'id': 'gen-test-1', 'choices': [{'delta': {'audio': {'data': data}}}]}


class StreamTests(unittest.TestCase):
    def test_official_sse_split_base64_and_usage(self):
        data = wav_bytes()
        encoded = base64.b64encode(data).decode()
        chunks = [audio_event(encoded[:13]), audio_event(encoded[13:]), {'choices': [], 'usage': {}}]
        self.assertEqual(generation.decode_stream(stream(chunks)), (data, 'gen-test-1'))

    def test_missing_invalid_truncated_error_and_url_outputs_fail_closed(self):
        cases = [stream([]), stream([{'error': {'message': 'private detail'}}]),
                 stream([audio_event('file:///etc/secret')]), stream([audio_event('AAAA')]),
                 stream([audio_event('AA=A')]), stream([audio_event('a')]),
                 stream([{'choices': 'wrong'}]), stream([{'choices': [None]}]),
                 stream([audio_event(base64.b64encode(wav_bytes()).decode())], done=False),
                 io.BytesIO(b'{"audio":{"url":"https://untrusted.invalid"}}')]
        for response in cases:
            with self.subTest(response=response), self.assertRaises(generation.GenerationError):
                generation.decode_stream(response)

    def test_bounded_bytes_time_and_citation_review(self):
        event = audio_event(base64.b64encode(wav_bytes()).decode())
        for limit in ('MAX_AUDIO', 'MAX_RESPONSE'):
            with patch.object(generation, limit, 32), self.assertRaises(generation.GenerationError):
                generation.decode_stream(stream([event]))
        with patch.object(generation.time, 'monotonic', side_effect=[0, 301]), \
                self.assertRaises(generation.GenerationError):
            generation.decode_stream(stream([event]))
        event['choices'][0]['delta']['annotations'] = [{'source': 'copyright citation'}]
        with self.assertRaises(generation.GenerationError):
            generation.decode_stream(stream([event]))

    def test_single_fixed_post_and_no_redirect_or_retry(self):
        response = stream([audio_event(base64.b64encode(wav_bytes()).decode())])
        response.status = 200
        with patch.object(generation.urllib.request, 'build_opener') as opener:
            opener.return_value.open.return_value.__enter__.return_value = response
            generation._request_audio('test-only-placeholder')
            request = opener.return_value.open.call_args.args[0]
            payload = json.loads(request.data)
            self.assertEqual(payload['model'], generation.MODEL)
            self.assertEqual(payload['messages'][0]['content'], generation.PROMPT)
            self.assertEqual(payload['audio'], {'format': 'wav'})
            self.assertTrue(payload['stream'])
            self.assertFalse(payload['provider']['allow_fallbacks'])
            self.assertEqual(opener.return_value.open.call_count, 1)
        self.assertIsNone(generation._NoRedirect().redirect_request(None, None, 302, '', {}, 'https://other.invalid'))
        with patch.object(generation.urllib.request, 'build_opener') as opener:
            opener.return_value.open.side_effect = urllib.error.URLError('private detail')
            with self.assertRaises(generation.GenerationError) as caught:
                generation._request_audio('test-only-placeholder')
            self.assertNotIn('private detail', str(caught.exception))
            self.assertEqual(opener.return_value.open.call_count, 1)


class GenerationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.music, self.operation = self.root / 'music', self.root / 'operation'
        self.music.mkdir()
        self.operation.mkdir()
        self.revision = 'a' * 32
        self.identity = 'ai-lyria-' + self.revision
        self.audio = wav_bytes()
        self.measurement = {'fileSha256': hashlib.sha256(self.audio).hexdigest(),
                            'pcmSha256': 'b' * 64, 'durationSeconds': 6.0, 'loudnessDb': -19.5,
                            'decoder': 'ffmpeg'}
        self.published = []
        for target, value in [('configured', True),
                              ('credentials', ('openrouter', 'OPENROUTER_API_KEY', 'test-only-placeholder')),
                              ('_request_audio', (self.audio, 'gen-test-1')),
                              ('_native_verify', self.measurement)]:
            context = patch.object(generation, target, return_value=value)
            setattr(self, target + '_mock', context.start())
            self.addCleanup(context.stop)
        for name, value in [('ROOT', self.music), ('_CACHE', None)]:
            context = patch.object(catalog, name, value)
            context.start()
            self.addCleanup(context.stop)

    def generate(self, publish=None):
        return generation.generate_track(self.music, self.operation,
                                         publish or (lambda: self.published.append(True)), self.revision)

    def test_automatic_per_source_and_retry(self):
        from automation_music import compose_once, arrangement_for
        queue = self.root / 'queue'
        (queue / 'music-maintenance').mkdir(parents=True)
        design = {'title': '설교', 'endingTitles': [], 'endingTexts': ['기도하자.']}
        record = {'sourceVideoId': 'HifXNUm67y8', 'musicArrangement': arrangement_for(design, {})}
        with patch('automation_music.media_root', return_value=self.root), \
             patch('automation_music.publish_catalog'):
            first = compose_once(self.root, queue, record)
            self.assertEqual(first, compose_once(self.root, queue, record))
            self._request_audio_mock.assert_called_once()
            self.assertIn('68 BPM', self._request_audio_mock.call_args.args[1])
            self.assertNotIn('기도하자', self._request_audio_mock.call_args.args[1])
            self.assertIn(first, catalog.tracks())
            record['sourceVideoId'] = 'ZTWjuHZqAKg'
            second = compose_once(self.root, queue, record)
            self.assertNotEqual(first, second)
            self.assertEqual(self._request_audio_mock.call_count, 2)
            record['sourceVideoId'] = '../invalid'
            with self.assertRaises(ValueError):
                compose_once(self.root, queue, record)
            self.assertEqual(self._request_audio_mock.call_count, 2)

    def test_normal_provider_terms_publication_catalog_and_replay(self):
        result = self.generate()
        self.assertEqual(result['addedIds'], [self.identity])
        self.assertFalse(result['recovered'])
        receipt = maintenance.read(self.operation / 'generation.json')
        self.assertEqual(receipt['state'], 'published')
        self.assertEqual(receipt['attempts'], 1)
        row = catalog.tracks()[self.identity]
        self.assertTrue(licensed(row))
        self.assertNotEqual(row['license'], 'CC0-1.0')
        self.assertEqual(row['durationSeconds'], 6)
        self.assertEqual(row['loudnessDb'], -19.5)
        public = catalog.catalog()[1]
        self.assertEqual(public['provenance'], row['provenance'])
        self.assertIn('licenseEvidenceSha256', public)
        self.assertNotIn('test-only-placeholder', (self.operation / 'generation.json').read_text())
        self.assertTrue(self.generate()['recovered'])
        self.assertEqual(self._request_audio_mock.call_count, 1)

    def test_missing_configuration_or_invalid_revision_never_spends(self):
        self.configured_mock.return_value = False
        with self.assertRaises(generation.GenerationError):
            self.generate()
        self.assertFalse((self.operation / 'generation.json').exists())
        for revision in (None, True, '../bad', 'a' * 31, 'A' * 32):
            with self.subTest(revision=revision), self.assertRaises(generation.GenerationError):
                generation.generate_track(self.music, self.operation, lambda: None, revision)
        self._request_audio_mock.assert_not_called()

    def test_ambiguous_failure_never_replays_or_publishes(self):
        self._request_audio_mock.side_effect = generation.GenerationError('ambiguous failure')
        for _ in range(2):
            with self.assertRaises(generation.GenerationError):
                self.generate()
        self.assertEqual(self._request_audio_mock.call_count, 1)
        self.assertEqual(maintenance.read(self.operation / 'generation.json')['state'], 'attempted')
        self.assertFalse((self.music / 'metadata.json').exists())
        self.assertEqual(self.published, [])

    def test_unsupported_completed_audio_is_retained_without_paid_replay(self):
        payload = b'not-a-wave-response' * 100
        self._request_audio_mock.side_effect = generation.UnsupportedAudio(payload, 'gen-format-test')
        for _ in range(2):
            with self.assertRaises(generation.GenerationError):
                self.generate()
        self._request_audio_mock.assert_called_once()
        receipt = maintenance.read(self.operation / 'generation.json')
        self.assertEqual(receipt['state'], 'unsupported')
        self.assertEqual(receipt['providerRequestId'], 'gen-format-test')
        self.assertEqual(receipt['responseSha256'], hashlib.sha256(payload).hexdigest())
        stored = self.operation / '.generation' / 'unsupported-response.bin'
        self.assertEqual(stored.read_bytes(), payload)
        self.assertEqual(stored.stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.music / 'metadata.json').exists())
        self.assertEqual(self.published, [])

    def test_attempt_receipt_exists_before_transport_and_disk_failure_prevents_spend(self):
        def transport(_key):
            self.assertEqual(maintenance.read(self.operation / 'generation.json')['state'], 'attempted')
            return self.audio, 'gen-test-1'
        self._request_audio_mock.side_effect = transport
        with patch.object(generation, '_durable', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.generate()
        self._request_audio_mock.assert_not_called()
        self.generate()

    def test_native_failure_keeps_received_receipt_and_resume_does_not_spend(self):
        self._native_verify_mock.side_effect = generation.GenerationError('native decode failed')
        with self.assertRaises(generation.GenerationError):
            self.generate()
        self.assertFalse((self.music / 'metadata.json').exists())
        self._native_verify_mock.side_effect = None
        self.assertTrue(self.generate()['recovered'])
        self.assertEqual(self._request_audio_mock.call_count, 1)

    def test_publication_interruption_reuses_verified_files_without_paid_retry(self):
        def fail():
            raise OSError('publication unavailable')
        with self.assertRaises(OSError):
            self.generate(fail)
        self.assertEqual(maintenance.read(self.operation / 'generation.json')['state'], 'verified')
        self.assertTrue(self.generate()['recovered'])
        self.assertEqual(self._request_audio_mock.call_count, 1)
        self.assertEqual(self._native_verify_mock.call_count, 1)

    def test_forged_license_provenance_and_evidence_are_rejected(self):
        self.generate()
        metadata = maintenance.read(self.music / 'metadata.json')
        for key, value in [('license', 'CC0-1.0'), ('provenance', {}),
                           ('licenseEvidenceSha256', '0' * 64), ('file', '../escape.wav')]:
            invalid = copy.deepcopy(metadata)
            invalid['tracks'][0][key] = value
            maintenance.write(self.music / 'metadata.json', invalid)
            self.assertNotIn(self.identity, catalog.tracks())
        maintenance.write(self.music / 'metadata.json', metadata)
        self.assertIn(self.identity, catalog.tracks())

    def test_generated_catalog_requires_checksum_bound_native_lufs_and_duration(self):
        self.generate()
        report = maintenance.read(self.music / 'decode-report.json')
        for key, value in [('fileSha256', '0' * 64), ('loudnessDb', None),
                           ('loudnessDb', float('nan')), ('durationSeconds', None)]:
            invalid = copy.deepcopy(report)
            invalid['verified'][self.identity][key] = value
            maintenance.write(self.music / 'decode-report.json', invalid)
            self.assertNotIn(self.identity, catalog.tracks())
        maintenance.write(self.music / 'decode-report.json', report)
        self.assertIn(self.identity, catalog.tracks())

    def test_exclusion_preserves_historical_playback_and_delete_reference_safety(self):
        self.generate()
        queue = self.root / 'queue'
        folder = queue / 'music-maintenance'
        folder.mkdir(parents=True)
        maintenance.write(folder / 'excluded.json', {'version': 1, 'excluded': [self.identity]})
        self.assertNotIn(self.identity, catalog.eligible_tracks(queue))
        self.assertEqual(catalog.normalize_music({'musicId': self.identity}), self.identity)
        refs = self.root / 'refs'
        refs.mkdir()
        maintenance.write(refs / 'selection.json', {'musicId': self.identity})
        with self.assertRaises(maintenance.MaintenanceError):
            maintenance.delete_track(self.identity, self.music, (refs,), lambda: None)
        (refs / 'selection.json').unlink()
        self.assertTrue(maintenance.delete_track(self.identity, self.music, (refs,), lambda: None))
        self.assertFalse((self.music / (self.identity + '.wav')).exists())


class PrerequisiteTests(unittest.TestCase):
    def test_capability_requires_enabled_marker_ffmpeg_and_valid_openrouter_key(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            marker = Path(temporary) / 'enabled'
            with patch.object(generation, 'ENABLED', marker), \
                    patch.object(generation.shutil, 'which', return_value='/usr/bin/ffmpeg'), \
                    patch.dict(generation.os.environ, {'AI_PROVIDER': 'openai',
                                                       'OPENROUTER_API_KEY': 'test-key'}, clear=True):
                self.assertFalse(generation.configured())
                marker.touch()
                self.assertTrue(generation.configured())
                with patch.object(generation.shutil, 'which', return_value=None):
                    self.assertFalse(generation.configured())
                for key in ('', 'contains space', 'x' * 1025):
                    with patch.dict(generation.os.environ, {'OPENROUTER_API_KEY': key}):
                        self.assertFalse(generation.configured())

    def test_frozen_worker_request_accepts_only_generate_limit_one(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            root = Path(temporary)
            queue, automation = root / 'queue', root / 'automation'
            (queue / '.drafts' / maintenance.SHARED).mkdir(parents=True)
            folder = queue / 'music-maintenance'
            folder.mkdir()
            automation.mkdir()
            with patch.object(maintenance, 'QUEUE', queue), \
                    patch.object(maintenance, 'AUTOMATION', automation), \
                    patch.object(maintenance, 'media_root', return_value=root), \
                    patch.object(maintenance, 'generate_track', return_value={'added': 1}) as generate:
                for index, fields in enumerate([{'limit': 1}, {'limit': True}, {'limit': 2},
                                                {}, {'limit': 1, 'prompt': 'client override'}]):
                    revision = f'{index:032x}'
                    operation = folder / revision
                    operation.mkdir()
                    request = dict(fields, action='generate', revision=revision)
                    maintenance.write(operation / 'request.json', request)
                    maintenance.write(folder / 'active.json', request)
                    result = maintenance.process()
                    self.assertEqual(result['status'], 'completed' if index == 0 else 'failed')
                self.assertEqual(generate.call_count, 1)


class NativeTests(unittest.TestCase):
    def test_duplicate_duration_and_lufs_guards_with_local_decode_fixture(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            root = Path(temporary)
            source = root / 'input.wav'
            source.write_bytes(wav_bytes())
            def decode(command, **kwargs):
                self.assertIn('-xerror', command)
                self.assertIn('file,pipe', command)
                shutil.copyfile(source, root / 'decoded.wav')
            with patch.object(generation.subprocess, 'run', side_effect=decode), \
                    patch('audio_loudness.measure_loudness', return_value=-20) as loudness:
                measured = generation._native_verify(source, root, {})
                with self.assertRaisesRegex(generation.GenerationError, '동일한'):
                    generation._native_verify(source, root, {'previous': measured})
                for value in (None, True, float('nan'), float('inf')):
                    loudness.return_value = value
                    with self.assertRaises(generation.GenerationError):
                        generation._native_verify(source, root, {})
                source.write_bytes(wav_bytes(1))
                with self.assertRaises(generation.GenerationError):
                    generation._native_verify(source, root, {})

    @unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg not installed; native LUFS verification unavailable')
    def test_real_native_decode_lufs_duplicate_and_invalid(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            root = Path(temporary)
            source = root / 'input.wav'
            source.write_bytes(wav_bytes())
            measured = generation._native_verify(source, root, {})
            self.assertEqual(measured['durationSeconds'], 6)
            self.assertIsInstance(measured['loudnessDb'], (int, float))
            with self.assertRaisesRegex(generation.GenerationError, '동일한'):
                generation._native_verify(source, root, {'previous': measured})
            source.write_bytes(b'not audio')
            with self.assertRaises(generation.GenerationError):
                generation._native_verify(source, root, {})


if __name__ == '__main__':
    unittest.main()
