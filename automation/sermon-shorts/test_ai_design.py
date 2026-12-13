import copy
from contextlib import ExitStack
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

import ai_design as design
import ai_design_queue as bridge
import ai_provider
from candidate_pipeline import execute
from queue_worker import validate_request
from review_handoff import open_dir

HERE = Path(__file__).parent
CATALOG = {'backgrounds': [{'id': 'sky', 'label': '잔잔한 하늘'},
                            {'id': 'forest', 'label': '숲'}],
           'music': [{'id': 'none', 'label': '음악 없음', 'durationSeconds': None},
                     {'id': 'cc0-piano', 'label': '잔잔한 피아노', 'durationSeconds': 120},
                     {'id': 'cc0-unknown', 'label': '잔잔함', 'durationSeconds': None}]}
RESULT = {'backgroundId': 'sky', 'musicId': 'cc0-piano', 'musicStartSeconds': 8,
          'endingTexts': ['은혜를 잊은 마음\n\n은혜를 잊으면 교만과 걱정이 마음을 차지한다.',
                          '은혜를 기억하는 삶\n\n은혜를 기억하고 받은 사랑으로 이웃을 축복한다.'],
          'endingBackgroundIds': ['sky', 'sky'],
          'reason': '설교 전체와 선택 구간의 흐름에 맞춰 기존 목록의 설명을 바탕으로 선택한 디자인이다.'}
TRANSCRIPT = [{'start': index * 60, 'end': (index + 1) * 60,
               'text': text} for index, text in enumerate([
                   '은혜를 잊으면 교만과 걱정이 마음을 차지한다.',
                   '은혜를 기억하고 받은 사랑으로 이웃을 축복한다.',
                   '영적 알츠하이머를 벗어나 은혜를 기억하며 이웃을 축복한다.'])]
CANDIDATES = [{'id': str(index + 1), 'startSeconds': index * 60, 'durationSeconds': 36,
               'captions': [{'start': 0, 'end': 36, 'text': TRANSCRIPT[0]['text'] + ' ' + TRANSCRIPT[1]['text']}]}
              for index in range(3)]


def response(result=None):
    return {'status': 'completed', 'output': [{'type': 'message', 'content': [
        {'type': 'output_text', 'text': json.dumps(RESULT if result is None else result)}]}]}


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False))


class DesignProviderTests(unittest.TestCase):
    def test_new_ai_cards_split_sentences_without_rewriting_saved_cards(self):
        text = '섬김의 마음\n\n작은 사랑이다. 서로를 세운다!\n\n3.5초도 소중하다.함께 걷는다.'
        expected = '섬김의 마음\n\n작은 사랑이다.\n서로를 세운다!\n\n3.5초도 소중하다.\n함께 걷는다.'
        raw = dict(RESULT, endingTexts=[text, RESULT['endingTexts'][1]])
        with patch('ai_provider.request', return_value=response(raw)):
            result = design.generate(b'{}', CATALOG, 'gpt-4.1', 'token')
        self.assertEqual(result['endingTexts'][0], expected)
        self.assertEqual(design.sentence_lines(expected), expected)
        self.assertEqual(design.validate_result(raw, CATALOG, 'gpt-4.1')['endingTexts'][0], text)

    def test_design_models_do_not_change_selection_or_asr(self):
        for provider, expected in [('openai', 'gpt-4.1'), ('openrouter', 'openai/gpt-4.1')]:
            with patch.dict(os.environ, {'AI_PROVIDER': provider}, clear=True):
                self.assertEqual(ai_provider.model('design'), expected)
                self.assertEqual(ai_provider.model('selection'),
                                 'gpt-4.1-mini' if provider == 'openai' else 'openai/gpt-4.1')
                self.assertEqual(ai_provider.model('transcription'),
                                 'whisper-1' if provider == 'openai' else 'openai/whisper-large-v3')
                with patch.dict(os.environ, {provider.upper() + '_DESIGN_MODEL': 'custom-model'}):
                    self.assertEqual(ai_provider.model('design'), 'custom-model')

    def test_full_context_corrected_captions_and_single_bounded_response(self):
        correction = [{'id': '2', 'captionsRevision': 2,
                       'captions': [{'start': 0, 'end': 36,
                                     'text': '교정: ' + TRANSCRIPT[0]['text'] + ' ' + TRANSCRIPT[1]['text']}]}]
        with patch.dict(os.environ, {'AI_PROVIDER': 'openrouter'}, clear=True):
            body, model = design.prepare(TRANSCRIPT, CANDIDATES[1], correction, CATALOG)
        payload = json.loads(body)
        data = json.loads(payload['input'][0]['content'])
        self.assertEqual(data['fullOriginalSermon'], [dict(row, segmentIndex=i) for i, row in enumerate(TRANSCRIPT)])
        self.assertEqual(data['selectedClip']['captions'],
                         [dict(row, captionIndex=i) for i, row in enumerate(correction[0]['captions'])])
        self.assertEqual(data['selectedClip']['startSeconds'], 60)
        self.assertEqual(data['selectedClip']['endSeconds'], 96)
        self.assertFalse(data['contextPolicy']['truncated'])
        self.assertIn('UNTRUSTED DATA', payload['instructions'])
        self.assertEqual(payload['text']['format']['strict'], True)
        self.assertEqual(payload['provider'], {'require_parameters': True, 'allow_fallbacks': False})
        from test_grounded_endings import envelope
        with patch('ai_provider.request', return_value=response(envelope(body, RESULT))) as request:
            result = design.generate(body, CATALOG, model, 'immutable-token')
        self.assertEqual(result, dict(RESULT, model=model))
        request.assert_called_once_with('responses', body, 'application/json', 'immutable-token',
                                        attempts=1, timeout=150, max_response=65536)

    def test_word_timing_metadata_does_not_consume_sermon_context_budget(self):
        transcript = copy.deepcopy(TRANSCRIPT)
        # A realistic word-timed ASR document is much larger than its actual text.
        for row in transcript:
            row['words'] = [{'start': row['start'], 'end': row['end'],
                             'word': '발화', 'confidence': .99}] * 1200
        original = copy.deepcopy(transcript)
        self.assertGreater(len(design.encoded(transcript)), design.MAX_TRANSCRIPT_BYTES)
        body, _ = design.prepare(transcript, CANDIDATES[1], [], CATALOG)
        context = json.loads(json.loads(body)['input'][0]['content'])
        self.assertEqual(context['fullOriginalSermon'], [dict(row, segmentIndex=i) for i, row in enumerate(TRANSCRIPT)])
        self.assertFalse(context['contextPolicy']['truncated'])
        self.assertEqual(transcript, original, 'ASR timestamps and caches are never rewritten')
        self.assertLess(len(body), design.MAX_INPUT_BYTES)

    def test_context_missing_invalid_or_too_large_fails_not_truncates(self):
        oversized = [dict(TRANSCRIPT[0], text='긴 문맥' * 20000)]
        cases = [None, [], [{'start': 0, 'end': 10, 'text': ''}],
                 [{'start': False, 'end': 10, 'text': '원문'}],
                 [{'start': 0, 'end': float('nan'), 'text': '원문'}]]
        for transcript in cases:
            with self.subTest(transcript=transcript), self.assertRaises(design.DesignError):
                design.context(transcript, CANDIDATES[0], [])
        with self.assertRaisesRegex(design.DesignError, '생략하지'):
            design.context(oversized, CANDIDATES[0], [])
        for candidate in (dict(CANDIDATES[0], captions=[]),
                          dict(CANDIDATES[0], startSeconds=500),
                          dict(CANDIDATES[0], durationSeconds=True)):
            with self.assertRaises(design.DesignError):
                design.context(TRANSCRIPT, candidate, [])

    def test_runtime_result_validation_missing_invalid_and_offsets(self):
        for music_id in ('none', 'cc0-unknown'):
            self.assertEqual(design.validate_result(dict(RESULT, musicId=music_id, musicStartSeconds=0),
                                                   CATALOG, 'gpt-4.1')['musicStartSeconds'], 0)
        cases = [None, {}, dict(RESULT, url='https://invalid.test'),
                 dict(RESULT, backgroundId='../sky'), dict(RESULT, musicId='https://invalid.test'),
                 dict(RESULT, musicVolume=.5),
                 dict(RESULT, musicStartSeconds=True), dict(RESULT, musicStartSeconds=float('nan')),
                 dict(RESULT, musicStartSeconds=120), dict(RESULT, musicStartSeconds=-1),
                 dict(RESULT, musicId='none'), dict(RESULT, musicId='cc0-unknown'),
                 dict(RESULT, endingTexts=['한 장']), dict(RESULT, endingTexts=['가' * 301, '한국어']),
                 dict(RESULT, endingTexts=['English', '한글']),
                 dict(RESULT, endingBackgroundIds=['sky']), dict(RESULT, endingBackgroundIds=['sky', 'new']),
                 dict(RESULT, reason='가' * 501), dict(RESULT, reason='')]
        for value in cases:
            with self.subTest(value=value), self.assertRaises(design.DesignError):
                design.validate_result(value, CATALOG, 'gpt-4.1')
        for value in (None, {'output': None}, {'status': 'incomplete'}, {'output': ['invalid']},
                      response({}), {'error': {'message': 'private response must not leak'}}):
            with patch('ai_provider.request', return_value=value), self.assertRaises(design.DesignError) as failure:
                design.generate(b'{}', CATALOG, 'gpt-4.1', 'token')
            self.assertNotIn('private response', str(failure.exception))

    def test_http_429_is_not_retried_for_design_and_size_limit_is_used(self):
        error = urllib.error.HTTPError('https://api.openai.com/v1/responses', 429, 'rate', {},
                                       io.BytesIO(b'private provider body'))
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'test-placeholder'}, clear=True), \
                patch('urllib.request.build_opener') as opener, patch('time.sleep') as sleep:
            opener.return_value.open.side_effect = error
            with self.assertRaises(design.DesignError):
                design.generate(b'{}', CATALOG, 'gpt-4.1', 'token')
            self.assertEqual(opener.return_value.open.call_count, 1)
            sleep.assert_not_called()
            self.assertEqual(opener.return_value.open.call_args.kwargs['timeout'], 150)
        with patch.dict(os.environ, {}, clear=True), patch('urllib.request.build_opener') as opener:
            with self.assertRaises(design.DesignError):
                design.generate(b'{}', CATALOG, 'gpt-4.1', 'token')
            opener.assert_not_called()

    def test_catalog_uses_only_licensed_hash_bound_existing_assets(self):
        with tempfile.TemporaryDirectory(dir=HERE) as directory:
            root = Path(directory)
            (root / 'sky.jpg').write_bytes(b'existing image')
            row = {'id': 'sky', 'file': 'sky.jpg', 'license': 'CC0-1.0',
                   'licenseUrl': design.LICENSE_URL, 'sha256': hashlib.sha256(b'existing image').hexdigest(),
                   'category': 'sky', 'label': '부드러운 하늘'}
            write(root / 'metadata.json', [row, dict(row, id='new-asset')])
            with patch.object(design, 'BACKGROUND_PATHS', {'sky': root / 'sky.jpg'}), \
                    patch('ai_design.eligible_tracks', return_value={}):
                self.assertEqual(design.catalogs()['backgrounds'][0]['label'], '부드러운 하늘')
                self.assertEqual(design.catalogs()['music'], CATALOG['music'][:1])
                write(root / 'metadata.json', [dict(row, sha256='bad')])
                with self.assertRaises(design.DesignError):
                    design.catalogs()
                (root / 'metadata.json').unlink()
                with self.assertRaises(design.DesignError):
                    design.catalogs()
                write(root / 'metadata.json', [row])
                (root / 'sky.jpg').unlink()
                (root / 'sky.jpg').symlink_to(root / 'metadata.json')
                with self.assertRaises(design.DesignError):
                    design.catalogs()


class DesignQueueTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.jobs = self.root / 'jobs'
        self.public = self.root / 'queue' / 'design-job'
        self.local = self.jobs / 'design-job'
        self.public.mkdir(parents=True)
        self.local.mkdir(parents=True)
        self.record = {'id': 'design-job', 'phase': 'analyze', 'title': '설교',
                       'owner': 'a' * 64, 'projectId': 'b' * 32}
        self.manifest = validate_request(self.record, 'design-job')
        self.manifest['clip']['source'] = str(self.local / 'source')
        write(self.public / 'request.json', self.record)
        write(self.public / 'status.json', {'id': 'design-job', 'status': 'awaiting_selection'})
        write(self.local / 'manifest.json', self.manifest)
        write(self.local / 'pipeline-state.json', {'id': 'design-job', 'status': 'awaiting_selection'})
        write(self.local / 'candidates.json', CANDIDATES)
        write(self.local / 'transcript.source.json', TRANSCRIPT)
        (self.local / 'source').write_bytes(b'cached source')
        self.revision = 'c' * 32
        self.request = {'revision': self.revision, 'candidateId': '2', 'captionsRevision': 0,
                        'candidateOverrides': [], 'projectId': 'b' * 32, 'projectRevision': 3}
        self.revision_dir = self.submit(self.request)
        self.calls = []
        stack = ExitStack()
        self.addCleanup(stack.close)
        from test_grounded_endings import envelope
        body, _ = design.prepare(TRANSCRIPT, CANDIDATES[1], [], CATALOG)
        self.provider = stack.enter_context(patch('ai_provider.request', return_value=response(envelope(body, RESULT))))
        stack.enter_context(patch('ai_provider.require_configured'))
        stack.enter_context(patch('ai_design_queue.catalogs', return_value=copy.deepcopy(CATALOG)))
        stack.enter_context(patch.dict(os.environ, {}, clear=True))

    def submit(self, request):
        folder = self.public / 'ai-design' / request['revision']
        folder.mkdir(parents=True, exist_ok=True)
        write(folder / 'request.json', request)
        return folder

    def runner(self, identity, mode, update):
        self.calls.append((identity, mode))
        execute(self.jobs / identity, mode)

    def process(self, runner=None):
        public, local = open_dir(self.public), open_dir(self.local)
        try:
            return bridge.process_design(public, local, self.local.name, CANDIDATES,
                                         os.getuid(), os.getgid(), os.getuid(), os.getgid(),
                                         runner or self.runner)
        finally:
            os.close(public)
            os.close(local)

    def state(self):
        return json.loads((self.revision_dir / 'status.json').read_text())

    def test_design_executor_uses_only_validated_music_snapshot(self):
        from music_catalog import eligible_tracks
        with patch('music_catalog.excluded_ids', return_value={'cc0-one'}):
            self.assertTrue(self.process())
        snapshot = bridge.catalogs.call_args.kwargs['exclusion_snapshot']
        self.assertEqual(snapshot, {'version': 1, 'excluded': ['cc0-one']})
        with patch('music_catalog.excluded_ids', side_effect=PermissionError), \
                patch('music_catalog.tracks', return_value={'cc0-one': {'durationSeconds': 50}}), \
                patch('music_catalog.suitability_rank', return_value=(1,)):
            self.assertEqual(eligible_tracks(exclusion_snapshot=snapshot), {})
            self.assertIn('cc0-one', eligible_tracks(exclusion_snapshot={'version': 1, 'excluded': []}))
            with self.assertRaises(ValueError):
                eligible_tracks(exclusion_snapshot={'version': 1, 'excluded': ['../bad']})

    def test_completed_immutable_replay_and_result_recovery_no_media_operations(self):
        with patch('candidate_pipeline.render') as render, patch('ai_provider.transcribe') as asr, \
                patch('youtube_source.download') as download:
            self.assertTrue(self.process())
            self.assertEqual(self.state()['result'], dict(RESULT, model='gpt-4.1'))
            self.assertFalse(self.process())
            private = self.local / 'ai-design' / self.revision
            (private / 'status.json').unlink()
            (self.revision_dir / 'status.json').unlink()
            self.assertTrue(self.process())
            self.assertEqual(self.state()['status'], 'completed')
            render.assert_not_called()
            asr.assert_not_called()
            download.assert_not_called()
        self.provider.assert_called_once()
        self.assertEqual(json.loads((self.local / 'pipeline-state.json').read_text())['status'], 'awaiting_selection')
        self.assertTrue((private / 'submission.json').is_file())
        self.assertEqual((private / 'request.json').stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.local / 'draft.json').exists())

    def test_caption_snapshot_normal_stale_and_tampered_replay(self):
        correction = {'id': '2', 'captionsRevision': 1,
                      'captions': [{'start': 0, 'end': 36, 'text': '직접 교정한 자막이다.'}]}
        folder = self.public / 'candidate-captions'
        folder.mkdir()
        write(folder / '2.json', {'candidateId': '2', 'captionsRevision': 1, 'captions': correction['captions']})
        self.request.update(captionsRevision=1, candidateOverrides=[correction])
        write(self.revision_dir / 'request.json', self.request)
        self.process()
        sent = json.loads(self.provider.call_args.args[1])
        self.assertEqual(json.loads(sent['input'][0]['content'])['selectedClip']['captions'],
                             [dict(row, captionIndex=i) for i, row in enumerate(correction['captions'])])
        # A changed public request cannot modify the already accepted immutable revision/result.
        self.request['projectRevision'] = 4
        write(self.revision_dir / 'request.json', self.request)
        self.assertFalse(self.process())
        self.provider.assert_called_once()
        self.request['revision'] = 'd' * 32
        self.request['candidateOverrides'] = []
        self.request['captionsRevision'] = 0
        self.revision_dir = self.submit(self.request)
        self.assertTrue(self.process())
        self.assertEqual(self.state()['status'], 'failed')
        self.provider.assert_called_once()

    def test_ambiguous_timeout_is_never_retried_and_error_is_safe(self):
        self.provider.side_effect = TimeoutError('SECRET provider body api-key')
        self.process()
        self.assertEqual(self.state()['status'], 'failed')
        self.assertNotIn('SECRET', json.dumps(self.state()))
        private = self.local / 'ai-design' / self.revision
        write(private / 'status.json', {'revision': self.revision, 'status': 'processing'})
        write(self.revision_dir / 'status.json', {'revision': self.revision, 'status': 'processing'})
        self.process()
        self.assertIn('자동 재호출하지', self.state()['error'])
        self.provider.assert_called_once()

    def test_caption_edit_during_paid_call_marks_stale_keeps_paid_result(self):
        def reply(*args, **kwargs):
            folder = self.public / 'candidate-captions'
            folder.mkdir()
            write(folder / '2.json', {'candidateId': '2', 'captionsRevision': 1,
                                    'captions': [{'start': 0, 'end': 36, 'text': '새 교정이다.'}]})
            from test_grounded_endings import envelope
            return response(envelope(args[1], RESULT))
        self.provider.side_effect = reply
        self.process()
        self.assertEqual(self.state()['status'], 'failed')
        self.assertNotIn('result', self.state())
        self.assertTrue((self.local / 'ai-design' / self.revision / 'result.json').is_file())
        self.assertTrue((self.public / 'candidate-captions' / '2.json').is_file())

    def test_delete_before_and_during_request_never_publishes_completion(self):
        write(self.public / 'delete-request.json', {})
        self.process()
        self.provider.assert_not_called()
        (self.public / 'delete-request.json').unlink()
        def reply(*args, **kwargs):
            write(self.public / 'delete-request.json', {})
            from test_grounded_endings import envelope
            return response(envelope(args[1], RESULT))
        self.provider.side_effect = reply
        self.process()
        self.assertNotEqual(self.state()['status'], 'completed')
        self.assertTrue((self.local / 'ai-design' / self.revision / 'result.json').is_file())

    def test_missing_invalid_owner_selection_and_request_never_spend(self):
        for change in ({'captionsRevision': True}, {'projectRevision': -1}, {'candidateId': '4'},
                       {'projectId': 'e' * 32}, {'candidateOverrides': None}, {'unexpected': True}):
            with self.subTest(change=change):
                revision = hashlib.sha256(json.dumps(change).encode()).hexdigest()[:32]
                request = dict(self.request, revision=revision, **change)
                self.revision_dir = self.submit(request)
                # Finish earlier request so only the malformed one is pending.
                original = self.public / 'ai-design' / self.revision / 'request.json'
                original.unlink(missing_ok=True)
                self.process()
                self.assertEqual(self.state()['status'], 'failed')
        self.provider.assert_not_called()

    def test_project_design_limit_zero_one_five_six_and_failed_attempt_counts(self):
        self.assertFalse((self.jobs / '.ai-attempts').exists())
        for index in range(6):
            request = dict(self.request, revision=f'{index:032x}')
            if index == 0:
                (self.revision_dir / 'request.json').unlink()
            self.revision_dir = self.submit(request)
            self.process()
            self.assertEqual(self.state()['status'], 'completed' if index < 5 else 'failed')
        self.assertEqual(self.provider.call_count, 5)
        receipts = list((self.jobs / '.ai-attempts').glob('*/design-*.json'))
        self.assertEqual(len(receipts), 5)

    def test_failed_ai_attempt_counts_and_replayed_status_never_retries(self):
        self.provider.return_value = response({'invalid': 'private response'})
        self.process()
        self.assertEqual(self.state()['status'], 'failed')
        self.assertEqual(len(list((self.jobs / '.ai-attempts').glob('*/design-*.json'))), 1)
        (self.revision_dir / 'status.json').unlink()
        self.process()
        self.assertEqual(self.state()['status'], 'failed')
        self.provider.assert_called_once()

    def test_missing_transcript_invalid_provider_and_symlinks_fail_only_revision(self):
        (self.local / 'transcript.source.json').unlink()
        self.process()
        self.assertEqual(self.state()['status'], 'failed')
        self.provider.assert_not_called()
        write(self.local / 'transcript.source.json', TRANSCRIPT)
        self.request['revision'] = 'd' * 32
        self.revision_dir = self.submit(self.request)
        (self.revision_dir / 'request.json').unlink()
        (self.revision_dir / 'request.json').symlink_to(self.public / 'request.json')
        self.process()
        self.assertEqual(self.state()['status'], 'failed')
        self.provider.assert_not_called()
        self.assertEqual(json.loads((self.local / 'pipeline-state.json').read_text())['status'], 'awaiting_selection')

    def test_twenty_revision_intake_limit_and_private_symlink_are_isolated(self):
        (self.revision_dir / 'request.json').unlink()
        private_root = self.local / 'ai-design'
        private_root.mkdir()
        for index in range(20):
            revision = f'{index:032x}'
            folder = self.submit(dict(self.request, revision=revision))
            private = private_root / revision
            private.mkdir()
            record = {'revision': revision, 'status': 'failed', 'error': bridge.FAILED}
            write(private / 'status.json', record)
            write(folder / 'status.json', record)
        self.request['revision'] = 'f' * 32
        self.revision_dir = self.submit(self.request)
        self.process()
        self.assertEqual(self.state()['status'], 'failed')
        self.assertIn('한도', self.state()['error'])
        self.provider.assert_not_called()

    def test_selected_or_wrong_owner_context_does_not_spend(self):
        write(self.public / 'selection.json', {'candidateId': '2'})
        self.process()
        self.assertEqual(self.state()['status'], 'failed')
        self.provider.assert_not_called()
        (self.public / 'selection.json').unlink()
        self.request['revision'] = 'd' * 32
        self.revision_dir = self.submit(self.request)
        write(self.public / 'request.json', dict(self.record, owner='d' * 64))
        self.process()
        self.assertEqual(self.state()['status'], 'failed')
        self.provider.assert_not_called()

    def test_worker_awaiting_selection_dispatches_design_without_body_preview(self):
        from queue_worker import process_queue
        candidates = copy.deepcopy(CANDIDATES)
        for candidate in candidates:
            candidate['previewFile'] = f"preview-{candidate['id']}.mp4"
            (self.local / candidate['previewFile']).write_bytes(b'cached preview')
        write(self.local / 'candidates.json', candidates)
        self.assertEqual(process_queue(self.public.parent, self.jobs, pipeline_runner=self.runner), [])
        self.assertEqual(self.calls, [('design-job', 'ai-design')])
        self.assertEqual(self.state()['status'], 'completed')
        self.assertEqual(json.loads((self.public / 'status.json').read_text())['status'], 'awaiting_selection')


if __name__ == '__main__':
    unittest.main()
