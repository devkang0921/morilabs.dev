"""Observed timing, legacy fallback and final body-clock regressions."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
import unicodedata
from unittest.mock import patch

from body_edit import retime_srt
from candidate_captions import captions_from_transcript, read_srt, write_srt
from caption_layout import LINE_UNITS, MAX_LINES, pages, write_caption_ass
from caption_timing import prepare_captions, timed_pages, timing_units
from ending_slide import write_ass
import test_render_execution


def text_units(text):
    return sum(0 if unicodedata.combining(char) else
               (2 if unicodedata.east_asian_width(char) in 'WF' else 1) for char in text)


class CaptionTimingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source, self.target = self.root / 'source.srt', self.root / 'paged.srt'
        self.words = ['첫번째말씀', '두번째말씀', '세번째말씀', '네번째말씀',
                      '다섯번째말씀', '여섯번째말씀', '마지막말씀']
        # Deliberately unequal speech intervals: proportional timing is wrong.
        self.units = [dict(start=start, end=end, text=text) for text, start, end in
                      zip(self.words, [0, 1, 2, 10, 12, 15, 19], [1, 2, 4, 11, 14, 18, 20])]
        self.cue = dict(start=0, end=20, text=' '.join(self.words) + '!')
        write_srt(self.source, [self.cue])

    def test_uses_observed_boundaries_and_preserves_manual_punctuation(self):
        result = timed_pages(self.cue, self.units)
        self.assertGreater(len(result), 1)
        self.assertEqual(''.join(''.join(c['text'].split()) for c in result),
                         ''.join(self.cue['text'].split()))
        self.assertTrue(all(c['start'] in [u['start'] for u in self.units] for c in result))
        self.assertTrue(all(c['end'] in [u['end'] for u in self.units] for c in result))
        self.assertNotEqual(result[0]['end'], pages(self.cue)[0]['end'])
        for cue in result:
            self.assertLessEqual(len(cue['text'].splitlines()), MAX_LINES)
            self.assertTrue(all(text_units(line) <= LINE_UNITS for line in cue['text'].splitlines()))

    def test_absolute_clock_and_nested_words(self):
        absolute = [dict(row, start=row['start'] + 175.11, end=row['end'] + 175.11)
                    for row in self.units]
        result = timing_units({'clock': 'source', 'segments': [{'words': absolute}]}, 175.11, 44.72)
        for actual, expected in zip(result, self.units):
            self.assertAlmostEqual(actual['start'], expected['start'])
            self.assertAlmostEqual(actual['end'], expected['end'])
        word = {'word': '말씀', 'start': 0, 'end': 1}
        self.assertEqual(timing_units({'clock': 'clip', 'words': [word]}, 175.11, 20)[0]['text'], '말씀')

    def test_invalid_timing_does_not_silently_fabricate_boundaries(self):
        values = [[], {}, {'clock': 'guess', 'segments': []},
                  {'clock': 'clip', 'words': [{'start': True, 'end': 2, 'word': 'x'}]},
                  {'clock': 'clip', 'words': [{'start': 0, 'end': float('nan'), 'word': 'x'}]},
                  {'clock': 'clip', 'words': [{'start': 2, 'end': 1, 'word': 'x'}]},
                  {'clock': 'clip', 'words': [{'start': 0, 'end': 1, 'word': ''}]},
                  {'clock': 'clip', 'words': [{'start': 0, 'end': 2, 'word': 'x'},
                                            {'start': 1, 'end': 3, 'word': 'y'}]}]
        for value in values:
            with self.subTest(value=value), self.assertRaises(ValueError):
                timing_units(value, 0, 20)

    def test_missing_or_mismatched_or_coarse_timing_is_explicit(self):
        original = self.source.read_bytes()
        result = prepare_captions(self.source, self.target, 20)
        self.assertEqual(result['mode'], 'approximate')
        self.assertEqual(result['approximateCues'], 1)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertIsNone(timed_pages(dict(self.cue, text='수정한 말씀 ' + self.cue['text']), self.units))
        self.assertIsNone(timed_pages(self.cue, [self.cue]))
        with self.assertRaisesRegex(ValueError, 'missing, mismatched, or too coarse'):
            prepare_captions(self.source, self.target, 20, require_timing=True)
        with self.assertRaises(ValueError):
            prepare_captions(self.source, self.target, 20, require_timing='true')

    def test_short_original_cue_keeps_original_clock(self):
        write_srt(self.source, [dict(start=1.1, end=2.4, text='짧은 말씀')])
        result = prepare_captions(self.source, self.target, 20, require_timing=True)
        self.assertEqual(result['source'], 'srt')
        self.assertEqual(result['mode'], 'timestamp-backed')
        self.assertEqual(read_srt(self.source, 20), read_srt(self.target, 20))
        self.assertEqual(self.source.read_bytes(), self.target.read_bytes())

    def test_sidecar_and_cached_transcript(self):
        timing = self.root / 'timing.json'
        timing.write_text(json.dumps({'clock': 'clip', 'segments': self.units}))
        result = prepare_captions(self.source, self.target, 20, timing_path=timing, require_timing=True)
        self.assertEqual(result['alignedCues'], 1)
        self.assertEqual(result['mode'], 'timestamp-backed')
        timing.write_text(json.dumps(self.units))
        result = prepare_captions(self.source, self.target, 20, cached_transcript=timing, require_timing=True)
        self.assertEqual(result['source'], 'source-transcript')
        timing.write_text('not json')
        with self.assertRaises(ValueError):
            prepare_captions(self.source, self.target, 20, timing_path=timing)
        result = prepare_captions(self.source, self.target, 20, cached_transcript=timing)
        self.assertEqual(result['source'], 'source-transcript-unusable')
        self.assertEqual(result['mode'], 'approximate')
        with self.assertRaises(ValueError):
            prepare_captions(self.source, self.target, 20,
                             cached_transcript=timing, require_timing=True)

    def test_observed_companion_preserves_coarse_source_transcript(self):
        transcript = self.root / 'transcript.source.json'
        transcript.write_text(json.dumps([self.cue]))
        before = transcript.read_bytes()
        observed = self.root / 'caption-timing.json'
        observed.write_text(json.dumps({'clock': 'source', 'words': self.units}))
        result = prepare_captions(self.source, self.target, 20,
                                  cached_transcript=transcript, require_timing=True)
        self.assertEqual(result['approximateCues'], 0)
        self.assertEqual(transcript.read_bytes(), before)

    def test_paginate_before_trim_never_restarts_long_cue(self):
        timing = self.root / 'timing.json'
        timing.write_text(json.dumps({'clock': 'clip', 'words': self.units}))
        prepare_captions(self.source, self.target, 20, timing_path=timing)
        trimmed = self.root / 'trimmed.srt'
        retime_srt(self.target, trimmed, [[0, 4], [10, 20]], 1.2)
        actual = read_srt(trimmed, 20)
        self.assertEqual(actual[0]['start'], 0)
        self.assertNotIn(self.words[0], actual[-1]['text'])
        self.assertIn(self.words[-1], actual[-1]['text'])
        self.assertAlmostEqual(actual[-1]['end'], 14 / 1.2, places=3)
        ass = self.root / 'captions.ass'
        write_caption_ass(trimmed, ass, 20, 'NanumGothic', pre_paged=True)
        self.assertEqual(ass.read_text().count('Dialogue:'), len(actual))

    def test_title_grows_and_long_title_stays_inside_band(self):
        target = self.root / 'title.ass'
        write_ass(target, '낮은 곳으로', title=True)
        self.assertNotIn(r'\N', target.read_text().split('Dialogue:')[1])
        self.assertIn('낮은 곳으로', target.read_text())
        write_ass(target, '첫째 줄\n둘째 줄', title=True)
        self.assertIn(r'첫째 줄\N둘째 줄', target.read_text().split('Dialogue:')[1])
        self.assertIn(r'\pos(540,388)', target.read_text())
        write_ass(target, '긴 제목을 화면에 맞춰 표시합니다 ' * 12, title=True)
        text = target.read_text()
        size = int(text.split('Style: Default,NanumGothic,')[1].split(',')[0])
        body = text.split(r'\pos(540,388)}')[1].splitlines()[0].split(r'\N')
        self.assertLess(size, 180)
        self.assertLessEqual(len(body) * size * 1.3, 480)
        self.assertTrue(all(text_units(line) * size * .55 <= 920 for line in body))

    def test_explicit_body_title_keeps_two_lines_and_unbroken_title_prefers_one(self):
        title = '[너는복이될지라]\n5.영적 알츠하이머'
        target = self.root / 'title.ass'
        for source in (title, title.replace('\n', '\r\n'), unicodedata.normalize('NFD', title)):
            write_ass(target, source, title=True)
            dialogue = target.read_text().split(r'\pos(540,388)}')[1].splitlines()[0]
            self.assertEqual(dialogue, title.replace('\n', r'\N'))
            self.assertEqual(dialogue.count(r'\N'), 1)
        write_ass(target, title.replace('\n', ' '), title=True)
        self.assertNotIn(r'\N', target.read_text().split('Dialogue: ', 1)[1])

    def test_partial_word_observations_never_drop_later_phrases_or_manual_corrections(self):
        text = '처음 말씀입니다. 다음 구절을 빠뜨리면 안 됩니다.'
        segments = [{'start': 10, 'end': 20, 'text': text,
                     'words': [{'text': '처음', 'start': 10.2, 'end': 10.7},
                               {'text': '말씀입니다.', 'start': 10.8, 'end': 11.5}]}]
        candidate = {'startSeconds': 10, 'durationSeconds': 10}
        captions = captions_from_transcript(segments, candidate)
        self.assertEqual(captions, [{'start': 0, 'end': 10, 'text': text}])
        cached = self.root / 'transcript.source.json'
        cached.write_text(json.dumps(segments))
        before = cached.read_bytes()
        for reviewed in (text, text.replace('처음', '교정된 첫')):
            write_srt(self.source, [dict(captions[0], text=reviewed)])
            result = prepare_captions(self.source, self.target, 10, clip_start=10,
                                      cached_transcript=cached, font_size=120)
            self.assertEqual(result['alignedCues'], 0)
            actual = read_srt(self.target, 10)
            self.assertEqual(''.join(row['text'].replace('\n', '').replace(' ', '')
                                     for row in actual), reviewed.replace(' ', ''))
            retimed, ass = self.root / 'retimed.srt', self.root / 'captions.ass'
            retime_srt(self.target, retimed, [[0, 10]], 1.2)
            write_caption_ass(retimed, ass, 10, 'NanumGothic', pre_paged=True)
            for phrase in ('다음', '빠뜨리면', '됩니다.'):
                self.assertIn(phrase, ass.read_text().replace(r'\N', ''))
        self.assertEqual(cached.read_bytes(), before)

    def test_actual_render_consumes_pages_before_trim_and_speed(self):
        h = test_render_execution.RenderExecutionTests('test_blank_has_no_ending_and_completion_persists')
        h.setUp()
        self.addCleanup(h.doCleanups)
        h.job.update(removeSilence=True, speed=1.2, introEnabled=True,
                     introDurationSeconds=2.8, title='낮은 곳으로')
        h.job['clip'].update(subtitles=str(self.source), keepRanges=[[0, 4], [10, 31]])
        timing = self.root / 'timing.json'
        timing.write_text(json.dumps({'clock': 'clip', 'words': self.units}))
        h.job['clip'].update(captionTiming=str(timing), requireCaptionTiming=True)
        info = copy.deepcopy(h.info)
        info['format']['duration'] = str(25 / 1.2 + 2.8)
        captured = []
        def encoder(command, cwd, **kwargs):
            captured.extend(read_srt(Path(cwd) / 'clip.srt', 31))
            h.encoder(command, cwd, **kwargs)
        with patch('render.probe', side_effect=lambda p: h.info if Path(p) == h.source else info), \
                patch('render.subprocess.run', side_effect=encoder), \
                patch('render.korean_font', return_value=h.source), \
                patch('render.Path.home', return_value=h.root):
            from render import render
            result = render(h.job, h.output)
        self.assertEqual(result['captionTiming']['mode'], 'timestamp-backed')
        self.assertEqual(result['bodyStartSeconds'], 2.8)
        self.assertNotIn(self.words[0], captured[-1]['text'])
        graph = h.command[h.command.index('-filter_complex') + 1]
        self.assertIn('setpts=PTS*1.2,ass=captions.ass', graph)
        self.assertIn('drawbox=x=0:y=1268:w=iw:h=652:color=black', graph)
        self.assertIn('atempo=1.2', graph)


if __name__ == '__main__':
    unittest.main()
