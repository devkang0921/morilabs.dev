import fcntl
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from candidate_pipeline import execute
from project_lifecycle import LOCAL_TOMBSTONE
from queue_worker import process_queue, validate_request
from review_handoff import metadata, persist_completion, process, stamp, utcnow


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.queue = self.root / 'queue'
        self.jobs = self.root / 'jobs'
        self.review = self.root / 'review'
        for path in (self.queue, self.jobs, self.review):
            path.mkdir()
        self.owner = 'a' * 64

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def read(self, path):
        return json.loads(path.read_text())

    def request(self, identity='job-1', **extra):
        record = dict(id=identity, phase='analyze', title='설교', owner=self.owner,
                      projectId='b' * 32, backgroundId='sky', endingTexts=[])
        record.update(extra)
        self.write(self.queue / identity / 'request.json', record)
        return self.queue / identity

    def delete(self, identity='job-1', value=None):
        self.write(self.queue / identity / 'delete-request.json', value or
                   {'id': identity, 'requestedAt': stamp(utcnow())})

    def run_queue(self, pipeline=None):
        def forbidden(*args):
            raise AssertionError('Unexpected render, paid analysis, or automatic finalize')
        return process_queue(self.queue, self.jobs, review_path=self.review, runner=forbidden,
                             pipeline_runner=pipeline or forbidden)

    def complete_source(self, previews=True):
        request = self.request('old-job')
        local = self.jobs / 'old-job'
        local.mkdir()
        manifest = validate_request(self.read(request / 'request.json'), 'old-job')
        manifest['clip']['source'] = str(local / 'source')
        self.write(local / 'manifest.json', manifest)
        (local / 'source').write_bytes(b'independent cached source media')
        candidates = [{'id': str(i + 1), 'startSeconds': i * 60, 'durationSeconds': 36,
                       'reason': '완전한 메시지', 'previewFile': f'preview-{i + 1}.mp4',
                       'previewVersion': 2, 'captions': [{'start': 0, 'end': 5, 'text': '원문'}],
                       'captionsRevision': 0} for i in range(3)]
        self.write(local / 'candidates.json', candidates)
        self.write(local / 'chosen.json', candidates)
        self.write(local / 'transcript.source.json', [
            {'start': i * 60, 'end': i * 60 + 5, 'text': '원문'} for i in range(3)])
        if previews:
            for i in range(1, 4):
                (local / f'preview-{i}.mp4').write_bytes(f'cached preview {i}'.encode())
        correction = {'candidateId': '1', 'captionsRevision': 7,
                      'captions': [{'start': 0, 'end': 5, 'text': '수정한 자막'}]}
        self.write(request / 'candidate-captions' / '1.json', correction)
        selection = {'candidateId': '1', 'speed': 1.1, 'backgroundId': 'sky', 'musicId': 'none',
                     'autoUploadYoutube': True, 'design': {'title': '최종 디자인', 'endingTexts': ['묵상']},
                     'candidateOverrides': [{'id': '1', 'captionsRevision': 7,
                                             'captions': correction['captions']}]}
        self.write(local / 'selection.snapshot.json', selection)
        self.write(request / 'selection.json', selection)
        self.write(request / 'status.json', {'id': 'old-job', 'status': 'completed', 'selection': selection})
        self.write(local / 'pipeline-state.json', {'status': 'completed'})
        self.write(local / 'preview.completion.json', metadata('old-job', '완료'))
        self.write(local / 'selected.results.json', [{'id': 'old-job-c1'}])
        (local / 'preview.mp4').write_bytes(b'completed output must survive')
        return request, local

    def test_archived_completion_can_clone_without_restarting_deleted_job(self):
        original, local = self.complete_source()
        self.delete('old-job')
        self.run_queue()
        self.request('new-clone', cloneFromJobId='old-job')
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.read(self.queue / 'new-clone' / 'status.json')['status'], 'awaiting_selection')
        self.assertEqual((self.jobs / 'new-clone' / 'source').read_bytes(), (local / 'source').read_bytes())
        self.assertTrue((original / 'delete-request.json').exists())
        self.assertEqual(self.read(original / 'status.json')['status'], 'deleted')
        self.assertEqual(self.read(self.queue / 'new-clone' / 'candidate-captions' / '1.json')['captionsRevision'], 7)

    def test_idle_delete_removes_only_exact_job_and_keeps_tombstone(self):
        request = self.request()
        (request / 'source').write_bytes(b'upload')
        self.write(request / 'selection.json', {'design': 'draft'})
        self.write(request / 'candidate-captions' / '1.json', {'captions': []})
        local = self.jobs / 'job-1'
        (local / 'shorts-scratch').mkdir(parents=True)
        (local / 'shorts-scratch' / 'preview.mp4').write_bytes(b'scratch')
        (local / 'source').write_bytes(b'original')
        self.write(local / 'transcript.source.json', [])
        self.write(local / 'manifest.json', {'id': 'job-1'})
        other = self.jobs / 'other'
        other.mkdir()
        (other / 'source').write_bytes(b'other job')
        shared = self.root / 'shared-background.jpg'
        shared.write_bytes(b'shared')
        self.delete()
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')
        self.assertEqual(set(p.name for p in request.iterdir()), {'delete-request.json', 'status.json'})
        self.assertEqual(set(p.name for p in local.iterdir()), {LOCAL_TOMBSTONE})
        self.assertEqual((other / 'source').read_bytes(), b'other job')
        self.assertEqual(shared.read_bytes(), b'shared')
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')

    def test_delete_before_materialize_and_missing_source(self):
        request = self.request()
        self.delete()
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')
        self.assertFalse((self.jobs / 'job-1').exists())

    def test_invalid_marker_and_owner_fail_closed(self):
        for record in ({'id': '../job', 'requestedAt': stamp(utcnow())},
                       {'id': 'job-1', 'requestedAt': 'bad'},
                       {'id': 'job-1', 'requestedAt': '2099-01-01T00:00:00Z'},
                       {'id': 'job-1', 'requestedAt': stamp(utcnow()), 'path': '../other'}):
            with self.subTest(record=record):
                request = self.request()
                (request / 'source').write_bytes(b'preserve')
                self.delete(value=record)
                self.run_queue()
                state = self.read(request / 'status.json')
                self.assertEqual(state['status'], 'deleting')
                self.assertEqual(state['stage'], 'delete_failed')
                self.assertIn('error', state)
                self.assertEqual((request / 'source').read_bytes(), b'preserve')
        self.request(owner='invalid')
        self.delete()
        self.run_queue()
        self.assertTrue((request / 'source').exists())

    def test_missing_request_invalid_json_and_symlink_marker_never_remove_source(self):
        request = self.request()
        (request / 'source').write_bytes(b'preserve')
        self.delete()
        (request / 'request.json').unlink()
        self.run_queue()
        self.assertEqual(self.read(request / 'status.json')['stage'], 'delete_failed')
        self.request()
        (request / 'delete-request.json').write_text('{')
        self.run_queue()
        self.assertTrue((request / 'source').exists())
        (request / 'delete-request.json').unlink()
        external = self.root / 'external-marker.json'
        self.write(external, {'id': 'job-1', 'requestedAt': stamp(utcnow())})
        (request / 'delete-request.json').symlink_to(external)
        self.run_queue()
        self.assertEqual(self.read(request / 'status.json')['stage'], 'delete_failed')
        self.assertTrue(external.exists())
        self.assertTrue((request / 'source').exists())

    def test_symlink_hardlink_and_directory_links_stop_before_cleanup(self):
        request = self.request()
        local = self.jobs / 'job-1'
        local.mkdir()
        target = self.root / 'shared'
        target.write_bytes(b'never touch')
        for kind in ('file', 'hard', 'directory'):
            with self.subTest(kind=kind):
                (local / 'source').write_bytes(b'own source')
                link = local / 'linked'
                if kind == 'hard':
                    os.link(target, link)
                else:
                    link.symlink_to(self.root if kind == 'directory' else target)
                self.delete()
                self.run_queue()
                self.assertEqual(self.read(request / 'status.json')['stage'], 'delete_failed')
                self.assertTrue((local / 'source').exists())
                self.assertEqual(target.read_bytes(), b'never touch')
                link.unlink()
        self.run_queue()
        self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')

    def test_locked_active_executor_defers_then_deletes(self):
        request = self.request()
        local = self.jobs / 'job-1'
        local.mkdir()
        (local / 'source').write_bytes(b'active')
        self.delete()
        fd = os.open(local, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.run_queue()
            self.assertEqual(self.read(request / 'status.json')['stage'], 'stopping')
            self.assertTrue((local / 'source').exists())
        finally:
            os.close(fd)
        self.run_queue()
        self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')

    def test_active_exact_selected_child_defers_and_cleans_late_output(self):
        from pipeline_queue import selected_job_id
        request = self.request()
        local = self.jobs / 'job-1'
        local.mkdir()
        (local / 'source').write_bytes(b'parent source')
        identity = selected_job_id('job-1', '1')
        child = self.jobs / identity
        child.mkdir()
        self.write(child / 'manifest.json', {'parentId': 'job-1', 'candidateId': '1',
                   'clip': {'source': str(local / 'source')}})
        self.delete()
        fd = os.open(child, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.run_queue()
            self.assertEqual(self.read(request / 'status.json')['stage'], 'stopping')
            self.assertTrue((local / 'source').exists())
            # A bounded phase may finish after the deletion marker; never publish it.
            self.write(child / 'preview.completion.json', metadata(identity, '늦은 출력'))
            (child / 'preview.mp4').write_bytes(b'late final output')
            self.assertEqual(process(self.jobs, self.review, queue=self.queue), [])
            self.assertFalse((self.review / identity).exists())
        finally:
            os.close(fd)
        self.run_queue()
        self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')
        self.assertEqual(set(p.name for p in child.iterdir()), {LOCAL_TOMBSTONE})
        self.assertEqual(set(p.name for p in local.iterdir()), {LOCAL_TOMBSTONE})

    def test_delete_arriving_during_analysis_callback_stops_next_phase(self):
        request = self.request()
        (request / 'source').write_bytes(b'source')
        calls = []
        def active(identity, mode, update):
            calls.append(mode)
            self.assertEqual(mode, 'analyze')
            self.delete(identity)
            update()
            self.assertEqual(self.read(request / 'status.json')['stage'], 'stopping')
            self.assertTrue((self.jobs / identity / 'source').exists())
        with patch('subprocess.run') as processes:
            self.assertEqual(self.run_queue(active), [])
        processes.assert_not_called()
        self.assertEqual(calls, ['analyze'])
        self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')

    def test_completed_and_legacy_references_are_protected_on_retries(self):
        request, local = self.complete_source()
        self.delete('old-job')
        for _ in range(2):
            self.run_queue()
            self.assertEqual(self.read(request / 'status.json')['stage'], 'deleted')
            self.assertTrue(self.read(request / 'status.json')['protectedCompleted'])
            self.assertTrue((local / 'source').exists())
            self.assertTrue((local / 'preview.mp4').exists())
        idle = self.request('idle')
        original = self.jobs / 'idle'
        original.mkdir()
        (original / 'source').write_bytes(b'referenced')
        self.write(self.jobs / 'legacy-result' / 'manifest.json', {
            'parentId': 'idle', 'clip': {'source': str(original / 'source')}})
        self.delete('idle')
        self.run_queue()
        self.assertEqual(self.read(idle / 'status.json')['stage'], 'delete_failed')
        self.assertTrue((original / 'source').exists())

    def test_default_production_runner_is_bound_inside_deletion_guard(self):
        _, old = self.complete_source()
        request = self.request('new-job')
        (request / 'source').write_bytes(b'new upload')
        candidates = self.read(old / 'candidates.json')
        def analyzed(identity, mode, update):
            self.assertEqual((identity, mode), ('new-job', 'analyze'))
            local = self.jobs / identity
            self.write(local / 'candidates.json', candidates)
            for number in range(1, 4):
                (local / f'preview-{number}.mp4').write_bytes(b'new preview')
            update()
        with patch('pipeline_queue.run_pipeline', side_effect=analyzed) as runner:
            self.assertEqual(process_queue(self.queue, self.jobs, review_path=self.review), [])
        runner.assert_called_once()
        self.assertEqual(self.read(request / 'status.json')['status'], 'awaiting_selection')

    def test_clone_is_independent_editable_and_has_no_completion_receipts(self):
        old_request, old = self.complete_source()
        new = self.request('new-job', cloneFromJobId='old-job', autoUploadYoutube=False)
        before = (old / 'source').read_bytes()
        with patch('ai_provider.request') as paid, patch('youtube_source.download') as download:
            self.assertEqual(self.run_queue(), [])
        paid.assert_not_called()
        download.assert_not_called()
        local = self.jobs / 'new-job'
        state = self.read(new / 'status.json')
        self.assertEqual(state['status'], 'awaiting_selection')
        self.assertEqual(len(state['candidates']), 3)
        self.assertEqual(self.read(new / 'candidate-captions' / '1.json')['captionsRevision'], 7)
        self.assertEqual((local / 'source').read_bytes(), before)
        self.assertNotEqual((local / 'source').stat().st_ino, (old / 'source').stat().st_ino)
        self.assertEqual((local / 'source').stat().st_nlink, 1)
        self.assertEqual(self.read(local / 'manifest.json')['clip']['source'], str(local / 'source'))
        self.assertEqual(self.read(local / 'manifest.json')['projectId'], 'b' * 32)
        for filename in ('selection.json', 'selection.snapshot.json', 'preview.mp4',
                         'preview.completion.json', 'selected.results.json'):
            self.assertFalse((local / filename).exists(), filename)
            self.assertFalse((new / filename).exists(), filename)
        self.assertEqual(self.read(local / 'pipeline-state.json'), {
            'id': 'new-job', 'status': 'awaiting_selection', 'stage': 'awaiting_selection'})
        (local / 'source').write_bytes(b'new independent content')
        self.assertEqual((old / 'source').read_bytes(), before)
        self.delete('new-job')
        self.run_queue()
        self.assertTrue((old / 'preview.mp4').exists())
        self.assertTrue((old_request / 'selection.json').exists())

    def test_cross_project_youtube_clone_checks_video_and_restores_selected_captions(self):
        original, cached = self.complete_source()
        url = 'https://www.youtube.com/watch?v=abcd1234XYZ'
        for path in (original / 'request.json', cached / 'manifest.json'):
            self.write(path, dict(self.read(path), sourceType='youtube', youtubeUrl=url))
        snapshot = self.read(cached / 'selection.snapshot.json')
        snapshot['candidateId'] = snapshot['candidateOverrides'][0]['id'] = '2'
        self.write(cached / 'selection.snapshot.json', snapshot)
        self.write(original / 'selection.json', snapshot)
        self.write(original / 'status.json', dict(id='old-job', status='completed', selection=snapshot))
        data = dict(projectId='c' * 32, sourceType='youtube', cloneFromJobId='old-job', analysisBatch=1)
        new = self.request('matching', youtubeUrl='https://youtu.be/abcd1234XYZ?t=60', **data)
        with patch('ai_provider.request') as paid, patch('youtube_source.download') as download:
            self.assertEqual(self.run_queue(), [])
            local = self.jobs / 'matching'
            self.assertEqual(self.read(new / 'status.json')['status'], 'awaiting_selection')
            self.assertEqual(self.read(new / 'candidate-captions' / '2.json')['captions'],
                             snapshot['candidateOverrides'][0]['captions'])
            for name in ('source', 'transcript.source.json', 'chosen.json'):
                self.assertEqual((local / name).read_bytes(), (cached / name).read_bytes())
                self.assertNotEqual((local / name).stat().st_ino, (cached / name).stat().st_ino)
            bad = self.request('mismatch', youtubeUrl='https://youtu.be/abcd1234XYz', **data)
            self.assertTrue(self.run_queue())
            self.assertEqual(self.read(bad / 'status.json')['status'], 'failed')
            self.assertFalse((self.jobs / 'mismatch').exists())
            self.assertFalse((bad / 'candidate-captions').exists())
        paid.assert_not_called()
        download.assert_not_called()

    def test_clone_reflink_and_unsupported_fallback_are_isolated(self):
        _, old = self.complete_source()
        def emulate(out, command, incoming):
            os.write(out, os.read(incoming, 1024))
        def unsupported(out, command, incoming):
            os.write(out, b'partial' * 100)
            raise OSError('unsupported')
        for job, ioctl in [('reflink', emulate), ('fallback', unsupported)]:
            self.request(job, cloneFromJobId='old-job', projectId='c' * 32)
            with patch('project_lifecycle.sys.platform', 'linux'), patch('fcntl.ioctl', side_effect=ioctl) as clone:
                self.assertEqual(self.run_queue(), [])
            self.assertEqual(clone.call_count, 4)
            for name in ('source', 'preview-1.mp4', 'preview-2.mp4', 'preview-3.mp4'):
                target = self.jobs / job / name
                expected = (old / name).read_bytes()
                self.assertEqual(target.read_bytes(), expected)
                self.assertEqual(target.stat().st_nlink, 1)
                target.write_bytes(b'edited')
                self.assertEqual((old / name).read_bytes(), expected)

    def test_clone_restores_two_batches_without_render_download_or_paid_calls(self):
        completed_request, completed = self.complete_source()
        pending_request = self.request('pending-batch', analysisBatch=1)
        pending = self.jobs / 'pending-batch'
        pending.mkdir()
        for name in ('source', 'candidates.json', 'chosen.json', 'transcript.source.json',
                     'preview-1.mp4', 'preview-2.mp4', 'preview-3.mp4'):
            (pending / name).write_bytes((completed / name).read_bytes())
        self.write(pending_request / 'status.json', {
            'id': 'pending-batch', 'status': 'awaiting_selection'})
        for identity in ('1', '2', '3'):
            self.write(pending_request / 'candidate-captions' / (identity + '.json'), {
                'candidateId': identity, 'captionsRevision': int(identity) + 10,
                'captions': [{'start': 0, 'end': 5, 'text': '배치 1 수정 ' + identity}]})
        # Immutable final captions must win over newer stray draft corrections.
        draft = self.read(completed_request / 'candidate-captions' / '1.json')
        draft['captions'][0]['text'] = '완료 후 임시 수정'
        self.write(completed_request / 'candidate-captions' / '1.json', draft)
        originals = {path: path.read_bytes() for folder in (pending, completed, completed_request)
                     for path in folder.rglob('*') if path.is_file()}
        for batch, source_id in ((1, 'pending-batch'), (2, 'old-job')):
            self.request('restored-' + str(batch), cloneFromJobId=source_id,
                         projectId='d' * 32, analysisBatch=batch, autoUploadYoutube=False)
        with patch('ai_provider.request') as paid, patch('youtube_source.download') as download, \
                patch('youtube_upload.process_completed', return_value=False):
            self.assertEqual(self.run_queue(), [])
            self.assertEqual(self.run_queue(), [])
            self.assertEqual(self.run_queue(), [])  # Retry is a cache-only no-op.
        paid.assert_not_called()
        download.assert_not_called()
        for batch, original in ((1, pending), (2, completed)):
            identity = 'restored-' + str(batch)
            request, local = self.queue / identity, self.jobs / identity
            state = self.read(request / 'status.json')
            self.assertEqual(state['status'], 'awaiting_selection')
            self.assertEqual(len(state['candidates']), 3)
            self.assertEqual(self.read(local / 'manifest.json')['projectId'], 'd' * 32)
            for name in ('source', 'transcript.source.json', 'chosen.json',
                         'preview-1.mp4', 'preview-2.mp4', 'preview-3.mp4'):
                self.assertEqual((local / name).read_bytes(), (original / name).read_bytes())
                self.assertNotEqual((local / name).stat().st_ino, (original / name).stat().st_ino)
            self.assertFalse((local / 'selection.snapshot.json').exists())
            self.assertFalse((local / 'preview.mp4').exists())
        for identity in ('1', '2', '3'):
            restored = self.queue / 'restored-1' / 'candidate-captions' / (identity + '.json')
            original = pending_request / 'candidate-captions' / (identity + '.json')
            self.assertEqual(self.read(restored), self.read(original))
            self.assertNotEqual(restored.stat().st_ino, original.stat().st_ino)
        final = self.read(self.queue / 'restored-2' / 'candidate-captions' / '1.json')
        self.assertEqual(final['captions'][0]['text'], '수정한 자막')
        for path, content in originals.items():
            self.assertEqual(path.read_bytes(), content)

    def test_clone_retention_removed_previews_regenerate_from_cache_only(self):
        _, old = self.complete_source(previews=False)
        # Legacy cache: captions absent from candidates; transcript chunks retained.
        candidates = self.read(old / 'candidates.json')
        for row in candidates:
            row.pop('captions')
            row.pop('previewVersion')
        self.write(old / 'candidates.json', candidates)
        transcript = self.read(old / 'transcript.source.json')
        (old / 'transcript.source.json').unlink()
        self.write(old / 'transcript-000.json', {'segments': transcript})
        (old / 'preview-1.mp4').write_bytes(b'obsolete preview')
        new = self.request('new-job', cloneFromJobId='old-job')
        calls = []
        def render_cached(manifest, output, progress):
            self.assertEqual(manifest['clip']['source'], str(self.jobs / 'new-job' / 'source'))
            output.write_bytes(b'new cache-only preview')
        def runner(identity, mode, update):
            calls.append(mode)
            self.assertEqual(mode, 'regenerate')
            self.assertFalse((self.jobs / identity / 'preview-1.mp4').exists())
            with patch('candidate_pipeline.render', side_effect=render_cached):
                execute(self.jobs / identity, mode)
            update()
        with patch('ai_provider.request') as paid, patch('candidate_pipeline.download') as download:
            self.assertEqual(self.run_queue(runner), [])
        paid.assert_not_called()
        download.assert_not_called()
        self.assertEqual(calls, ['regenerate'])
        self.assertEqual(self.read(new / 'status.json')['status'], 'awaiting_selection')
        self.assertEqual(self.read(new / 'candidate-captions' / '1.json')['captions'][0]['text'], '수정한 자막')

    def test_clone_rejects_frozen_selection_and_deleted_or_unfinished_source(self):
        old_request, _ = self.complete_source()
        new = self.request('new-job', cloneFromJobId='old-job')
        self.write(new / 'selection.json', {'candidateId': '1'})
        self.assertTrue(self.run_queue())
        self.assertFalse((self.jobs / 'new-job').exists())
        (new / 'selection.json').unlink()
        (new / 'status.json').unlink()
        for status in ('queued', 'analyzing', 'rendering', 'source_ready', 'failed', 'deleted', None):
            with self.subTest(status=status):
                self.write(old_request / 'status.json', {'id': 'old-job', 'status': status})
                self.assertTrue(self.run_queue())
                self.assertFalse((self.jobs / 'new-job').exists())
                (new / 'status.json').unlink()
        self.write(old_request / 'status.json', {'id': 'old-job', 'status': 'completed'})
        self.destructive_delete('old-job')
        self.assertTrue(self.run_queue())
        self.assertFalse((self.jobs / 'new-job').exists())

    def test_pending_clone_fails_closed_for_lock_tombstone_and_invalid_cache(self):
        old_request, old = self.complete_source()
        self.write(old_request / 'status.json', {'id': 'old-job', 'status': 'awaiting_selection'})
        new = self.request('new-job', cloneFromJobId='old-job')
        candidates = self.read(old / 'candidates.json')
        lock = os.open(old, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, lock)
        for invalid in ('lock', 'tombstone', 'missing_candidates', 'invalid_candidates', 'delete'):
            with self.subTest(invalid=invalid):
                if invalid == 'lock':
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                elif invalid == 'tombstone':
                    self.write(old / LOCAL_TOMBSTONE, {'id': 'old-job'})
                elif invalid == 'missing_candidates':
                    (old / 'candidates.json').unlink()
                elif invalid == 'invalid_candidates':
                    self.write(old / 'candidates.json', candidates[:2])
                else:
                    self.delete('old-job')
                with patch('ai_provider.request') as paid, patch('youtube_source.download') as download:
                    self.assertTrue(self.run_queue())
                paid.assert_not_called()
                download.assert_not_called()
                self.assertFalse((self.jobs / 'new-job').exists())
                self.assertTrue((old / 'preview.mp4').exists())
                (new / 'status.json').unlink()
                fcntl.flock(lock, fcntl.LOCK_UN)
                (old / LOCAL_TOMBSTONE).unlink(missing_ok=True)
                self.write(old / 'candidates.json', candidates)

    def test_clone_missing_source_never_falls_back_to_download_or_paid_api(self):
        _, old = self.complete_source()
        (old / 'source').unlink()
        new = self.request('new-job', cloneFromJobId='old-job')
        with patch('ai_provider.request') as paid, patch('youtube_source.download') as download:
            self.assertTrue(self.run_queue())
        paid.assert_not_called()
        download.assert_not_called()
        self.assertEqual(self.read(new / 'status.json')['status'], 'failed')
        self.assertTrue((old / 'preview.mp4').exists())
        self.assertFalse((self.jobs / 'new-job').exists())

    def test_clone_invalid_ownership_paths_symlinks_and_hardlinks(self):
        _, old = self.complete_source()
        for source_id, owner in (('../old-job', self.owner), ('new-job', self.owner),
                                 ('missing', self.owner), ('old-job', 'c' * 64)):
            with self.subTest(source_id=source_id, owner=owner):
                new = self.request('new-job', cloneFromJobId=source_id, owner=owner)
                (new / 'status.json').unlink(missing_ok=True)
                self.assertTrue(self.run_queue())
                self.assertFalse((self.jobs / 'new-job').exists())
        source = old / 'source'
        source.unlink()
        external = self.root / 'unrelated-source'
        external.write_bytes(b'outside')
        for hard in (False, True):
            if hard:
                os.link(external, source)
            else:
                source.symlink_to(external)
            new = self.request('new-job', cloneFromJobId='old-job')
            (new / 'status.json').unlink(missing_ok=True)
            self.assertTrue(self.run_queue())
            self.assertFalse((self.jobs / 'new-job').exists())
            self.assertEqual(external.read_bytes(), b'outside')
            source.unlink()

    def test_handoff_never_republishes_tombstoned_job_or_legacy_child(self):
        request = self.request()
        local = self.jobs / 'job-1'
        local.mkdir()
        self.write(local / 'preview.completion.json', metadata('job-1', '설교'))
        (local / 'preview.mp4').write_bytes(b'late generated copy')
        self.write(local / 'manifest.json', {'id': 'job-1'})
        child = self.jobs / 'job-1-c1'
        child.mkdir()
        self.write(child / 'manifest.json', {'parentId': 'job-1'})
        self.write(child / 'preview.completion.json', metadata('job-1-c1', '설교'))
        (child / 'preview.mp4').write_bytes(b'child late copy')
        (local / 'shorts-scratch').mkdir()
        (local / 'shorts-scratch' / 'preview.mp4').write_bytes(b'scratch')
        self.delete()
        self.assertEqual(process(self.jobs, self.review, queue=self.queue), [])
        self.assertFalse((self.review / 'job-1').exists())
        self.assertFalse((self.review / 'job-1-c1').exists())
        # Local tombstone still prevents resurrection if the queue was archived.
        self.write(local / LOCAL_TOMBSTONE, {'id': 'job-1'})
        (request / 'delete-request.json').unlink()
        self.assertEqual(process(self.jobs, self.review), [])
        self.assertFalse((self.review / 'job-1').exists())

    def test_legacy_review_mapping_backfills_existing_bundle_without_changing_video(self):
        local = self.jobs / 'old-parent-c2'
        local.mkdir()
        original = metadata('old-parent-c2', '이전 완료 영상')
        self.write(local / 'preview.completion.json', original)
        (local / 'preview.mp4').write_bytes(b'original completed video')
        self.assertEqual(process(self.jobs, self.review, queue=self.queue), [])
        video = self.review / 'old-parent-c2' / 'preview.mp4'
        inode = video.stat().st_ino
        self.write(local / 'manifest.json', {'parentId': 'old-parent'})
        self.assertEqual(process(self.jobs, self.review, queue=self.queue), [])
        enriched = self.read(self.review / 'old-parent-c2' / 'review.json')
        self.assertEqual(enriched, dict(original, sourceJobId='old-parent'))
        self.assertEqual(self.read(local / 'preview.completion.json'), enriched)
        self.assertEqual(video.stat().st_ino, inode)
        self.assertEqual(video.read_bytes(), b'original completed video')
        self.assertEqual(process(self.jobs, self.review, queue=self.queue), [])

    def destructive_delete(self, identity):
        self.delete(identity)
        marker = self.queue / identity / 'delete-request.json'
        self.write(marker, dict(self.read(marker), deleteOutputs=True))

    def test_explicit_deletion_removes_completed_parent_and_child_but_not_other_output(self):
        request, local = self.complete_source()
        from pipeline_queue import selected_job_id
        child_id = selected_job_id('old-job', '1')
        child = self.jobs / child_id
        self.write(child / 'manifest.json', {
            'parentId': 'old-job', 'candidateId': '1',
            'clip': {'source': str(local / 'source')}})
        self.write(child / 'preview.completion.json', metadata(child_id, 'child'))
        (child / 'preview.mp4').write_bytes(b'child output')
        other = self.jobs / 'other-job'
        self.write(other / 'preview.completion.json', metadata('other-job', 'other'))
        (other / 'preview.mp4').write_bytes(b'other output')
        (request / 'final-preview.mp4').write_bytes(b'final copy')
        self.assertEqual(process(self.jobs, self.review, queue=self.queue), [])
        self.destructive_delete('old-job')
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')
        for identity in ('old-job', child_id):
            self.assertFalse((self.review / identity / 'review.json').exists())
            self.assertFalse((self.review / identity / 'preview.mp4').exists())
            self.assertEqual((self.review / ('.deleted-' + identity)).read_bytes(), b'deleted\n')
        self.assertEqual(set(p.name for p in local.iterdir()), {LOCAL_TOMBSTONE})
        self.assertEqual(set(p.name for p in child.iterdir()), {LOCAL_TOMBSTONE})
        self.assertFalse((request / 'final-preview.mp4').exists())
        self.assertTrue((self.review / 'other-job' / 'preview.mp4').exists())
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(process(self.jobs, self.review, queue=self.queue), [])
        # Even stale files recreated by an old retry cannot be handed off again.
        self.write(local / 'preview.completion.json', metadata('old-job', 'retry'))
        (local / 'preview.mp4').write_bytes(b'late output')
        self.assertEqual(process(self.jobs, self.review, queue=self.queue), [])
        self.assertFalse((self.review / 'old-job' / 'preview.mp4').exists())
        self.assertEqual(self.run_queue(), [])
        self.assertFalse((local / 'preview.mp4').exists())

    def test_explicit_deletion_of_handed_off_child_without_private_artifacts_is_repeatable(self):
        from pipeline_queue import selected_job_id
        request, local = self.complete_source()
        child_id = selected_job_id('old-job', '2')
        bundle = self.review / child_id
        self.write(bundle / 'review.json', dict(metadata(child_id, 'child'), sourceJobId='old-job'))
        (bundle / 'preview.mp4').write_bytes(b'completed child')
        self.destructive_delete('old-job')
        for _ in range(2):
            self.assertEqual(self.run_queue(), [])
            self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')
            self.assertFalse((bundle / 'preview.mp4').exists())
            self.assertFalse((bundle / 'review.json').exists())

    def test_delete_outputs_flag_is_strict_and_false_keeps_legacy_protection(self):
        request, local = self.complete_source()
        identity = 'old-job'
        for value in (False, None, 0, 1, 'true', [], {}):
            with self.subTest(value=value):
                self.delete(identity)
                path = request / 'delete-request.json'
                self.write(path, dict(self.read(path), deleteOutputs=value))
                self.run_queue()
                self.assertEqual(self.read(request / 'status.json')['stage'],
                                 'deleted' if value is False else 'delete_failed')
                self.assertTrue((local / 'preview.mp4').exists())
                self.assertFalse((local / '.project-cancel.json').exists())
                self.assertFalse((self.review / ('.deleted-' + identity)).exists())

    def test_explicit_deletion_waits_for_executor_and_cancels_only_its_context(self):
        from project_lifecycle import (CANCEL_REQUEST, DeletionPending,
                                       check_execution_cancelled, execute_locked)
        request = self.request('active')
        (request / 'source').write_bytes(b'upload')
        local = self.jobs / 'active'
        self.write(local / 'manifest.json', {'clip': {'source': str(local / 'source')}})
        (local / 'source').write_bytes(b'original')
        def active():
            self.destructive_delete('active')
            self.run_queue()
            self.assertTrue((local / CANCEL_REQUEST).exists())
            self.assertTrue((local / 'source').exists())
            self.assertEqual(self.read(request / 'status.json')['stage'], 'stopping')
            with self.assertRaises(DeletionPending):
                check_execution_cancelled()
        with self.assertRaises(DeletionPending):
            execute_locked(local, active)
        check_execution_cancelled()  # Outside this execution there is no cancellation.
        self.run_queue()
        self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')

    def test_destructive_final_completion_race_is_cleaned_in_same_queue_tick(self):
        _, source = self.complete_source()
        request = self.request('racing', cloneFromJobId='old-job')
        self.assertEqual(self.run_queue(), [])
        self.write(request / 'selection.json', self.read(source / 'selection.snapshot.json'))
        def finish(identity, mode, update):
            self.assertEqual((identity, mode), ('racing', 'final'))
            self.destructive_delete(identity)
            update()
            local = self.jobs / identity
            self.assertTrue((local / '.project-cancel.json').exists())
            self.write(local / 'preview.completion.json', metadata(identity, 'late final'))
            (local / 'preview.mp4').write_bytes(b'late output')
        self.assertEqual(self.run_queue(pipeline=finish), [])
        self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')
        self.assertFalse((request / 'final-preview.mp4').exists())
        self.assertFalse((self.jobs / 'racing' / 'preview.mp4').exists())
        self.assertTrue((source / 'source').exists())
        self.assertTrue((source / 'preview.mp4').exists())
        self.assertEqual(process(self.jobs, self.review, queue=self.queue), [])
        self.assertFalse((self.review / 'racing' / 'preview.mp4').exists())

    def test_destructive_cleanup_rejects_unsafe_tombstone_and_foreign_child(self):
        from pipeline_queue import selected_job_id
        request, local = self.complete_source()
        child_id = selected_job_id('old-job', '1')
        child = self.jobs / child_id
        self.write(child / 'manifest.json', {'parentId': 'different', 'candidateId': '1',
                   'clip': {'source': str(local / 'source')}})
        (child / 'source').write_bytes(b'foreign')
        self.destructive_delete('old-job')
        self.run_queue()
        self.assertEqual(self.read(request / 'status.json')['stage'], 'delete_failed')
        self.assertTrue((child / 'source').exists())
        self.assertTrue((local / 'preview.mp4').exists())
        self.write(child / 'manifest.json', {'parentId': 'old-job', 'candidateId': '1',
                   'clip': {'source': str(local / 'source')}})
        outside = self.root / 'protected'
        outside.write_text('protected')
        (self.review / '.deleted-old-job').symlink_to(outside)
        self.run_queue()
        self.assertEqual(self.read(request / 'status.json')['stage'], 'delete_failed')
        self.assertEqual(outside.read_text(), 'protected')
        self.assertTrue((local / 'preview.mp4').exists())

    def test_destructive_cleanup_preserves_shared_original_source(self):
        request, local = self.complete_source()
        dependent = self.jobs / 'dependent'
        self.write(dependent / 'manifest.json', {
            'parentId': 'old-job', 'clip': {'source': str(local / 'source')}})
        (dependent / 'preview.mp4').write_bytes(b'other completed output')
        self.destructive_delete('old-job')
        self.run_queue()
        self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')
        self.assertTrue((local / 'source').exists())
        self.assertFalse((local / 'preview.mp4').exists())
        self.assertEqual((dependent / 'preview.mp4').read_bytes(), b'other completed output')
        self.assertEqual(set(path.name for path in local.iterdir()), {LOCAL_TOMBSTONE, 'source'})
        self.run_queue()
        self.assertTrue((local / 'source').exists())

    def test_destructive_cleanup_rejects_linked_artifacts(self):
        request, local = self.complete_source()
        self.destructive_delete('old-job')
        outside = self.root / 'original'
        outside.write_bytes(b'protected original')
        for link in ('symlink', 'hardlink'):
            path = local / 'linked-artifact'
            if link == 'symlink':
                path.symlink_to(outside)
            else:
                os.link(outside, path)
            self.run_queue()
            self.assertEqual(self.read(request / 'status.json')['stage'], 'delete_failed')
            self.assertEqual(outside.read_bytes(), b'protected original')
            self.assertTrue((local / 'preview.mp4').exists())
            path.unlink()
        self.run_queue()
        self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')
        self.assertEqual(outside.read_bytes(), b'protected original')

    def test_destructive_symlink_request_cannot_cancel_or_delete(self):
        request, local = self.complete_source()
        outside = self.root / 'marker.json'
        self.write(outside, {'id': 'old-job', 'requestedAt': stamp(utcnow()),
                            'deleteOutputs': True})
        (request / 'delete-request.json').symlink_to(outside)
        self.run_queue()
        self.assertEqual(self.read(request / 'status.json')['stage'], 'delete_failed')
        self.assertFalse((local / '.project-cancel.json').exists())
        self.assertTrue((local / 'preview.mp4').exists())
        self.assertTrue(outside.exists())

    def test_destructive_cleanup_missing_artifacts_and_owner_mismatch(self):
        request = self.request('missing')
        self.destructive_delete('missing')
        self.run_queue()
        self.assertEqual(self.read(request / 'status.json')['status'], 'deleted')
        request, local = self.complete_source()
        manifest = self.read(local / 'manifest.json')
        self.write(local / 'manifest.json', dict(manifest, owner='c' * 64))
        self.write(local / LOCAL_TOMBSTONE, {'id': 'old-job'})
        self.destructive_delete('old-job')
        self.run_queue()
        self.assertEqual(self.read(request / 'status.json')['stage'], 'delete_failed')
        self.assertTrue((local / 'source').exists())
        self.assertTrue((local / 'preview.mp4').exists())

    def test_new_review_metadata_maps_to_original_queue_job(self):
        output = self.jobs / 'legacy-parent-c1' / 'preview.mp4'
        output.parent.mkdir()
        record = persist_completion(output, '설교', extra={'sourceJobId': 'legacy-parent'})
        self.assertEqual(record['sourceJobId'], 'legacy-parent')
        output.write_bytes(b'rendered')
        self.assertEqual(process(self.jobs, self.review, queue=self.queue), [])
        self.assertEqual(self.read(self.review / 'legacy-parent-c1' / 'review.json')['sourceJobId'],
                         'legacy-parent')


if __name__ == '__main__':
    unittest.main()
