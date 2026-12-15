"""Offline end-to-end queue adapter tests; no providers, media downloads or uploads."""
import copy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ai_design
import automation_rank
import candidate_pipeline
import review_handoff
from automation_pipeline import PipelineFailure, QueuePipeline, SHARED_OWNER, identities
from automation_worker import SETTINGS
from test_automation_worker import NEW, OUTPUT, write

HERE = Path(__file__).parent


def reply(value):
    return {'status': 'completed', 'output': [{'type': 'message', 'content': [
        {'type': 'output_text', 'text': json.dumps(value, ensure_ascii=False)}]}]}


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.jobs, self.review, self.manual = (self.root / name for name in ('jobs', 'review', 'manual'))
        for folder in (self.jobs, self.review, self.manual, self.root / 'queue'):
            folder.mkdir()
        self.ids = identities(NEW)
        self.local = self.jobs / self.ids['jobId']
        self.record = {'sourceVideoId': NEW, 'title': '자동 설교', 'settings': copy.deepcopy(SETTINGS)}
        self.modes, self.best_calls, self.uploads = [], 0, 0
        self.pipeline = self.make_pipeline()
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {'SERMON_AI_PROVIDER': 'openai', 'OPENAI_API_KEY': 'offline-fixture'}).start()
        patch('ai_provider.configured', return_value=True).start()
        patch('ai_provider.require_configured').start()
        patch('pipeline_queue.configured', return_value=True).start()
        patch('youtube_oauth.configured', return_value=True).start()
        patch('youtube_upload.process_completed', side_effect=self.upload).start()
        patch('youtube_source.download', side_effect=self.download).start()
        patch('render.probe', return_value={'format': {'duration': 600},
                                                   'streams': [{'codec_type': 'audio'}, {'codec_type':'video', 'width':1920, 'height':1080}]}).start()
        self.asr = patch('ai_provider.transcribe', return_value=[{
            'start': 0, 'end': 600, 'text': '원본 말씀입니다.',
            'words': [{'word': '말씀입니다.', 'start': 100.15, 'end': 101.4}]}]).start()
        patch('caption_correction.correct', side_effect=lambda rows, *_, **kwargs: rows).start()
        self.choose = patch('ai_provider.choose', return_value=[{
            'id': str(i + 1), 'startSeconds': i * 100, 'durationSeconds': 36,
            'reason': '완전한 메시지'} for i in range(3)]).start()
        patch('candidate_pipeline.render_candidates', side_effect=self.candidates).start()
        patch('candidate_pipeline.render', side_effect=self.render).start()
        patch('ai_design.catalogs', return_value={'backgrounds': [{'id': 'sky'}],
                                                'music': [{'id': 'none'}]}).start()
        self.ai = patch('ai_provider.request', side_effect=self.ai_response).start()

    def make_pipeline(self):
        return QueuePipeline(self.root, SHARED_OWNER, os.getuid(), os.getgid(), os.getuid(), os.getgid(),
                             jobs=self.jobs, review=self.review, manual_queue=self.manual,
                             runner=self.run_pipeline, best_runner=self.best)

    def download(self, _url, job, *_args, **_kwargs):
        (job / 'source').write_bytes(b'original source retained')
        return {'durationSeconds': 600, 'hasAudio': True}

    def candidates(self, job, manifest, chosen, progress, transcript):
        result = []
        for row in chosen:
            identity = row['id']
            (job / f'preview-{identity}.mp4').write_bytes(b'candidate fixture')
            result.append(dict(row, previewFile=f'preview-{identity}.mp4', captionsRevision=0,
                               previewVersion=candidate_pipeline.PREVIEW_VERSION,
                               captions=[{'start': .15, 'end': 1.4, 'text': '원본 말씀입니다.'}]))
        write(job / 'candidates.json', result)
        return result

    def run_pipeline(self, job_id, mode, update):
        self.modes.append(mode)
        if mode == 'ai-design':
            from ai_design_queue import execute_design
            execute_design(self.jobs / job_id)
        elif mode == 'preview':
            job = self.jobs / job_id
            revision = json.loads((job / 'body-preview.snapshot.json').read_text())['revision']
            folder = job / 'body-previews' / revision
            write(folder / 'render-manifest.json', {'clip': {'keepRanges': [[0, 35]]},
                                                       'musicId': 'none', 'musicVolume': 0.25})
            write(folder / 'status.json', {'revision': revision, 'status': 'completed', 'bodyDurationSeconds': 35})
            (folder / 'preview.mp4').write_bytes(b'silence-removed native-contract preview')
        else:
            candidate_pipeline.execute(self.jobs / job_id, mode)
        update()

    def best(self, job_id):
        self.best_calls += 1
        automation_rank.execute(self.jobs / job_id)

    def ai_response(self, *args, **kwargs):
        name = json.loads(args[1])['text']['format']['name']
        if name == 'automation_best':
            self.assertEqual(kwargs['attempts'], 1)
            return reply({'candidateId': '2', 'reason': '완결된 메시지'})
        from test_grounded_endings import envelope
        design = {'backgroundId': 'sky', 'musicId': 'none', 'musicStartSeconds': 0,
                  'endingTexts': ['말씀을 기억함\n\n원본 말씀입니다.\n\n원본 말씀입니다!\n\n원본 말씀입니다?',
                                  '말씀을 되새김\n\n원본 말씀입니다.'],
                  'endingBackgroundIds': ['sky', 'sky'], 'reason': '원본 메시지에 충실한 디자인'}
        return reply(envelope(args[1], design))

    def render(self, manifest, output, **kwargs):
        output.write_bytes(b'verified rendered fixture')
        review_handoff.persist_completion(output, manifest['title'])

    def upload(self, request, local, jobs, job_id, state, uid, gid, review_path):
        self.uploads += 1
        from queue_worker import atomic_json
        atomic_json(request, 'status.json', dict(state, youtubeUpload={
            'status': 'uploaded', 'videoId': OUTPUT, 'privacyStatus': 'private'}), uid, gid)
        return True

    def finish(self, limit=12):
        stages = []
        for _ in range(limit):
            outcome = self.pipeline.step(self.record)
            stages.append(outcome['stage'])
            # Reconstruct controller after every action to exercise durable artifacts.
            self.pipeline = self.make_pipeline()
            if outcome['stage'] == 'completed':
                return stages, outcome
        self.fail('pipeline did not finish: ' + repr(stages))

    def telegram_ledger(self, status):
        job = identities(NEW, True)['jobId']
        write(self.root / 'ledger.json', {'records': {NEW: dict(self.record, id=job, status=status,
                                                                delivery='telegram')}})
        return job

    def test_export_and_manual_clone(self):
        import automation_edits as edits
        import queue_worker as queue
        self.test_telegram_final_no_upload()
        source = self.telegram_ledger('completed')
        original = self.root / 'queue' / source
        request = json.loads((original / 'request.json').read_text())
        write(original / 'request.json', dict(request, token='never-public'))
        original.chmod(0o700)
        for _ in range(2):
            edits.publish_completed(self.root, self.manual, source, os.getgid())
        export = self.manual / '.automation-edits' / source
        self.assertEqual({p.name for p in export.iterdir()}, {'request.json','status.json','selection.json'})
        exported = json.loads((export / 'selection.json').read_text())
        self.assertEqual(exported['design']['endingFontSizes'], [76, 76, 76])
        self.assertEqual(original.stat().st_mode & 0o777, 0o700)
        self.assertEqual(export.stat().st_mode & 0o777, 0o750)
        for path in export.iterdir():
            self.assertNotIn('never-public', path.read_text())
            self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        dest = '7' * 32
        record = dict(json.loads((export / 'request.json').read_text()), id=dest, projectId='8'*32,
                      cloneFromJobId=source, cloneFromAutomation=True, analysisBatch=1, autoUploadYoutube=False)
        for invalid in ({'owner':'f'*64}, {'id':source}, {'cloneFromAutomation':1}, {'analysisBatch':2},
                        {'cloneFromJobId':'a'*32}, {'autoUploadYoutube':True}):
            bad = dict(record, **invalid)
            with self.assertRaises(ValueError):
                queue.validate_request(bad, bad['id'])
        (self.manual / dest).mkdir()
        write(self.manual / dest / 'request.json', record)
        def run():
            return queue.process_queue(self.manual, self.jobs, os.getuid(), os.getgid(), os.getuid(), os.getgid(),
                                       review_path=self.review, pipeline_runner=self.fail, automation_root=self.root)
        before = {f:f.read_bytes() for base in (original,self.jobs/source) for f in base.rglob('*') if f.is_file()}
        self.assertEqual(run(), [])
        state = json.loads((self.manual / dest / 'status.json').read_text())
        self.assertEqual(state['status'], 'awaiting_selection')
        self.assertEqual(len(state['candidates']), 3)
        self.assertFalse((self.jobs / dest / 'selection.snapshot.json').exists())
        self.assertEqual(before, {f:f.read_bytes() for f in before})
        self.assertEqual(self.uploads, 0)
        self.asr.assert_called_once()
        self.choose.assert_called_once()
        self.telegram_ledger('failed')
        with self.assertRaises(ValueError):
            edits.publish_completed(self.root, self.manual, source, os.getgid())
        (self.manual / ('6'*32)).mkdir()
        write(self.manual / ('6'*32) / 'request.json', dict(record, id='6'*32))
        self.assertTrue(run())
        self.assertFalse((self.jobs / ('6'*32)).exists())

    def authorize_selection_resume(self):
        import automation_operator as operator
        self.record['delivery'] = 'telegram'
        self.pipeline.step(self.record)
        self.choose.side_effect = RuntimeError('private-provider-message')
        with self.assertRaisesRegex(PipelineFailure, 'selection_submission_uncertain'):
            self.pipeline.step(self.record)
        job = self.telegram_ledger('failed')
        store = operator.Store(self.root)
        self.addCleanup(store.close)
        def maintenance(approve):
            return operator.selection(store, job, self.jobs, self.manual, authorize=approve)
        self.assertFalse(maintenance(False)['authorized'])
        self.assertTrue(maintenance(True)['authorized'])
        with self.assertRaises(ValueError):
            maintenance(True)
        return job

    def test_successful_selection_resume(self):
        job = self.authorize_selection_resume()
        self.choose.side_effect = None
        self.pipeline.step(self.record)
        self.assertEqual(len(json.loads((self.jobs / job / 'candidates.json').read_text())), 3)
        self.assertEqual(self.choose.call_count, 2)
        self.asr.assert_called_once()
        self.assertEqual(self.uploads, 0)

    def test_failed_selection_resume(self):
        job = self.authorize_selection_resume()
        with self.assertRaises(PipelineFailure):
            self.pipeline.step(self.record)
        local = self.jobs / job
        self.assertTrue((local / 'selection.resubmission.json').exists())
        with self.assertRaises(ValueError):
            candidate_pipeline.execute(local, 'analysis')
        self.assertNotIn('private-provider-message', (local / 'pipeline-state.json').read_text())
        self.assertEqual(self.choose.call_count, 2)
        self.asr.assert_called_once()

    def test_automatic_title_calendar(self):
        from automation_pipeline import automatic_title
        for raw in ('250229 설교', '261332 설교', '261213설교', '261213', '설교 261213'):
            self.assertEqual(automatic_title({'title': raw}), (raw, ''))
        self.assertEqual(automatic_title({'title': '000229  설교'}), ('설교', '2000-02-29'))
        self.assertEqual(automatic_title({'title': '설교', 'sourcePublishedDate': '2026-01-01'}),
                         ('설교', '2026-01-01'))

    def test_automatic_cards_keep_order_headings_and_all_sentences(self):
        from automation_pipeline import automatic_design
        self.pipeline.prepare_background(self.record, {})
        result = {'endingTexts': ['기억\n\n첫 문장입니다.\n\n둘째입니다!\n\n셋째입니까?', '적용\n\n함께 실천합시다.']}
        original = copy.deepcopy(result)
        design = automatic_design(self.record, result)
        self.assertEqual(result, original)
        self.assertEqual(design['endingTitles'], ['기억', '기억', '적용'])
        self.assertEqual(design['endingFontSizes'], [76, 76, 76])
        self.assertEqual(design['endingTexts'], ['첫 문장입니다.\n\n둘째입니다!', '셋째입니까?', '함께 실천합시다.'])
        self.assertEqual(design['endingBackgroundIds'], [design['introBackgroundId']] * 3)
        with self.assertRaisesRegex(PipelineFailure, 'invalid_ending_sentences'):
            automatic_design(self.record, {'endingTexts': ['완전합니다. 미완성']})

    def test_rotation_restarts_legacy_and_latest_completed_only(self):
        from test_automation_worker import OLD
        first = copy.deepcopy(self.record)
        self.pipeline.prepare_background(first, {})
        previous = dict(sourceVideoId=OLD, status='completed', completedAt='2026-12-06',
                        slideBackgroundId=first['slideBackgroundId'])
        records = {OLD: previous, NEW: self.record, 'failed': dict(status='failed')}
        self.pipeline.prepare_background(self.record, records)
        choice = self.record['slideBackgroundId']
        self.assertNotEqual(choice, previous['slideBackgroundId'])
        retry = json.loads(json.dumps(self.record))
        self.make_pipeline().prepare_background(retry, {})
        self.assertEqual(retry['slideBackgroundId'], choice)
        previous.pop('slideBackgroundId')
        folder = self.jobs / identities(OLD)['jobId']
        folder.mkdir()
        write(folder / 'final-render-manifest.json', {'introBackgroundId': first['slideBackgroundId'],
                                                       'endingBackgroundIds': [choice]})
        retry.pop('slideBackgroundId')
        self.make_pipeline().prepare_background(retry, records)
        self.assertNotIn(retry['slideBackgroundId'], (first['slideBackgroundId'], choice))

    def test_fresh_soundtrack_precedes_render_and_survives_restart(self):
        self.record.update(delivery='telegram', freshMusic=True, stage='queued')
        identity = 'ai-lyria-' + 'a' * 32
        tracks = {identity: {'durationSeconds': 120}, 'fixture': {'durationSeconds': 120}}
        with patch('music_catalog.tracks', return_value=tracks), \
             patch('music_catalog.eligible_tracks', return_value=tracks), \
             patch.object(QueuePipeline, 'compose', create=True, return_value=identity) as compose:
            for _ in range(12):
                outcome = self.pipeline.step(self.record)
                self.record['stage'] = outcome['stage']
                self.pipeline = self.make_pipeline()
                if outcome['stage'] == 'completed':
                    break
            self.assertEqual(outcome['stage'], 'completed')
            compose.assert_called_once()
            final = json.loads((self.jobs / outcome['reviewOutputId'] / 'final-render-manifest.json').read_text())
            self.assertEqual(final['musicId'], identity)
            self.assertEqual(final['musicStartSeconds'], 0)

    def test_telegram_final_no_upload(self):
        self.record.update(delivery='telegram', title='261213 기적을 체험하는 삶')
        tracks = {'fixture': {'durationSeconds': 120}}
        with patch('music_catalog.tracks', return_value=tracks), \
             patch('music_catalog.eligible_tracks', return_value=tracks), \
             patch('youtube_oauth.configured', side_effect=AssertionError('OAuth')):
            stages, outcome = self.finish()
        self.assertEqual(stages, ['download', 'analysis', 'choose_best', 'ai_design', 'render', 'completed'])
        identity = outcome['reviewOutputId']
        self.assertRegex(identity, r'^[0-9a-f]{32}$')
        local = self.jobs / identity
        snapshot = json.loads((local / 'selection.snapshot.json').read_text())
        self.assertFalse(snapshot['autoUploadYoutube'])
        final = json.loads((local / 'final-render-manifest.json').read_text())
        self.assertEqual(final['musicId'], 'fixture')
        self.assertEqual(final['title'], '기적을 체험하는 삶')
        self.assertEqual(final['sourcePublishedDate'], '2026-12-13')
        self.assertEqual(final['endingTexts'], ['원본 말씀입니다.\n\n원본 말씀입니다!', '원본 말씀입니다?', '원본 말씀입니다.'])
        self.assertEqual(final['endingBackgroundIds'], [final['introBackgroundId']] * 3)
        self.assertEqual(final['introBackgroundId'], self.record['slideBackgroundId'])
        self.assertEqual(final['endingFontSizes'], [76, 76, 76])
        from slide_timing import normalize_timing, timeline
        items, _, _ = timeline(final['storyboardOrder'], final['endingTexts'], normalize_timing(final), 75)
        self.assertEqual([item[2] for item in items[:-1]], ['fade'] * 4)
        self.assertIn('원본 말씀입니다.', Path(final['clip']['subtitles']).read_text())
        self.assertEqual((self.review / identity / 'preview.mp4').read_bytes(), b'verified rendered fixture')
        self.assertEqual(self.uploads, 0)

    def test_full_native_queue_source_analysis_rank_design_final_private_confirmation(self):
        stages, outcome = self.finish()
        self.assertEqual(stages, ['download', 'analysis', 'choose_best', 'ai_design',
                                  'render', 'private_upload', 'completed'])
        self.assertEqual(self.modes, ['download', 'analysis', 'ai-design', 'final'])
        self.assertEqual(self.best_calls, 1)
        self.asr.assert_called_once()
        self.choose.assert_called_once()
        self.assertEqual(self.ai.call_count, 2)
        self.assertEqual(self.uploads, 1)
        self.assertEqual(outcome['youtubeVideoId'], OUTPUT)
        self.assertEqual(outcome['reviewOutputId'], self.ids['jobId'])
        snapshot = json.loads((self.local / 'selection.snapshot.json').read_text())
        self.assertEqual(snapshot['candidateId'], '2')
        self.assertTrue(snapshot['autoUploadYoutube'])
        final = json.loads((self.local / 'final-render-manifest.json').read_text())
        self.assertEqual(Path(final['clip']['subtitles']).read_text(),
                         '1\n00:00:00,150 --> 00:00:01,400\n원본 말씀입니다.\n\n')
        self.assertEqual(final['clip']['startSeconds'], 100)
        self.assertTrue((self.review / self.ids['jobId'] / 'preview.mp4').is_file())
        self.assertEqual(list(self.manual.iterdir()), [])
        self.assertEqual((self.jobs / self.ids['sourceJobId'] / 'source').read_bytes(), b'original source retained')
        self.assertEqual(self.pipeline.step(self.record)['stage'], 'completed')
        self.assertEqual(self.uploads, 1)
        self.assertEqual(self.ai.call_count, 2)

    def test_analysis_signal_requires_observed_success_status(self):
        source_ready = {'status': 'source_ready'}
        for status, expected in (('analyzing', False), ('awaiting_selection', True)):
            with self.subTest(status=status), patch.object(self.pipeline, 'status', side_effect=[
                    source_ready, {'status': 'analyzing'}, {'status': status}]), \
                    patch.object(self.pipeline, 'process'):
                outcome = self.pipeline.step(self.record)
            self.assertIs(outcome['analysisCompleted'], expected)
        with patch.object(self.pipeline, 'status', side_effect=[source_ready,
                {'status': 'analyzing'}, PipelineFailure('analysis_failed')]), \
                patch.object(self.pipeline, 'process'):
            with self.assertRaises(PipelineFailure):
                self.pipeline.step(self.record)

    def test_silence_removal_requires_real_existing_preview_revision_contract(self):
        self.record['settings']['removeSilence'] = True
        stages, _ = self.finish()
        self.assertIn('body_preview', stages)
        self.assertIn('preview', self.modes)
        final = json.loads((self.local / 'final-render-manifest.json').read_text())
        self.assertEqual(final['clip']['keepRanges'], [[0, 35]])
        snapshot = json.loads((self.local / 'selection.snapshot.json').read_text())
        self.assertIn('bodyPreviewRevision', snapshot)

    def test_ambiguous_best_receipt_never_reissues_paid_request(self):
        self.pipeline.step(self.record)
        self.pipeline.step(self.record)
        write(self.local / 'automation-best.submission.json', {'version': 1, 'model': 'fixture'})
        with self.assertRaisesRegex(ValueError, 'ambiguous_no_retry'):
            self.pipeline.step(self.record)
        self.ai.assert_not_called()
        self.asr.assert_called_once()
        self.choose.assert_called_once()

    def test_best_response_invalid_candidate_durable_receipt_blocks_retry(self):
        self.pipeline.step(self.record)
        self.pipeline.step(self.record)
        self.ai.side_effect = None
        self.ai.return_value = reply({'candidateId': '4', 'reason': 'not permitted'})
        with self.assertRaisesRegex(ValueError, 'invalid_best_candidate'):
            self.pipeline.step(self.record)
        with self.assertRaisesRegex(ValueError, 'ambiguous_no_retry'):
            self.pipeline.step(self.record)
        self.assertEqual(self.ai.call_count, 1)

    def test_cancel_tombstone_before_next_stage_stops_without_deleting_source(self):
        self.pipeline.step(self.record)
        source = self.jobs / self.ids['sourceJobId']
        write(source / '.project-deleted.json', {'status': 'deleting'})
        with self.assertRaises((PipelineFailure, ValueError)):
            self.pipeline.step(self.record)
        self.assertTrue((source / 'source').exists())
        self.asr.assert_not_called()

    def test_final_private_visibility_required_even_with_video_id(self):
        self.finish()
        path = self.root / 'queue' / self.ids['jobId'] / 'status.json'
        state = json.loads(path.read_text())
        state['youtubeUpload']['privacyStatus'] = 'public'
        write(path, state)
        with self.assertRaisesRegex(PipelineFailure, 'upload_confirmation_invalid'):
            self.pipeline.step(self.record)

    def test_manual_retention_excludes_auto_without_pruning_any_auto_media(self):
        self.finish()
        now = datetime.now(timezone.utc) + timedelta(days=1)
        for i in range(21):
            job = self.jobs / f'manual-{i}'
            job.mkdir()
            (job / 'source').write_bytes(b'manual original')
            (job / 'preview.mp4').write_bytes(b'manual video')
            write(job / 'preview.completion.json', review_handoff.metadata(
                job.name, 'manual', now - timedelta(minutes=22 - i)))
        automatic = self.review / self.ids['jobId'] / 'preview.mp4'
        self.assertEqual(review_handoff.process(self.jobs, self.review, now=now,
                                               settings=self.root / 'settings.json', queue=self.manual), [])
        self.assertTrue(automatic.is_file())
        self.assertEqual(len(list(self.review.glob('manual-*/preview.mp4'))), 20)
        self.assertTrue((self.local / 'preview-1.mp4').is_file())
        self.assertTrue((self.local / 'source').is_file())


if __name__ == '__main__':
    unittest.main()
