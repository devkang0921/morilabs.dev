"""Normalization contract, real-process bounds, cache-only maintenance and native LUFS."""
import array
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import wave

import audio_loudness as audio
import enrich_loudness
import music_catalog
from music_envelope import envelope, gain_at, volume_filter


class LoudnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source.wav'
        self.source.write_bytes(b'cached-media')

    def test_different_masters_and_speech_share_target(self):
        for speech in (-12, -24, -36):
            for track in (-8, -18, -28):
                state = audio.normalization(speech, track)
                self.assertTrue(state['available'])
                target = min(speech - 3, track + 20 * math.log10(4))
                self.assertAlmostEqual(track + 20 * math.log10(state['effectiveGain']), target)
                self.assertEqual(state['targetOffsetDb'], -3)
                self.assertEqual(state['maxGain'], 4)
                settings = envelope(40, 3, 31, effective_gain=state['effectiveGain'])
                self.assertEqual(settings['bodyGain'], settings['slideGain'])
                for at in (2, 4, 20, 35, 38):
                    self.assertAlmostEqual(gain_at(settings, at), state['effectiveGain'])
                self.assertEqual(settings['musicVolume'], .25)
                self.assertIn(f"volume={state['effectiveGain']},", volume_filter(settings))

    def test_prominent_music_default_and_manual_scaling(self):
        baseline = audio.normalization(-20, -12)
        self.assertAlmostEqual(baseline['effectiveGain'], 10 ** (-11 / 20))
        previous_gain = 10 ** (-24 / 20)
        self.assertAlmostEqual(20 * math.log10(baseline['effectiveGain'] / previous_gain), 13)
        self.assertAlmostEqual(audio.normalization(-20, -12, .5)['effectiveGain'],
                               baseline['effectiveGain'] * 2)
        self.assertAlmostEqual(audio.normalization(-20, -32)['effectiveGain'],
                               baseline['effectiveGain'] * 10)

    def test_manual_bounds_zero_and_fallback(self):
        for value in (None, True, False, 'NaN', float('nan'), float('inf'), {}, 10 ** 999):
            for speech, music in ((value, -20), (-20, value)):
                result = audio.normalization(speech, music, .3)
                self.assertEqual(result['effectiveGain'], .3)
                self.assertEqual(result['status'], 'unavailable')
                self.assertEqual(audio.normalization(speech, music, 0)['effectiveGain'], 0)
        for manual in (0, .25, .5, 1):
            self.assertEqual(audio.normalization(-20, -23, manual)['effectiveGain'], manual / .25)
        self.assertEqual(audio.normalization(-20, -60, 0)['effectiveGain'], 0)
        self.assertEqual(audio.normalization(-20, -60)['effectiveGain'], 4)
        self.assertEqual(audio.normalization(1e308, -1e308, 1)['effectiveGain'], 4)
        self.assertEqual(audio.normalization(-1e308, 1e308, 1)['effectiveGain'], 0)
        for bad in (-.1, 1.1, None, True, float('inf')):
            with self.assertRaises(ValueError):
                audio.normalization(-20, -20, bad)
        self.assertEqual(gain_at(envelope(40, 3, 31, effective_gain=4), 20), 4)
        with self.assertRaises(ValueError):
            envelope(40, 3, 31, effective_gain=4.01)

    def test_native_report_input_not_output_and_silence(self):
        self.assertEqual(audio.parse_loudness('prefix\n{"input_i":"-21.3","output_i":"-24"}'), -21.3)
        for report in ('', '{}', '{"input_i":"-inf"}', '{"input_i":"nan"}',
                       '{"input_i":"-70.00"}', '{"input_i":true}', '{"input_i":null}'):
            self.assertIsNone(audio.parse_loudness(report))

    def test_analysis_exact_interval_ranges_and_speed(self):
        with patch.object(audio, '_run_analysis', return_value='{"input_i":"-22"}') as run:
            value = audio.measure_loudness(self.source, start=12, duration=31,
                                           ranges=[[1, 9], [11, 30]], speed=1.2)
        self.assertEqual(value, -22)
        command = run.call_args.args[0]
        self.assertEqual(command[command.index('-ss') + 1], '12')
        self.assertEqual(command[command.index('-t') + 1], '31')
        graph = command[command.index('-filter_complex') + 1]
        self.assertIn('atrim=start=1.0:end=9.0', graph)
        self.assertIn('concat=n=2:v=0:a=1[bodya]', graph)
        self.assertIn('[bodya]' + audio.speech_filter(1.2), graph)
        self.assertNotIn('apad', graph)
        self.assertNotIn('adelay', graph)
        self.assertEqual(command[command.index('-threads') + 1], '2')
        with patch.object(audio, '_run_analysis', return_value='{"input_i":"-22"}') as run:
            audio.measure_loudness(self.source)
        self.assertNotIn('-ss', run.call_args.args[0])
        self.assertNotIn('-t', run.call_args.args[0])
        for args in ({'start': 0}, {'duration': 5}, {'start': -1, 'duration': 5},
                     {'ranges': [[0, 1]]}, {'start': 0, 'duration': 5, 'ranges': [[3, 1]]}):
            with self.assertRaises(ValueError):
                audio.measure_loudness(self.source, **args)
        self.assertIsNone(audio.measure_loudness(self.root / 'absent'))
        with patch.object(audio, '_run_analysis', side_effect=subprocess.TimeoutExpired('ffmpeg', 180)):
            self.assertIsNone(audio.measure_loudness(self.source))

    def test_process_timeout_and_cancellation_reap_child(self):
        began = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            audio._run_analysis([sys.executable, '-c', 'import time; time.sleep(20)'], timeout=.2)
        self.assertLess(time.monotonic() - began, 3)
        from project_lifecycle import DeletionPending
        calls = []
        def cancel():
            calls.append(1)
            if len(calls) > 2:
                raise DeletionPending('cancelled')
        began = time.monotonic()
        with patch.object(audio, 'check_execution_cancelled', side_effect=cancel):
            with self.assertRaises(DeletionPending):
                audio._run_analysis([sys.executable, '-c', 'import time; time.sleep(20)'])
        self.assertLess(time.monotonic() - began, 3)
        report = audio._run_analysis([sys.executable, '-c',
                                     'import sys; sys.stderr.write("x"*100000+"END")'])
        self.assertEqual(len(report), 65536)
        self.assertTrue(report.endswith('END'))

    def test_sha_bound_full_track_cache_and_missing_analysis_retry(self):
        cache = self.root / 'cache'
        with patch.object(audio, 'measure_loudness', return_value=-19) as measure:
            self.assertEqual(audio.measured_music(self.source, cache_dir=cache), -19)
            self.assertEqual(audio.measured_music(self.source, cache_dir=cache), -19)
            measure.assert_called_once_with(self.source)
            self.source.write_bytes(b'changed-master')
            self.assertEqual(audio.measured_music(self.source, cache_dir=cache), -19)
            self.assertEqual(measure.call_count, 2)
        self.source.write_bytes(b'silent')
        with patch.object(audio, 'measure_loudness', return_value=None) as measure:
            self.assertIsNone(audio.measured_music(self.source, cache_dir=cache))
            self.assertIsNone(audio.measured_music(self.source, cache_dir=cache))
            self.assertEqual(measure.call_count, 2)

    def job(self, status='awaiting_selection'):
        job = self.root / 'job'
        job.mkdir()
        (job / 'source').write_bytes(b'cached-only')
        rows = [{'id': '1', 'startSeconds': 10, 'durationSeconds': 31,
                 'speechLoudnessDb': 999, 'title': 'keep', 'captionsRevision': 3}]
        audio.atomic_json(job / 'candidates.json', rows)
        audio.atomic_json(job / 'pipeline-state.json', {'status': status, 'candidates': rows, 'other': 'keep'})
        return job

    def test_enrichment_is_explicit_idle_cache_only(self):
        job = self.job()
        before = (job / 'candidates.json').read_bytes()
        with patch.object(enrich_loudness, 'measure_loudness', return_value=-23) as measure:
            self.assertFalse(enrich_loudness.enrich_job(job)['written'])
            measure.assert_not_called()
            self.assertEqual((job / 'candidates.json').read_bytes(), before)
            result = enrich_loudness.enrich_job(job, write=True)
            measure.assert_called_once_with(job / 'source', start=10, duration=31, speed=1)
        self.assertEqual(result['measured'], 1)
        row = json.loads((job / 'candidates.json').read_text())[0]
        self.assertEqual(row['speechLoudnessDb'], -23)
        self.assertEqual(row['captionsRevision'], 3)
        state = json.loads((job / 'pipeline-state.json').read_text())
        self.assertEqual(state['other'], 'keep')
        self.assertEqual(state['candidates'], [row])
        with patch.object(enrich_loudness, 'measure_loudness', return_value=None):
            enrich_loudness.enrich_job(job, write=True)
        self.assertNotIn('speechLoudnessDb', json.loads((job / 'candidates.json').read_text())[0])

    def test_active_or_missing_cache_enrichment_refused(self):
        job = self.job(status='rendering_final')
        with patch.object(enrich_loudness, 'measure_loudness') as measure:
            with self.assertRaises(ValueError):
                enrich_loudness.enrich_job(job, write=True)
            measure.assert_not_called()
        audio.atomic_json(job / 'pipeline-state.json', {'status': 'awaiting_selection'})
        (job / 'source').unlink()
        with self.assertRaises(ValueError):
            enrich_loudness.enrich_job(job, write=True)

    def test_public_status_only_enriches_idle_matching_candidates(self):
        job = self.job()
        queue = self.root / 'queue'
        request = queue / job.name
        request.mkdir(parents=True)
        cached = json.loads((job / 'candidates.json').read_text())
        public = [dict(cached[0], publicOnly='keep')]
        audio.atomic_json(request / 'status.json', {'status': 'awaiting_selection',
                                                    'candidates': public, 'other': 'keep'})
        with patch.object(enrich_loudness, 'measure_loudness', return_value=-25):
            enrich_loudness.enrich_job(job, write=True)
        enrich_loudness.refresh_candidate_status(job, queue, write=True)
        record = json.loads((request / 'status.json').read_text())
        self.assertEqual(record['candidates'][0]['speechLoudnessDb'], -25)
        self.assertEqual(record['candidates'][0]['publicOnly'], 'keep')
        self.assertEqual(record['other'], 'keep')
        audio.atomic_json(request / 'selection.json', {})
        with self.assertRaises(ValueError):
            enrich_loudness.refresh_candidate_status(job, queue, write=True)
        audio.atomic_json(job / 'selection.snapshot.json', {})
        with self.assertRaises(ValueError):
            enrich_loudness.enrich_job(job, write=True)

    def test_public_capabilities_preserves_unrelated_fields(self):
        path = self.root / 'capabilities.json'
        audio.atomic_json(path, {'aiConfigured': True, 'music': []})
        path.chmod(0o640)
        with patch.object(music_catalog, 'catalog', return_value=[{'id': 'none'},
                          {'id': 'cc0-tone', 'loudnessDb': -18}]):
            enrich_loudness.refresh_capabilities(path, write=True)
        self.assertTrue(json.loads(path.read_text())['aiConfigured'])
        self.assertEqual(json.loads(path.read_text())['music'][1]['loudnessDb'], -18)
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)


class LoudnessIntegrationTests(unittest.TestCase):
    def test_renderer_measures_chosen_ranges_uniform_gain_offsets_and_repeat(self):
        from test_music_processing import RenderMusicTests
        harness = RenderMusicTests()
        harness.setUp()
        self.addCleanup(harness.doCleanups)
        h = harness.h
        h.job['clip'].update(startSeconds=5, durationSeconds=36,
                             keepRanges=[[0, 12], [19, 36]])
        h.job.update(speed=1.8, removeSilence=True, introEnabled=True,
                     endingTexts=['end'], transitionEffect='fade', musicStartSeconds=119.9,
                     speechLoudnessDb=999)  # Untrusted request value must be ignored.
        total = 29 / 1.8 + 4.2
        for index, (speech, track, volume) in enumerate(((-20, -12, .25), (-32, -30, .5),
                                                        (-10, -60, 1), (-20, -12, 0),
                                                        (None, -12, .25))):
            h.output = h.root / f'normalized-{index}' / 'preview.mp4'
            h.job['musicVolume'] = volume
            with patch('render.measure_loudness', return_value=speech) as measure, \
                    patch('render.measured_music', return_value=track) as music:
                result, graph = harness.run_music(total=total)
            measure.assert_called_once_with(h.source, start=5.0, duration=36.0,
                                            ranges=[[0.0, 12.0], [19.0, 36.0]], speed=1.8)
            music.assert_called_once_with(harness.track)
            expected = audio.normalization(speech, track, volume)
            self.assertEqual(result['musicNormalization'], expected)
            settings = result['musicEnvelope']
            self.assertEqual(settings['musicVolume'], volume)
            self.assertEqual(settings['bodyGain'], expected['effectiveGain'])
            self.assertEqual(settings['slideGain'], expected['effectiveGain'])
            self.assertIn(f"volume={expected['effectiveGain']},", graph)
            self.assertIn('-stream_loop', h.command)
            self.assertIn('119.900000000', h.command)
            self.assertIn('alimiter=limit=0.95:level=false:latency=true', graph)
            self.assertEqual(json.loads(h.output.with_suffix('.metrics.json').read_text())['musicNormalization'], expected)
            self.assertEqual(json.loads(h.output.with_suffix('.completion.json').read_text())['musicVolume'], volume)

    def test_music_maintenance_preserves_licensed_assets_and_native_duration(self):
        from test_music_processing import CatalogDurationTests
        harness = CatalogDurationTests()
        harness.setUp()
        self.addCleanup(harness.doCleanups)
        harness.duration_report(120)
        asset = harness.root / harness.row['file']
        before = asset.read_bytes()
        with patch.object(enrich_loudness, 'measured_music', return_value=-18) as measure:
            enrich_loudness.enrich_music()
            measure.assert_not_called()
            result = enrich_loudness.enrich_music(write=True)
            measure.assert_called_once_with(asset)
        self.assertEqual(asset.read_bytes(), before)
        self.assertEqual(result['measured'], 1)
        row = music_catalog.catalog()[1]
        self.assertEqual(row['durationSeconds'], 120)
        self.assertEqual(row['loudnessDb'], -18)
        native = json.loads((harness.root / 'decode-report.json').read_text())['verified']['cc0-test']
        self.assertEqual(native['fileSha256'], harness.row['sha256'])

    def test_catalog_loudness_must_be_native_finite_and_sha_bound(self):
        from test_music_processing import CatalogDurationTests
        harness = CatalogDurationTests()
        harness.setUp()
        self.addCleanup(harness.doCleanups)
        # The fixture hashes actual bytes and rejects unlicensed/foreign metadata.
        harness.duration_report(120)
        report_path = harness.root / 'decode-report.json'
        original = json.loads(report_path.read_text())
        digest = harness.row['sha256']
        for value, digest, available in ((-18.2, digest, True), (None, digest, False),
                                         (True, digest, False), ('-18', digest, False),
                                         (float('nan'), digest, False), (-18, '0' * 64, False)):
            report = json.loads(json.dumps(original))
            native = report['verified']['cc0-test']
            native.update(loudnessDb=value, fileSha256=digest)
            report_path.write_text(json.dumps(report))
            music_catalog._CACHE = None
            choices = music_catalog.catalog()
            if digest != harness.row['sha256']:
                self.assertEqual([row['id'] for row in choices], ['none'])
                self.assertNotIn('loudnessDb', music_catalog.tracks()['cc0-test'])
                continue
            row = choices[1]
            self.assertEqual('loudnessDb' in row, available)
            if available:
                self.assertEqual(row['loudnessDb'], value)
            self.assertNotIn('fileSha256', row)


@unittest.skipUnless(shutil.which('ffmpeg'), 'native FFmpeg required')
class NativeLoudnessTests(unittest.TestCase):
    def test_actual_decoded_masters_speech_silence_ranges_and_speed(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temp:
            root = Path(temp)
            def tone(name, amplitude):
                path = root / name
                samples = array.array('h', (round(amplitude * 32767 * math.sin(2 * math.pi * 440 * i / 48000))
                                           for i in range(48000 * 4)))
                if sys.byteorder != 'little':
                    samples.byteswap()
                with wave.open(str(path), 'wb') as output:
                    output.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
                    output.writeframes(samples.tobytes())
                return path
            loud = tone('master-loud.wav', .3)
            quiet = tone('master-quiet.wav', .03)
            silence = tone('silence.wav', 0)
            loud_db = audio.measured_music(loud, cache_dir=root / 'cache')
            quiet_db = audio.measured_music(quiet, cache_dir=root / 'cache')
            self.assertIsNotNone(loud_db)
            self.assertAlmostEqual(loud_db - quiet_db, 20, delta=.1)
            self.assertIsNone(audio.measure_loudness(silence))
            for speech in (loud, quiet):
                speech_db = audio.measure_loudness(speech, start=.5, duration=3,
                                                   ranges=[[0, 1], [1.5, 3]], speed=1.2)
                self.assertIsNotNone(speech_db)
                for music_db in (loud_db, quiet_db):
                    gain = audio.normalization(speech_db, music_db)['effectiveGain']
                    target = min(speech_db - 3, music_db + 20 * math.log10(4))
                    self.assertAlmostEqual(music_db + 20 * math.log10(gain), target, delta=.01)


if __name__ == '__main__':
    unittest.main()
