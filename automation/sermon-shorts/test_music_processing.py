"""Music contract, exact timeline and immutable replay; no paid/native services.

Encoder stand-ins inspect the generated graph, not audible output. Run the real
FFmpeg checks described in MUSIC_PROCESSING.md on the renderer host as well.
"""
import copy
import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import body_preview
import candidate_pipeline
import music_catalog
import music_envelope
import test_body_edit as body_tests
import test_candidate_pipeline as pipeline_tests
import test_project_lifecycle as lifecycle_tests
import test_render_execution as render_tests
from queue_worker import validate_request
from render import render
from review_handoff import persist_completion


class OffsetContractTests(unittest.TestCase):
    candidates = [{'id': '1'}]
    selection = {'candidateId': '1', 'speed': 1.2, 'backgroundId': 'sky', 'musicId': 'none'}

    def preview(self, **changes):
        return dict(self.selection, revision='a' * 32, removeSilence=False, **changes)

    def test_omitted_zero_and_nonzero_across_contracts(self):
        for fields, expected in (({}, 0), ({'musicStartSeconds': 0}, 0),
                                 ({'musicStartSeconds': 32.125}, 32.125),
                                 ({'musicStartSeconds': 86400}, 86400)):
            with self.subTest(fields=fields):
                self.assertEqual(music_catalog.normalize_music_start(fields), expected)
                selection = candidate_pipeline.validate_selection(dict(self.selection, **fields), self.candidates)
                preview = body_preview.validate_preview_request(self.preview(**fields), self.candidates)
                request = validate_request(dict(id='job-1', phase='analyze', title='', **fields), 'job-1')
                for record in (selection, preview, request):
                    self.assertEqual(record['musicStartSeconds'], expected)
                self.assertTrue(body_preview.matches_selection(preview, dict(selection, removeSilence=False)))

    def test_invalid_offsets_rejected_at_every_entry(self):
        for value in (True, False, None, '10', [], {}, -0.01, 86400.01, 10 ** 1000,
                      float('nan'), float('inf'), -float('inf')):
            with self.subTest(value=value):
                for check in (
                    lambda: music_catalog.normalize_music({'musicId': 'none', 'musicStartSeconds': value}),
                    lambda: candidate_pipeline.validate_selection(
                        dict(self.selection, musicStartSeconds=value), self.candidates),
                    lambda: body_preview.validate_preview_request(
                        self.preview(musicStartSeconds=value), self.candidates),
                    lambda: validate_request({'id': 'job-1', 'phase': 'analyze', 'title': '',
                                              'musicStartSeconds': value}, 'job-1')):
                    with self.assertRaisesRegex(ValueError, 'musicStartSeconds'):
                        check()

    def test_known_duration_strict_end_and_none_never_catalogs(self):
        with patch.object(music_catalog, '_CACHE', {'cc0-test': {'durationSeconds': 40}}):
            self.assertEqual(music_catalog.normalize_music({'musicId': 'cc0-test', 'musicStartSeconds': 39.999}),
                             'cc0-test')
            for offset in (40, 41):
                with self.assertRaisesRegex(ValueError, 'before the end'):
                    music_catalog.normalize_music({'musicId': 'cc0-test', 'musicStartSeconds': offset})
        with patch.object(music_catalog, 'tracks', side_effect=AssertionError('no music lookup')):
            self.assertEqual(music_catalog.normalize_music({'musicId': 'none', 'musicStartSeconds': 86400}), 'none')
            self.assertIsNone(music_catalog.music_path({}))

    def test_volume_missing_normal_and_zero_across_contracts(self):
        for fields, expected in (({}, .25), ({'musicVolume': 0}, 0),
                                 ({'musicVolume': .63}, .63), ({'musicVolume': 1}, 1)):
            with self.subTest(fields=fields):
                self.assertEqual(music_catalog.normalize_music_volume(fields), expected)
                selection = candidate_pipeline.validate_selection(dict(self.selection, **fields), self.candidates)
                preview = body_preview.validate_preview_request(self.preview(**fields), self.candidates)
                request = validate_request(dict(id='job-1', phase='analyze', title='', **fields), 'job-1')
                for record in (selection, preview, request):
                    self.assertEqual(record['musicVolume'], expected)
                self.assertTrue(body_preview.matches_selection(preview, dict(selection, removeSilence=False)))
        self.assertTrue(body_preview.matches_selection(self.preview(),
                        dict(self.selection, removeSilence=False, musicVolume=.25)))
        self.assertFalse(body_preview.matches_selection(self.preview(),
                         dict(self.selection, removeSilence=False, musicVolume=0)))

    def test_invalid_volumes_rejected_at_every_entry(self):
        for value in (True, False, None, '0.5', [], {}, -.01, 1.01, 10 ** 1000,
                      float('nan'), float('inf'), -float('inf')):
            with self.subTest(value=value):
                for check in (
                    lambda: music_catalog.normalize_music_volume({'musicVolume': value}),
                    lambda: music_catalog.normalize_music({'musicId': 'none', 'musicVolume': value}),
                    lambda: candidate_pipeline.validate_selection(
                        dict(self.selection, musicVolume=value), self.candidates),
                    lambda: body_preview.validate_preview_request(
                        self.preview(musicVolume=value), self.candidates),
                    lambda: validate_request({'id': 'job-1', 'phase': 'analyze', 'title': '',
                                              'musicVolume': value}, 'job-1'),
                    lambda: music_envelope.envelope(20, 4, 10, value)):
                    with self.assertRaisesRegex(ValueError, 'musicVolume'):
                        check()

    def test_legacy_zero_matches_but_changed_section_does_not(self):
        request = self.preview()
        selection = dict(self.selection, removeSilence=False)
        self.assertTrue(body_preview.matches_selection(request, selection))
        self.assertTrue(body_preview.matches_selection(request, dict(selection, musicStartSeconds=0)))
        self.assertFalse(body_preview.matches_selection(request, dict(selection, musicStartSeconds=1)))


class CatalogDurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        content, evidence = b'fixture asset', b'fixture license evidence'
        self.row = {'id': 'cc0-test', 'file': 'cc0-test.wav', 'label': 'Test',
                    'description': 'Warm gentle modern piano ambient, 80 bpm',
                    'license': 'CC0-1.0', 'licenseUrl': 'https://creativecommons.org/publicdomain/zero/1.0/',
                    'attributionRequired': False, 'sha256': hashlib.sha256(content).hexdigest(),
                    'licenseEvidence': 'cc0-test.license.html',
                    'licenseEvidenceSha256': hashlib.sha256(evidence).hexdigest()}
        (self.root / self.row['file']).write_bytes(content)
        (self.root / self.row['licenseEvidence']).write_bytes(evidence)
        (self.root / 'metadata.json').write_text(json.dumps({'tracks': [self.row]}))
        self.patches = [patch.object(music_catalog, 'ROOT', self.root),
                        patch.object(music_catalog, '_CACHE', None)]
        for context in self.patches:
            context.start()
            self.addCleanup(context.stop)

    def duration_report(self, duration, digest=None):
        report = {'verified': {'cc0-test': {'durationSeconds': duration,
                                           'fileSha256': digest or self.row['sha256']}}}
        (self.root / 'decode-report.json').write_text(json.dumps(report))
        music_catalog._CACHE = None
        return music_catalog.tracks()['cc0-test']

    def test_verified_duration_public_but_paths_stay_private(self):
        self.duration_report(123.456)
        row = music_catalog.catalog()[1]
        self.assertEqual(row['durationSeconds'], 123.456)
        self.assertEqual(set(row), {'id', 'label', 'license', 'licenseUrl',
                                    'attributionRequired', 'durationSeconds'})
        self.assertNotIn('durationSeconds', music_catalog.catalog()[0])

    def test_missing_invalid_and_stale_metadata_omit_duration(self):
        self.assertNotIn('durationSeconds', music_catalog.tracks()['cc0-test'])
        self.assertEqual([row['id'] for row in music_catalog.catalog()], ['none'])
        for value in (True, 0, -1, '12', None, 10 ** 1000, float('nan'), float('inf')):
            with self.subTest(value=value):
                self.assertNotIn('durationSeconds', self.duration_report(value))
                self.assertEqual([row['id'] for row in music_catalog.catalog()], ['none'])
        self.assertNotIn('durationSeconds', self.duration_report(42, '0' * 64))
        (self.root / 'decode-report.json').write_text('{broken')
        music_catalog._CACHE = None
        self.assertNotIn('durationSeconds', music_catalog.tracks()['cc0-test'])
        self.assertEqual([row['id'] for row in music_catalog.catalog()], ['none'])


class EnvelopeTests(unittest.TestCase):
    def test_uniform_gain_across_slides_body_and_boundaries_with_edge_fades(self):
        for volume in (0, .25, .6, 1):
            settings = music_envelope.envelope(20, 4, 10, volume)
            for seconds in (2, 3.4, 3.7, 4, 10, 14, 14.3, 14.6, 18):
                with self.subTest(volume=volume, seconds=seconds):
                    self.assertAlmostEqual(music_envelope.gain_at(settings, seconds), volume)
            for boundary in (0, 20):
                self.assertAlmostEqual(music_envelope.gain_at(settings, boundary), 0)
            for boundary in (4, 14):
                left = music_envelope.gain_at(settings, boundary - 1e-5)
                right = music_envelope.gain_at(settings, boundary + 1e-5)
                self.assertEqual(left, right)
            self.assertIn(f'volume={float(volume)},', music_envelope.volume_filter(settings))

    def test_body_first_last_only_and_short_never_overshoot(self):
        for total, start, duration in ((20, 0, 10), (20, 10, 10), (10, 0, 10),
                                       (.2, 0, .2), (2.2, .3, 1.6)):
            with self.subTest(total=total, start=start):
                settings = music_envelope.envelope(total, start, duration)
                for index in range(501):
                    at = total * index / 500
                    gain = music_envelope.gain_at(settings, at)
                    self.assertGreaterEqual(gain, -1e-12)
                    self.assertLessEqual(gain, .25 + 1e-12)
                self.assertLessEqual(settings['fadeInSeconds'] + settings['fadeOutSeconds'], total)

    def test_invalid_timeline(self):
        for args in ((0, 0, 1), (1, -1, 1), (1, 0, 0), (1, 0, 2),
                     (True, 0, 1), (float('nan'), 0, 1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                music_envelope.envelope(*args)

    def test_first_tail_then_full_loop_for_exact_final_duration(self):
        command = ['ffmpeg']
        graph = ';'.join(music_envelope.append_music_input(command, 'music.wav', 7.5, 10, 31, 4))
        self.assertEqual(command, ['ffmpeg', '-threads', '2', '-ss', '7.500000000', '-i', 'music.wav',
                                   '-threads', '2', '-stream_loop', '-1', '-i', 'music.wav'])
        self.assertIn('atrim=duration=2.500000000', graph)
        self.assertIn('atrim=duration=28.500000000', graph)
        self.assertIn('[musictail][musicloop]concat=n=2:v=0:a=1[musicraw]', graph)
        for index in (4, 5):
            self.assertIn(f'[{index}:a:0]aresample=48000', graph)
        command = []
        graph = ';'.join(music_envelope.append_music_input(command, 'music.wav', 5, 40, 31, 1))
        self.assertNotIn('-stream_loop', command)
        self.assertIn('atrim=duration=31.000000000', graph)


class RenderMusicTests(unittest.TestCase):
    def setUp(self):
        self.h = render_tests.RenderExecutionTests()
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.track = self.h.root / 'cc0-test.wav'
        self.track.write_bytes(b'fake audio; never decoded')
        for context in (patch.object(music_catalog, 'ROOT', self.h.root),
                        patch.object(music_catalog, '_CACHE', {'cc0-test': {'file': self.track.name}})):
            context.start()
            self.addCleanup(context.stop)
        self.h.job.update(musicId='cc0-test', musicStartSeconds=17.5)
        self.probes = []

    def run_music(self, total=31, track_duration=120, audio_only=False):
        h = self.h
        def probe(path):
            self.probes.append(Path(path))
            if Path(path) == self.track:
                return {'streams': [{'codec_type': 'audio'}], 'format': {'duration': str(track_duration)}}
            info = copy.deepcopy(h.info)
            info['format']['duration'] = '120' if Path(path) == h.source else str(total)
            if audio_only and Path(path) == h.source:
                info['streams'] = [{'codec_type': 'audio'}]
            return info
        with patch('render.probe', side_effect=probe), \
                patch('render.subprocess.run', side_effect=h.encoder), \
                patch('render.korean_font', return_value=h.source), \
                patch('render.Path.home', return_value=h.root):
            result = render(h.job, h.output)
        return result, h.command[h.command.index('-filter_complex') + 1]

    def test_same_middle_section_persisted_and_uniform_default_gain(self):
        result, graph = self.run_music()
        self.assertEqual(result['musicStartSeconds'], 17.5)
        self.assertEqual(result['musicEnvelope']['bodyStartSeconds'], 0)
        self.assertEqual(result['musicEnvelope']['bodyEndSeconds'], 31)
        self.assertIn('17.500000000', self.h.command)
        self.assertIn('volume=0.25,', graph)
        self.assertEqual(result['musicVolume'], .25)
        self.assertNotIn('volume=0.10', graph)
        self.assertIn('alimiter=limit=0.95:level=false:latency=true', graph)
        self.assertEqual(json.loads(self.h.output.with_suffix('.completion.json').read_text())['musicStartSeconds'], 17.5)
        self.assertEqual(json.loads(self.h.output.with_suffix('.metrics.json').read_text())['musicStartSeconds'], 17.5)
        self.assertEqual(self.probes.count(self.track), 1)

    def test_manual_gain_zero_and_invalid_render_receipts_and_unchanged_speech(self):
        speech = None
        for index, volume in enumerate((0, .62, 1)):
            self.h.job['musicVolume'] = volume
            self.h.output = self.h.root / f'volume-{index}' / 'preview.mp4'
            result, graph = self.run_music()
            self.assertIn(f'volume={float(volume)},', graph)
            self.assertEqual(result['musicVolume'], volume)
            self.assertEqual(result['musicEnvelope']['musicVolume'], volume)
            for suffix in ('.completion.json', '.metrics.json'):
                self.assertEqual(json.loads(self.h.output.with_suffix(suffix).read_text())['musicVolume'], volume)
            current_speech = next(part for part in graph.split(';') if part.endswith('[speech]'))
            if speech is not None:
                self.assertEqual(current_speech, speech)
            speech = current_speech
            self.assertIn('17.500000000', self.h.command)
        for value in (None, True, float('nan'), float('inf'), -.1, 1.1, '0.25'):
            self.h.job['musicVolume'] = value
            self.h.command = []
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'musicVolume'):
                self.run_music()
            self.assertEqual(self.h.command, [])

    def test_storyboard_body_first_middle_last_with_overlap(self):
        self.h.job.update(introEnabled=True, endingTexts=['Ending'], transitionEffect='fade')
        for name, order, start in (
            ('first', ['body', 'intro', 'ending-0'], 0),
            ('middle', ['intro', 'body', 'ending-0'], .6),
            ('last', ['ending-0', 'intro', 'body'], 4.2)):
            with self.subTest(name=name):
                self.h.output = self.h.root / name / 'preview.mp4'
                self.h.job['storyboardOrder'] = order
                result, graph = self.run_music(total=35.2)
                self.assertAlmostEqual(result['bodyStartSeconds'], start)
                self.assertAlmostEqual(result['musicEnvelope']['bodyStartSeconds'], start)
                self.assertAlmostEqual(result['musicEnvelope']['bodyEndSeconds'], start + 31)
                self.assertEqual(graph.count('xfade='), 2)
                self.assertAlmostEqual(music_envelope.gain_at(result['musicEnvelope'], start + 10), .25)

    def test_disabled_intro_endings_and_blank_skips(self):
        self.h.job.update(introEnabled=False, endingEnabled=False, endingTexts=['hidden', '', 'hidden'],
                          storyboardOrder=['ending-2', 'body', 'ending-0', 'ending-1'])
        result, graph = self.run_music()
        self.assertEqual(result['storyboardOrder'], self.h.job['storyboardOrder'])
        self.assertEqual(result['durationSeconds'], 31)
        self.assertEqual(result['musicEnvelope']['bodyStartSeconds'], 0)
        self.assertNotIn('xfade=', graph)
        self.h.output = self.h.root / 'skipped' / 'preview.mp4'
        self.h.job.update(endingEnabled=True, endingTexts=['', '', 'shown'],
                          endingDurations=[None, None, 3], endingTransitions=[None, None, 'fade'])
        result, _ = self.run_music(total=33.6)
        self.assertEqual(result['storyboardOrder'], self.h.job['storyboardOrder'])
        self.assertAlmostEqual(result['bodyStartSeconds'], 2.6)

    def test_retained_ranges_speed_and_short_audio_only_loop_indices(self):
        self.h.job['clip']['durationSeconds'] = 36
        self.h.job['clip']['keepRanges'] = [[0, 12], [19, 36]]
        self.h.job.update(speed=1.8, removeSilence=True, introEnabled=True,
                          endingTexts=['end'], transitionEffect='fade')
        total = 29 / 1.8 + 4.2
        result, graph = self.run_music(total=total)
        self.assertAlmostEqual(result['bodyDurationSeconds'], 29 / 1.8)
        self.assertAlmostEqual(result['musicEnvelope']['bodyEndSeconds'], .6 + 29 / 1.8)
        self.assertIn('atempo=1.8', graph)
        self.assertIn('atrim=start=19.0:end=36.0', graph)
        self.h.output = self.h.root / 'short' / 'preview.mp4'
        self.h.job.update(introEnabled=False, endingEnabled=False, musicStartSeconds=119.9)
        self.h.job['clip']['keepRanges'] = [[0, .36]]
        result, graph = self.run_music(total=.2, audio_only=True)
        self.assertAlmostEqual(result['bodyDurationSeconds'], .2)
        self.assertIn('[3:v]', graph)  # source, sought tail, whole-file loop, background
        self.assertIn('[2:a:0]aresample=48000', graph)
        self.assertAlmostEqual(result['musicEnvelope']['fadeInSeconds'], .1)
        self.assertAlmostEqual(result['musicEnvelope']['fadeOutSeconds'], .1)

    def test_probed_end_of_track_fails_before_encoding(self):
        for offset in (120, 120.001):
            self.h.job['musicStartSeconds'] = offset
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, 'before the end'):
                self.run_music()
            self.assertEqual(self.h.command, [])
            self.assertFalse(self.h.output.exists())
        self.h.job['musicStartSeconds'] = 119.999
        result, graph = self.run_music()
        self.assertEqual(result['musicStartSeconds'], 119.999)
        self.assertIn('[musictail][musicloop]concat', graph)

    def test_missing_invalid_music_probe_safe_error_and_none_no_probe(self):
        for duration in (0, -1, 'nan', 'inf', 'broken'):
            with self.subTest(duration=duration), self.assertRaisesRegex(ValueError, 'duration could not be verified') as caught:
                self.run_music(track_duration=duration)
            self.assertNotIn(str(self.track), str(caught.exception))
        self.h.job.update(musicId='none', musicStartSeconds=86400)
        self.probes.clear()
        result, graph = self.run_music()
        self.assertNotIn(self.track, self.probes)
        self.assertNotIn('musicraw', graph)
        self.assertNotIn('amix=', graph)
        self.assertIsNone(result['musicEnvelope'])
        self.assertFalse(result['musicIncluded'])


class BodyFinalReplayTests(unittest.TestCase):
    def setUp(self):
        self.h = body_tests.BodyPreviewQueueTests()
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)

    def test_body_final_and_immutable_queue_preserve_middle_section(self):
        h = self.h
        h.request.update(musicId='cc0-test', musicStartSeconds=23.125, musicVolume=.6)
        (h.public / 'request.json').write_text(json.dumps(h.request))
        def renderer(job, output, **kwargs):
            h.rendered.append(copy.deepcopy(job))
            output.write_bytes(b'verified stand-in')
            persist_completion(output, job.get('title', ''), extra={
                'musicId': job['musicId'], 'musicStartSeconds': job['musicStartSeconds'],
                'musicVolume': job['musicVolume']})
        with patch.object(h, 'renderer', side_effect=renderer), \
                patch.object(music_catalog, '_CACHE', {'cc0-test': {'id': 'cc0-test', 'durationSeconds': 120}}):
            self.assertEqual(h.run_queue(), [])
            status = json.loads((h.public / 'status.json').read_text())
            self.assertAlmostEqual(status['bodyDurationSeconds'], 29 / 1.2)
            self.assertEqual(status['musicStartSeconds'], 23.125)
            self.assertEqual(status['musicVolume'], .6)
            self.assertNotIn('source', json.dumps(status))
            private = h.fixture.jobs / 'job-1'
            selection = {key: value for key, value in h.request.items() if key != 'revision'}
            selection['bodyPreviewRevision'] = h.revision
            (h.fixture.job / 'selection.json').write_text(json.dumps(selection))
            self.assertEqual(h.run_queue(), [])
            for record in h.rendered:
                self.assertEqual(record['musicStartSeconds'], 23.125)
                self.assertEqual(record['musicVolume'], .6)
            for filename in ('selection.snapshot.json', 'final-render-manifest.json'):
                frozen = json.loads((private / filename).read_text())
                self.assertEqual(frozen['musicStartSeconds'], 23.125)
                self.assertEqual(frozen['musicVolume'], .6)
            final_state = json.loads((h.fixture.job / 'status.json').read_text())
            self.assertEqual(final_state['musicStartSeconds'], 23.125)
            self.assertEqual(final_state['musicVolume'], .6)
            (h.fixture.job / 'selection.json').write_text(json.dumps(
                dict(selection, musicStartSeconds=50, musicVolume=0)))
            self.assertEqual(h.run_queue(), [])
            self.assertEqual(json.loads((h.fixture.job / 'status.json').read_text()), final_state)
            self.assertEqual(h.modes, ['preview', 'final'])

    def test_old_revision_without_offset_replays_as_zero(self):
        h = self.h
        self.assertEqual(h.run_queue(), [])
        private = h.fixture.jobs / 'job-1' / 'body-previews' / h.revision
        for name in ('request.json', 'render-manifest.json', 'status.json'):
            path = private / name
            record = json.loads(path.read_text())
            record.pop('musicStartSeconds', None)
            record.pop('musicVolume', None)
            path.write_text(json.dumps(record))
        (h.public / 'status.json').write_text(json.dumps({'status': 'queued'}))
        self.assertEqual(h.run_queue(), [])
        self.assertEqual(len(h.rendered), 1)
        selection = {key: value for key, value in h.request.items() if key != 'revision'}
        selection.update(bodyPreviewRevision=h.revision, musicStartSeconds=0)
        manifest = body_preview.final_preview(h.fixture.jobs / 'job-1', selection)
        self.assertEqual(music_catalog.normalize_music_start(manifest), 0)
        self.assertEqual(music_catalog.normalize_music_volume(manifest), .25)
        self.assertEqual(json.loads((h.public / 'status.json').read_text())['musicVolume'], .25)
        self.assertEqual(json.loads((h.public / 'status.json').read_text())['musicStartSeconds'], 0)

    def test_stale_volume_rejects_final_and_render_snapshot_mismatch(self):
        h = self.h
        h.request['musicVolume'] = 0
        (h.public / 'request.json').write_text(json.dumps(h.request))
        self.assertEqual(h.run_queue(), [])
        selection = {key: value for key, value in h.request.items() if key != 'revision'}
        selection.update(bodyPreviewRevision=h.revision, musicVolume=.25)
        private = h.fixture.jobs / 'job-1'
        with self.assertRaisesRegex(ValueError, 'matching completed body preview'):
            body_preview.final_preview(private, selection)
        selection['musicVolume'] = 0
        manifest_path = private / 'body-previews' / h.revision / 'render-manifest.json'
        original = json.loads(manifest_path.read_text())
        for value in (.25, None, True, float('nan')):
            manifest_path.write_text(json.dumps(dict(original, musicVolume=value)))
            with self.subTest(value=value), self.assertRaises(ValueError):
                body_preview.final_preview(private, selection)
        original.pop('musicVolume')
        manifest_path.write_text(json.dumps(original))
        with self.assertRaisesRegex(ValueError, 'matching completed body preview'):
            body_preview.final_preview(private, selection)

    def test_stale_offset_rejects_final_and_render_snapshot_mismatch(self):
        h = self.h
        h.request['musicStartSeconds'] = 10
        (h.public / 'request.json').write_text(json.dumps(h.request))
        self.assertEqual(h.run_queue(), [])
        selection = {key: value for key, value in h.request.items() if key != 'revision'}
        selection.update(bodyPreviewRevision=h.revision, musicStartSeconds=11)
        private = h.fixture.jobs / 'job-1'
        with self.assertRaisesRegex(ValueError, 'matching completed body preview'):
            body_preview.final_preview(private, selection)
        selection['musicStartSeconds'] = 10
        manifest_path = private / 'body-previews' / h.revision / 'render-manifest.json'
        manifest = json.loads(manifest_path.read_text())
        manifest.pop('musicStartSeconds')
        manifest_path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, 'matching completed body preview'):
            body_preview.final_preview(private, selection)


class QueueSnapshotMusicTests(unittest.TestCase):
    def test_selected_children_freeze_and_publish_same_section(self):
        h = pipeline_tests.PipelineQueueTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.assertEqual(h.run_queue(), [])
        selection = {'candidateIds': ['1', '3'], 'speed': 1.8, 'backgroundId': 'sky',
                     'musicId': 'cc0-test', 'musicStartSeconds': 37.75, 'musicVolume': 0}
        (h.job / 'selection.json').write_text(json.dumps(selection))
        original_runner = h.runner
        def runner(identity, mode, update):
            original_runner(identity, mode, update)
            if mode == 'final':
                folder = h.jobs / identity
                frozen = json.loads((folder / 'selection.snapshot.json').read_text())
                path = folder / 'preview.completion.json'
                completion = json.loads(path.read_text())
                completion.update(musicId=frozen['musicId'], musicStartSeconds=frozen['musicStartSeconds'],
                                  musicVolume=frozen['musicVolume'])
                path.write_text(json.dumps(completion))
        with patch.object(h, 'runner', side_effect=runner), \
                patch.object(music_catalog, '_CACHE', {'cc0-test': {'id': 'cc0-test', 'durationSeconds': 120}}):
            self.assertEqual(h.run_queue(), [])
            state = json.loads((h.job / 'status.json').read_text())
            self.assertEqual(len(state['results']), 2)
            for row in state['results']:
                self.assertEqual(row['musicStartSeconds'], 37.75)
                self.assertEqual(row['musicVolume'], 0)
                self.assertEqual(row['musicId'], 'cc0-test')
                child = h.jobs / row['id']
                frozen = json.loads((child / 'selection.snapshot.json').read_text())
                self.assertEqual(frozen['musicStartSeconds'], 37.75)
                self.assertEqual(frozen['musicVolume'], 0)
            (h.job / 'selection.json').write_text(json.dumps(dict(selection, musicStartSeconds=5, musicVolume=1)))
            self.assertEqual(h.run_queue(), [])
            self.assertEqual(json.loads((h.job / 'status.json').read_text()), state)

    def test_legacy_manifest_and_multi_child_snapshots_replay_without_rewrite(self):
        h = pipeline_tests.PipelineQueueTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.assertEqual(h.run_queue(), [])
        parent = h.jobs / 'job-1'
        manifest_path = parent / 'manifest.json'
        manifest = json.loads(manifest_path.read_text())
        manifest.pop('musicVolume')
        manifest_path.write_text(json.dumps(manifest))
        legacy_manifest_bytes = manifest_path.read_bytes()
        selection = {'candidateIds': ['1', '2'], 'speed': 1, 'backgroundId': 'sky', 'musicId': 'none'}
        (h.job / 'selection.json').write_text(json.dumps(selection))
        self.assertEqual(h.run_queue(), [])
        frozen_paths = [parent / 'selection.snapshot.json']
        state = json.loads((h.job / 'status.json').read_text())
        for result in state['results']:
            child = h.jobs / result['id']
            frozen_paths.extend(child / name for name in ('manifest.json', 'selection.snapshot.json'))
        frozen_bytes = {}
        for path in frozen_paths:
            record = json.loads(path.read_text())
            record.pop('musicVolume', None)
            path.write_text(json.dumps(record))
            frozen_bytes[path] = path.read_bytes()
        (h.job / 'selection.json').write_text(json.dumps(dict(selection, musicVolume=1)))
        (h.job / 'status.json').write_text(json.dumps({'id': 'job-1', 'status': 'queued'}))
        self.assertEqual(h.run_queue(), [])
        self.assertEqual(manifest_path.read_bytes(), legacy_manifest_bytes)
        for path, content in frozen_bytes.items():
            self.assertEqual(path.read_bytes(), content)
        state = json.loads((h.job / 'status.json').read_text())
        self.assertEqual(state['selection']['musicVolume'], .25)
        self.assertTrue(all(row['musicVolume'] == .25 for row in state['results']))
        self.assertEqual(h.calls, ['analyze', 'final', 'final'])
        for value in (None, True, float('nan'), -.1, 1.1):
            manifest_path.write_text(json.dumps(dict(manifest, musicVolume=value)))
            (h.job / 'status.json').write_text(json.dumps({'id': 'job-1', 'status': 'queued'}))
            with self.subTest(value=value):
                self.assertIn('musicVolume', h.run_queue()[0])

    def test_clone_preserves_requested_offset_without_final_receipts(self):
        h = lifecycle_tests.LifecycleTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        h.complete_source()
        h.request('new-job', cloneFromJobId='old-job', musicId='cc0-test', musicStartSeconds=51.5,
                  musicVolume=.73)
        with patch.object(music_catalog, '_CACHE', {'cc0-test': {'id': 'cc0-test', 'durationSeconds': 120}}):
            self.assertEqual(h.run_queue(), [])
        child = h.jobs / 'new-job'
        manifest = h.read(child / 'manifest.json')
        self.assertEqual(manifest['musicStartSeconds'], 51.5)
        self.assertEqual(manifest['musicVolume'], .73)
        self.assertEqual(manifest['musicId'], 'cc0-test')
        self.assertFalse((child / 'selection.snapshot.json').exists())
        self.assertFalse((child / 'preview.completion.json').exists())


if __name__ == '__main__':
    unittest.main()
