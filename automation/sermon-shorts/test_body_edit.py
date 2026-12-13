"""Body edit timeline/native graph and immutable queue revision regression tests."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from body_edit import normalize_silence, ranges_from_detection, validate_ranges, retime_srt, detect_ranges
from body_preview import validate_preview_request
from candidate_pipeline import execute, validate_selection
from review_handoff import persist_completion
import test_candidate_pipeline as queue_tests
import test_render_execution as render_tests


class EditLogicTests(unittest.TestCase):
    def test_boolean_is_strict(self):
        self.assertFalse(normalize_silence({}))
        for value in (True, False):
            self.assertEqual(normalize_silence({'removeSilence': value}), value)
        for value in (None, 0, 1, 'true', [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_silence({'removeSilence': value})

    def test_silence_ranges_padding_and_missing_and_all_silent(self):
        self.assertEqual(ranges_from_detection('', 31), [[0, 31]])
        self.assertEqual(ranges_from_detection('silence_start: 5\nsilence_end: 7', 31),
                         [[0, 5.12], [6.88, 31]])
        self.assertEqual(ranges_from_detection('silence_start: 0\nsilence_end: 2\nsilence_start: 29', 31),
                         [[1.88, 29.12]])
        with self.assertRaises(ValueError):
            ranges_from_detection('silence_start: 0', 31)
        for ranges in ([], [[2, 1]], [[-1, 2]], [[0, 32]], [[0, 2], [1, 3]],
                       [[False, 2]], [[0, float('nan')]]):
            with self.subTest(ranges=ranges), self.assertRaises(ValueError):
                validate_ranges(ranges, 31)

    def test_detection_is_bounded_and_has_fixed_filter(self):
        with patch('body_edit.subprocess.run') as command:
            command.return_value.stderr = ''
            self.assertEqual(detect_ranges('/private/source', 35, 31), [[0, 31]])
        self.assertEqual(command.call_args.kwargs['timeout'], 180)
        self.assertIn('asetpts=PTS-STARTPTS,silencedetect=noise=-35dB:d=0.4', command.call_args.args[0])
        self.assertIn('0:a:0', command.call_args.args[0])
        self.assertNotIn('shell', command.call_args.kwargs)

    def test_subtitles_retime_removed_gaps_and_speed(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            source, target = Path(directory) / 'source.srt', Path(directory) / 'edited.srt'
            source.write_text('1\n00:00:01,000 --> 00:00:03,000\nFirst\n\n'
                              '2\n00:00:04,000 --> 00:00:07,000\nCross gap\n\n'
                              '3\n00:00:05,100 --> 00:00:05,900\nRemoved\n')
            retime_srt(source, target, [[0, 5], [6, 10]], 1.2)
            text = target.read_text()
            self.assertIn('00:00:00,833 --> 00:00:02,500\nFirst', text)
            self.assertIn('00:00:03,333 --> 00:00:04,167\nCross gap', text)
            self.assertIn('00:00:04,167 --> 00:00:05,000\nCross gap', text)
            self.assertNotIn('Removed', text)
            source.write_text('invalid')
            with self.assertRaises(ValueError):
                retime_srt(source, target, [[0, 10]], 1)


class EditedRenderTests(render_tests.RenderExecutionTests):
    def test_video_audio_trim_and_speed_same_timeline(self):
        self.job.update(removeSilence=True, speed=1.2)
        self.job['clip']['keepRanges'] = [[0, 12], [19, 31]]
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '20'
        with patch('render.probe', side_effect=lambda path: self.info if Path(path) == self.source else info), \
                patch('render.korean_font', return_value=self.source), \
                patch('render.subprocess.run', side_effect=self.encoder), \
                patch('render.Path.home', return_value=self.root):
            from render import render
            result = render(self.job, self.output)
        graph = self.command[self.command.index('-filter_complex') + 1]
        self.assertIn('[0:v:0]setpts=PTS-STARTPTS[localv]', graph)
        self.assertIn('[0:a:0]asetpts=PTS-STARTPTS[locala]', graph)
        self.assertIn('[localv]split=2', graph)
        self.assertIn('[locala]asplit=2', graph)
        self.assertIn('trim=start=19.0:end=31.0', graph)
        self.assertIn('atrim=start=19.0:end=31.0', graph)
        self.assertIn('concat=n=2:v=1:a=0[bodyv]', graph)
        self.assertIn('concat=n=2:v=0:a=1[bodya]', graph)
        self.assertIn('[bodya]asetpts=PTS-STARTPTS,atempo=1.2', graph)
        self.assertIn('setpts=PTS/1.2[body]', graph)
        self.assertEqual(result['bodyDurationSeconds'], 20)
        self.assertTrue(result['removeSilence'])
        self.assertEqual(result['durationSeconds'], 20)

    def test_caption_source_clock_compacted_then_speed_applied_once(self):
        self.job.update(removeSilence=True, speed=1.2)
        self.job['clip']['keepRanges'] = [[0, 12], [19, 31]]
        subtitles = self.root / 'source.srt'
        subtitles.write_text('1\n00:00:20,000 --> 00:00:22,000\nKept\n')
        self.job['clip']['subtitles'] = str(subtitles)
        info = copy.deepcopy(self.info)
        info['format']['duration'] = '20'
        captured = []

        def encoder(command, cwd, **kwargs):
            captured.append((Path(cwd) / 'clip.srt').read_text())
            return self.encoder(command, cwd, **kwargs)

        with patch('render.probe', side_effect=lambda path: self.info if Path(path) == self.source else info), \
                patch('render.subprocess.run', side_effect=encoder), \
                patch('render.korean_font', return_value=self.source), \
                patch('render.Path.home', return_value=self.root):
            from render import render
            render(self.job, self.output)
        self.assertIn('00:00:13,000 --> 00:00:15,000', captured[0])
        graph = self.command[self.command.index('-filter_complex') + 1]
        self.assertIn('[text]setpts=PTS*1.2,ass=captions.ass', graph)
        self.assertIn("fontsdir=fonts,setpts=PTS/1.2[main]", graph)

    def test_audio_only_uses_trimmed_background_duration(self):
        self.job.update(removeSilence=True)
        self.job['clip']['keepRanges'] = [[0, 10], [21, 31]]
        output_info = copy.deepcopy(self.info)
        output_info['format']['duration'] = '20'
        source_info = {'streams': [{'codec_type': 'audio'}], 'format': {'duration': '31'}}
        with patch('render.probe', side_effect=lambda path: source_info if Path(path) == self.source else output_info), \
                patch('render.korean_font', return_value=self.source), \
                patch('render.subprocess.run', side_effect=self.encoder), \
                patch('render.Path.home', return_value=self.root):
            from render import render
            result = render(self.job, self.output)
        graph = self.command[self.command.index('-filter_complex') + 1]
        self.assertNotIn('[0:v]', graph)
        self.assertIn('trim=duration=20.0', graph)
        self.assertEqual(result['durationSeconds'], 20)


class BodyPreviewQueueTests(unittest.TestCase):
    def setUp(self):
        self.fixture = queue_tests.PipelineQueueTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.assertEqual(self.fixture.run_queue(), [])
        self.revision = 'a' * 32
        self.request = {'revision': self.revision, 'candidateId': '2', 'speed': 1.2,
                        'removeSilence': True, 'backgroundId': 'sky', 'musicId': 'none'}
        self.public = self.fixture.job / 'body-previews' / self.revision
        self.public.mkdir(parents=True)
        (self.public / 'request.json').write_text(json.dumps(self.request))
        (self.public / 'status.json').write_text(json.dumps({'revision': self.revision, 'status': 'queued'}))
        self.rendered = []
        self.modes = []

    def renderer(self, job, output, **kwargs):
        self.rendered.append(copy.deepcopy(job))
        output.write_bytes(b'verified encoder stand-in')
        persist_completion(output, job.get('title', ''))

    def runner(self, identity, mode, update):
        self.modes.append(mode)
        execute(self.fixture.jobs / identity, mode)
        update()

    def run_queue(self):
        from queue_worker import process_queue
        with patch('body_preview.detect_ranges', return_value=[[0, 12], [19, 36]]), \
                patch('render.render', side_effect=self.renderer), \
                patch('candidate_pipeline.render', side_effect=self.renderer):
            return process_queue(self.fixture.queue, self.fixture.jobs, pipeline_runner=self.runner)

    def test_actual_revision_snapshot_and_final_reuse(self):
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.modes, ['preview'])
        self.assertEqual(json.loads((self.public / 'status.json').read_text())['status'], 'completed')
        self.assertTrue((self.public / 'preview.mp4').is_file())
        self.assertEqual((self.public / 'preview.mp4').stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.rendered[0]['introEnabled'])
        self.assertEqual(self.rendered[0]['storyboardOrder'], ['body'])
        self.assertEqual(self.rendered[0]['speed'], 1.2)
        self.assertEqual(self.rendered[0]['clip']['keepRanges'], [[0, 12], [19, 36]])
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.modes, ['preview'])
        selection = {key: value for key, value in self.request.items() if key != 'revision'}
        selection['bodyPreviewRevision'] = self.revision
        selection['autoUploadYoutube'] = True
        (self.fixture.job / 'selection.json').write_text(json.dumps(selection))
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.modes, ['preview', 'final'])
        self.assertEqual(self.rendered[-1]['clip']['keepRanges'], self.rendered[0]['clip']['keepRanges'])
        self.assertEqual(self.rendered[-1]['clip']['startSeconds'], 60)
        self.assertEqual(self.rendered[-1]['speed'], self.rendered[0]['speed'])
        state = json.loads((self.fixture.job / 'status.json').read_text())
        self.assertEqual(state['youtubeUpload']['status'], 'not_configured')
        self.assertEqual(state['youtubeUpload']['privacyStatus'], 'private')
        self.assertTrue(state['selection']['autoUploadYoutube'])
        self.assertEqual(state['finalPreviewFile'], 'final-preview.mp4')
        self.assertEqual((self.fixture.job / 'final-preview.mp4').read_bytes(), b'verified encoder stand-in')
        self.assertEqual((self.fixture.job / 'final-preview.mp4').stat().st_mode & 0o777, 0o600)
        capabilities = json.loads((self.fixture.queue / 'capabilities.json').read_text())
        self.assertIs(capabilities['youtubeUploadConfigured'], False)
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(json.loads((self.fixture.job / 'status.json').read_text()), state)

    def test_settings_mismatch_cannot_finalize(self):
        self.assertEqual(self.run_queue(), [])
        selection = {key: value for key, value in self.request.items() if key != 'revision'}
        selection.update(bodyPreviewRevision=self.revision, speed=1)
        (self.fixture.job / 'selection.json').write_text(json.dumps(selection))
        self.assertIn('matching completed body preview', self.run_queue()[0])
        self.assertEqual(self.modes, ['preview'])

    def test_failure_is_revision_local_and_retry_not_reencoded(self):
        with patch('body_preview.detect_ranges', side_effect=ValueError('No speech')):
            from queue_worker import process_queue
            self.assertEqual(process_queue(self.fixture.queue, self.fixture.jobs,
                                           pipeline_runner=self.runner), [])
        self.assertEqual(json.loads((self.public / 'status.json').read_text())['status'], 'failed')
        self.assertEqual(json.loads((self.fixture.job / 'status.json').read_text())['status'], 'awaiting_selection')
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.modes, ['preview'])

    def test_only_one_revision_per_tick_and_cap(self):
        other = self.public.parent / ('b' * 32)
        other.mkdir()
        record = dict(self.request, revision=other.name)
        (other / 'request.json').write_text(json.dumps(record))
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.modes, ['preview'])
        self.assertFalse((other / 'preview.mp4').exists())
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.modes, ['preview', 'preview'])
        for i in range(19):
            (self.public.parent / f'{i:032x}').mkdir()
        self.assertIn('Too many body preview revisions', self.run_queue()[0])

    def test_strict_contract_and_legacy_selection(self):
        candidates = [{'id': '1'}, {'id': '2'}, {'id': '3'}]
        self.assertEqual(validate_preview_request(self.request, candidates),
                         dict(self.request, musicStartSeconds=0, musicVolume=.25))
        for fields in ({'revision': '../x'}, {'removeSilence': 'true'}, {'speed': 9},
                       {'candidateId': '4'}, {'unexpected': True}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                validate_preview_request(dict(self.request, **fields), candidates)
        old = {'candidateIds': ['1', '2', '3'], 'speed': 1, 'backgroundId': 'sky', 'musicId': 'none'}
        self.assertEqual(validate_selection(old, candidates), dict(old, musicStartSeconds=0, musicVolume=.25))
        from pipeline_queue import youtube_upload_state
        self.assertEqual(youtube_upload_state({})['status'], 'disabled')
        for value in (None, 0, 1, 'true', [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_selection(dict(old, autoUploadYoutube=value), candidates)
        with self.assertRaises(ValueError):
            validate_selection(dict(old, bodyPreviewRevision=self.revision, removeSilence=False), candidates)


if __name__ == '__main__':
    unittest.main()
