"""Native offline OAuth/resumable transport and completed-worker regression tests."""
import copy
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import candidate_pipeline
import test_candidate_pipeline as queue_tests
import youtube_oauth as oauth
import youtube_upload as upload
from queue_worker import process_queue
from review_handoff import persist_completion

CHANNEL = 'UC' + 'a' * 22
SESSION = 'https://www.googleapis.com/upload/youtube/v3/videos?upload_id=test-only'
COMPLETE = (200, {}, json.dumps({'id': 'abcdefghijk', 'status': {'privacyStatus': 'private'}}).encode())


class OAuthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.addCleanup(patch.stopall)
        patch.object(oauth, 'OAUTH_ROOT', self.root).start()
        self.config = {'client_id': 'test-client', 'client_secret': 'test-secret',
                       'redirect_uri': 'https://admin.example.test/oauth', 'expected_channel_id': CHANNEL}
        self.tokens = {'refresh_token': 'test-refresh', 'access_token': 'test-access',
                       'expires_at': time.time() + 3600, 'channel_id': CHANNEL, 'channel_title': 'Test'}
        self.save('config.json', self.config)
        self.save('tokens.json', self.tokens)

    def save(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value))
        path.chmod(0o600)

    def test_capability_valid_missing_malformed_insecure(self):
        self.assertTrue(oauth.configured())
        for change in ({'expires_at': True}, {'expires_at': float('inf')}, {'expires_at': -1},
                       {'channel_id': 'UC' + 'b' * 22}, {'refresh_token': ''}, {'access_token': 'bad\nheader'}):
            with self.subTest(change=change):
                self.save('tokens.json', dict(self.tokens, **change))
                self.assertFalse(oauth.configured())
        self.save('tokens.json', self.tokens)
        (self.root / 'tokens.json').chmod(0o644)
        self.assertFalse(oauth.configured())
        (self.root / 'tokens.json').unlink()
        self.assertFalse(oauth.configured())
        (self.root / 'tokens.json').symlink_to(self.root / 'config.json')
        self.assertFalse(oauth.configured())

    def test_refresh_absolute_expiry_and_mode_channel_check(self):
        self.save('tokens.json', dict(self.tokens, expires_at=0))
        replies = [(200, {}, b'{"access_token":"new-token","expires_in":3600}'),
                   (200, {}, json.dumps({'items': [{'id': CHANNEL}]}).encode())]
        with patch.object(oauth, 'request', side_effect=replies) as request:
            before = time.time()
            with oauth.authorized(lambda: None) as (headers, channel):
                self.assertEqual(channel, CHANNEL)
                self.assertEqual(headers['Authorization'], 'Bearer new-token')
        tokens = json.loads((self.root / 'tokens.json').read_text())
        self.assertGreaterEqual(tokens['expires_at'], before + 3600)
        self.assertEqual(tokens['refresh_token'], 'test-refresh')
        self.assertEqual((self.root / 'tokens.json').stat().st_mode & 0o777, 0o600)
        self.assertEqual(request.call_args_list[0].args[1], oauth.TOKEN_URL)
        self.assertEqual(request.call_args_list[1].args[1], oauth.CHANNEL_URL)

    def test_channel_mismatch_and_refresh_error_do_not_leak(self):
        with patch.object(oauth, 'request', return_value=(200, {}, b'{"items":[{"id":"wrong"}]}')):
            with self.assertRaisesRegex(oauth.UploadError, '^channel_mismatch$'):
                with oauth.authorized(lambda: None):
                    self.fail('wrong channel authorized')
        self.save('tokens.json', dict(self.tokens, expires_at=0))
        with patch.object(oauth, 'request', return_value=(400, {}, b'test-refresh test-secret')):
            with self.assertRaisesRegex(oauth.UploadError, '^oauth_refresh_failed$'):
                with oauth.authorized(lambda: None):
                    self.fail('bad refresh authorized')

    def test_shared_lock_contention_fails_closed(self):
        with oauth.locked():
            self.assertFalse(oauth.configured())
            with self.assertRaisesRegex(oauth.UploadError, '^oauth_busy$'):
                with oauth.authorized(lambda: None):
                    self.fail('lock bypassed')
        self.assertTrue(oauth.configured())

    def test_fixed_endpoints_reject_redirect_targets(self):
        self.assertEqual(oauth.session_url(SESSION), SESSION)
        for url in (None, 'http://www.googleapis.com/upload/youtube/v3/videos?x=1',
                    'https://evil.test/upload/youtube/v3/videos?x=1',
                    'https://www.googleapis.com:443/upload/youtube/v3/videos?x=1',
                    'https://user@www.googleapis.com/upload/youtube/v3/videos?x=1',
                    SESSION + '#x', SESSION + '\r\nHeader: bad',
                    'https://www.googleapis.com/other?x=1'):
            with self.subTest(url=url), self.assertRaises(oauth.UploadError):
                oauth.session_url(url)
        with patch('http.client.HTTPSConnection') as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 302
            response.getheaders.return_value = [('Location', 'https://evil.test/')]
            response.read.return_value = b''
            self.assertEqual(oauth.request('POST', oauth.INSERT_URL)[0], 302)
            self.assertEqual(connection.call_count, 1)


class WorkerUploadTests(unittest.TestCase):
    save = OAuthTests.save

    def setUp(self):
        OAuthTests.setUp(self)
        self.fixture = queue_tests.PipelineQueueTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.local = self.fixture.jobs / 'job-1'
        self.review = self.root / 'review'
        self.review.mkdir()
        self.network = patch.object(oauth, 'request', side_effect=AssertionError('unexpected network')).start()
        self.assertEqual(self.tick(), [])
        self.selection = {'candidateId': '2', 'speed': 1.2, 'removeSilence': True,
                          'backgroundId': 'sky', 'musicId': 'none', 'autoUploadYoutube': True}

    def tick(self):
        return process_queue(self.fixture.queue, self.fixture.jobs,
                             pipeline_runner=self.fixture.runner, review_path=self.review)

    def finish_render(self, selection=None):
        (self.fixture.job / 'selection.json').write_text(json.dumps(selection or self.selection))
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status()['status'], 'completed')
        self.network.assert_not_called()

    def status(self):
        return json.loads((self.fixture.job / 'status.json').read_text())

    def receipt(self, local=None):
        return json.loads(((local or self.local) / upload.RECEIPT).read_text())

    def channel(self):
        return 200, {}, json.dumps({'items': [{'id': CHANNEL}]}).encode()

    def successful(self):
        return [self.channel(), (200, {'location': SESSION}, b''), (308, {}, b''), COMPLETE]

    def test_actual_private_insert_completed_tick_and_no_reupload(self):
        self.finish_render()
        self.assertEqual(self.status()['youtubeUpload']['status'], 'pending')
        self.network.side_effect = self.successful()
        self.assertEqual(self.tick(), [])
        saved = self.status()
        self.assertEqual(saved['youtubeUpload']['status'], 'uploaded')
        self.assertEqual(saved['youtubeUpload']['videoId'], 'abcdefghijk')
        insertion = self.network.call_args_list[1]
        self.assertEqual(insertion.args[:2], ('POST', oauth.INSERT_URL))
        self.assertEqual(json.loads(insertion.args[3])['status'], {'privacyStatus': 'private'})
        self.assertNotIn('session', json.dumps(saved))
        self.assertEqual((self.local / upload.RECEIPT).stat().st_mode & 0o777, 0o600)
        self.network.reset_mock()
        self.network.side_effect = AssertionError('no duplicate')
        self.assertEqual(self.tick(), [])
        self.network.assert_not_called()
        self.assertEqual(self.status(), saved)
        self.assertEqual(self.fixture.calls, ['analyze', 'final'])

    def test_uncertain_final_response_queries_status_without_insert_or_bytes(self):
        self.finish_render()
        self.network.side_effect = self.successful()[:-1] + [oauth.UploadError('provider_connection_interrupted', True)]
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status()['status'], 'completed')
        self.assertEqual(self.status()['youtubeUpload']['status'], 'failed')
        receipt = self.receipt()
        self.assertTrue(receipt['retryable'])
        receipt['retryAt'] = 0
        (self.local / upload.RECEIPT).write_text(json.dumps(receipt))
        self.network.reset_mock()
        self.network.side_effect = [self.channel(), COMPLETE]
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status()['youtubeUpload']['status'], 'uploaded')
        self.assertEqual([call.args[0] for call in self.network.call_args_list], ['GET', 'PUT'])
        self.assertEqual(self.network.call_args_list[1].args[2]['Content-Length'], '0')

    def test_uncertain_initiation_never_blind_reinserts(self):
        self.finish_render()
        self.network.side_effect = [self.channel(), oauth.UploadError('provider_connection_interrupted', True)]
        self.assertEqual(self.tick(), [])
        self.assertFalse(self.receipt()['retryable'])
        self.network.reset_mock()
        self.assertEqual(self.tick(), [])
        self.network.assert_not_called()

    def test_crash_after_initiation_marker_never_inserts(self):
        self.finish_render()
        (self.local / upload.RECEIPT).write_text(json.dumps(
            {'version': 1, 'status': 'uploading', 'phase': 'initiating'}))
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status()['youtubeUpload']['errorCode'], 'upload_initiation_uncertain_no_reinsert')
        self.network.assert_not_called()

    def test_partial_resume_correct_range_and_expired_session_no_reinsert(self):
        self.finish_render()
        self.network.side_effect = [self.channel(), (200, {'location': SESSION}, b''),
                                    (308, {'range': 'bytes=0-1'}, b''), COMPLETE]
        self.assertEqual(self.tick(), [])
        chunk = self.network.call_args_list[-1]
        size = (self.local / 'preview.mp4').stat().st_size
        self.assertEqual(chunk.args[2]['Content-Range'], f'bytes 2-{size - 1}/{size}')
        self.assertEqual(chunk.args[3], (self.local / 'preview.mp4').read_bytes()[2:])
        receipt = self.receipt()
        receipt.update(status='uploading')
        (self.local / upload.RECEIPT).write_text(json.dumps(receipt))
        self.network.reset_mock()
        self.network.side_effect = [self.channel(), (404, {}, b'')]
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status()['youtubeUpload']['errorCode'], 'upload_session_expired_no_reinsert')
        self.assertFalse(self.receipt()['retryable'])
        self.assertEqual([call.args[0] for call in self.network.call_args_list], ['GET', 'PUT'])

    def test_no_legacy_upload_even_with_original_opt_in(self):
        self.finish_render()
        (self.local / upload.INTENT).unlink()
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status()['youtubeUpload']['status'], 'disabled')
        self.assertEqual(self.status()['youtubeUpload']['errorCode'], 'legacy_not_enrolled')
        self.network.assert_not_called()

    def test_no_upload_when_false_or_settings_mutate_after_snapshot(self):
        self.finish_render(dict(self.selection, autoUploadYoutube=False))
        (self.fixture.job / 'selection.json').write_text(json.dumps(self.selection))
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status()['youtubeUpload']['status'], 'disabled')
        self.network.assert_not_called()

    def test_missing_connection_then_connect_is_ready_without_rerender(self):
        (self.root / 'tokens.json').unlink()
        self.finish_render()
        self.assertEqual(self.status()['youtubeUpload']['status'], 'not_configured')
        self.assertEqual(self.tick(), [])
        self.save('tokens.json', self.tokens)
        self.network.side_effect = self.successful()
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status()['youtubeUpload']['status'], 'uploaded')
        self.assertEqual(self.fixture.calls, ['analyze', 'final'])

    def test_channel_mismatch_is_upload_only_failure(self):
        self.finish_render()
        self.network.side_effect = [(200, {}, b'{"items":[{"id":"wrong"}]}')]
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status()['status'], 'completed')
        self.assertEqual(self.status()['youtubeUpload']['errorCode'], 'channel_mismatch')
        self.assertEqual(self.network.call_count, 1)

    def test_review_delete_before_upload_and_racing_retention(self):
        self.finish_render()
        (self.review / '.deleted-job-1').write_bytes(b'deleted\n')
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status()['youtubeUpload']['errorCode'], 'output_deleted')
        self.network.assert_not_called()
        (self.review / '.deleted-job-1').unlink()
        (self.local / upload.RECEIPT).unlink()
        def delete_after_channel(*args):
            (self.local / 'preview.mp4').unlink()
            return self.channel()
        self.network.side_effect = delete_after_channel
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.network.call_count, 1)
        self.assertEqual(self.status()['youtubeUpload']['errorCode'], 'output_removed')

    def test_project_delete_during_channel_check_blocks_insert(self):
        from project_lifecycle import DELETE_REQUEST
        self.finish_render()
        def deleting(*args):
            (self.fixture.job / DELETE_REQUEST).write_text(json.dumps({'id': 'job-1', 'action': 'delete'}))
            return self.channel()
        self.network.side_effect = deleting
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.network.call_count, 1)
        self.assertNotEqual(self.receipt()['status'], 'uploaded')

    def test_handoff_review_copy_uploads_and_mutated_file_is_rejected(self):
        self.finish_render()
        bundle = self.review / 'job-1'
        bundle.mkdir()
        (bundle / 'review.json').write_bytes((self.local / 'preview.completion.json').read_bytes())
        (self.local / 'preview.mp4').rename(bundle / 'preview.mp4')
        self.network.side_effect = self.successful()
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status()['youtubeUpload']['status'], 'uploaded')
        (self.local / upload.RECEIPT).unlink()
        def change_after_channel(*args):
            (bundle / 'preview.mp4').write_bytes(b'changed after hash')
            return self.channel()
        self.network.reset_mock()
        self.network.side_effect = change_after_channel
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.network.call_count, 1)
        self.assertEqual(self.status()['youtubeUpload']['errorCode'], 'output_changed')

    def test_unsafe_location_and_nonprivate_receipt_fail_closed(self):
        self.finish_render()
        self.network.side_effect = [self.channel(), (200, {'location': 'https://evil.test/'}, b'')]
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status()['youtubeUpload']['errorCode'], 'invalid_upload_endpoint')
        self.assertEqual(self.network.call_count, 2)
        (self.local / upload.RECEIPT).unlink()
        self.network.reset_mock()
        self.network.side_effect = self.successful()[:-1] + [(200, {}, b'{"id":"abcdefghijk","status":{"privacyStatus":"public"}}')]
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status()['youtubeUpload']['errorCode'], 'unverified_upload_completion')
        self.assertEqual(self.status()['status'], 'completed')

    def test_multi_output_sequential_upload_status(self):
        selected = {key: value for key, value in self.selection.items() if key != 'candidateId'}
        selected['candidateIds'] = ['1', '3']
        self.finish_render(selected)
        self.network.side_effect = self.successful()
        self.assertEqual(self.tick(), [])
        states = [row['youtubeUpload']['status'] for row in self.status()['results']]
        self.assertEqual(states, ['uploaded', 'pending'])
        self.network.side_effect = self.successful()
        self.assertEqual(self.tick(), [])
        self.assertEqual([row['youtubeUpload']['status'] for row in self.status()['results']], ['uploaded', 'uploaded'])
        self.assertEqual(self.status()['youtubeUpload']['status'], 'uploaded')


class DirectFinalTests(unittest.TestCase):
    def setUp(self):
        self.fixture = queue_tests.PipelineQueueTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.assertEqual(self.fixture.run_queue(), [])
        self.selection = {'candidateId': '2', 'speed': 1.2, 'removeSilence': True,
                          'backgroundId': 'sky', 'musicId': 'none',
                          'design': {'title': 'Saved design', 'introEnabled': False, 'endingEnabled': False},
                          'candidateOverrides': [{'id': '2', 'captionsRevision': 3,
                              'captions': [{'start': 0, 'end': 3, 'text': 'Authoritative correction'}]}]}
        corrections = self.fixture.job / 'candidate-captions'
        corrections.mkdir()
        correction = dict(self.selection['candidateOverrides'][0])
        correction['candidateId'] = correction.pop('id')
        (corrections / '2.json').write_text(json.dumps(correction))

    def test_no_step04_render_then_explicit_direct_final_uses_saved_captions(self):
        self.assertEqual(self.fixture.run_queue(), [])
        self.assertEqual(self.fixture.calls, ['analyze'])
        (self.fixture.job / 'selection.json').write_text(json.dumps(self.selection))
        rendered, modes = [], []
        def render(manifest, output, **kwargs):
            rendered.append(copy.deepcopy(manifest))
            output.write_bytes(b'final renderer stand-in')
            persist_completion(output, manifest['title'])
        def runner(identity, mode, update):
            modes.append(mode)
            candidate_pipeline.execute(self.fixture.jobs / identity, mode)
            update()
        with patch('candidate_pipeline.render', side_effect=render):
            self.assertEqual(process_queue(self.fixture.queue, self.fixture.jobs, pipeline_runner=runner), [])
        self.assertEqual(modes, ['final'])
        self.assertEqual(rendered[0]['title'], 'Saved design')
        self.assertTrue(rendered[0]['removeSilence'])
        self.assertEqual(rendered[0]['speed'], 1.2)
        self.assertIn('Authoritative correction', Path(rendered[0]['clip']['subtitles']).read_text())
        self.assertFalse((self.fixture.jobs / 'job-1' / 'body-previews').exists())

    def test_direct_final_rejects_stale_or_omitted_corrected_captions(self):
        for change in ({'candidateOverrides': []}, {'candidateOverrides': [
                dict(self.selection['candidateOverrides'][0], captionsRevision=2)]}):
            with self.subTest(change=change):
                (self.fixture.job / 'selection.json').write_text(json.dumps(dict(self.selection, **change)))
                (self.fixture.job / 'status.json').write_text(json.dumps(
                    {'id': 'job-1', 'status': 'awaiting_selection'}))
                errors = self.fixture.run_queue()
                self.assertIn('Caption correction changed', errors[0])
                self.assertFalse((self.fixture.jobs / 'job-1' / 'selection.snapshot.json').exists())
        self.assertEqual(self.fixture.calls, ['analyze'])


if __name__ == '__main__':
    unittest.main()
