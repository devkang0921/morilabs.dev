"""Heading/body contracts; no paid providers or external encoder required."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from candidate_pipeline import execute, validate_selection
from ending_slide import (ending_layout, normalize_ending_parts, normalize_endings,
                          normalize_slide_options, normalize_storyboard_snapshot,
                          write_ending_ass)
from queue_worker import validate_request


class EndingTitleTests(unittest.TestCase):
    def test_wide_latin_fits_and_korean_words_stay_whole(self):
        from ending_slide import text_width_units
        lines = ending_layout('WMWM@@ ' * 14, 'WMWM@@ ' * 30, 120)
        for line in lines:
            units = sum(text_width_units(char, True) for char in line['text'])
            self.assertLessEqual(units * line['size'] * .55, 980)
        korean = ending_layout('성육신의 의미', '예수님의 이 땅에 오심은 하나님의 계획과 약속에서 비롯되었다.', 120)
        self.assertEqual(' '.join(line['text'] for line in korean if not line['bold']),
                         '예수님의 이 땅에 오심은 하나님의 계획과 약속에서 비롯되었다.')

    def test_missing_and_legacy_first_separator_only(self):
        self.assertEqual(normalize_ending_parts({}), [])
        self.assertEqual(normalize_ending_parts({'endingText': '제목\n\n본문\n\n마침'}),
                         [('제목', '본문\n\n마침')])
        for body in ('한 줄', '첫 줄\n둘째 줄\n\n본문', '첫 줄\n둘째 줄'):
            with self.subTest(body=body):
                self.assertEqual(normalize_ending_parts({'endingTexts': [body]}), [('', body)])
        # Legacy combined strings retain their historical 300-character bound,
        # not the new explicit heading bound; no migration/paid regeneration.
        self.assertEqual(normalize_ending_parts({'endingTexts': ['가' * 101 + '\n\n본문']})[0][0],
                         '가' * 101)

    def test_explicit_empty_heading_suppresses_legacy_split(self):
        body = '제목 아님\n\n본문 그대로'
        self.assertEqual(normalize_ending_parts({'endingTexts': [body], 'endingTitles': ['']}),
                         [('', body)])
        self.assertEqual(normalize_ending_parts({'endingTexts': ['', '본문'],
                                                'endingTitles': ['제목만', '제목']}),
                         [('제목만', ''), ('제목', '본문')])
        self.assertEqual(normalize_endings({'endingTexts': ['', ''], 'endingTitles': ['제목', '']}),
                         ['제목'])

    def test_explicit_types_lengths_unicode_controls(self):
        for invalid in (None, '', {}, [None], [1], [True], [], ['', ''], ['가' * 101], ['x\x00']):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_storyboard_snapshot({'endingTexts': ['본문'], 'endingTitles': invalid})
        for invalid in ({'endingTitles': []}, {'endingText': '', 'endingTitles': ['']},
                        {'endingTexts': None, 'endingTitles': []},
                        {'endingTexts': [None], 'endingTitles': ['']},
                        {'endingTexts': ['가' * 301], 'endingTitles': ['']}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_storyboard_snapshot(invalid)
        for title in ('가' * 100, '😀' * 100):
            self.assertEqual(normalize_ending_parts({'endingTexts': ['b' * 300],
                                                     'endingTitles': [title]}), [(title, 'b' * 300)])
        self.assertEqual(normalize_ending_parts({'endingTexts': [], 'endingTitles': []}), [])

    def test_snapshot_preserves_raw_index_styles_and_legacy_absence(self):
        job = {'endingTexts': ['', '', '본문'], 'endingTitles': ['제목만', '', '제목'],
               'endingBackgroundIds': ['forest', None, 'sky'],
               'endingFontIds': ['nanum-myeongjo', None, 'nanum-gothic'],
               'endingFontSizes': [64, None, 48], 'endingDurations': [4, 5, 6],
               'endingTransitions': ['fade', None, 'none'],
               'storyboardOrder': ['ending-2', 'ending-1', 'body', 'ending-0']}
        original = copy.deepcopy(job)
        snapshot = normalize_storyboard_snapshot(job)
        self.assertEqual(snapshot, normalize_storyboard_snapshot(snapshot))
        for key, value in original.items():
            self.assertEqual(snapshot[key], value)
        self.assertEqual(job, original)
        compact = normalize_slide_options(job)
        self.assertEqual(compact['endingBackgroundIds'], ['forest', 'sky'])
        self.assertEqual(compact['endingFontIds'], ['nanum-myeongjo', 'nanum-gothic'])
        self.assertEqual(compact['endingFontSizes'], [64, 48])
        legacy = normalize_storyboard_snapshot({'endingTexts': ['제목\n\n본문', '']})
        self.assertNotIn('endingTitles', legacy)
        self.assertEqual(legacy['endingTexts'], ['제목\n\n본문', ''])

    def test_intake_and_selection_preserve_explicit_pair(self):
        design = {'title': '설교', 'endingTexts': ['', '본문'], 'endingTitles': ['제목만', '제목']}
        manifest = validate_request(dict(design, id='job-1', phase='analyze'), 'job-1')
        selection = validate_selection({'candidateId': '1', 'backgroundId': 'sky',
                                        'musicId': 'none', 'design': design}, [{'id': '1'}])
        for record in (manifest, selection['design']):
            self.assertEqual(record['endingTitles'], design['endingTitles'])
            self.assertEqual(record['endingTexts'], design['endingTexts'])
        self.assertEqual(manifest['storyboardOrder'], ['body', 'ending-0', 'ending-1'])

    def test_final_manifest_does_not_inherit_titles_for_legacy_design(self):
        candidates = [{'id': '1', 'startSeconds': 10, 'durationSeconds': 36}]
        for explicit in (False, True):
            with self.subTest(explicit=explicit), tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temp:
                job = Path(temp)
                design = {'title': '설교', 'endingTexts': ['새 제목\n\n새 본문']}
                if explicit:
                    design['endingTitles'] = ['명시 제목']
                manifest = {'title': '설교', 'endingTexts': [''], 'endingTitles': ['이전 제목'],
                            'backgroundId': 'sky', 'clip': {'source': '/unused'}}
                selection = {'candidateId': '1', 'backgroundId': 'sky', 'musicId': 'none', 'design': design}
                for name, value in (('manifest.json', manifest), ('candidates.json', candidates),
                                    ('selection.snapshot.json', selection)):
                    (job / name).write_text(json.dumps(value))
                with patch('candidate_pipeline.render') as encoder:
                    execute(job, 'final')
                final = encoder.call_args.args[0]
                self.assertEqual(final.get('endingTitles'), design.get('endingTitles'))
                self.assertEqual(final['endingTexts'], design['endingTexts'])
                self.assertEqual(json.loads((job / 'final-render-manifest.json').read_text()), final)

    def test_heading_shrinks_independently_before_wrapping_with_unicode_and_fonts(self):
        from ending_slide import FONT_OPTIONS
        headings = ['성육신의 의미와 하나님의 약속을 기억합니다', 'WIDE LATIN MWM @@@ 12345',
                    'Cafe\u0301 은혜와 사랑 信仰を守る', '믿음\n  소망   사랑', '𝑨𝑩𝑪 Ωμέγα 은혜']
        for heading in headings:
            with self.subTest(heading=heading):
                rows = ending_layout(heading, '본문 크기는 유지합니다.', 65)
                titles = [row for row in rows if row['bold']]
                body = [row for row in rows if not row['bold']]
                self.assertEqual(len(titles), 1)
                self.assertTrue(all(row['size'] == 65 for row in body))
                self.assertGreaterEqual(titles[0]['size'], 24)
                title_bottom = titles[-1]['y'] + titles[-1]['size'] * 1.3 / 2
                body_top = body[0]['y'] - body[0]['size'] * 1.3 / 2
                self.assertAlmostEqual(body_top - title_bottom, 48)
        long_rows = ending_layout('W' * 100, '본문', 65)
        self.assertGreater(len([row for row in long_rows if row['bold']]), 1)
        self.assertTrue(all(row['size'] == 24 for row in long_rows if row['bold']))
        self.assertTrue(all(row['size'] == 65 for row in long_rows if not row['bold']))
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            path = Path(directory) / 'ending.ass'
            for font_id, (_, family) in FONT_OPTIONS.items():
                for align, anchor in [('left', 50), ('center', 540)]:
                    with self.subTest(font=font_id, align=align):
                        write_ending_ass(path, headings[0], '본문 크기', font_id=font_id,
                                         font_size=65, text_align=align, explicit=True)
                        text = path.read_text()
                        self.assertIn('Style: Default,' + family + ',', text)
                        self.assertIn(r'\pos(' + str(anchor) + ',', text)
                        self.assertIn(r'\fs65\b0', text)
                        self.assertEqual(text.count(r'\b1}'), 1)

    def test_geometry_gap_safe_bounds_and_ass_escape(self):
        self.assertEqual([row['size'] for row in ending_layout('제목', '본문')], [95, 76])
        lines = ending_layout('제목', '본문', 54)
        self.assertEqual([line['bold'] for line in lines], [True, False])
        self.assertEqual([line['size'] for line in lines], [68, 54])
        title_bottom = lines[0]['y'] + lines[0]['size'] * 1.3 / 2
        body_top = lines[1]['y'] - lines[1]['size'] * 1.3 / 2
        self.assertAlmostEqual(body_top - title_bottom, 48)
        for heading, body in (('가' * 100, '나' * 300), ('제목만', ''), ('', '본문만'),
                              ('제\n' * 49, '본문'), ('', '')):
            with self.subTest(heading=heading, body=body):
                rows = ending_layout(heading, body, 120)
                for row in rows:
                    self.assertGreaterEqual(row['y'] - row['size'] * 1.3 / 2, 310)
                    self.assertLessEqual(row['y'] + row['size'] * 1.3 / 2, 1610)
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temp:
            path = Path(temp) / 'ending.ass'
            write_ending_ass(path, r'{제목}\값', '본문')
            ass = path.read_text()
            self.assertIn(r'\b1}', ass)
            self.assertIn(r'\b0}', ass)
            self.assertIn('｛제목｝＼값', ass)
            self.assertNotIn(r'{제목}\값', ass)
            write_ending_ass(path, '제목만', '')
            self.assertEqual(path.read_text().count('Dialogue:'), 1)
            write_ending_ass(path, '', '제목 아닌 본문\n\n마침', explicit=True)
            ass = path.read_text()
            self.assertEqual(ass.count('Dialogue:'), 3)
            self.assertNotIn(r'\b1}', ass)
            self.assertIn(r'\pos(540,960.00)\fs76\b0}', ass)


if __name__ == '__main__':
    unittest.main()
