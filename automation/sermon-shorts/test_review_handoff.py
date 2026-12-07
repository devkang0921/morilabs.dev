import json
import os
from pathlib import Path
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from review_handoff import metadata, persist_completion, process, stamp, validate_record
from ending_slide import normalize_text, read_settings, wrap_text


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.jobs = self.root / 'jobs'
        self.review = self.root / 'review'
        self.jobs.mkdir()
        self.review.mkdir()
        self.settings = self.root / 'settings.json'
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.job = self.jobs / 'job-1'
        self.job.mkdir()
        self.original = self.job / 'source'
        self.original.write_bytes(b'original')
        self.video = self.job / 'preview.mp4'
        self.video.write_bytes(b'verified fixture')
        self.record = metadata('job-1', '설교', self.now)
        self.completion = self.job / 'preview.completion.json'
        self.completion.write_text(json.dumps(self.record))

    def run_worker(self, now=None):
        return process(self.jobs, self.review, now=now or self.now, settings=self.settings)

    def test_atomic_handoff_and_idempotency(self):
        self.assertEqual(self.run_worker(), [])
        target = self.review / 'job-1'
        self.assertEqual((target / 'preview.mp4').read_bytes(), b'verified fixture')
        self.assertEqual(json.loads((target / 'review.json').read_text()), self.record)
        self.assertEqual(target.stat().st_mode & 0o777, 0o700)
        self.assertEqual((target / 'preview.mp4').stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.video.exists())
        self.assertEqual(self.original.read_bytes(), b'original')
        self.assertEqual(self.run_worker(), [])

    def test_handoff_preserves_private_candidates_for_reedit(self):
        for index in range(1, 4):
            (self.job / f'preview-{index}.mp4').write_bytes(b'cached candidate')
        self.assertEqual(self.run_worker(), [])
        self.assertEqual(self.run_worker(), [])
        for index in range(1, 4):
            self.assertEqual((self.job / f'preview-{index}.mp4').read_bytes(), b'cached candidate')

    def test_age_never_expires_completed_output(self):
        self.run_worker()
        self.video.write_bytes(b'redundant generated copy')
        before = self.now + timedelta(days=7, microseconds=-1)
        self.run_worker(before)
        target = self.review / 'job-1' / 'preview.mp4'
        self.assertTrue(target.exists())
        self.video.write_bytes(b'retry copy')
        self.assertEqual(self.run_worker(self.now + timedelta(days=7)), [])
        self.assertTrue(target.exists())
        self.assertFalse(self.video.exists())
        self.assertTrue(self.original.exists())
        self.assertTrue(self.completion.exists())
        self.assertEqual(self.run_worker(self.now + timedelta(days=8)), [])

    def test_existing_completion_does_not_reset(self):
        with patch('review_handoff.utcnow', return_value=self.now + timedelta(days=1)):
            self.assertEqual(persist_completion(self.video, 'new title'), self.record)

    def test_missing_metadata_not_published_legacy_removed_by_age(self):
        self.completion.unlink()
        os.utime(self.video, (self.now.timestamp(), self.now.timestamp()))
        self.run_worker()
        self.assertFalse((self.review / 'job-1').exists())
        self.assertTrue(self.video.exists())
        self.run_worker(self.now + timedelta(days=7))
        self.assertFalse(self.video.exists())
        self.assertTrue(self.original.exists())

    def test_invalid_metadata_not_published_eventually_cleaned(self):
        self.completion.write_text('{}')
        os.utime(self.video, (self.now.timestamp(), self.now.timestamp()))
        self.assertTrue(self.run_worker())
        self.assertFalse((self.review / 'job-1').exists())
        self.run_worker(self.now + timedelta(days=7))
        self.assertFalse(self.video.exists())

    def test_symlink_video_and_job_never_followed(self):
        self.video.unlink()
        self.video.symlink_to(self.original)
        (self.jobs / 'evil').symlink_to(self.job, target_is_directory=True)
        self.assertTrue(self.run_worker())
        self.assertEqual(self.original.read_bytes(), b'original')
        self.assertFalse((self.review / 'job-1').exists())
        self.run_worker(self.now + timedelta(days=7))
        self.assertTrue(self.original.exists())

    def test_symlink_staging_does_not_block_other_jobs_or_touch_target(self):
        (self.review / '.pending-evil').symlink_to(self.job, target_is_directory=True)
        self.assertTrue(self.run_worker())
        self.assertTrue((self.review / 'job-1' / 'preview.mp4').exists())
        self.assertEqual(self.original.read_bytes(), b'original')
        self.assertTrue(self.completion.exists())

    def test_hardlinked_video_rejected(self):
        self.video.unlink()
        os.link(self.original, self.video)
        self.assertTrue(self.run_worker())
        self.assertFalse((self.review / 'job-1').exists())

    def test_partial_export_and_failed_render_cleanup(self):
        stage = self.review / '.pending-job-1'
        stage.mkdir()
        (stage / 'preview.mp4').write_bytes(b'partial')
        work = self.job / 'shorts-crashed'
        work.mkdir()
        partial = work / 'preview.mp4'
        partial.write_bytes(b'partial')
        os.utime(partial, (self.now.timestamp(), self.now.timestamp()))
        self.run_worker()
        self.assertFalse(stage.exists())
        self.run_worker(self.now + timedelta(days=7))
        self.assertFalse(partial.exists())
        self.assertTrue(self.original.exists())

    def test_invalid_dates_ids_and_expiry(self):
        for changes in ({'id': '../evil'},
                        {'completedAt': 'bad'}, {'title': None}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_record(dict(self.record, **changes), 'job-1')
        for value in ('../evil', '', '.hidden', 'x' * 97):
            with self.assertRaises(ValueError):
                metadata(value, '')

    def request_delete(self, job_id='job-1'):
        marker = self.review / ('.deleted-' + job_id)
        marker.write_bytes(b'deleted\n')
        return marker

    def test_manual_delete_all_copies_preserves_originals_and_receipts(self):
        queue = self.root / 'queue'
        queued = queue / 'job-1'
        queued.mkdir(parents=True)
        self.assertEqual(self.run_worker(), [])
        bundle = self.review / 'job-1'
        scratch = self.job / 'shorts-work'
        scratch.mkdir()
        for folder in (self.job, bundle, queued, scratch):
            for name in ('preview.mp4', 'final.mp4', 'preview-1.mp4',
                         'preview-2.mp4', 'preview-3.mp4'):
                (folder / name).write_bytes(b'generated')
            (folder / 'original.mp4').write_bytes(b'original')
            (folder / 'status.json').write_text('{"results":["job-1"]}')
        marker = self.request_delete()
        for _ in range(2):
            self.assertEqual(process(self.jobs, self.review, now=self.now,
                                     settings=self.settings, queue=queue), [])
        for folder in (self.job, bundle, queued, scratch):
            self.assertEqual(sorted(p.name for p in folder.glob('*.mp4')), ['original.mp4'])
            self.assertEqual((folder / 'status.json').read_text(), '{"results":["job-1"]}')
        self.assertTrue(self.completion.exists())
        self.assertTrue((bundle / 'review.json').exists())
        self.assertTrue(marker.exists())
        self.assertEqual(self.original.read_bytes(), b'original')
        self.video.write_bytes(b'recreated retry')
        self.assertEqual(self.run_worker(), [])
        self.assertFalse(self.video.exists())
        self.assertFalse((bundle / 'preview.mp4').exists())

    def test_delete_before_publish_and_missing_metadata(self):
        self.request_delete()
        self.assertEqual(self.run_worker(), [])
        self.assertFalse(self.video.exists())
        self.assertFalse((self.review / 'job-1').exists())
        self.completion.unlink()
        self.video.write_bytes(b'retry without completion')
        self.request_delete('missing-job')
        self.assertEqual(self.run_worker(), [])
        self.assertFalse(self.video.exists())
        self.assertTrue(self.original.exists())

    def test_invalid_marker_blocks_publish_without_deleting(self):
        marker = self.request_delete()
        for data in (b'', b'invalid\n', b'deleted\nextra'):
            marker.write_bytes(data)
            self.assertTrue(self.run_worker())
            self.assertTrue(self.video.exists())
            self.assertFalse((self.review / 'job-1').exists())
        marker.unlink()
        marker.symlink_to(self.original)
        self.assertTrue(self.run_worker())
        self.assertTrue(self.video.exists())
        self.assertEqual(self.original.read_bytes(), b'original')
        marker.unlink()
        os.link(self.original, marker)
        self.assertTrue(self.run_worker())
        self.assertTrue(self.video.exists())

    def test_delete_symlink_outputs_unlinked_but_directories_never_followed(self):
        self.request_delete()
        self.video.unlink()
        self.video.symlink_to(self.original)
        outside = self.root / 'untouched'
        outside.mkdir()
        (outside / 'preview.mp4').write_bytes(b'untouched')
        (self.review / 'job-1').symlink_to(outside, target_is_directory=True)
        (self.job / 'shorts-evil').symlink_to(outside, target_is_directory=True)
        self.assertTrue(self.run_worker())
        self.assertFalse(self.video.is_symlink())
        self.assertEqual((outside / 'preview.mp4').read_bytes(), b'untouched')
        self.assertEqual(self.original.read_bytes(), b'original')

    def test_delete_during_copy_never_publishes(self):
        original_read = os.read
        requested = False

        def read_then_delete(fd, size):
            nonlocal requested
            data = original_read(fd, size)
            if data and not requested:
                requested = True
                self.request_delete()
            return data

        with patch('review_handoff.os.read', side_effect=read_then_delete):
            self.assertEqual(self.run_worker(), [])
        self.assertTrue(requested)
        self.assertFalse(self.video.exists())
        self.assertFalse((self.review / 'job-1').exists())
        self.assertFalse((self.review / '.pending-job-1').exists())

    def test_manual_delete_keeps_latest_twenty_boundary(self):
        for number in range(2, 22):
            name = f'job-{number}'
            folder = self.jobs / name
            folder.mkdir()
            (folder / 'preview.mp4').write_bytes(b'generated')
            record = metadata(name, 'title', self.now + timedelta(seconds=number))
            (folder / 'preview.completion.json').write_text(json.dumps(record))
        self.request_delete('job-21')
        self.assertEqual(self.run_worker(self.now + timedelta(minutes=1)), [])
        self.assertFalse((self.review / 'job-1').exists())
        self.assertFalse((self.review / 'job-21').exists())
        self.assertEqual(len(list(self.review.glob('*/preview.mp4'))), 19)
        self.assertTrue(self.completion.exists())
        self.assertTrue(self.original.exists())

    def test_invalid_marker_ids_ignored(self):
        for name in ('.deleted-', '.deleted-.hidden', '.deleted-' + 'x' * 97):
            (self.review / name).write_bytes(b'deleted\n')
        self.assertEqual(self.run_worker(), [])
        self.assertTrue((self.review / 'job-1' / 'preview.mp4').exists())

    def prepare_admin_job(self):
        self.video.unlink()
        self.completion.unlink()
        (self.job / 'manifest.json').write_text(json.dumps({'useAdminEndingText': True}))

    def test_settings_snapshotted_once_per_job(self):
        self.prepare_admin_job()
        self.settings.write_text(json.dumps({'endingText': ' 안녕하세요\r\n감사합니다 '}))
        self.assertEqual(self.run_worker(), [])
        snapshot = self.job / 'ending-settings.json'
        self.assertEqual(read_settings(snapshot), '안녕하세요\n감사합니다')
        self.settings.write_text(json.dumps({'endingText': 'changed'}))
        self.run_worker(self.now + timedelta(days=1))
        self.assertEqual(read_settings(snapshot), '안녕하세요\n감사합니다')
        self.assertEqual(json.loads(snapshot.read_text())['synchronizedAt'], stamp(self.now))
        self.assertEqual(json.loads(snapshot.read_text())['id'], 'job-1')
        self.assertEqual(snapshot.stat().st_mode & 0o777, 0o644)

    def test_missing_settings_explicit_blank_snapshot(self):
        self.prepare_admin_job()
        self.assertEqual(self.run_worker(), [])
        self.assertEqual(read_settings(self.job / 'ending-settings.json'), '')

    def test_invalid_settings_fail_closed(self):
        self.prepare_admin_job()
        snapshot = self.job / 'ending-settings.json'
        for raw in ('bad', '{}', '{"endingText":null}', '{"endingText":42}'):
            self.settings.write_text(raw)
            self.run_worker()
            with self.assertRaises(ValueError):
                read_settings(snapshot)
            snapshot.unlink()
        self.settings.unlink()
        self.settings.symlink_to(self.original)
        self.run_worker()
        with self.assertRaises(ValueError):
            read_settings(snapshot)


class TextTests(unittest.TestCase):
    def test_normal_blank_and_wrap(self):
        self.assertEqual(normalize_text(' \r\n '), '')
        self.assertEqual(normalize_text('한글\r\n멘트'), '한글\n멘트')
        self.assertEqual(wrap_text('가' * 16), '가' * 15 + '\n가')
        self.assertEqual(wrap_text('a' * 31), 'a' * 30 + '\na')
        self.assertEqual(normalize_text('%{shell}:a\\b'), '%{shell}:a\\b')

    def test_invalid(self):
        for value in (None, 1, [], 'a' * 301, 'a\t', '\x00', '한\n' * 17):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_text(value)


if __name__ == '__main__':
    unittest.main()
