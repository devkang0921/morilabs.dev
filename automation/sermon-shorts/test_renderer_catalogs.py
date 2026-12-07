"""Catalog compatibility and snapshot/filter propagation (no native encoding)."""
import copy
from pathlib import Path
import unittest
from unittest.mock import patch

from ending_slide import FONT_DIRECTORY, FONT_OPTIONS, korean_font, normalize_storyboard_snapshot
from queue_worker import validate_request
from slide_timing import TRANSITIONS, normalize_timing
from test_render_execution import RenderExecutionTests


class RendererCatalogTests(unittest.TestCase):
    def setUp(self):
        self.h = RenderExecutionTests('test_blank_has_no_ending_and_completion_persists')
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)

    def test_exact_catalogs(self):
        self.assertEqual(FONT_OPTIONS, {
            'nanum-gothic': ('NanumGothic.ttf', 'NanumGothic'),
            'nanum-myeongjo': ('NanumMyeongjo.ttf', 'NanumMyeongjo'),
            'nanum-square-round': ('NanumSquareRoundR.ttf', 'NanumSquareRound'),
            'nanum-barun-gothic': ('NanumBarunGothic.ttf', 'NanumBarunGothic'),
            'nanum-square': ('NanumSquareR.ttf', 'NanumSquare'),
            'nanum-gothic-coding': ('NanumGothicCoding.ttf', 'NanumGothicCoding'),
        })
        self.assertEqual(TRANSITIONS, ('none', 'fade', 'slideleft', 'slideright',
                                       'slideup', 'slidedown', 'wipeleft', 'wiperight'))
        self.assertEqual(str(FONT_DIRECTORY), '/usr/share/fonts/truetype/nanum')

    def test_all_catalog_values_survive_raw_snapshots(self):
        for font in FONT_OPTIONS:
            for effect in TRANSITIONS:
                with self.subTest(font=font, effect=effect):
                    request = {
                        'id': 'job-1', 'phase': 'analyze', 'title': 'Title',
                        'fontId': font, 'introFontId': font, 'introEnabled': True,
                        'endingTexts': ['one', '', 'two'],
                        'endingFontIds': [font, None, font],
                        'transitionEffect': effect, 'introTransition': effect,
                        'endingTransitions': [effect, None, effect],
                    }
                    manifest = validate_request(request, 'job-1')
                    snapshot = normalize_storyboard_snapshot(manifest)
                    self.assertEqual(normalize_storyboard_snapshot(dict(manifest, **snapshot)), snapshot)
                    for key in ('introFontId', 'endingFontIds', 'transitionEffect',
                                'introTransition', 'endingTransitions'):
                        self.assertEqual(snapshot[key], request[key])
                    self.assertEqual(manifest['fontId'], font)
                    self.assertEqual(snapshot['introDurationSeconds'], 2 if effect == 'none' else 2.8)
                    self.assertEqual(snapshot['endingDurationSeconds'], 5)

    def test_all_fonts_reach_title_intro_ending_and_subtitle_filters(self):
        h = self.h
        subtitle = h.root / 'subtitles.srt'
        subtitle.write_text('1\n00:00:00,000 --> 00:00:01,000\nCaption\n')
        h.job['clip']['subtitles'] = str(subtitle)
        h.job.update(title='Title', introEnabled=True, endingTexts=['Ending'])
        info = copy.deepcopy(h.info)
        info['format']['duration'] = '36'
        for font, (_, family) in FONT_OPTIONS.items():
            with self.subTest(font=font):
                h.output = h.root / font / 'preview.mp4'
                h.job.update(fontId=font, introFontId=font, endingFontIds=[font])

                def encoder(command, cwd, **kwargs):
                    h.encoder(command, cwd, **kwargs)
                    for name, size in (('title', 180), ('intro', 90), ('ending-1', 54), ('captions', 78)):
                        self.assertIn(f'Style: Default,{family},{size},',
                                      (Path(cwd) / f'{name}.ass').read_text())

                result = h.run_render(info, encoder)
                graph = h.command[h.command.index('-filter_complex') + 1]
                self.assertIn('ass=captions.ass:fontsdir=fonts', graph)
                self.assertEqual(result['fontId'], font)
                self.assertEqual(result['introFontId'], font)
                self.assertEqual(result['endingFontIds'], [font])

    def test_all_effects_reach_filters_with_default_durations(self):
        h = self.h
        del h.job['introDurationSeconds']
        del h.job['endingDurationSeconds']
        h.job.update(introEnabled=True, endingTexts=['one', '', 'two'])
        for effect in TRANSITIONS:
            with self.subTest(effect=effect):
                h.output = h.root / effect / 'preview.mp4'
                h.job.update(transitionEffect=effect, introTransition=effect,
                             endingTransitions=[effect, None, effect])
                info = copy.deepcopy(h.info)
                total = 43 if effect == 'none' else 42.6
                info['format']['duration'] = str(total)
                result = h.run_render(info)
                graph = h.command[h.command.index('-filter_complex') + 1]
                self.assertEqual(graph.count('xfade='), 0 if effect == 'none' else 3)
                if effect != 'none':
                    self.assertEqual(graph.count(f'xfade=transition={effect}:duration=0.4'), 3)
                    self.assertIn('offset=2.400000000', graph)
                    self.assertIn('offset=33.000000000', graph)
                    self.assertIn('offset=37.600000000', graph)
                self.assertEqual(result['introDurationSeconds'], 2 if effect == 'none' else 2.8)
                self.assertEqual(result['endingDurationSeconds'], 5)
                self.assertEqual(result['transitionEffect'], effect)
                self.assertEqual(result['endingTransitions'], [effect, None, effect])
                self.assertAlmostEqual(result['bodyStartSeconds'], 2 if effect == 'none' else 2.4)

    def test_missing_defaults_and_invalid_catalog_values(self):
        self.assertEqual(normalize_timing({}), {
            'introDurationSeconds': 2, 'endingDurationSeconds': 5,
            'transitionEffect': 'none', 'introTransition': None})
        for key in ('fontId', 'introFontId', 'endingFontIds',
                    'transitionEffect', 'introTransition', 'endingTransitions'):
            for value in ('unknown', '', '../file', True, 1, [], {}):
                with self.subTest(key=key, value=value):
                    options = {key: [value] if key.startswith('ending') else value}
                    self.h.job.update(endingTexts=['one'])
                    original = dict(self.h.job)
                    self.h.job.update(options)
                    with self.assertRaises(ValueError):
                        self.h.run_render()
                    self.h.job = original
        self.assertEqual(self.h.command, [])

    def test_registered_but_missing_font_file_fails(self):
        for font, (filename, _) in FONT_OPTIONS.items():
            with self.subTest(font=font), \
                    patch('ending_slide.subprocess.check_output',
                          return_value=str(FONT_DIRECTORY / filename) + '\n'), \
                    patch('ending_slide.Path.is_file', return_value=False):
                with self.assertRaises(ValueError):
                    korean_font(font)


if __name__ == '__main__':
    unittest.main()
