import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from queue_worker import process_queue, run_bounded, validate_request
from review_handoff import metadata


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.queue = self.root / 'queue'
        self.jobs = self.root / 'jobs'
        self.review = self.root / 'review'
        for directory in (self.queue, self.jobs, self.review):
            directory.mkdir()
        self.job = self.queue / 'job-1'
        self.job.mkdir()
        self.source = self.job / 'source'
        self.source.write_bytes(b'original source')
        self.request = {'id': 'job-1', 'title': '설교', 'startSeconds': 0,
                        'durationSeconds': 31, 'endingTexts': ['첫째', ' ', '둘째']}
        self.save_request()
        self.calls = []

    def save_request(self):
        (self.job / 'request.json').write_text(json.dumps(self.request))

    def runner(self, job_id):
        self.calls.append(job_id)
        job = self.jobs / job_id
        (job / 'preview.mp4').write_bytes(b'verified result')
        (job / 'preview.completion.json').write_text(json.dumps(metadata(job_id, '설교')))

    def run_queue(self, runner=None):
        return process_queue(self.queue, self.jobs, runner=runner or self.runner,
                             review_path=self.review)

    def state(self):
        return json.loads((self.job / 'status.json').read_text())

    def test_normal_atomic_intake_render_status_and_original_retention(self):
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.calls, ['job-1'])
        manifest = json.loads((self.jobs / 'job-1' / 'manifest.json').read_text())
        self.assertEqual(manifest['endingTexts'], ['첫째', '', '둘째'])
        self.assertEqual(manifest['clip']['source'], str(self.jobs / 'job-1' / 'source'))
        self.assertEqual(self.source.read_bytes(), b'original source')
        self.assertEqual((self.jobs / 'job-1' / 'source').read_bytes(), b'original source')
        self.assertEqual(self.state()['status'], 'completed')
        self.assertIn('expiresAt', self.state())
        self.assertEqual((self.job / 'status.json').stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.jobs / 'job-1').stat().st_mode & 0o777, 0o700)
        self.assertFalse((self.jobs / '.queue-job-1').exists())
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.calls, ['job-1'])

    def test_restored_multiline_title_without_unsupported_controls(self):
        for title in ('낮은 곳으로', '낮은\n곳으로', '낮은\r\n곳으로', '낮은\r곳으로'):
            result = validate_request(dict(self.request, title=title), 'job-1')
            self.assertEqual(result['title'], title.replace('\r\n', '\n').replace('\r', '\n'))
        for title in (None, 3, '말씀\x00', '말씀\t', '말씀\u202e'):
            with self.subTest(title=title), self.assertRaises(ValueError):
                validate_request(dict(self.request, title=title), 'job-1')
        with self.assertRaises(ValueError):
            validate_request({k: v for k, v in self.request.items() if k != 'title'}, 'job-1')

    def test_background_allowlist_and_legacy_default(self):
        self.assertEqual(validate_request(self.request, 'job-1')['backgroundId'], 'sky')
        for value in ('sky', 'mountains-002', 'forest-001', 'river-023', 'sea-002', 'light-001', 'sky-004', 'sky-005'):
            record = dict(self.request, backgroundId=value)
            self.assertEqual(validate_request(record, 'job-1')['backgroundId'], value)
        for value in (None, '', 'Sky', 'ocean', '../sky', '/tmp/sky.jpg',
                      'https://example.org/photo.jpg', 'sky.jpg', [], 1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_request(dict(self.request, backgroundId=value), 'job-1')

    def test_selected_background_persisted_and_not_changed_by_later_request(self):
        self.request['backgroundId'] = 'forest-001'
        self.save_request()
        self.assertEqual(self.run_queue(), [])
        path = self.jobs / 'job-1' / 'manifest.json'
        manifest = path.read_bytes()
        self.assertEqual(json.loads(manifest)['backgroundId'], 'forest-001')
        self.request['backgroundId'] = 'mountains-002'
        self.save_request()
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(path.read_bytes(), manifest)
        self.assertEqual(self.calls, ['job-1'])

    def test_missing_source_fails_explicitly_without_render(self):
        self.source.unlink()
        self.assertTrue(self.run_queue())
        self.assertEqual(self.state()['status'], 'failed')
        self.assertEqual(self.calls, [])

    def test_symlink_source_not_followed(self):
        outside = self.root / 'protected'
        outside.write_bytes(b'keep')
        self.source.unlink()
        self.source.symlink_to(outside)
        self.assertTrue(self.run_queue())
        self.assertEqual(self.state()['status'], 'failed')
        self.assertEqual(outside.read_bytes(), b'keep')
        self.assertEqual(self.calls, [])

    def test_symlink_queue_entry_does_not_block_valid_job(self):
        (self.queue / 'aaa').symlink_to(self.job, target_is_directory=True)
        self.assertTrue(self.run_queue())
        self.assertEqual(self.state()['status'], 'completed')
        self.assertEqual(self.calls, ['job-1'])

    def test_invalid_request_and_shell_paths_rejected(self):
        for changes in ({'id': '../evil'}, {'title': 3}, {'title': 'a\x00'},
                        {'startSeconds': True}, {'startSeconds': -1},
                        {'durationSeconds': 30}, {'durationSeconds': float('nan')},
                        {'endingTexts': None}, {'endingTexts': ['a'] * 11},
                        {'endingTexts': ['a' * 301]}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_request(dict(self.request, **changes), 'job-1')
        self.request['source'] = '/etc/shadow; touch /tmp/evil'
        self.assertEqual(self.run_queue(), [])
        manifest = json.loads((self.jobs / 'job-1' / 'manifest.json').read_text())
        self.assertEqual(manifest['clip']['source'], str(self.jobs / 'job-1' / 'source'))

    def test_failed_render_is_terminal_and_preserves_original(self):
        def failed(job_id):
            raise subprocess.CalledProcessError(1, ['fixed-command'])
        self.assertTrue(self.run_queue(failed))
        self.assertEqual(self.state()['status'], 'failed')
        self.assertTrue(self.source.exists())
        self.assertTrue((self.jobs / 'job-1' / 'source').exists())
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.calls, [])

    def test_crash_after_completion_recovers_without_rerender(self):
        self.run_queue()
        before = self.state()['completedAt']
        (self.job / 'status.json').write_text('{"id":"job-1","status":"rendering"}')
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.calls, ['job-1'])
        self.assertEqual(self.state()['completedAt'], before)

    def test_clock_without_final_video_does_not_claim_completion(self):
        self.run_queue()
        (self.jobs / 'job-1' / 'preview.mp4').unlink()
        (self.job / 'status.json').write_text('{"id":"job-1","status":"rendering"}')
        def no_output(job_id):
            pass
        self.assertTrue(self.run_queue(no_output))
        self.assertEqual(self.state()['status'], 'failed')
        self.assertIn('did not publish', self.state()['error'])

    def test_only_one_job_per_tick_and_hidden_upload_ignored(self):
        hidden = self.queue / '.part-upload'
        hidden.mkdir()
        second = self.queue / 'job-2'
        second.mkdir()
        (second / 'source').write_bytes(b'second original')
        (second / 'request.json').write_text(json.dumps(dict(self.request, id='job-2')))
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.calls, ['job-1'])
        self.assertFalse((second / 'status.json').exists())
        self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.calls, ['job-1', 'job-2'])
        self.assertTrue(hidden.exists())

    def test_bounded_command_no_shell_fixed_user_limits_and_root_code(self):
        with patch('queue_worker.subprocess.run') as run:
            run_bounded('job-1')
            args, kwargs = run.call_args
            command = args[0]
            self.assertIn('--uid=ubuntu', command)
            self.assertIn('CPUQuota=200%', command)
            self.assertIn('MemoryMax=3G', command)
            self.assertIn('-I', command)
            self.assertIn('/usr/local/lib/sermon-shorts-review/render_entry.py', command)
            self.assertNotIn('shell', kwargs)
            self.assertEqual(kwargs['timeout'], 1100)
            with self.assertRaises(ValueError):
                run_bounded('x; touch /tmp/evil')
            self.assertEqual(run.call_count, 1)


class DismissalTests(QueueTests):
    now = datetime(2026, 5, 1, tzinfo=timezone.utc)

    def save_state(self, **changes):
        state = {'id': 'job-1', 'status': 'completed', **changes}
        (self.job / 'status.json').write_text(json.dumps(state))
        return state

    def sweep(self):
        from queue_worker import dismiss_expired
        from review_handoff import open_dir
        descriptor = open_dir(self.queue)
        try:
            with patch('queue_worker.utcnow', return_value=self.now):
                return dismiss_expired(descriptor, os.getuid(), os.getgid())
        finally:
            os.close(descriptor)

    def test_boundary_and_timestamp_precedence(self):
        for age, expected in ((86399, False), (86400, True), (86401, True), (-1, False)):
            with self.subTest(age=age):
                marker = self.job / 'dismissed.json'
                marker.unlink(missing_ok=True)
                state = self.save_state(
                    completedAt=(self.now - timedelta(seconds=age)).isoformat(),
                    updatedAt='2000-01-01T00:00:00Z')
                self.assertEqual(self.sweep(), [])
                self.assertEqual(marker.exists(), expected)
                self.assertEqual(self.state(), state)
                if expected:
                    self.assertEqual(json.loads(marker.read_text()), {
                        'id': 'job-1', 'reason': 'expired',
                        'dismissedAt': '2026-05-01T00:00:00Z'})
                    self.assertEqual(marker.stat().st_uid, os.getuid())
                    self.assertEqual(marker.stat().st_mode & 0o777, 0o600)

    def test_missing_invalid_and_legacy_stamps(self):
        for value in (None, '', 'not-a-date', 123, [], {}, '2026-01-01T00:00:00'):
            with self.subTest(value=value):
                marker = self.job / 'dismissed.json'
                marker.unlink(missing_ok=True)
                self.save_state(completedAt=value, updatedAt=value)
                self.assertEqual(self.sweep(), [])
                self.assertFalse(marker.exists())
                state = self.save_state(completedAt=value, updatedAt='2026-04-30T00:00:00Z')
                self.assertEqual(self.sweep(), [])
                self.assertFalse(marker.exists())
                self.assertEqual(self.state(), state)
        state = self.save_state(updatedAt='2026-04-30T00:00:00Z')
        self.assertEqual(self.sweep(), [])
        self.assertTrue((self.job / 'dismissed.json').exists())
        self.assertEqual(self.state(), state)
        (self.job / 'dismissed.json').unlink()
        self.save_state()
        self.assertEqual(self.sweep(), [])
        self.assertFalse((self.job / 'dismissed.json').exists())

    def test_active_failed_and_missing_status_are_untouched(self):
        for status in ('queued', 'analyzing', 'rendering', 'awaiting_selection', 'failed'):
            state = self.save_state(status=status, completedAt='2000-01-01T00:00:00Z')
            self.assertEqual(self.sweep(), [])
            self.assertEqual(self.state(), state)
            self.assertFalse((self.job / 'dismissed.json').exists())
        (self.job / 'status.json').unlink()
        self.assertEqual(self.sweep(), [])
        self.assertFalse((self.job / 'dismissed.json').exists())

    def test_manual_markers_and_symlink_paths_are_never_replaced(self):
        self.save_state(completedAt='2000-01-01T00:00:00Z')
        marker = self.job / 'dismissed.json'
        for record in ({'reason': 'manual'}, {}, {'dismissedAt': 'legacy'}):
            marker.write_text(json.dumps(record))
            original = marker.read_bytes()
            self.assertEqual(self.sweep(), [])
            self.assertEqual(marker.read_bytes(), original)
        marker.unlink()
        protected = self.root / 'protected'
        protected.write_bytes(b'keep')
        marker.symlink_to(protected)
        self.assertEqual(self.sweep(), [])
        self.assertTrue(marker.is_symlink())
        self.assertEqual(protected.read_bytes(), b'keep')
        (self.queue / 'linked-job').symlink_to(self.job, target_is_directory=True)
        self.assertTrue(self.sweep())
        self.assertEqual(protected.read_bytes(), b'keep')

    def test_expiry_preserves_every_existing_file_and_never_requeues(self):
        self.assertEqual(self.run_queue(), [])
        self.save_state(**{**self.state(), 'completedAt': '2000-01-01T00:00:00Z'})
        for name in ('selection.json', 'results.json', 'retry.json', 'final-preview.mp4'):
            (self.job / name).write_bytes(b'preserved')
        (self.review / 'latest20.json').write_bytes(b'review is independent')
        before = {path: path.read_bytes() for directory in (self.job, self.jobs, self.review)
                  for path in directory.rglob('*') if path.is_file()}
        with patch('queue_worker.utcnow', return_value=self.now):
            self.assertEqual(self.run_queue(), [])
            marker = (self.job / 'dismissed.json').read_bytes()
            self.assertEqual(self.run_queue(), [])
        self.assertEqual(self.calls, ['job-1'])
        self.assertEqual((self.job / 'dismissed.json').read_bytes(), marker)
        for path, content in before.items():
            self.assertEqual(path.read_bytes(), content, str(path))

    def test_sweep_not_starved_by_earlier_active_job(self):
        late = self.queue / 'zzz-completed'
        late.mkdir()
        (late / 'status.json').write_text(json.dumps({
            'id': late.name, 'status': 'completed', 'completedAt': '2000-01-01T00:00:00Z'}))
        self.assertEqual(self.run_queue(), [])
        self.assertTrue((late / 'dismissed.json').exists())
        self.assertEqual(self.calls, ['job-1'])

    def test_completion_recovery_uses_original_receipt_clock(self):
        self.assertEqual(self.run_queue(), [])
        completed = self.state()['completedAt']
        (self.job / 'status.json').write_text('{"id":"job-1","status":"rendering"}')
        later = datetime.fromisoformat(completed.replace('Z', '+00:00')) + timedelta(days=2)
        with patch('queue_worker.utcnow', return_value=later):
            self.assertEqual(self.run_queue(), [])
            self.assertEqual(self.state()['completedAt'], completed)
            self.assertEqual(self.run_queue(), [])
        self.assertTrue((self.job / 'dismissed.json').exists())
        self.assertEqual(self.calls, ['job-1'])


if __name__ == '__main__':
    unittest.main()
