"""Exercise renderer publication/error paths with a deterministic encoder stand-in.

These tests verify file/state/filter construction, not FFmpeg appearance or sound.
"""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from render import render
from review_handoff import metadata
from datetime import datetime, timezone


class RenderExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / 'source'
        self.source.write_bytes(b'original')
        self.output = self.root / 'job-1' / 'preview.mp4'
        self.job = {'introDurationSeconds': 1, 'endingDurationSeconds': 4, 'status': 'ready', 'title': '', 'segments': [{'kind': 'sermon'}],
                    'clip': {'source': str(self.source), 'startSeconds': 0, 'durationSeconds': 31},
                    'upload': {'privacyStatus': 'private', 'autoPublish': False}}
        self.info = {'streams': [{'codec_type': 'video', 'width': 1080, 'height': 1920},
                                 {'codec_type': 'audio'}], 'format': {'duration': '31'}}
        self.command = []
        self.ending = None

    def encoder(self, command, cwd, **kwargs):
        self.command = command
        Path(command[-1]).write_bytes(b'verified-encoding')
        text = Path(cwd) / 'ending-1.ass'
        self.ending = text.read_text().split('Dialogue: ', 1)[1].split(',', 9)[9].rstrip('\n') if text.exists() else None

    def run_render(self, info=None, encoder=None):
        with patch('render.probe', return_value=info or self.info), \
                patch('render.subprocess.run', side_effect=encoder or self.encoder), \
                patch('render.korean_font', return_value=self.source), \
                patch('render.Path.home', return_value=self.root):
            return render(self.job, self.output)

    def test_two_minute_source_excerpt_reaches_renderer_and_overflow_is_rejected(self):
        self.job['clip']['durationSeconds'] = 120
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '120'
        self.run_render(info=info)
        self.assertEqual(float(self.command[self.command.index('-t') + 1]), 120)
        self.assertTrue(self.output.exists())
        for duration in (120.01, float('nan'), None):
            self.job['clip']['durationSeconds'] = duration
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                self.run_render(info=info)

    def test_automatic_final_inclusive_range_and_probe_guard(self):
        for index, (planned, measured) in enumerate([(60, 60), (120, 120), (59, 59), (60, 59.99), (120, 120.01)]):
            self.output = self.root / ('a070feed' + f'{index:024x}') / 'preview.mp4'
            self.job['clip']['durationSeconds'] = planned
            self.info['format']['duration'] = str(measured)
            if 60 <= measured <= 120:
                self.run_render()
                self.assertTrue(self.output.exists())
            else:
                with self.assertRaisesRegex((ValueError, RuntimeError), '60~120'):
                    self.run_render()
                self.assertFalse(self.output.exists())

    def test_execution_cancellation_kills_only_its_encoder_before_publication(self):
        import sys
        import time
        from project_lifecycle import CANCEL_REQUEST, DeletionPending, execute_locked
        self.output.parent.mkdir()
        actual_popen = subprocess.Popen
        processes = []
        def encoder(command, **kwargs):
            # Real child process deliberately stalls without progress output.
            # Cancellation must be polled, not depend on encoded timestamps.
            script = ('from pathlib import Path; import time; '
                      f'Path({str(self.output.parent / CANCEL_REQUEST)!r}).write_text("cancel"); '
                      'time.sleep(30)')
            process = actual_popen([sys.executable, '-c', script], **kwargs)
            processes.append(process)
            return process
        began = time.monotonic()
        with patch('render.probe', return_value=self.info), \
                patch('render.subprocess.Popen', side_effect=encoder), \
                patch('render.korean_font', return_value=self.source), \
                patch('render.Path.home', return_value=self.root):
            with self.assertRaises(DeletionPending):
                execute_locked(self.output.parent, lambda: render(
                    self.job, self.output, progress=lambda value: None))
        self.assertLess(time.monotonic() - began, 5)
        self.assertEqual(len(processes), 1)
        self.assertLess(processes[0].returncode, 0)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.output.with_suffix('.completion.json').exists())
        self.assertTrue(self.source.exists())

    @patch('render.korean_font', new=lambda _: Path(__file__))
    def test_output_missing_audio_is_not_published(self):
        output_info = copy.deepcopy(self.info)
        output_info['streams'] = [stream for stream in output_info['streams']
                                  if stream['codec_type'] != 'audio']
        with patch('render.probe', side_effect=lambda path:
                   self.info if Path(path) == self.source else output_info), \
                patch('render.subprocess.run', side_effect=self.encoder), \
                patch('render.Path.home', return_value=self.root):
            with self.assertRaisesRegex(RuntimeError, 'audio stream missing'):
                render(self.job, self.output)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.output.with_suffix('.completion.json').exists())

    def test_blank_has_no_ending_and_completion_persists(self):
        self.job['endingText'] = ' \n '
        result = self.run_render()
        self.assertEqual(result['durationSeconds'], 31)
        self.assertIsNone(self.ending)
        self.assertNotIn('/assets/backgrounds/', ' '.join(self.command))
        self.assertTrue(self.output.exists())
        completion = self.output.with_suffix('.completion.json')
        record = json.loads(completion.read_text())
        self.assertEqual(record['completedAt'], result['completedAt'])
        self.output.unlink()  # Simulate handoff, then rerender retry.
        second = self.run_render()
        self.assertEqual(second['completedAt'], result['completedAt'])
        self.assertEqual(second['expiresAt'], result['expiresAt'])
        self.assertTrue(self.source.exists())

    def test_nonblank_korean_file_text_no_filter_interpolation(self):
        self.job['endingText'] = '감사합니다 %{n}:\\값'
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '35'
        result = self.run_render(info)
        self.assertEqual(result['durationSeconds'], 35)
        self.assertEqual(self.ending, '감사합니다 %｛n｝:＼값')
        filters = self.command[self.command.index('-filter_complex') + 1]
        self.assertIn('ass=ending-1.ass', filters)
        self.assertIn('force_original_aspect_ratio=increase', filters)
        self.assertIn('black@0.45', filters)
        self.assertNotIn(self.job['endingText'], filters)

    def test_multiple_slides_order_blanks_and_array_override(self):
        self.job['endingTexts'] = ['첫째', '  ', '둘째']
        self.job['endingText'] = 'legacy ignored'
        self.job['useAdminEndingText'] = True  # Explicit array needs no shared setting.
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '39'
        result = self.run_render(info)
        self.assertEqual(result['durationSeconds'], 39)
        self.assertEqual(result['endingTexts'], ['첫째', '', '둘째'])
        self.assertEqual(self.ending, '첫째')
        filters = self.command[self.command.index('-filter_complex') + 1]
        self.assertIn('ending-2.ass', filters)
        self.assertIn('[main][ending0][ending1]concat=n=3', filters)
        self.assertNotIn('[ending2]', filters)

    def test_explicit_title_only_keeps_raw_style_timing_and_order(self):
        self.job.update(endingTexts=['', '', '본문'], endingTitles=['제목만', '', '제목'],
                        endingBackgroundIds=['forest', None, 'sky'],
                        endingFontIds=['nanum-myeongjo', None, 'nanum-gothic'],
                        endingFontSizes=[64, None, 48], endingDurations=[4, 5, 6],
                        storyboardOrder=['ending-2', 'ending-1', 'body', 'ending-0'])
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '41'
        captured = {}

        def encoder(command, cwd, **kwargs):
            self.encoder(command, cwd, **kwargs)
            for path in Path(cwd).glob('ending-*.ass'):
                captured[path.name] = path.read_text()

        result = self.run_render(info, encoder)
        self.assertEqual(result['endingTexts'], ['', '', '본문'])
        self.assertEqual(result['endingTitles'], ['제목만', '', '제목'])
        self.assertEqual(result['bodyStartSeconds'], 6)
        self.assertEqual(result['durationSeconds'], 41)
        filters = self.command[self.command.index('-filter_complex') + 1]
        self.assertIn('[ending1][main][ending0]concat=n=3', filters)
        self.assertIn('trim=duration=4', filters)
        self.assertIn('trim=duration=6', filters)
        self.assertIn('NanumMyeongjo', captured['ending-1.ass'])
        self.assertIn(r'\fs80\b1}', captured['ending-1.ass'])
        self.assertEqual(captured['ending-1.ass'].count('Dialogue:'), 1)
        self.assertEqual(captured['ending-2.ass'].count('Dialogue:'), 2)
        self.assertNotIn('ending-3.ass', captured)

    def test_explicit_empty_heading_uses_new_body_geometry_without_legacy_split(self):
        self.job.update(endingTexts=['첫 문단\n\n둘째 문단'], endingTitles=[''])
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '35'
        result = self.run_render(info)
        self.assertEqual(result['endingTitles'], [''])
        self.assertNotIn(r'\b1}', self.ending)
        self.assertEqual(self.ending.count(r'\b0}'), 3)
        self.assertIn(r'\pos(540,960.00)\fs54\b0}', self.ending)

    def test_disabled_endings_preserve_explicit_titles_without_rendering_them(self):
        self.job.update(endingTexts=[''], endingTitles=['제목만'], endingEnabled=False)
        result = self.run_render()
        self.assertEqual(result['endingTitles'], ['제목만'])
        self.assertEqual(result['endingTexts'], [''])
        self.assertEqual(result['durationSeconds'], 31)
        self.assertIsNone(self.ending)
        self.assertNotIn('ending-1.ass', ' '.join(self.command))

    def test_legacy_heading_is_rendered_without_mutating_raw_metrics(self):
        self.job['endingTexts'] = ['제목\n\n본문']
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '35'
        result = self.run_render(info)
        self.assertEqual(result['endingTexts'], ['제목\n\n본문'])
        self.assertNotIn('endingTitles', result)
        self.assertIn(r'\b1}', self.ending)
        self.assertIn(r'\b0}', self.ending)

    def test_selected_background_reused_for_every_slide(self):
        from ending_slide import BACKGROUND_PATHS
        for background_id in BACKGROUND_PATHS:
            with self.subTest(background_id=background_id):
                self.output = self.root / background_id / 'preview.mp4'
                self.job.update(backgroundId=background_id, endingTexts=['first', 'second'])
                info = copy.deepcopy(self.info)
                info['format']['duration'] = '39'
                result = self.run_render(info)
                self.assertEqual(result['backgroundId'], background_id)
                self.assertEqual(self.command.count(str(BACKGROUND_PATHS[background_id])), 2)
                for other in set(BACKGROUND_PATHS) - {background_id}:
                    self.assertNotIn(str(BACKGROUND_PATHS[other]), self.command)

    def test_missing_background_id_defaults_to_sky(self):
        from ending_slide import BACKGROUND_PATHS
        self.job['endingTexts'] = ['message']
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '35'
        self.assertEqual(self.run_render(info)['backgroundId'], 'sky')
        self.assertIn(str(BACKGROUND_PATHS['sky']), self.command)

    def test_invalid_background_rejected_before_encoding_even_when_blank(self):
        for value in (None, '', 'ocean', '../sky', '../../secret', '/tmp/sky.jpg',
                      'https://example.org/sky.jpg', 'sky.jpg', 'Sky', [], 1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.job['backgroundId'] = value
                self.run_render()
        self.assertEqual(self.command, [])

    @patch('render.korean_font', new=lambda _: Path(__file__))
    def test_missing_asset_fails_only_for_nonblank_slides(self):
        missing = self.root / 'missing.jpg'
        with patch.dict('render.BACKGROUND_PATHS', {'sky': missing}):
            # Use real media validation: blank text must not touch the asset.
            with patch('render.probe', return_value=self.info), \
                    patch('render.subprocess.run', side_effect=self.encoder), \
                    patch('render.Path.home', return_value=self.root):
                self.assertEqual(render(self.job, self.output)['endingTexts'], [])
                self.output = self.root / 'nonblank' / 'preview.mp4'
                self.job['endingTexts'] = ['message']
                with self.assertRaises(FileNotFoundError):
                    render(self.job, self.output)
                self.assertFalse(self.output.exists())

    def test_invalid_slide_arrays_fail_before_encoding(self):
        for value in (None, 'text', ['a'] * 11, [1], ['x' * 301]):
            self.job['endingTexts'] = value
            with self.assertRaises(ValueError):
                self.run_render()
        self.assertFalse(self.output.exists())

    def test_verification_failure_never_publishes_or_starts_clock(self):
        info = copy.deepcopy(self.info)
        info['streams'][0]['width'] = 640
        with self.assertRaises(RuntimeError):
            self.run_render(info)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.output.with_suffix('.completion.json').exists())
        self.assertFalse(list(self.output.parent.glob('shorts-*/preview.mp4')))

    def test_speech_fades_once_after_speed_and_silence_compaction_before_padding(self):
        self.job['clip'].update(durationSeconds=36, keepRanges=[[1, 19], [22, 35]])
        self.job.update(speed=1.2, removeSilence=True)
        info = copy.deepcopy(self.info)
        info['format']['duration'] = str(31 / 1.2)
        source_info = copy.deepcopy(self.info)
        source_info['format']['duration'] = '36'
        with patch('render.probe', side_effect=lambda path: source_info if Path(path) == self.source else info), \
                patch('render.subprocess.run', side_effect=self.encoder), \
                patch('render.korean_font', return_value=self.source), \
                patch('render.Path.home', return_value=self.root):
            result = render(self.job, self.output)
        graph = self.command[self.command.index('-filter_complex') + 1]
        self.assertEqual(graph.count('afade=t=in:'), 1)
        self.assertEqual(graph.count('afade=t=out:'), 1)
        self.assertIn('[bodya]asetpts=PTS-STARTPTS,atempo=1.2,asetpts=N/SR/TB,afade=t=in:st=0:d=0.080000000,', graph)
        self.assertIn('afade=t=out:st=25.683333333:d=0.150000000,asetpts=N/SR/TB,apad,', graph)
        self.assertEqual(result['bodyDurationSeconds'], 31 / 1.2)
        self.assertIn('concat=n=2:v=0:a=1[bodya]', graph)

    def test_speech_fade_small_duration_missing_and_invalid(self):
        from render import speech_boundary_fade
        import re
        for duration in (.01, .1, .23, 1, 31):
            graph = speech_boundary_fade(duration)
            fade_in, start, fade_out = map(float, re.search(
                r'd=([0-9.]+),afade=t=out:st=([0-9.]+):d=([0-9.]+)', graph).groups())
            self.assertGreater(fade_in, 0)
            self.assertGreater(fade_out, 0)
            self.assertGreaterEqual(start + 1e-8, fade_in)
            self.assertAlmostEqual(start + fade_out, duration, places=8)
        for value in (None, True, 0, -1, '31', float('nan'), float('inf')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                speech_boundary_fade(value)

    def test_encoder_failure_never_publishes(self):
        def failed(command, cwd, **kwargs):
            Path(command[-1]).write_bytes(b'partial')
            raise subprocess.CalledProcessError(1, command)
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_render(encoder=failed)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.output.with_suffix('.completion.json').exists())
        self.assertFalse(list(self.output.parent.glob('shorts-*/preview.mp4')))

    def test_admin_snapshot_missing_invalid_and_normal(self):
        self.job['useAdminEndingText'] = True
        with self.assertRaises(FileNotFoundError):
            self.run_render()
        self.output.parent.mkdir()
        settings = self.output.parent / 'ending-settings.json'
        settings.write_text('{"endingText":"","error":"unreadable"}')
        with self.assertRaises(ValueError):
            self.run_render()
        self.job['requestedAt'] = '2020-01-01T00:00:00Z'
        settings.write_text('{"id":"job-1","endingText":"",'
                            '"synchronizedAt":"2020-01-01T00:00:00Z"}')
        self.assertEqual(self.run_render()['endingText'], '')

    def test_stale_or_wrong_job_settings_rejected(self):
        self.job['useAdminEndingText'] = True
        self.job['requestedAt'] = '2020-01-02T00:00:00Z'
        self.output.parent.mkdir()
        settings = self.output.parent / 'ending-settings.json'
        for record in ({'id': 'job-1', 'endingText': '',
                        'synchronizedAt': '2020-01-01T00:00:00Z'},
                       {'id': 'other', 'endingText': '',
                        'synchronizedAt': '2020-01-03T00:00:00Z'},
                       {'id': 'job-1', 'endingText': '',
                        'synchronizedAt': '2999-01-03T00:00:00Z'}):
            settings.write_text(json.dumps(record))
            with self.assertRaises(ValueError):
                self.run_render()
        self.assertFalse(self.output.exists())

    def test_speed_and_music_filters_and_persisted_credit(self):
        from music_catalog import catalog
        available = catalog()[1:]
        if not available:
            self.skipTest('No completed licensed music assets')
        self.job['clip']['durationSeconds'] = 36
        self.job.update(speed=1.2, musicId=available[0]['id'])
        source_info = copy.deepcopy(self.info)
        source_info['format']['duration'] = '120'
        output_info = copy.deepcopy(self.info)
        output_info['format']['duration'] = '30'
        def inspect(path):
            return source_info if Path(path) == self.source else output_info
        with patch('render.probe', side_effect=inspect), \
                patch('render.subprocess.run', side_effect=self.encoder), \
                patch('render.Path.home', return_value=self.root):
            result = render(self.job, self.output)
        filters = self.command[self.command.index('-filter_complex') + 1]
        self.assertIn('atempo=1.2', filters)
        self.assertIn('setpts=PTS/1.2', filters)
        self.assertIn('volume=0.25,', filters)
        self.assertEqual(result['musicVolume'], .25)
        self.assertIn('alimiter=limit=0.95:level=false:latency=true', filters)
        self.assertEqual(result['musicStartSeconds'], 0)
        self.assertEqual(result['musicEnvelope']['bodyGain'], 0.25)
        self.assertIn('amix=inputs=2', filters)
        self.assertIn('[a]aresample=async=1:first_pts=0[continuousa]', filters)
        self.assertIn('[continuousa]', self.command)
        self.assertTrue(result['musicIncluded'])
        self.assertEqual(result['musicAttribution'], '')
        record = json.loads(self.output.with_suffix('.completion.json').read_text())
        self.assertEqual(record['musicAttribution'], '')

    @patch('render.korean_font', new=lambda _: Path(__file__))
    def test_audio_only_uses_selected_photo_as_body(self):
        from ending_slide import BACKGROUND_PATHS
        source_info = {'streams': [{'codec_type': 'audio'}], 'format': {'duration': '120'}}
        def inspect(path):
            return source_info if Path(path) == self.source else self.info
        with patch('render.probe', side_effect=inspect), \
                patch('render.subprocess.run', side_effect=self.encoder), \
                patch('render.Path.home', return_value=self.root):
            render(self.job, self.output)
        self.assertIn(str(BACKGROUND_PATHS['sky']), self.command)
        filters = self.command[self.command.index('-filter_complex') + 1]
        self.assertNotIn('[0:v]', filters)
        self.assertIn('[1:v]', filters)

    def test_old_completion_keeps_clock_without_age_cutoff(self):
        self.output.parent.mkdir()
        self.output.with_suffix('.completion.json').write_text(json.dumps(
            metadata('job-1', '', datetime(2000, 1, 1, tzinfo=timezone.utc))))
        self.run_render()
        self.assertTrue(self.output.exists())
        record = json.loads(self.output.with_suffix('.completion.json').read_text())
        self.assertEqual(record['completedAt'], '2000-01-01T00:00:00Z')
        self.assertIsNone(record['expiresAt'])


if __name__ == '__main__':
    unittest.main()
