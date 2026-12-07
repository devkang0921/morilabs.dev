"""Timing contract, immutable snapshots and actual FFmpeg graph construction.

Command harness assertions are not proof of encoded media. Native filter tests
run only when ffmpeg and ffprobe are installed.
"""
import copy
import itertools
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from ending_slide import normalize_storyboard_snapshot
from queue_worker import validate_request
from slide_timing import TRANSITIONS, normalize_timing, timeline, video_graph
from test_render_execution import RenderExecutionTests


OPTIONS = {
    'introDurationSeconds': 2.5, 'endingDurationSeconds': 6,
    'endingDurations': [1, 15, None], 'transitionEffect': 'fade',
    'introTransition': 'slideleft', 'endingTransitions': ['none', 'slideright', None],
}


class TimingContractTests(unittest.TestCase):
    def test_defaults_and_raw_snapshot_roundtrip(self):
        self.assertEqual(normalize_timing({}), {
            'introDurationSeconds': 2, 'endingDurationSeconds': 5,
            'transitionEffect': 'none', 'introTransition': None})
        job = dict(OPTIONS, endingTexts=['first', ' ', 'last'])
        snapshot = normalize_storyboard_snapshot(job)
        self.assertEqual(normalize_storyboard_snapshot(snapshot), snapshot)
        for key, value in OPTIONS.items():
            self.assertEqual(snapshot[key], value)
        job['endingDurations'] = list(job['endingDurations'])
        snapshot = normalize_storyboard_snapshot(job)
        job['endingDurations'][0] = 9
        self.assertEqual(snapshot['endingDurations'], [1, 15, None])

    def test_missing_and_null_defaults_follow_effective_transitions(self):
        for global_effect in TRANSITIONS:
            for intro_effect in (None, *TRANSITIONS):
                for null_scalars in (False, True):
                    job = {'transitionEffect': global_effect, 'introTransition': intro_effect,
                           'introEnabled': True, 'endingTexts': ['first', '', 'last'],
                           'endingTransitions': ['none', 'slideleft', None],
                           'endingDurations': [None, None, None]}
                    if null_scalars:
                        job.update(introDurationSeconds=None, endingDurationSeconds=None)
                    with self.subTest(job=job):
                        original = copy.deepcopy(job)
                        snapshot = normalize_storyboard_snapshot(job)
                        self.assertEqual(job, original)
                        self.assertEqual(normalize_storyboard_snapshot(dict(job, **snapshot)), snapshot)
                        items, _, _ = timeline(['intro', 'body', 'ending-0', 'ending-1', 'ending-2'],
                                               snapshot['endingTexts'], snapshot, 31)
                        expected_intro = 2 if (intro_effect or global_effect) == 'none' else 2.8
                        expected_ending = 5
                        self.assertEqual(items[0][1], expected_intro)
                        self.assertEqual(items[2][1], 5)
                        self.assertEqual(items[3][1], expected_ending)
                        self.assertEqual(snapshot['endingDurations'][1],
                                         None)

    def test_explicit_durations_are_never_reinterpreted_as_defaults(self):
        for seconds in (0.8, 2, 2.8, 4, 4.8, 15):
            for effect in TRANSITIONS:
                job = {'introDurationSeconds': seconds, 'endingDurationSeconds': seconds,
                       'transitionEffect': effect, 'introTransition': 'none',
                       'endingTexts': ['first', 'second', 'last'],
                       'endingTransitions': ['fade', 'none', None],
                       'endingDurations': [None, 0.8, 15]}
                with self.subTest(seconds=seconds, effect=effect):
                    snapshot = normalize_storyboard_snapshot(job)
                    for key, value in job.items():
                        self.assertEqual(snapshot[key], value)
                    self.assertEqual(normalize_storyboard_snapshot(snapshot), snapshot)
                    items, _, _ = timeline(['ending-0', 'ending-1', 'ending-2'],
                                           snapshot['endingTexts'], snapshot, 31)
                    self.assertEqual([item[1] for item in items], [seconds, 0.8, 15])

    def test_missing_ending_array_resolves_override_defaults(self):
        job = {'transitionEffect': 'fade', 'endingTexts': ['one', 'two'],
               'endingTransitions': ['none', None]}
        snapshot = normalize_storyboard_snapshot(job)
        self.assertNotIn('endingDurations', snapshot)
        self.assertEqual(snapshot['endingDurationSeconds'], 5)
        self.assertEqual(normalize_storyboard_snapshot(snapshot), snapshot)
        job.update(endingDurations=[0.8, 15], endingDurationSeconds=None)
        self.assertEqual(normalize_timing(job)['endingDurations'], [0.8, 15])

    def test_invalid_at_intake_and_render(self):
        from render import validate
        base = {'id': 'job-1', 'phase': 'analyze', 'title': '', 'endingTexts': ['one', ''],
                'status': 'ready', 'upload': {'privacyStatus': 'private', 'autoPublish': False},
                'clip': {'startSeconds': 0, 'durationSeconds': 31}, 'segments': [{'kind': 'sermon'}]}
        invalid_numbers = [True, False, 0, 0.79, 16, float('nan'), float('inf'),
                           -float('inf'), '4', [], {}]
        cases = []
        for key in ('introDurationSeconds', 'endingDurationSeconds'):
            cases.extend({key: value} for value in invalid_numbers)
        for key in ('transitionEffect', 'introTransition'):
            cases.extend({key: value} for value in [True, 1, '', 'Fade', 'wipe', [], {}])
        cases.append({'transitionEffect': None})
        for key in ('endingDurations', 'endingTransitions'):
            cases.extend({key: value} for value in [None, '', [], [None], [None] * 3, {}])
        cases.extend({'endingDurations': [None, value]} for value in invalid_numbers if value is not None)
        cases.extend({'endingTransitions': [None, value]} for value in [True, 1, '', [], {}, 'bad'])
        for options in cases:
            with self.subTest(options=options):
                for validator in (lambda job: validate_request(job, 'job-1'), validate):
                    with self.assertRaises(ValueError):
                        validator(dict(base, **options))
        for key in ('endingDurations', 'endingTransitions'):
            with self.assertRaises(ValueError):
                normalize_timing({key: []})

    def test_all_orders_and_effects(self):
        for order in itertools.permutations(['intro', 'body', 'ending-0']):
            for effect in TRANSITIONS:
                options = normalize_timing({'introDurationSeconds': 2.5,
                                            'endingDurationSeconds': 7, 'transitionEffect': effect})
                items, starts, total = timeline(order, ['one'], options, 30)
                overlap = 0 if effect == 'none' else .4
                self.assertAlmostEqual(total, 39.5 - overlap * 2)
                expected = 0
                for token, seconds, _ in items:
                    self.assertAlmostEqual(starts[token], expected)
                    expected += seconds - overlap
                graph = ';'.join(video_graph(items, ['[a]', '[b]', '[c]']))
                self.assertEqual(graph.count('xfade='), 0 if effect == 'none' else 2)
                if effect != 'none':
                    self.assertIn(f'xfade=transition={effect}:duration=0.4', graph)

    def test_blank_does_not_contribute_boundary_and_last_effect_ignored(self):
        options = normalize_timing(dict(OPTIONS, endingTexts=['first', '', 'last']))
        items, starts, total = timeline(['intro', 'ending-1', 'ending-0', 'body', 'ending-2'],
                                        ['first', '', 'last'], options, 31)
        self.assertEqual([item[0] for item in items], ['intro', 'ending-0', 'body', 'ending-2'])
        self.assertAlmostEqual(starts['body'], 3.1)
        self.assertAlmostEqual(total, 39.7)
        graph = ';'.join(video_graph(items, ['[i]', '[e0]', '[b]', '[e2]']))
        self.assertEqual(graph.count('xfade='), 2)
        self.assertIn('concat=n=2', graph)
        self.assertNotIn('transition=slideright', graph)
        items, _, total = timeline(['body'], [], normalize_timing({'transitionEffect': 'fade'}), 31)
        self.assertEqual(total, 31)
        self.assertNotIn('xfade', ';'.join(video_graph(items, ['[main]'])))


class TimingRenderTests(unittest.TestCase):
    def setUp(self):
        self.h = RenderExecutionTests('test_blank_has_no_ending_and_completion_persists')
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)

    def test_mixed_transitions_duration_audio_music_subtitles_and_indices(self):
        h = self.h
        subtitle = h.root / 'subtitles.srt'
        subtitle.write_text('1\n00:00:06,000 --> 00:00:07,000\nCaption\n')
        h.job['clip'].update(durationSeconds=36, subtitles=str(subtitle))
        h.job.update(OPTIONS, introEnabled=True, speed=1.2, endingTexts=['first', '', 'last'],
                     storyboardOrder=['ending-2', 'intro', 'ending-1', 'body', 'ending-0'])
        # 6 + 2.5 + 30 + 1 minus three overlaps (last ending's none is ignored).
        info = copy.deepcopy(h.info)
        info['format']['duration'] = '38.3'
        source = {'streams': [{'codec_type': 'audio'}], 'format': {'duration': '120'}}
        from render import render
        with patch('render.probe', side_effect=lambda p: source if Path(p) == h.source else info), \
                patch('render.subprocess.run', side_effect=h.encoder), \
                patch('render.korean_font', return_value=h.source), \
                patch('render.music_path', return_value=h.source), \
                patch('render.Path.home', return_value=h.root):
            result = render(h.job, h.output)
        graph = h.command[h.command.index('-filter_complex') + 1]
        self.assertAlmostEqual(result['bodyStartSeconds'], 7.7)
        self.assertAlmostEqual(result['durationSeconds'], 38.3)
        self.assertIn('atempo=1.2,asetpts=N/SR/TB,afade=t=in:st=0:d=0.080000000,', graph)
        self.assertIn('afade=t=out:st=29.850000000:d=0.150000000,adelay=7700:all=1', graph)
        self.assertIn('[4:a:0]aresample=48000', graph)
        self.assertIn('atrim=duration=38.300000000', graph)
        self.assertIn('[5:v]', graph)  # audio-only body input, not duration-derived index
        self.assertIn('trim=duration=2.5', graph)
        self.assertIn('trim=duration=6', graph)
        self.assertIn('trim=duration=1', graph)
        self.assertIn('setpts=PTS*1.2,ass=captions.ass', graph)
        self.assertIn('offset=5.600000000', graph)
        self.assertIn('offset=7.700000000', graph)
        self.assertIn('offset=37.300000000', graph)
        self.assertIn('[speech][bed]amix', graph)
        for key, value in OPTIONS.items():
            self.assertEqual(result[key], value)

    def test_auto_defaults_reach_render_after_snapshot_roundtrip(self):
        h = self.h
        h.job.update(introEnabled=True, introDurationSeconds=None, endingDurationSeconds=None,
                     transitionEffect='fade', introTransition='none',
                     endingTexts=['one', '', 'two'], endingTransitions=['none', None, 'fade'])
        snapshot = normalize_storyboard_snapshot(h.job)
        h.job.update(snapshot)
        h.job.update(normalize_storyboard_snapshot(h.job))
        info = copy.deepcopy(h.info)
        # Intro hard cut, body fade, first ending hard cut, final effect has no overlap.
        info['format']['duration'] = '42.6'
        result = h.run_render(info)
        graph = h.command[h.command.index('-filter_complex') + 1]
        self.assertEqual(result['introDurationSeconds'], 2)
        self.assertEqual(result['endingDurationSeconds'], 5)
        self.assertNotIn('endingDurations', result)
        self.assertEqual(result['bodyStartSeconds'], 2)
        self.assertEqual(graph.count('xfade='), 1)
        self.assertIn('trim=duration=2,', graph)
        self.assertEqual(graph.count('trim=duration=5,'), 2)
        self.assertIn('duration=0.4:offset=32.600000000', graph)

    def test_no_effect_keeps_concat_and_custom_durations(self):
        h = self.h
        h.job.update(introEnabled=True, introDurationSeconds=3,
                     endingTexts=['one'], endingDurationSeconds=5.5)
        info = copy.deepcopy(h.info)
        info['format']['duration'] = '39.5'
        result = h.run_render(info)
        graph = h.command[h.command.index('-filter_complex') + 1]
        self.assertIn('[intro][main][ending0]concat=n=3', graph)
        self.assertNotIn('xfade=', graph)
        self.assertEqual(result['bodyStartSeconds'], 3)


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),
                     'Native FFmpeg/FFprobe unavailable; graph mocks are not rendering proof')
class NativeTransitionTests(unittest.TestCase):
    def test_actual_five_second_ending_defaults_all_transitions(self):
        for effect in TRANSITIONS:
            with self.subTest(effect=effect), tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
                options = normalize_storyboard_snapshot({
                    'endingTexts': ['first', 'second'], 'transitionEffect': effect})
                items, _, _ = timeline(['body', 'ending-0', 'ending-1'],
                                       options['endingTexts'], options, 1.5)
                self.assertEqual([item[1] for item in items], [1.5, 5, 5])
                command = ['ffmpeg', '-v', 'error', '-y', '-filter_complex_threads', '1']
                for color, (_, seconds, _) in zip(('red', 'green', 'blue'), items):
                    command += ['-f', 'lavfi', '-i', f'color=c={color}:s=96x160:r=30:d={seconds}']
                graph = ';'.join(video_graph(items, [f'[{i}:v]' for i in range(3)]))
                output = Path(directory) / 'default-five.mp4'
                subprocess.run(command + ['-filter_complex', graph, '-map', '[v]',
                                          '-c:v', 'mpeg4', str(output)], check=True, capture_output=True)
                result = json.loads(subprocess.check_output([
                    'ffprobe', '-v', 'quiet', '-show_format', '-of', 'json', str(output)]))
                expected = 11.5 - (0.8 if effect != 'none' else 0)
                self.assertAlmostEqual(float(result['format']['duration']), expected, delta=.08)

    def test_actual_filters_all_effects_and_mixed_cuts(self):
        for effects in (['fade', 'slideleft', 'slideright', 'none'],
                        ['slideup', 'slidedown', 'wipeleft', 'none'],
                        ['wiperight', 'none', 'slideup', 'fade'],
                        ['slideleft', 'none', 'slideright', 'fade'], ['none'] * 4):
            with self.subTest(effects=effects), tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
                items = [(str(i), 1.5, effect) for i, effect in enumerate(effects)]
                command = ['ffmpeg', '-v', 'error', '-y', '-filter_complex_threads', '1']
                for color in ('red', 'green', 'blue', 'white'):
                    command += ['-f', 'lavfi', '-i', f'color=c={color}:s=96x160:r=30:d=1.5']
                graph = ';'.join(video_graph(items, [f'[{i}:v]' for i in range(4)]))
                output = Path(directory) / 'test.mp4'
                subprocess.run(command + ['-filter_complex', graph, '-map', '[v]',
                                          '-c:v', 'mpeg4', str(output)], check=True, capture_output=True)
                result = json.loads(subprocess.check_output([
                    'ffprobe', '-v', 'quiet', '-show_format', '-of', 'json', str(output)]))
                expected = 6 - .4 * sum(effect != 'none' for effect in effects[:-1])
                self.assertAlmostEqual(float(result['format']['duration']), expected, delta=.08)


if __name__ == '__main__':
    unittest.main()
