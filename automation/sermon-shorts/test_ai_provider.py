"""Provider contracts tested without credentials, paid requests, or FFmpeg."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import ai_provider as ai


class OpenRouterTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {
            'AI_PROVIDER': 'openrouter', 'OPENROUTER_API_KEY': 'test-only-placeholder',
        }, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        directory = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)

    def test_configuration_normal_missing_invalid_and_legacy(self):
        self.assertTrue(ai.configured())
        self.assertEqual(ai.model('transcription'), 'openai/whisper-large-v3')
        for change, message in (
                ({'OPENROUTER_API_KEY': ''}, 'OPENROUTER_API_KEY'),
                ({'OPENROUTER_API_KEY': 'bad\nkey'}, 'OPENROUTER_API_KEY'),
                ({'AI_PROVIDER': 'unknown'}, 'AI_PROVIDER')):
            with self.subTest(change=change), patch.dict(os.environ, change):
                self.assertFalse(ai.configured())
                with patch('urllib.request.build_opener') as opener:
                    with self.assertRaisesRegex(ai.ProviderError, message):
                        ai.request('responses', b'{}', 'application/json', 'test')
                    opener.assert_not_called()
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'legacy-test'}, clear=True):
            self.assertEqual(ai.provider(), 'openai')
            self.assertTrue(ai.configured())
        for value in ('', 'bad\nmodel', 'x' * 201):
            with patch.dict(os.environ, {'OPENROUTER_SELECTION_MODEL': value}):
                with self.assertRaisesRegex(ai.ProviderError, 'OPENROUTER_SELECTION_MODEL'):
                    ai.choose([], 180, self.work, lambda *args: None)

    def test_https_routing_and_invalid_response(self):
        opener = MagicMock()
        opener.open.return_value = io.BytesIO(b'{"ok":true}')
        with patch('urllib.request.build_opener', return_value=opener):
            self.assertEqual(ai.request('responses', b'{}', 'application/json', 'test'), {'ok': True})
            request = opener.open.call_args.args[0]
            self.assertEqual(request.full_url, 'https://openrouter.ai/api/v1/responses')
            self.assertEqual(request.get_header('Authorization'), 'Bearer test-only-placeholder')
            for body in (b'private invalid json', b'[]', b'{"error":{"message":"private"}}'):
                opener.open.return_value = io.BytesIO(body)
                with self.assertRaises(ai.ProviderError) as caught:
                    ai.request('responses', b'{}', 'application/json', 'test')
                self.assertNotIn('private', str(caught.exception))
            with self.assertRaises(ai.ProviderError):
                ai.request('https://other.test/', b'', 'application/json', 'test')

    def test_completed_nullable_error_and_failed_status(self):
        for result in ({'status': 'completed', 'error': None, 'output': []},
                       {'status': 'completed', 'output': []}):
            opener = MagicMock()
            opener.open.return_value = io.BytesIO(json.dumps(result).encode())
            with patch('urllib.request.build_opener', return_value=opener):
                self.assertEqual(ai.request('responses', b'{}', 'application/json', 'test'), result)
        for result in ({'error': {}}, {'error': False}, {'error': ''},
                       {'status': 'failed', 'error': None},
                       {'status': 'incomplete', 'error': None},
                       {'status': 'in_progress'}, {'status': 'queued'}):
            opener = MagicMock()
            opener.open.return_value = io.BytesIO(json.dumps(result).encode())
            with patch('urllib.request.build_opener', return_value=opener):
                with self.assertRaises(ai.ProviderError):
                    ai.request('responses', b'{}', 'application/json', 'test')

    def test_selection_model_override(self):
        with patch.dict(os.environ, {'OPENROUTER_SELECTION_MODEL': 'openai/gpt-4.1-mini'}):
            self.assertEqual(ai.model('selection'), 'openai/gpt-4.1-mini')
            self.assertEqual(ai.model('design'), 'openai/gpt-4.1')

    def test_selection_schema_response_and_cache(self):
        candidates = [{'startSeconds': i * 60, 'durationSeconds': 36, 'reason': '문맥'}
                      for i in range(3)]
        response = {'output': [{'type': 'message', 'content': [
            {'type': 'output_text', 'text': json.dumps({'candidates': candidates})}]}]}
        segments = [{'start': i * 60, 'end': i * 60 + 36, 'text': 'Complete sentence.'}
                    for i in range(3)]
        with patch('ai_provider.request', return_value=response) as network:
            result = ai.choose(segments, 180, self.work, lambda *args: None)
            self.assertEqual(ai.choose([], 180, self.work, lambda *args: None), result)
            network.assert_called_once()
            self.assertEqual(network.call_args.kwargs['attempts'], 1)
            payload = json.loads(network.call_args.args[1])
            self.assertEqual(payload['model'], 'openai/gpt-4.1')
            self.assertTrue(payload['provider']['require_parameters'])
            self.assertTrue(payload['text']['format']['strict'])
            fields = payload['text']['format']['schema']['properties']['candidates']['items']['properties']
            self.assertEqual(fields['durationSeconds'],
                             {'type': 'number', 'minimum': 36, 'maximum': 120})
            self.assertEqual(fields['startSeconds']['maximum'], 144)
        (self.work / 'chosen.json').unlink()
        for response in ({}, {'output': None}, {'output': [None]},
                         {'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': 'secret'}]}]}):
            with patch('ai_provider.request', return_value=response):
                with self.assertRaisesRegex(ai.ProviderError, 'unusable excerpts'):
                    ai.choose(segments, 180, self.work, lambda *args: None)
            self.assertFalse((self.work / 'chosen.json').exists())

    def test_dense_windows_use_only_valid_nonoverlapping_ids(self):
        segments = [{'start': i*5, 'end': i*5+4.72, 'text': '완전한 문장입니다.'} for i in range(65)]
        from excerpt_boundaries import windows
        allowed = windows(segments, 325)
        ids = [next(i for i, w in enumerate(allowed, 1) if w['startSeconds'] == t) for t in (0,100,200)]
        def answer(numbers):
            result = {'candidates': [{'windowId': n, 'reason': '근거'} for n in numbers]}
            return {'output': [{'type':'message','content':[{'type':'output_text','text':json.dumps(result)}]}]}
        with patch('ai_provider.request', return_value=answer(ids)) as api:
            picked = ai.choose(segments, 325, self.work, lambda *_: None, prior_ranges=[])
            self.assertEqual([x['startSeconds'] for x in picked], [0,99.9,199.9])
            payload = json.loads(api.call_args.args[1])
            self.assertEqual(json.loads(payload['input'])['allowedExcerptWindows'][0][0], 1)
            self.assertEqual(api.call_count, 1)
        (self.work / 'chosen.json').unlink()
        for bad in (0, True, '2', len(allowed)+1, ids[1], 2):
            with patch('ai_provider.request', return_value=answer([ids[0],bad,ids[1]])):
                with self.assertRaises(ai.ProviderError):
                    ai.choose(segments, 325, self.work, lambda *_: None)
            self.assertFalse((self.work / 'chosen.json').exists())

    def test_candidate_duration_limits_distinctness_and_legacy_cache(self):
        for duration in (36, 51, 60, 119.9, 120):
            candidates = [{'startSeconds': i * 130, 'durationSeconds': duration}
                          for i in range(3)]
            with self.subTest(duration=duration):
                result = ai.validate_candidates(candidates, 400)
                self.assertEqual(len(result), 3)
                self.assertEqual([row['durationSeconds'] for row in result], [duration] * 3)
                (self.work / 'chosen.json').write_text(json.dumps(result))
                with patch('ai_provider.request') as request:
                    self.assertEqual(ai.choose([], 400, self.work, lambda *_: None), result)
                    request.assert_not_called()
        valid = [{'startSeconds': i * 130, 'durationSeconds': 120} for i in range(3)]
        invalid = [None, [], valid[:2], valid + [valid[0]], [valid[0]] * 3]
        for duration in (0, 35.99, 120.01, float('nan'), float('inf'), None, 'invalid'):
            invalid.append([dict(valid[0], durationSeconds=duration), *valid[1:]])
        invalid.append([dict(valid[0], startSeconds=-1), *valid[1:]])
        invalid.append([*valid[:2], dict(valid[2], startSeconds=300)])
        for candidates in invalid:
            with self.subTest(candidates=candidates), self.assertRaises(ai.ProviderError):
                ai.validate_candidates(candidates, 400)

    def test_cached_word_timing_is_preserved_without_new_provider_request(self):
        cache = self.work / 'transcript-000.json'
        payload = {'segments': [{'start': 0, 'end': 5, 'text': '말씀 입니다.'}],
                   'words': [{'start': 0, 'end': 1, 'word': '말씀'},
                             {'start': 3, 'end': 4, 'word': '입니다.'},
                             {'start': True, 'end': 5, 'word': 'invalid'}]}
        cache.write_text(json.dumps(payload))
        with patch('ai_provider.request', side_effect=AssertionError('No paid replay')):
            result = ai.transcribe(self.work / 'source', self.work, 5, lambda *args: None)
        self.assertEqual(result[0]['text'], '말씀 입니다.')
        self.assertEqual(result[0]['words'], [{'start': 0, 'end': 1, 'text': '말씀'},
                                            {'start': 3, 'end': 4, 'text': '입니다.'}])
        payload['words'] = None
        cache.write_text(json.dumps(payload))
        self.assertNotIn('words', ai.transcribe(self.work / 'source', self.work, 5,
                                              lambda *args: None)[0])

    def test_timestamped_multipart_transcription_and_missing_invalid_segments(self):
        def encode(command, **kwargs):
            Path(command[-1]).write_bytes(b'fake-audio')
        valid = {'segments': [{'start': 0, 'end': 40, 'text': '설교'}]}
        with patch('ai_provider.subprocess.run', side_effect=encode), \
                patch('ai_provider.request', return_value=valid) as network:
            result = ai.transcribe(self.work / 'source', self.work, 180, lambda *args: None)
            self.assertEqual(result, valid['segments'])
            endpoint, body, content_type, token = network.call_args.args
            self.assertEqual(endpoint, 'audio/transcriptions')
            self.assertIn(b'openai/whisper-large-v3', body)
            self.assertIn(b'verbose_json', body)
            self.assertIn(b'timestamp_granularities[]', body)
            self.assertTrue(content_type.startswith('multipart/form-data; boundary='))
            self.assertEqual(len(token), 64)
        cache = self.work / 'transcript-000.json'
        cache.unlink()
        for invalid in ({'text': 'no timestamps'}, {'segments': [None]},
                        {'segments': [{'start': True, 'end': 30, 'text': 'bad'}]},
                        {'segments': [{'start': 25, 'end': 10, 'text': 'bad'}]}):
            with patch('ai_provider.subprocess.run', side_effect=encode), \
                    patch('ai_provider.request', return_value=invalid):
                with self.assertRaises(ai.ProviderError):
                    ai.transcribe(self.work / 'source', self.work, 180, lambda *args: None)
            self.assertFalse(cache.exists())
        with patch.dict(os.environ, {'OPENROUTER_API_KEY': ''}), \
                patch('ai_provider.subprocess.run') as encoder:
            with self.assertRaisesRegex(ai.ProviderError, 'OPENROUTER_API_KEY'):
                ai.transcribe(self.work / 'source', self.work, 180, lambda *args: None)
            encoder.assert_not_called()


if __name__ == '__main__':
    unittest.main()
