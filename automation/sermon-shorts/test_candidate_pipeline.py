import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone

import ai_provider
from candidate_pipeline import execute, validate_selection
from music_catalog import catalog, normalize_music, normalize_speed, tracks
from queue_worker import process_queue, validate_request
from review_handoff import metadata, process
from youtube_source import canonical_url


class ContractTests(unittest.TestCase):
    def test_analyze_request_without_legacy_bounds(self):
        record = {'id': 'job-1', 'phase': 'analyze', 'title': '설교', 'endingTexts': [], 'backgroundId': 'sky'}
        self.assertEqual(validate_request(record, 'job-1')['phase'], 'analyze')
        for change in ({'phase': 'evil'}, {'sourceType': 'url'}, {'title': None},
                       {'sourceType': 'youtube', 'youtubeUrl': 'https://evil.test/video'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_request(dict(record, **change), 'job-1')

    def test_candidate_distinctness_missing_invalid(self):
        valid = [{'startSeconds': i * 60, 'durationSeconds': 36, 'reason': 'complete thought'} for i in range(3)]
        self.assertEqual([c['id'] for c in ai_provider.validate_candidates(valid, 180)], ['1', '2', '3'])
        for invalid in (None, [], valid[:2], [None, *valid[1:]], [valid[0]] * 3,
                        [dict(valid[0], startSeconds=float('nan')), *valid[1:]],
                        [dict(valid[0], durationSeconds=True), *valid[1:]],
                        [*valid[:2], dict(valid[2], startSeconds=175)]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                ai_provider.validate_candidates(invalid, 180)

    def test_selection_allowlists(self):
        selection = {'candidateId': '1', 'speed': 1.1, 'backgroundId': 'sky', 'musicId': 'none'}
        candidates = [{'id': '1'}, {'id': '2'}, {'id': '3'}]
        self.assertEqual(validate_selection(selection, candidates), dict(selection, musicStartSeconds=0, musicVolume=.25))
        for change in ({'candidateId': '../1'}, {'speed': True}, {'speed': 1.85},
                       {'backgroundId': '../secret'}, {'musicId': 'https://evil.test/a.mp3'}, {'path': '/tmp'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_selection(dict(selection, **change), candidates)
        for value in (None, {}, []):
            with self.assertRaises(ValueError):
                validate_selection(value, candidates)
        for speed in (1, 1.1, 1.2):
            self.assertEqual(normalize_speed({'speed': speed}), speed)

    def test_final_design_after_candidate_selection(self):
        base = {'candidateId': '1', 'speed': 1, 'backgroundId': 'sky', 'musicId': 'none'}
        design = {'title': '수정한 제목', 'endingTexts': ['새 엔딩'],
                  'backgroundId': 'forest', 'introEnabled': True,
                  'transitionEffect': 'fade'}
        selection = dict(base, design=design)
        candidates = [{'id': '1', 'startSeconds': 10, 'durationSeconds': 36}]
        normalized = validate_selection(selection, candidates)
        self.assertEqual(normalized['design']['introDurationSeconds'], 2.8)
        for invalid in (None, {}, dict(design, clip={'source': '/etc/passwd'}),
                        dict(design, fontId='invalid')):
            with self.assertRaises(ValueError):
                validate_selection(dict(base, design=invalid), candidates)
        with tempfile.TemporaryDirectory() as directory:
            job = Path(directory)
            manifest = {'title': '기존 제목', 'endingTexts': [], 'backgroundId': 'sky',
                        'clip': {'source': '/original', 'startSeconds': 0, 'durationSeconds': 36}}
            for name, record in [('manifest.json', manifest), ('candidates.json', candidates),
                                 ('selection.snapshot.json', selection)]:
                (job / name).write_text(json.dumps(record))
            with patch('candidate_pipeline.render') as encoder:
                execute(job, 'final')
            final = encoder.call_args.args[0]
            self.assertEqual(final['title'], design['title'])
            self.assertEqual(final['endingTexts'], ['새 엔딩'])
            self.assertEqual(final['backgroundId'], 'forest')
            self.assertEqual(final['clip']['source'], '/original')
            self.assertEqual(final['clip']['startSeconds'], 10)

    def test_multiple_selection_contract(self):
        base = {'speed': 1.1, 'backgroundId': 'sky', 'musicId': 'none'}
        candidates = [{'id': str(i)} for i in range(1, 4)]
        for ids in (['1'], ['1', '3'], ['1', '2', '3']):
            selection = dict(base, candidateIds=ids)
            self.assertEqual(validate_selection(selection, candidates), dict(selection, musicStartSeconds=0, musicVolume=.25))
        for ids in (None, [], '1', [1], ['1', '1'], ['4'], ['1', '2', '3', '1'], [{}]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                validate_selection(dict(base, candidateIds=ids), candidates)
        for selection in (base, dict(base, candidateIds=['1'], candidateId='1')):
            with self.assertRaises(ValueError):
                validate_selection(selection, candidates)
        with self.assertRaises(ValueError):
            validate_selection(dict(base, candidateIds=['3']), candidates[:2])

    def test_youtube_strict_canonicalization(self):
        canonical = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'
        for url in (canonical, 'https://youtu.be/dQw4w9WgXcQ', 'https://youtube.com/shorts/dQw4w9WgXcQ'):
            self.assertEqual(canonical_url(url), canonical)
        for url in (None, '', 'http://youtu.be/dQw4w9WgXcQ', 'https://youtube.com.evil.test/watch?v=dQw4w9WgXcQ',
                    canonical + '&list=abc', 'https://user@youtube.com/watch?v=dQw4w9WgXcQ',
                    'https://youtube.com:443/watch?v=dQw4w9WgXcQ', 'https://127.0.0.1/video',
                    'https://youtu.be/../secret', 'https://youtu.be/dQw4w9WgXcQ#fragment'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                canonical_url(url)

    def test_missing_key_is_actionable_and_no_network(self):
        with patch.dict(os.environ, {}, clear=True), patch('urllib.request.build_opener') as opener:
            with self.assertRaisesRegex(ValueError, 'OPENAI_API_KEY'):
                ai_provider.request('responses', b'{}', 'application/json', 'test')
            opener.assert_not_called()

    def test_actual_catalog_hashes_and_credits(self):
        entries = catalog()
        self.assertEqual(entries[0]['id'], 'none')
        for entry in entries[1:]:
            self.assertEqual(normalize_music(entry), 'none')  # API field is musicId, not id.
            self.assertEqual(normalize_music({'musicId': entry['id']}), entry['id'])
            self.assertFalse(entry['attributionRequired'])
            self.assertEqual(entry['license'], 'CC0-1.0')
            self.assertEqual(entry['licenseUrl'], 'https://creativecommons.org/publicdomain/zero/1.0/')


class ProviderTests(unittest.TestCase):
    def test_cached_timestamp_chunks_resume_without_network_or_encoder(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            work = Path(temporary)
            for index, end in ((0, 600), (1, 100)):
                (work / f'transcript-{index:03}.json').write_text(json.dumps({
                    'segments': [{'start': 0, 'end': end, 'text': '설교 문장'}]}))
            with patch('ai_provider.request') as network, patch('ai_provider.subprocess.run') as encoder:
                segments = ai_provider.transcribe(work/'source', work, 700, lambda *args: None)
            self.assertEqual(segments[1]['start'], 600)
            self.assertEqual(segments[1]['end'], 700)
            network.assert_not_called()
            encoder.assert_not_called()

    def test_real_responses_contract_and_cached_selection(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            work = Path(temporary)
            candidates = [{'startSeconds': i*60, 'durationSeconds': 36, 'reason': 'context'} for i in range(3)]
            payload = {'output': [{'type': 'message', 'content': [
                {'type': 'output_text', 'text': json.dumps({'candidates': candidates})}]}]}
            with patch('ai_provider.request', return_value=payload) as network:
                segments = [{'start': i * 60, 'end': i * 60 + 36, 'text': 'Complete sermon sentence.'}
                            for i in range(3)]
                result = ai_provider.choose(segments, 180, work, lambda *args: None)
                again = ai_provider.choose([], 180, work, lambda *args: None)
            self.assertEqual(result, again)
            self.assertEqual(network.call_count, 1)
            endpoint, body, content_type, token = network.call_args.args
            self.assertEqual(endpoint, 'responses')
            request = json.loads(body)
            self.assertFalse(request['store'])
            self.assertTrue(request['text']['format']['strict'])
            self.assertEqual(len(token), 64)

    def test_transient_retries_bounded_and_auth_errors_redacted(self):
        import io
        import urllib.error
        from unittest.mock import MagicMock
        opener = MagicMock()
        opener.open.side_effect = [urllib.error.HTTPError('url', 429, 'private', {'Retry-After': '999'}, None),
                                  io.BytesIO(b'{"ok":true}')]
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'test-only-placeholder'}), \
                patch('urllib.request.build_opener', return_value=opener), \
                patch('ai_provider.time.sleep') as sleep:
            self.assertEqual(ai_provider.request('responses', b'{}', 'application/json', 'stable'), {'ok': True})
            sleep.assert_called_once_with(30)
            opener.open.side_effect = urllib.error.HTTPError('url', 401, 'private-provider-body', {}, None)
            with self.assertRaisesRegex(ValueError, 'OPENAI_API_KEY') as caught:
                ai_provider.request('responses', b'{}', 'application/json', 'stable')
            self.assertNotIn('private-provider-body', str(caught.exception))


class PipelineQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.queue, self.jobs = self.root / 'queue', self.root / 'jobs'
        self.queue.mkdir()
        self.jobs.mkdir()
        self.job = self.queue / 'job-1'
        self.job.mkdir()
        (self.job / 'source').write_bytes(b'original retained')
        self.request = {'id': 'job-1', 'phase': 'analyze', 'title': '설교', 'endingTexts': [], 'backgroundId': 'sky'}
        (self.job / 'request.json').write_text(json.dumps(self.request))
        self.calls = []

    def runner(self, identity, mode, update):
        self.calls.append(mode)
        local = self.jobs / identity
        if mode == 'analyze':
            candidates = [{'id': str(i), 'startSeconds': (i-1)*60, 'durationSeconds': 36,
                           'previewFile': f'preview-{i}.mp4', 'musicId': 'none', 'speed': 1,
                           'backgroundId': 'sky'} for i in range(1, 4)]
            for candidate in candidates:
                (local / candidate['previewFile']).write_bytes(b'verified candidate')
            (local / 'candidates.json').write_text(json.dumps(candidates))
        else:
            (local / 'preview.mp4').write_bytes(b'verified final')
            (local / 'preview.completion.json').write_text(json.dumps(metadata(identity, '설교')))

    def run_queue(self):
        return process_queue(self.queue, self.jobs, pipeline_runner=self.runner)

    def test_three_atomic_private_previews_and_immutable_selection(self):
        self.assertEqual(self.run_queue(), [])
        state = json.loads((self.job / 'status.json').read_text())
        self.assertEqual(state['status'], 'awaiting_selection')
        self.assertEqual(len(state['candidates']), 3)
        for i in range(1, 4):
            self.assertEqual((self.job / f'preview-{i}.mp4').stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.calls, ['analyze'])
        selection = {'candidateId': '2', 'speed': 1.2, 'backgroundId': 'forest', 'musicId': 'none'}
        (self.job / 'selection.json').write_text(json.dumps(selection))
        self.assertEqual(self.run_queue(), [])
        snapshot = self.jobs / 'job-1' / 'selection.snapshot.json'
        self.assertEqual(json.loads(snapshot.read_text()), dict(selection, musicStartSeconds=0, musicVolume=.25))
        (self.job / 'selection.json').write_text(json.dumps(dict(selection, speed=1)))
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(json.loads(snapshot.read_text()), dict(selection, musicStartSeconds=0, musicVolume=.25))
        self.assertEqual(self.calls, ['analyze', 'final'])
        self.assertEqual((self.job / 'source').read_bytes(), b'original retained')

    def test_selected_one_two_three_distinct_review_outputs(self):
        from pipeline_queue import selected_job_id
        for ids in (['1'], ['1', '3'], ['1', '2', '3']):
            with self.subTest(ids=ids):
                # Each case has an independent isolated queue.
                test = PipelineQueueTests()
                test.setUp()
                try:
                    review = test.root / 'review'
                    review.mkdir()
                    test.run_queue()
                    selection = {'candidateIds': ids, 'speed': 1.2,
                                 'backgroundId': 'forest', 'musicId': 'none'}
                    (test.job / 'selection.json').write_text(json.dumps(selection))
                    self.assertEqual(test.run_queue(), [])
                    state = json.loads((test.job / 'status.json').read_text())
                    self.assertEqual(state['status'], 'completed')
                    self.assertEqual(state['completedCount'], len(ids))
                    self.assertEqual([r['candidateId'] for r in state['results']], ids)
                    self.assertEqual(test.calls, ['analyze'] + ['final'] * len(ids))
                    self.assertEqual(process(test.jobs, review, queue=test.queue,
                                             settings=test.root / 'missing'), [])
                    for identity in ids:
                        child_id = selected_job_id('job-1', identity)
                        self.assertRegex(child_id, r'^[0-9a-f]{32}$')
                        self.assertTrue((review / child_id / 'preview.mp4').exists())
                        manifest = json.loads((test.jobs / child_id / 'manifest.json').read_text())
                        self.assertEqual(manifest['clip']['source'], str(test.jobs / 'job-1' / 'source'))
                    self.assertFalse((test.jobs / 'job-1' / 'preview.mp4').exists())
                    self.assertTrue((test.jobs / 'job-1' / 'source').exists())
                finally:
                    test.doCleanups()

    def test_selected_children_share_global_twenty_retention(self):
        self.run_queue()
        selection = {'candidateIds': ['1', '2', '3'], 'speed': 1,
                     'backgroundId': 'sky', 'musicId': 'none'}
        (self.job / 'selection.json').write_text(json.dumps(selection))
        self.assertEqual(self.run_queue(), [])
        review = self.root / 'review'
        review.mkdir()
        now = datetime.now(timezone.utc)
        for index in range(21):
            identity = f'older-{index:02}'
            local = self.jobs / identity
            local.mkdir()
            (local / 'source').write_bytes(b'original')
            (local / 'preview.mp4').write_bytes(b'old final')
            (local / 'preview.completion.json').write_text(json.dumps(
                metadata(identity, '', now - timedelta(days=1, minutes=index))))
        self.assertEqual(process(self.jobs, review, now=now, settings=self.root / 'missing'), [])
        self.assertEqual(len(list(review.glob('*/preview.mp4'))), 20)
        state = json.loads((self.job / 'status.json').read_text())
        for result in state['results']:
            self.assertTrue((review / result['id'] / 'preview.mp4').exists())
        self.assertEqual(len(list(self.jobs.glob('*/source'))), 22)
        self.assertEqual(process(self.jobs, review, now=now, settings=self.root / 'missing'), [])
        self.assertEqual(len(list(review.glob('*/preview.mp4'))), 20)

    def test_selected_execute_uses_each_excerpt_and_shared_settings(self):
        from review_handoff import persist_completion
        order = ['ending-2', 'intro', 'ending-1', 'body', 'ending-0']
        self.request.update(fontId='nanum-myeongjo', endingTexts=['first', ' ', 'last'],
                            introEnabled=True, storyboardOrder=order,
                            introFontId=None, introFontSize=100, introBackgroundId='river',
                            endingFontIds=['nanum-square-round', None, None],
                            endingFontSizes=[32, 120, None],
                            endingBackgroundIds=['sea', 'bible', None])
        timing = {'introDurationSeconds': 2.5, 'endingDurationSeconds': 7,
                  'endingDurations': [1, 15, None], 'transitionEffect': 'fade',
                  'introTransition': None, 'endingTransitions': ['none', 'slideleft', 'slideright']}
        self.request.update(timing)
        (self.job / 'request.json').write_text(json.dumps(self.request))
        self.run_queue()
        # The private manifest, not a later edit of the public request, wins.
        changed_request = dict(self.request, storyboardOrder=list(reversed(order)))
        (self.job / 'request.json').write_text(json.dumps(changed_request))
        selection = {'candidateIds': ['1', '2', '3'], 'speed': 1.2,
                     'backgroundId': 'forest', 'musicId': 'none'}
        (self.job / 'selection.json').write_text(json.dumps(selection))
        self.assertEqual(self.run_queue(), ['queue job-1: Existing render job conflicts with request'])
        persisted = json.loads((self.jobs / 'job-1' / 'manifest.json').read_text())
        self.assertEqual(persisted['storyboardOrder'], order)
        (self.job / 'request.json').write_text(json.dumps(self.request))
        (self.job / 'status.json').write_text(json.dumps({'id': 'job-1', 'status': 'queued'}))
        rendered = []
        def renderer(manifest, output, progress):
            rendered.append(manifest)
            progress(50)
            state = json.loads((output.parent / 'pipeline-state.json').read_text())
            self.assertEqual(state['progress'], 50)
            output.write_bytes(b'verified test output')
            persist_completion(output, manifest['title'])
        def pipeline(identity, mode, update):
            execute(self.jobs / identity, mode)
            update()
        with patch('candidate_pipeline.render', side_effect=renderer):
            self.assertEqual(process_queue(self.queue, self.jobs, pipeline_runner=pipeline), [])
        self.assertEqual([m['clip']['startSeconds'] for m in rendered], [0, 60, 120])
        for manifest in rendered:
            for key, value in timing.items():
                self.assertEqual(manifest[key], value)
            self.assertEqual(manifest['clip']['source'], str(self.jobs / 'job-1' / 'source'))
            self.assertEqual(manifest['speed'], 1.2)
            self.assertEqual(manifest['backgroundId'], 'forest')
            self.assertEqual(manifest['musicId'], 'none')
            self.assertEqual(manifest['fontId'], 'nanum-myeongjo')
            self.assertEqual(manifest['endingTexts'], ['first', '', 'last'])
            self.assertEqual(manifest['storyboardOrder'], order)
            self.assertTrue(manifest['introEnabled'])
            self.assertEqual(manifest['endingBackgroundIds'], ['sea', 'bible', None])
            self.assertIsNone(manifest['introFontId'])
            self.assertEqual(manifest['introFontSize'], 100)
            self.assertEqual(manifest['introBackgroundId'], 'river')
            self.assertEqual(manifest['endingFontIds'], ['nanum-square-round', None, None])
            self.assertEqual(manifest['endingFontSizes'], [32, 120, None])
        self.assertEqual(json.loads((self.job / 'status.json').read_text())['completedCount'], 3)

    def test_selected_retry_preserves_handed_off_intermediate_and_snapshot(self):
        from pipeline_queue import selected_job_id
        self.run_queue()
        review = self.root / 'review'
        review.mkdir()
        selection = {'candidateIds': ['1', '2', '3'], 'speed': 1.2,
                     'backgroundId': 'forest', 'musicId': 'none'}
        (self.job / 'selection.json').write_text(json.dumps(selection))
        seen = []
        def interrupted(identity, mode, update):
            seen.append(identity)
            if identity == selected_job_id('job-1', '2'):
                raise subprocess.CalledProcessError(1, 'test')
            self.runner(identity, mode, update)
            update()
            state = json.loads((self.job / 'status.json').read_text())
            self.assertEqual(state['status'], 'rendering')
            self.assertLess(state['progress'], 100)
        self.assertEqual(process_queue(self.queue, self.jobs, pipeline_runner=interrupted,
                                       review_path=review), [])
        state = json.loads((self.job / 'status.json').read_text())
        self.assertEqual(state['status'], 'failed')
        self.assertEqual(state['completedCount'], 1)
        receipt = state['results'][0]
        self.assertEqual(process(self.jobs, review, settings=self.root / 'missing'), [])
        self.assertFalse((self.jobs / receipt['id'] / 'preview.mp4').exists())
        (self.job / 'selection.json').write_text(json.dumps(dict(selection, candidateIds=['3'], speed=1)))
        (self.job / 'status.json').write_text(json.dumps({'id': 'job-1', 'status': 'queued'}))
        self.assertEqual(process_queue(self.queue, self.jobs, pipeline_runner=self.runner,
                                       review_path=review), [])
        state = json.loads((self.job / 'status.json').read_text())
        self.assertEqual(state['status'], 'completed')
        self.assertEqual(state['selection'], dict(selection, musicStartSeconds=0, musicVolume=.25))
        self.assertEqual(state['results'][0], receipt)
        self.assertEqual(self.calls, ['analyze', 'final', 'final', 'final'])
        # Recovery after parent status loss does not re-render, even after retention eviction.
        for child in self.jobs.iterdir():
            (child / 'preview.mp4').unlink(missing_ok=True)
        (review / receipt['id'] / 'preview.mp4').unlink()
        (self.job / 'status.json').unlink()
        self.assertEqual(process_queue(self.queue, self.jobs, pipeline_runner=self.runner,
                                       review_path=review), [])
        self.assertEqual(self.calls, ['analyze', 'final', 'final', 'final'])

    def test_analysis_missing_key_explicit_status(self):
        self.assertEqual(self.run_queue(), [])
        local = self.jobs / 'job-1'
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, 'OPENAI_API_KEY'):
                execute(local, 'analyze')
        state = json.loads((local / 'pipeline-state.json').read_text())
        self.assertEqual(state['status'], 'failed')
        self.assertIsNone(state['progress'])

    def test_invalid_selection_does_not_render(self):
        self.run_queue()
        (self.job / 'selection.json').write_text('{"candidateId":"../secret"}')
        self.assertTrue(self.run_queue())
        self.assertEqual(self.calls, ['analyze'])
        self.assertEqual(json.loads((self.job / 'status.json').read_text())['status'], 'failed')

    def test_twenty_global_completed_outputs_all_copies_originals_retained(self):
        review = self.root / 'review'
        review.mkdir()
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for index in range(23):
            identity = f'completed-{index:02}'
            job = self.jobs / identity
            job.mkdir()
            record = metadata(identity, '', now - timedelta(minutes=23-index))
            (job / 'source').write_bytes(b'original')
            (job / 'preview.mp4').write_bytes(b'final')
            (job / 'preview.completion.json').write_text(json.dumps(record))
            bundle = self.queue / identity
            bundle.mkdir()
            (bundle / 'preview.mp4').write_bytes(b'copy')
            for i in range(1, 4):
                (bundle / f'preview-{i}.mp4').write_bytes(b'candidate')
        errors = process(self.jobs, review, queue=self.queue, now=now, settings=self.root/'missing')
        self.assertEqual(errors, [])
        self.assertEqual(len(list(review.glob('*/preview.mp4'))), 20)
        for index in range(23):
            identity = f'completed-{index:02}'
            self.assertTrue((self.jobs / identity / 'source').exists())
            self.assertFalse((self.jobs / identity / 'preview.mp4').exists())
            self.assertEqual((self.queue / identity / 'preview.mp4').exists(), index >= 3)
            self.assertFalse((self.queue / identity / 'preview-1.mp4').exists())
        self.assertTrue((self.job / 'source').exists())
        self.assertEqual(process(self.jobs, review, queue=self.queue, now=now + timedelta(days=365),
                                 settings=self.root/'missing'), [])
        self.assertEqual(len(list(review.glob('*/preview.mp4'))), 20)


if __name__ == '__main__':
    unittest.main()
