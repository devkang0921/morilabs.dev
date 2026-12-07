"""Snapshot validation and renderer command/ASS checks (not visual rendering)."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ending_slide import (BACKGROUND_PATHS, FONT_OPTIONS, FONT_DIRECTORY, korean_font,
                          normalize_font, normalize_ending_backgrounds, normalize_slide_options, wrap_text, write_ass)
from queue_worker import validate_request
from candidate_pipeline import execute
from test_render_execution import RenderExecutionTests


class SlideContractTests(unittest.TestCase):
    def test_missing_normal_and_invalid_font(self):
        self.assertEqual(normalize_font({}), 'nanum-gothic')
        for value in FONT_OPTIONS:
            self.assertEqual(normalize_font({'fontId': value}), value)
        for value in (None, '', 1, [], {}, '../font.ttf', 'NanumGothic'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_font({'fontId': value})

    def test_raw_indices_nulls_and_invalid_backgrounds(self):
        self.assertIsNone(normalize_ending_backgrounds({}))
        request = {'id': 'job-1', 'phase': 'analyze', 'title': 'Title',
                   'endingTexts': ['first', ' ', 'last'],
                   'endingBackgroundIds': ['forest', 'sea', None],
                   'fontId': 'nanum-myeongjo'}
        manifest = validate_request(request, 'job-1')
        self.assertEqual(manifest['endingTexts'], ['first', '', 'last'])
        self.assertEqual(manifest['endingBackgroundIds'], ['forest', 'sea', None])
        self.assertEqual(manifest['fontId'], 'nanum-myeongjo')
        for value in (None, 'sky', [], ['sky'], ['sky', None, 'bad'],
                      ['sky', '../secret', None], ['sky', [], None]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_request(dict(request, endingBackgroundIds=value), 'job-1')
        with self.assertRaises(ValueError):
            normalize_ending_backgrounds({'endingBackgroundIds': []})

    def test_slide_option_defaults_and_strict_raw_alignment(self):
        self.assertEqual(normalize_slide_options({}), {
            'introFontId': None, 'introFontSize': 90, 'introBackgroundId': None})
        request = {'endingTexts': ['one', ' ', 'two'],
                   'introFontId': 'nanum-myeongjo', 'introFontSize': 120,
                   'introBackgroundId': 'sea',
                   'endingFontIds': [None, 'nanum-myeongjo', 'nanum-square-round'],
                   'endingFontSizes': [32, 120, None]}
        result = normalize_slide_options(request)
        self.assertEqual(result['endingFontIds'], [None, 'nanum-square-round'])
        self.assertEqual(result['endingFontSizes'], [32, None])
        for key in ('introFontId', 'introBackgroundId'):
            for value in (False, 90, [], {}, '../font', ''):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    normalize_slide_options({key: value})
        for value in (None, True, False, 90.0, 31, 201, '90', [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_slide_options({'introFontSize': value})
        self.assertEqual(normalize_slide_options({'introFontSize': 200})['introFontSize'], 200)
        for key in ('endingFontIds', 'endingFontSizes'):
            for values in (None, [], [None], 'bad', [None, False, None],
                           [None, 90.0, None], [None, '../font', None]):
                with self.subTest(key=key, values=values), self.assertRaises(ValueError):
                    normalize_slide_options(dict(request, **{key: values}))
            with self.assertRaises(ValueError):
                normalize_slide_options({key: []})
        for value in (31, 121, '54', {}, []):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_slide_options(dict(request, endingFontSizes=[None, value, None]))

    def test_new_alignment_roundtrip_legacy_missing_and_invalid(self):
        from ending_slide import normalize_ending_alignment, write_ending_ass
        self.assertEqual(normalize_ending_alignment({}), 'center')
        request = {'id': 'job-1', 'phase': 'analyze', 'title': 'Title',
                   'fontId': 'nanum-barun-gothic', 'endingFontIds': ['nanum-barun-gothic'],
                   'endingTextAlign': 'left', 'endingTexts': ['본문이다.'],
                   'endingFontSizes': [65]}
        normalized = validate_request(request, 'job-1')
        self.assertEqual(normalized['endingTextAlign'], 'left')
        self.assertEqual(normalized['fontId'], 'nanum-barun-gothic')
        self.assertEqual(normalized['endingFontIds'], ['nanum-barun-gothic'])
        for value in ('right', None, True, 0, [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_slide_options({'endingTextAlign': value})
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            target = Path(directory) / 'ending.ass'
            for alignment, expected in (('left', r'\an4\pos(50,'), ('center', r'\an5\pos(540,')):
                write_ending_ass(target, '은혜를 기억함', '받은 은혜를 기억한다.', font_size=65,
                                 text_align=alignment, explicit=True)
                self.assertIn(expected, target.read_text())
                self.assertIn(r'\fs65', target.read_text())

    def test_exact_installed_font_selection_and_missing(self):
        for identity, (filename, family) in FONT_OPTIONS.items():
            expected = FONT_DIRECTORY / filename
            with patch('ending_slide.subprocess.check_output', return_value=str(expected) + '\n'), \
                    patch('ending_slide.Path.is_file', return_value=True):
                self.assertEqual(korean_font(identity), expected)
            with patch('ending_slide.subprocess.check_output', return_value='/other/font.ttf\n'):
                with self.assertRaises(ValueError):
                    korean_font(identity)
            with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
                ass = Path(directory) / 'slide.ass'
                write_ass(ass, wrap_text('가' * 200, line_units=22), intro=True, font_id=identity)
                text = ass.read_text()
                self.assertIn(f'Style: Default,{family},52,', text)
                self.assertEqual(text.count(r'\N'), 18)
                write_ass(ass, 'ending', font_id=identity)
                self.assertIn(f'Style: Default,{family},54,', ass.read_text())

    def test_candidates_and_final_preserve_snapshot(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            job = Path(directory)
            manifest = validate_request({'id': 'job-1', 'phase': 'analyze', 'title': 'Title',
                                         'fontId': 'nanum-square-round',
                                         'introFontId': 'nanum-myeongjo', 'introFontSize': 88,
                                         'introBackgroundId': 'river',
                                         'introDurationSeconds': 2.5, 'endingDurationSeconds': 5,
                                         'endingDurations': [None, 15, 1],
                                         'transitionEffect': 'fade', 'introTransition': 'none',
                                         'endingTransitions': ['slideleft', None, 'slideright'],
                                         'endingFontIds': [None, 'nanum-gothic', 'nanum-myeongjo'],
                                         'endingFontSizes': [32, 120, None],
                                         'endingTexts': ['one', ' ', 'two'],
                                         'storyboardOrder': ['ending-2', 'body', 'ending-1', 'ending-0'],
                                         'endingBackgroundIds': ['sea', 'bible', None]}, 'job-1')
            (job / 'manifest.json').write_text(json.dumps(manifest))
            chosen = [{'id': str(i + 1), 'startSeconds': i * 36, 'durationSeconds': 31}
                      for i in range(3)]
            info = {'streams': [{'codec_type': 'audio'}], 'format': {'duration': 120}}
            with patch('candidate_pipeline.require_configured'), \
                    patch('candidate_pipeline.probe', return_value=info), \
                    patch('candidate_pipeline.transcribe', return_value=[]), \
                    patch('candidate_pipeline.choose', return_value=chosen), \
                    patch('candidate_pipeline.render', side_effect=lambda _, output, **kw:
                          output.write_bytes(b'preview') if output.parent.parent.name == '.step02-v2' else None) as renderer:
                execute(job, 'analyze')
                candidates = json.loads((job / 'candidates.json').read_text())
                for candidate in candidates:
                    for key in ('introFontId', 'introFontSize', 'introBackgroundId',
                                'endingFontIds', 'endingFontSizes'):
                        self.assertEqual(candidate[key], manifest[key])
                    self.assertEqual(candidate['endingTexts'], [])
                    self.assertEqual(candidate['storyboardOrder'], ['body'])
                    self.assertEqual(candidate['fontId'], 'nanum-square-round')
                    self.assertEqual(candidate['endingBackgroundIds'], ['sea', 'bible', None])
                (job / 'selection.snapshot.json').write_text(json.dumps(
                    {'candidateId': '1', 'speed': 1, 'backgroundId': 'forest', 'musicId': 'none'}))
                execute(job, 'final')
                for call in renderer.call_args_list[3:]:
                    for key in ('introFontId', 'introFontSize', 'introBackgroundId',
                                'endingFontIds', 'endingFontSizes', 'endingTexts', 'storyboardOrder'):
                        self.assertEqual(call.args[0][key], manifest[key])
                    self.assertEqual(call.args[0]['fontId'], 'nanum-square-round')
                    self.assertEqual(call.args[0]['endingBackgroundIds'], ['sea', 'bible', None])
                for key in ('introDurationSeconds', 'endingDurationSeconds', 'endingDurations',
                            'transitionEffect', 'introTransition', 'endingTransitions'):
                    for candidate in candidates:
                        self.assertEqual(candidate[key], manifest[key])
                    for call in renderer.call_args_list[3:]:
                        self.assertEqual(call.args[0][key], manifest[key])
                self.assertEqual(renderer.call_args.args[0]['backgroundId'], 'forest')


class SlideRenderTests(RenderExecutionTests):
    def test_new_ending_left65_lighter_overlay_preserves_intro_and_manual_size(self):
        self.job.update(title='설교', introEnabled=True, endingTexts=['은혜를 기억한다.'],
                        endingTextAlign='left')
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '36'
        def encoder(command, cwd, **kwargs):
            self.encoder(command, cwd, **kwargs)
            text = (Path(cwd) / 'ending-1.ass').read_text()
            self.assertIn(r'\an4\pos(50,', text)
            self.assertIn(r'\fs' + str(self.job.get('endingFontSizes', [65])[0]), text)
        result = self.run_render(info=info, encoder=encoder)
        self.assertEqual(result['endingFontSizes'], [65])
        self.assertEqual(result['endingTextAlign'], 'left')
        filters = self.command[self.command.index('-filter_complex') + 1]
        self.assertEqual(filters.count('black@0.58'), 1)
        self.assertEqual(filters.count('black@0.45'), 1)
        self.job['endingFontSizes'] = [72]
        self.output = self.root / 'manual-size' / 'preview.mp4'
        result = self.run_render(info=info, encoder=encoder)
        self.assertEqual(result['endingFontSizes'], [72])

    def test_overrides_intro_font_and_isolated_fonts_directory(self):
        self.job.update(title='가' * 200, introEnabled=True, fontId='nanum-myeongjo',
                        backgroundId='forest', endingTexts=['first', ' ', 'last'],
                        endingBackgroundIds=['sea', 'bible', None])
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '40'
        def encoder(command, cwd, **kwargs):
            self.encoder(command, cwd, **kwargs)
            work = Path(cwd)
            self.assertEqual([p.name for p in (work / 'fonts').iterdir()], ['font.ttf'])
            self.assertIn('Default,NanumMyeongjo,52,', (work / 'intro.ass').read_text())
            self.assertIn('Default,NanumMyeongjo,54,', (work / 'ending-1.ass').read_text())
        result = self.run_render(info, encoder)
        self.assertEqual(result['fontId'], 'nanum-myeongjo')
        self.assertEqual(result['endingBackgroundIds'], ['sea', 'bible', 'forest'])
        self.assertEqual(self.command.count(str(BACKGROUND_PATHS['forest'])), 2)
        self.assertEqual(self.command.count(str(BACKGROUND_PATHS['sea'])), 1)
        self.assertNotIn(str(BACKGROUND_PATHS['bible']), self.command)
        filters = self.command[self.command.index('-filter_complex') + 1]
        self.assertNotIn('fontsdir=.', filters)

    def test_each_slide_ass_and_background_use_own_options(self):
        self.job.update(title='Existing title', introEnabled=True, fontId='nanum-gothic',
                        introFontId='nanum-myeongjo', introFontSize=120,
                        introBackgroundId='river', backgroundId='forest',
                        endingTexts=['first', ' ', 'last'],
                        endingFontIds=['nanum-square-round', 'nanum-myeongjo', None],
                        endingFontSizes=[32, 120, None],
                        endingBackgroundIds=['sea', 'bible', None])
        subtitle = self.root / 'subtitles.srt'
        subtitle.write_text('1\n00:00:00,000 --> 00:00:01,000\nSubtitle\n')
        self.job['clip']['subtitles'] = str(subtitle)
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '40'
        def encoder(command, cwd, **kwargs):
            self.encoder(command, cwd, **kwargs)
            work = Path(cwd)
            # The body title now fits one line before considering wrapping.
            self.assertNotIn(r'\N', (work / 'title.ass').read_text())
            for filename, family, size in (('title', 'NanumGothic', 118),
                                          ('intro', 'NanumMyeongjo', 120),
                                          ('ending-1', 'NanumSquareRound', 32),
                                          ('ending-2', 'NanumGothic', 54), ('captions', 'NanumGothic', 78)):
                self.assertIn(f'Style: Default,{family},{size},',
                              (work / (filename + '.ass')).read_text())
            self.assertIn('Existingtitle', (work / 'intro.ass').read_text()
                          .replace(r'\N', '').replace(' ', ''))
            self.assertEqual({p.name for p in (work / 'fonts').iterdir()},
                             {'font.ttf', 'nanum-myeongjo.ttf', 'nanum-square-round.ttf'})
        result = self.run_render(info, encoder)
        self.assertEqual(result['endingFontIds'], ['nanum-square-round', 'nanum-myeongjo', 'nanum-gothic'])
        self.assertEqual(result['endingFontSizes'], [32, 120, 54])
        self.assertEqual(result['introBackgroundId'], 'river')
        for background in ('river', 'sea', 'forest'):
            self.assertEqual(self.command.count(str(BACKGROUND_PATHS[background])), 1)
        filters = self.command[self.command.index('-filter_complex') + 1]
        self.assertIn('ass=captions.ass:fontsdir=fonts', filters)

    def test_invalid_options_fail_before_encoding(self):
        for options in ({'fontId': None}, {'fontId': '../font'},
                        {'introFontSize': True}, {'introFontSize': 90.0},
                        {'introFontId': '../font'}, {'introBackgroundId': False},
                        {'endingFontIds': []}, {'endingFontSizes': []},
                        {'endingTexts': [''], 'endingFontSizes': [31]},
                        {'endingTexts': [''], 'endingFontIds': ['bad']},
                        {'endingBackgroundIds': []},
                        {'endingTexts': [''], 'endingBackgroundIds': ['bad']}):
            original = dict(self.job)
            self.job.update(options)
            with self.assertRaises(ValueError):
                self.run_render()
            self.job = original
        self.assertEqual(self.command, [])


if __name__ == '__main__':
    unittest.main()
