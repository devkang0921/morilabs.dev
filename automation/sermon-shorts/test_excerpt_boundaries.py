import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ai_provider as ai
from excerpt_boundaries import windows, align


class ExcerptBoundaryTests(unittest.TestCase):
    def transcript(self):
        return [{'start': i * 60, 'end': i * 60 + 40, 'text': '온전한 문장입니다.'}
                for i in range(3)]

    def response(self, items):
        return {'output': [{'type': 'message', 'content': [
            {'type': 'output_text', 'text': json.dumps({'candidates': items})}]}]}

    def test_automatic_speed_filters_windows_before_ai(self):
        segments = [{'start': i * 10, 'end': i * 10 + 10, 'text': '문장입니다.'} for i in range(30)]
        choices = [dict(startSeconds=i * 100, durationSeconds=80) for i in range(3)]
        with tempfile.TemporaryDirectory() as d, patch('ai_provider.request', return_value=self.response(choices)) as api:
            ai.choose(segments, 300, Path(d), lambda *_: None, automatic_speed=1.2)
            allowed = json.loads(json.loads(api.call_args.args[1])['input'])['allowedExcerptWindows']
            self.assertEqual({w['durationSeconds'] for w in allowed}, {80, 90, 100})
        with tempfile.TemporaryDirectory() as d, patch('ai_provider.request') as api:
            with self.assertRaises(ai.ProviderError):
                ai.choose(self.transcript(), 180, Path(d), lambda *_: None, automatic_speed=1.2)
            api.assert_not_called()

    def test_ai_mid_sentence_is_rejected_before_cache(self):
        items = [{'startSeconds': i * 60 + 1, 'durationSeconds': 36} for i in range(3)]
        with tempfile.TemporaryDirectory() as directory, patch(
                'ai_provider.request', return_value=self.response(items)):
            with self.assertRaises(ValueError):
                ai.choose(self.transcript(), 180, Path(directory), lambda *_: None)
            self.assertFalse((Path(directory) / 'chosen.json').exists())

    def test_safe_response_gaps_and_immutable_cache(self):
        segments = self.transcript()
        choices = windows(segments, 180)
        selected = [choice for choice in choices if choice['durationSeconds'] == 40]
        with tempfile.TemporaryDirectory() as directory, patch(
                'ai_provider.request', return_value=self.response(selected)) as request:
            result = ai.choose(segments, 180, Path(directory), lambda *_: None)
            payload = json.loads(request.call_args.args[1])
            self.assertEqual(json.loads(payload['input'])['allowedExcerptWindows'], choices)
            self.assertEqual(ai.choose([], 180, Path(directory), lambda *_: None), result)
            request.assert_called_once()
            self.assertEqual(result[0]['durationSeconds'], 40)
            self.assertAlmostEqual(result[1]['startSeconds'] + result[1]['durationSeconds'], 100)
            ai.validate_candidates(result, 180)

    def test_untranscribed_following_words_are_not_added_as_tail_padding(self):
        # Production report: old clip ended at 221.55, sentence ends at 219.83.
        # The ASR gap contains '여러분들 우리가', not guaranteed silence.
        segments = [
            {'start': 175.11, 'end': 196.53, 'text': '순종하심입니다.'},
            {'start': 196.65, 'end': 219.83, 'text': '자신의 뜻과 생각을 주장하지 않으셨죠.'},
            {'start': 226.65, 'end': 252.67, 'text': '다음 설명입니다.'},
        ]
        allowed = windows(segments, 260)
        choice = next(w for w in allowed if w['startSeconds'] == 175.11)
        result = align([choice], allowed, 260, segments)[0]
        self.assertAlmostEqual(result['startSeconds'] + result['durationSeconds'], 219.83)
        self.assertLess(result['startSeconds'] + result['durationSeconds'], 221.55)

    def test_continuations_overlaps_and_coarse_segments(self):
        self.assertEqual(windows([{'start': 0, 'end': 121, 'text': '문장이다. 다음 문장이다.'}], 121), [])
        segments = [{'start': 0, 'end': 40, 'text': '신성을 버리셨다.'},
                    {'start': 40.1, 'end': 48, 'text': '라는 말이 아닙니다.'}]
        self.assertEqual(windows(segments, 60), [{'startSeconds': 0, 'durationSeconds': 48}])
        segments[1]['text'] = '계속 이어지는데'
        segments[0]['text'] = '이처럼 높고'
        self.assertEqual(windows(segments, 60), [])
        segments = [{'start': 0, 'end': 45, 'text': '끝입니다.'},
                    {'start': 40, 'end': 60, 'text': '다음입니다.'}]
        # Never cut the overlap; the whole 60-second passage is now allowed.
        self.assertEqual(windows(segments, 60), [{'startSeconds': 0, 'durationSeconds': 60}])

    def test_long_complete_sentences_are_allowed_without_padding(self):
        for length in (36, 51, 60, 90, 120):
            segments = [{'start': 0, 'end': length, 'text': '온전한 말씀입니다.'}]
            allowed = windows(segments, 150)
            self.assertEqual(allowed, [{'startSeconds': 0, 'durationSeconds': length}])
            self.assertEqual(align(allowed, allowed, 150, segments), allowed)
        for length in (35.99, 120.01):
            self.assertEqual(windows([{'start': 0, 'end': length, 'text': '끝입니다.'}], 150), [])
        self.assertEqual(windows([{'start': 0, 'end': 90, 'text': '이어지는 말씀은'}], 150), [])

    def test_missing_invalid_and_source_bounds(self):
        for value in ([], None, [None], [{'start': 0, 'end': float('nan'), 'text': '끝이다.'}],
                      [{'start': 0, 'end': 40, 'text': ''}]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                windows(value, 180)
        segments = [{'start': 0, 'end': 51, 'text': '끝이다.'}]
        allowed = windows(segments, 51)
        self.assertEqual(align(allowed, allowed, 51, segments), allowed)

    def test_no_safe_windows_never_calls_paid_provider(self):
        with tempfile.TemporaryDirectory() as directory, patch('ai_provider.request') as request:
            with self.assertRaises(ValueError):
                ai.choose([{'start': 0, 'end': 180, 'text': '길고 시간 경계가 없는 대본이다.'}],
                          180, Path(directory), lambda *_: None)
            request.assert_not_called()


if __name__ == '__main__':
    unittest.main()
