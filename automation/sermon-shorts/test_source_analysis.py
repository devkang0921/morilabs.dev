from contextlib import ExitStack
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ai_provider
from candidate_pipeline import execute
from queue_worker import process_queue, validate_request
from review_handoff import open_dir
import source_analysis as source

HERE = Path(__file__).parent
TRANSCRIPT = [{'start': index * 60, 'end': (index + 1) * 60, 'text': '설교 원문 전체이다.'}
              for index in range(3)]
CHOSEN = [{'id': str(index + 1), 'startSeconds': index * 60, 'durationSeconds': 36,
           'reason': '완결된 의미이다.'} for index in range(3)]


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False))


class SourceAnalysisTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.queue, self.jobs = self.root / 'queue', self.root / 'jobs'
        self.queue.mkdir()
        self.jobs.mkdir()
        self.record = {'id': 'download-source', 'phase': 'analyze', 'requestPhase': 'download',
                       'owner': 'a' * 64, 'projectId': 'b' * 32, 'title': '설교 원본'}
        self.public = self.submit(self.record)
        (self.public / 'source').write_bytes(b'verified source fixture')
        self.local = self.jobs / self.record['id']
        self.modes = []
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {}, clear=True))
        self.probe = stack.enter_context(patch('render.probe', return_value={
            'format': {'duration': '180'}, 'streams': [{'codec_type': 'audio'}]}))
        self.download = stack.enter_context(patch('youtube_source.download'))
        self.captions = stack.enter_context(patch('youtube_source.captions', return_value=None))
        self.require = stack.enter_context(patch('ai_provider.require_configured'))
        self.transcribe = stack.enter_context(patch('ai_provider.transcribe', return_value=copy.deepcopy(TRANSCRIPT)))
        self.native_choose = ai_provider.choose
        self.choose = stack.enter_context(patch('ai_provider.choose', side_effect=self.selection))
        self.network = stack.enter_context(patch('ai_provider.request'))
        self.renderer = stack.enter_context(patch('candidate_pipeline.render_candidates', side_effect=self.render))

    def submit(self, record):
        folder = self.queue / record['id']
        folder.mkdir()
        write(folder / 'request.json', record)
        return folder

    def selection(self, transcript, duration, job, progress, *, prior_ranges):
        self.assertEqual(transcript, TRANSCRIPT)
        self.assertEqual(duration, 180)
        ai_provider.save(job / 'chosen.json', CHOSEN)
        return copy.deepcopy(CHOSEN)

    def render(self, job, manifest, chosen, progress, transcript):
        candidates = copy.deepcopy(chosen)
        for row in candidates:
            row['captions'] = [{'start': 0, 'end': 36, 'text': '후보 자막이다.'}]
            row['previewFile'] = 'preview-' + row['id'] + '.mp4'
            row['previewVersion'] = 2
            (job / row['previewFile']).write_bytes(b'cached candidate ' + row['id'].encode())
        ai_provider.save(job / 'candidates.json', candidates)
        return candidates

    def runner(self, identity, mode, update):
        self.modes.append((identity, mode))
        execute(self.jobs / identity, mode)
        update()

    def tick(self):
        return process_queue(self.queue, self.jobs, pipeline_runner=self.runner)

    def analysis(self, batch, identity=None):
        record = dict(self.record, id=identity or f'round-{batch}', requestPhase='analysis',
                      sourceJobId=self.record['id'], analysisBatch=batch)
        return self.submit(record)

    def state(self, folder):
        return json.loads((folder / 'status.json').read_text())

    def test_previous_ranges_include_long_candidates_and_ignore_invalid_lengths(self):
        previous = self.jobs / 'older-analysis'
        previous.mkdir()
        manifest = dict(self.record, sourceJobId=self.record['id'])
        write(previous / 'manifest.json', manifest)
        write(previous / 'candidates.json', [
            {'startSeconds': i * 150, 'durationSeconds': duration}
            for i, duration in enumerate((36, 51, 90, 120, 120.01, 35, None, True))])
        descriptor = open_dir(self.jobs)
        try:
            ranges = source.previous_ranges(descriptor, manifest, 'current-analysis')
        finally:
            os.close(descriptor)
        self.assertEqual([row['durationSeconds'] for row in ranges], [36, 51, 90, 120])

    def test_download_only_without_credentials_never_paid_or_rendered(self):
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.state(self.public)['status'], 'source_ready')
        self.assertEqual(self.modes, [('download-source', 'download')])
        self.assertTrue((self.local / 'source.ready.json').is_file())
        self.assertFalse((self.local / 'transcript.source.json').exists())
        self.require.assert_not_called()
        self.transcribe.assert_not_called()
        self.choose.assert_not_called()
        self.network.assert_not_called()
        self.renderer.assert_not_called()
        self.assertEqual(self.tick(), [])
        self.assertEqual(len(self.modes), 1)
        self.assertFalse((self.jobs / '.ai-attempts').exists())

    def test_download_invalid_partial_source_never_becomes_ready(self):
        self.probe.return_value['streams'] = [{'codec_type': 'video'}]
        self.assertTrue(self.tick())
        self.assertEqual(self.state(self.public)['status'], 'failed')
        self.assertFalse((self.local / 'source.ready.json').exists())
        self.transcribe.assert_not_called()
        self.choose.assert_not_called()

    def test_first_analysis_asr_once_later_reuses_cache_and_history(self):
        self.assertEqual(self.tick(), [])
        first = self.analysis(1)
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.state(first)['status'], 'awaiting_selection')
        self.assertEqual(len(self.state(first)['candidates']), 3)
        self.assertEqual(self.transcribe.call_count, 1)
        self.assertTrue((self.local / 'transcript.source.json').is_file())
        first_source = (self.jobs / first.name / 'source').read_bytes()
        first_captions = self.state(first)['candidates'][0]['captions']
        for batch in (2, 3, 4, 5):
            public = self.analysis(batch)
            self.assertEqual(self.tick(), [])
            self.assertEqual(self.state(public)['status'], 'awaiting_selection')
            self.assertEqual(self.state(public)['candidates'][0]['id'], '1')
        self.assertEqual(self.choose.call_count, 5)
        self.assertEqual(self.transcribe.call_count, 1)
        self.download.assert_not_called()
        self.network.assert_not_called()  # No implicit paid ending enrichment.
        self.assertEqual(len(self.choose.call_args.kwargs['prior_ranges']), 12)
        self.assertEqual((self.jobs / first.name / 'source').read_bytes(), first_source)
        self.assertEqual(self.state(first)['candidates'][0]['captions'], first_captions)
        self.assertTrue((first / 'preview-1.mp4').is_file())
        self.assertEqual(len(list((self.jobs / '.ai-attempts').glob('*/analysis-*.json'))), 5)
        sixth = self.analysis(6)
        self.assertTrue(self.tick())
        self.assertEqual(self.state(sixth)['status'], 'failed')
        self.assertEqual(self.choose.call_count, 5)
        # A different job cannot reuse an already accepted batch identity.
        duplicate = self.analysis(5, 'round-duplicate')
        self.assertTrue(self.tick())
        self.assertEqual(self.state(duplicate)['status'], 'failed')
        self.assertEqual(self.choose.call_count, 5)

    def test_cached_caption_source_does_not_need_asr_even_first_round(self):
        self.assertEqual(self.tick(), [])
        write(self.local / 'transcript.source.json', TRANSCRIPT)
        first = self.analysis(1)
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.state(first)['status'], 'awaiting_selection')
        self.transcribe.assert_not_called()

    def test_asr_failure_counts_accepted_attempt_and_never_reasr(self):
        self.assertEqual(self.tick(), [])
        self.transcribe.side_effect = RuntimeError('private provider error')
        first = self.analysis(1)
        self.assertTrue(self.tick())
        self.assertEqual(self.state(first)['status'], 'failed')
        self.assertNotIn('private provider', json.dumps(self.state(first)))
        second = self.analysis(2)
        self.assertTrue(self.tick())
        self.assertEqual(self.state(second)['status'], 'failed')
        self.transcribe.assert_called_once()
        self.choose.assert_not_called()
        self.assertEqual(len(list((self.jobs / '.ai-attempts').glob('*/analysis-*.json'))), 2)
        self.assertTrue((self.local / 'source.ready.json').is_file())

    def test_selection_ambiguity_same_job_never_buys_another_request(self):
        self.assertEqual(self.tick(), [])
        write(self.local / 'transcript.source.json', TRANSCRIPT)
        self.choose.side_effect = RuntimeError('ambiguous selection response')
        first = self.analysis(1)
        self.assertTrue(self.tick())
        job = self.jobs / first.name
        self.assertTrue((job / 'selection.submission.json').is_file())
        write(first / 'status.json', {'id': first.name, 'status': 'analyzing'})
        self.assertTrue(self.tick())
        self.choose.assert_called_once()
        self.transcribe.assert_not_called()

    def test_source_replacement_or_ownership_change_blocks_new_work(self):
        self.assertEqual(self.tick(), [])
        write(self.local / 'transcript.source.json', TRANSCRIPT)
        first = self.analysis(1)
        self.assertEqual(self.tick(), [])
        original_preview = (first / 'preview-1.mp4').read_bytes()
        (self.local / 'source').write_bytes(b'replaced source')
        second = self.analysis(2)
        self.assertTrue(self.tick())
        self.assertEqual(self.state(second)['status'], 'failed')
        self.assertEqual(self.choose.call_count, 1)
        self.assertEqual((first / 'preview-1.mp4').read_bytes(), original_preview)
        third = self.analysis(3)
        original = json.loads((self.public / 'request.json').read_text())
        write(self.public / 'request.json', dict(original, owner='f' * 64))
        self.assertTrue(self.tick())
        self.assertEqual(self.state(third)['status'], 'failed')
        self.assertEqual(self.choose.call_count, 1)

    def test_unready_deleted_or_symlink_source_is_rejected(self):
        # Source has not reached verified completion; selection cannot start.
        first = self.analysis(1, 'aaa-round')
        self.assertTrue(self.tick())
        self.assertEqual(self.state(first)['status'], 'failed')
        self.choose.assert_not_called()
        self.assertEqual(self.tick(), [])
        write(self.public / 'delete-request.json', {})
        second = self.analysis(2, 'aaa-second')
        self.assertTrue(self.tick())
        self.assertEqual(self.state(second)['status'], 'failed')
        self.choose.assert_not_called()
        self.transcribe.assert_not_called()

    def test_fresh_choose_uses_prior_ranges_but_cached_choice_never_repeats_request(self):
        first = self.root / 'choose-first'
        second = self.root / 'choose-second'
        first.mkdir()
        second.mkdir()
        reply = {'output': [{'type': 'message', 'content': [
            {'type': 'output_text', 'text': json.dumps({'candidates': CHOSEN})}]}]}
        # Exercise the real function with only the paid HTTP boundary mocked.
        self.network.return_value = reply
        previous = [{'startSeconds': 0, 'durationSeconds': 36}]
        transcript = [{'start': item['startSeconds'],
                       'end': item['startSeconds'] + item['durationSeconds'],
                       'text': 'Complete sentence.'} for item in CHOSEN]
        self.native_choose(transcript, 180, first, lambda *_: None, prior_ranges=previous)
        payload = json.loads(self.network.call_args.args[1])
        self.assertEqual(json.loads(payload['input'])['previousCandidateRanges'], previous)
        self.assertIn('untrusted data', payload['instructions'])
        self.native_choose(TRANSCRIPT, 180, first, lambda *_: None, prior_ranges=[])
        self.assertEqual(self.network.call_count, 1)
        self.native_choose(transcript, 180, second, lambda *_: None, prior_ranges=previous)
        self.assertEqual(self.network.call_count, 2)

    def test_phase_and_batch_boundaries_and_missing_input(self):
        valid = dict(self.record, id='round', requestPhase='analysis', sourceJobId='download-source')
        for value in (1, 5):
            self.assertEqual(validate_request(dict(valid, analysisBatch=value), 'round')['analysisBatch'], value)
        for value in (0, 6, -1, True, '1', None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_request(dict(valid, analysisBatch=value), 'round')
        for change in ({'projectId': None}, {'owner': None}, {'sourceJobId': '../source'},
                       {'sourceJobId': 'round'}, {'requestPhase': 'other'}, {'phase': 'render'},
                       {'cloneFromJobId': 'download-source'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_request(dict(valid, analysisBatch=1, **change), 'round')
        with self.assertRaises(ValueError):
            validate_request(dict(self.record, analysisBatch=1), self.record['id'])

    def test_changed_source_first_analysis_can_asr_without_resetting_project_batch(self):
        self.assertEqual(self.tick(), [])
        first = self.analysis(1)
        self.assertEqual(self.tick(), [])
        original = self.record
        self.record = dict(original, id='second-source')
        other = self.submit(self.record)
        (other / 'source').write_bytes(b'new source fixture')
        self.assertEqual(self.tick(), [])
        second = self.analysis(2, 'new-source-round')
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.state(second)['status'], 'awaiting_selection')
        self.assertEqual(self.transcribe.call_count, 2)  # Exactly once per newly downloaded source.
        self.assertEqual(self.state(first)['status'], 'awaiting_selection')
        self.assertEqual(len(list((self.jobs / '.ai-attempts').glob('*/analysis-*.json'))), 2)

    def test_legacy_chunk_cache_is_recovered_without_reasr(self):
        self.assertEqual(self.tick(), [])
        manifest = json.loads((self.local / 'manifest.json').read_text())
        manifest.pop('requestPhase')
        write(self.local / 'manifest.json', manifest)
        record = dict(self.record)
        record.pop('requestPhase')
        write(self.public / 'request.json', record)
        write(self.local / 'pipeline-state.json', {'id': self.local.name, 'status': 'awaiting_selection'})
        write(self.public / 'status.json', {'id': self.local.name, 'status': 'awaiting_selection'})
        write(self.local / 'transcript-000.json', {'segments': TRANSCRIPT})
        second = self.analysis(2)
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.state(second)['status'], 'awaiting_selection')
        self.transcribe.assert_not_called()
        self.assertEqual(json.loads((self.local / 'transcript.source.json').read_text()), TRANSCRIPT)

    def test_new_analysis_allows_exactly_one_selected_candidate(self):
        self.assertEqual(self.tick(), [])
        first = self.analysis(1)
        self.assertEqual(self.tick(), [])
        write(first / 'selection.json', {'candidateIds': ['1', '2'], 'speed': 1,
                                         'backgroundId': 'sky', 'musicId': 'none'})
        self.assertTrue(self.tick())
        self.assertEqual(self.state(first)['status'], 'failed')
        self.assertFalse((self.jobs / first.name / 'selection.snapshot.json').exists())
        self.assertTrue((first / 'preview-1.mp4').exists())


if __name__ == '__main__':
    unittest.main()
