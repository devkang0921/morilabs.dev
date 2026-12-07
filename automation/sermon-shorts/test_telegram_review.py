"""Finite no-network review-contract tests; no Telegram/AI/download/final sends."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from automation_worker import Store
import review_preparation
import telegram_review as tr
import telegram_review_render as rr
import test_render_execution as render_tests


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


class FakeBot(tr.Bot):
    def __init__(self):
        super().__init__({'SERMON_AUTOMATION_TELEGRAM_TOKEN': '1:private-test-only',
                          'SERMON_AUTOMATION_TELEGRAM_CHAT_ID': '42'})
        self.calls, self.updates = [], []
        self.webhook, self.error = '', None

    def request(self, method, payload, video=None):
        self.calls.append((method, payload, video))
        if self.error == method:
            raise tr.TelegramError('transport')
        if method == 'getWebhookInfo':
            return {'url': self.webhook}
        if method == 'getUpdates':
            if self.error == 'conflict':
                raise tr.TelegramError(409)
            return self.updates
        if method == 'sendVideo':
            return {'message_id': 12, 'chat': {'id': 42}, 'from': {'id': 99, 'is_bot': True},
                    'video': {'file_unique_id': 'video-unique'}}
        return {'message_id': 13}


class ReviewContractTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.queue, self.jobs = self.root / 'queue', self.root / 'jobs'
        self.queue.mkdir()
        self.jobs.mkdir()
        state = self.root / 'state'
        state.mkdir()
        self.store = Store(state)
        self.addCleanup(self.store.close)
        self.item = {'projectId': 'b' * 32, 'id': 'a' * 32, 'preparationId': 'c' * 32,
                     'state': 'ready', 'title': '검토 제목'}
        self.key = self.item['projectId'] + ':' + self.item['preparationId']
        self.hash = 'd' * 64
        self.bridge_state = 'snapshot-ready'
        self.bridge_calls = []
        self.env = {'SERMON_TELEGRAM_REVIEW_ENABLED': '1',
                    'SERMON_TELEGRAM_REVIEW_CONSUMER_CONFIRMED': '1'}
        self.bot = FakeBot()
        self.now = 1000
        self.launched = []
        public = self.queue / self.item['id'] / 'telegram-review' / self.item['preparationId']
        snapshot = dict(tr.identity(self.item), version=1, reviewHash=self.hash,
                        selection={'candidateId': '1', 'musicId': 'none'})
        write(public / 'snapshot.json', snapshot)
        write(self.jobs / self.item['id'] / 'manifest.json', {'title': 'saved'})
        write(self.jobs / self.item['id'] / 'candidates.json', [])
        self.controller = tr.Controller(self.store, self.bridge, os.getuid(), os.getgid(), self.bot,
            env=self.env, queue=self.queue, jobs=self.jobs, clock=lambda: self.now,
            launcher=self.launch, is_active=lambda unit: True)

    def bridge(self, command, item=None, **fields):
        self.bridge_calls.append((command, fields))
        state = self.bridge_state
        if command != 'telegram-snapshot' and state == 'snapshot-ready':
            state = 'approved' if command == 'telegram-approve' else 'rejected'
        return dict(tr.identity(item), state=state, title=item['title'], reviewHash=self.hash)

    def launch(self, item, uid, gid):
        self.launched.append(item)
        return 'unique-review-unit'

    def row(self):
        return tr.load(self.store)['reviews'][self.key]

    def ready(self):
        tr.enqueue(self.store, self.item)
        self.assertEqual(self.controller.tick(), 'observed')
        row = self.row()
        self.assertEqual(row['state'], 'rendering')
        target = rr.folder(self.item, self.jobs)
        output = target / 'review.mp4'
        output.write_bytes(b'private-review-encoding')
        write(target / 'render-status.json', {'state': 'ready', 'reviewHash': self.hash,
              'bytes': output.stat().st_size, 'sha256': hashlib.sha256(output.read_bytes()).hexdigest()})
        self.controller.tick()
        return self.row()

    def callback(self, row, action='a'):
        return {'id': 'query-1', 'data': 'rv:' + action + ':' + row['token'],
                'from': {'id': 42, 'is_bot': False},
                'message': {'message_id': 12, 'date': 1000, 'chat': {'id': 42, 'type': 'private'},
                            'from': {'id': 99, 'is_bot': True},
                            'video': {'file_unique_id': 'video-unique'}}}

    def deliver(self, callback, update=10):
        self.bot.updates = [{'update_id': update, 'callback_query': callback}]
        return self.controller.tick()

    def test_mp4_then_approval_only_once_and_durable_offset(self):
        row = self.ready()
        self.assertEqual(row['state'], 'awaiting-approval')
        self.assertEqual(len(self.launched), 1)
        self.assertFalse((self.queue / self.item['id'] / 'selection.json').exists())
        self.assertFalse((self.jobs / self.item['id'] / 'selection.snapshot.json').exists())
        self.assertFalse(any('approve' in call[0] for call in self.bridge_calls))
        video = [call for call in self.bot.calls if call[0] == 'sendVideo'][0]
        buttons = [button for line in video[1]['reply_markup']['inline_keyboard'] for button in line]
        self.assertEqual([button['text'] for button in buttons], ['승인하고 제작', '배경음악 변경', '이 배경음악 제거하고 변경'])
        self.assertTrue(all(len(button['callback_data'].encode()) <= 64 for button in buttons))
        self.assertEqual(video[2].name, 'review.mp4')
        callback = self.callback(row)
        self.deliver(callback)
        self.assertEqual(self.row()['state'], 'approved')
        self.assertEqual(self.store.load(tr.CONSUMER, {})['offset'], 11)
        self.deliver(callback, update=11)
        self.controller.tick()  # Simulate durable replay of same update after restart.
        self.assertEqual(sum(call[0] == 'telegram-approve' for call in self.bridge_calls), 1)
        self.assertEqual(sum(call[0] == 'sendVideo' for call in self.bot.calls), 1)
        self.assertEqual(sum(call[0] == 'sendMessage' for call in self.bot.calls), 2)

    def test_final_completion_notice_is_retained_without_producing(self):
        row = self.ready()
        self.deliver(self.callback(row))
        public = self.queue / self.item['id']
        frozen = json.loads((rr.folder(self.item, self.jobs) / 'input.json').read_text())['snapshot']['selection']
        write(public / 'selection.json', frozen)
        write(public / 'status.json', {'status': 'completed', 'youtubeUpload': {'status': 'disabled'}})
        self.controller.tick()
        self.controller.tick()
        self.assertEqual(sum(call[0] == 'sendMessage' for call in self.bot.calls), 3)
        self.assertEqual(sum(call[0] == 'telegram-approve' for call in self.bridge_calls), 1)
        self.assertEqual(len(self.launched), 1)

    def test_final_failure_and_private_upload_outcomes_each_notify_once(self):
        snapshot_path = self.queue / self.item['id'] / 'telegram-review' / self.item['preparationId'] / 'snapshot.json'
        snapshot = json.loads(snapshot_path.read_text())
        snapshot['selection']['autoUploadYoutube'] = True
        write(snapshot_path, snapshot)
        row = self.ready()
        self.deliver(self.callback(row))
        public = self.queue / self.item['id']
        write(public / 'selection.json', snapshot['selection'])
        write(public / 'status.json', {'status': 'completed', 'youtubeUpload': {'status': 'pending'}})
        self.controller.tick()
        write(public / 'status.json', {'status': 'completed', 'youtubeUpload': {'status': 'uploaded'}})
        self.controller.tick()
        self.controller.tick()
        self.assertEqual(sum(call[0] == 'sendMessage' for call in self.bot.calls), 4)
        ledger = tr.load(self.store)
        ledger['reviews'][self.key].pop('finalNotification')
        self.store.save(tr.RECEIPTS, ledger)
        write(public / 'status.json', {'status': 'failed'})
        self.controller.tick()
        self.controller.tick()
        self.assertTrue(self.row()['finalFailed'])
        self.assertEqual(sum(call[0] == 'sendMessage' for call in self.bot.calls), 5)

    def test_chat_ack_precedes_bridge_and_stale_reply_is_durable(self):
        row = self.ready()
        actual = self.bridge

        def checked(command, item=None, **fields):
            messages = [p['text'] for m, p, _ in self.bot.calls if m == 'sendMessage']
            self.assertTrue(any('요청을 받았습니다' in text for text in messages))
            return actual(command, item, **fields)

        self.controller.bridge = checked
        self.bridge_state = 'stale'
        callback = self.callback(row)
        self.deliver(callback)
        messages = [p['text'] for m, p, _ in self.bot.calls if m == 'sendMessage']
        self.assertEqual(len(messages), 2)
        self.assertIn('유효하지 않거나 만료', messages[-1])
        self.deliver(callback, update=11)
        self.assertEqual(sum(m == 'sendMessage' for m, _, _ in self.bot.calls), 2)
        self.assertFalse(any(c[0] == 'telegram-approve' for c in self.bridge_calls))

        callback['from']['id'] = 999
        callback['id'] = 'unauthorized'
        self.deliver(callback, update=12)
        self.assertEqual(sum(m == 'sendMessage' for m, _, _ in self.bot.calls), 2)

    def test_reject_never_calls_approve(self):
        row = self.ready()
        self.deliver(self.callback(row, 'r'))
        self.assertEqual(self.row()['state'], 'rejected')
        self.assertFalse(any(call[0] == 'telegram-approve' for call in self.bridge_calls))

    def test_invalid_forged_and_out_of_context_callbacks_are_rejected(self):
        row = self.ready()
        original = self.callback(row)
        variants = [None, '', 'rv:a:' + 'z' * 32, 'rv:a:../../secret']
        callbacks = [dict(original, data=data) for data in variants]
        callbacks += [dict(original, message=None), dict(original, **{'from': None})]
        for group, field, value in [('from', 'id', 43), ('from', 'is_bot', True),
                                    ('message', 'message_id', 13), ('message', 'date', 0),
                                    ('message', 'date', '1000')]:
            changed = copy.deepcopy(original)
            changed[group][field] = value
            callbacks.append(changed)
        for field, value in [('chat', {'id': -42, 'type': 'group'}),
                             ('video', {'file_unique_id': 'other'}),
                             ('from', {'id': 100, 'is_bot': True})]:
            changed = copy.deepcopy(original)
            changed['message'][field] = value
            callbacks.append(changed)
        for index, callback in enumerate(callbacks):
            with self.subTest(index=index):
                self.deliver(callback, update=index + 1)
                self.assertEqual(self.row()['state'], 'awaiting-approval')
        self.assertFalse(any(call[0] == 'telegram-approve' for call in self.bridge_calls))

    def test_expired_and_edited_or_deleted_project_fail_closed(self):
        row = self.ready()
        self.hash = 'e' * 64
        self.deliver(self.callback(row))
        self.assertEqual(self.row()['state'], 'stale')
        self.assertFalse(any(call[0] == 'telegram-approve' for call in self.bridge_calls))

    def test_expiry_prevents_publication(self):
        row = self.ready()
        self.now = row['expiresAt']
        self.deliver(self.callback(row))
        self.assertEqual(self.row()['state'], 'expired')
        self.assertFalse(any(call[0] == 'telegram-approve' for call in self.bridge_calls))

    def test_ambiguous_send_is_terminal_and_never_retried(self):
        self.bot.error = 'sendVideo'
        self.ready()
        self.assertEqual(self.row()['state'], 'delivery-unknown')
        self.bot.error = None
        self.controller.tick()
        self.assertEqual(sum(call[0] == 'sendVideo' for call in self.bot.calls), 1)

    def test_crash_after_send_writeahead_and_confirmation_not_retried(self):
        self.ready()
        ledger = tr.load(self.store)
        ledger['reviews'][self.key]['state'] = 'sending'
        self.store.save(tr.RECEIPTS, ledger)
        self.controller.tick()
        self.assertEqual(self.row()['state'], 'delivery-unknown')
        self.assertEqual(sum(call[0] == 'sendVideo' for call in self.bot.calls), 1)

    def test_approval_intent_recovers_with_idempotent_php_command(self):
        self.ready()
        ledger = tr.load(self.store)
        ledger['reviews'][self.key]['state'] = 'approving'
        self.store.save(tr.RECEIPTS, ledger)
        self.controller.tick()
        self.assertEqual(self.row()['state'], 'approved')
        self.assertEqual(sum(call[0] == 'sendMessage' for call in self.bot.calls), 1)

    def test_webhook_consumer_conflict_and_missing_attestation_do_not_poll_or_send(self):
        self.env.pop('SERMON_TELEGRAM_REVIEW_CONSUMER_CONFIRMED')
        self.assertEqual(self.controller.tick(), 'consumer_not_confirmed')
        self.assertEqual(self.bot.calls, [])
        self.env['SERMON_TELEGRAM_REVIEW_CONSUMER_CONFIRMED'] = '1'
        self.bot.webhook = 'https://existing-consumer.invalid/hook'
        self.assertEqual(self.controller.tick(), 'consumer_conflict')
        self.assertEqual([call[0] for call in self.bot.calls], ['getWebhookInfo'])
        self.bot.webhook = ''
        self.controller.tick()
        self.assertEqual(len(self.bot.calls), 1)  # Conflict latch survives restart.

    def test_409_conflict_is_latched_and_single_local_consumer_lock(self):
        self.bot.error = 'conflict'
        self.assertEqual(self.controller.tick(), 'consumer_conflict')
        self.assertEqual(self.store.load(tr.CONSUMER, {})['conflict'], 'another_consumer')
        with self.store.lock(tr.LOCK):
            self.assertEqual(self.controller.tick(), 'busy')

    def test_legacy_ready_requires_explicit_single_project_enqueue(self):
        ledger = {'version': 1, 'receipts': {}}
        with patch.dict(os.environ, self.env):
            review_preparation.notify_receipt(self.store, ledger, self.item, None,
                                               review_preparation.datetime.now(review_preparation.timezone.utc))
        self.assertEqual(tr.load(self.store)['reviews'], {})
        tr.enqueue(self.store, self.item, explicit=True)
        self.assertTrue(self.row()['explicit'])
        tr.enqueue(self.store, self.item, explicit=True)
        self.assertEqual(len(tr.load(self.store)['reviews']), 1)

    def test_new_ready_enqueues_without_network_and_never_rerenders_same_preparation(self):
        ledger = {'version': 1, 'receipts': {}}
        with patch.dict(os.environ, self.env):
            review_preparation.notify_receipt(self.store, ledger, self.item, None,
                review_preparation.datetime.now(review_preparation.timezone.utc), newly_ready=True)
        self.assertEqual(self.row()['state'], 'queued')
        self.assertEqual(self.bot.calls, [])
        self.ready()
        self.controller.tick()
        self.assertEqual(len(self.launched), 1)

    def test_review_observer_does_not_wait_on_global_automation_lock(self):
        with self.store.lock('.lock'):
            self.assertTrue(tr.enqueue(self.store, self.item))
            self.assertEqual(self.controller.tick(), 'observed')
        self.assertEqual(self.row()['state'], 'rendering')

    def test_group_approval_requires_explicit_ids(self):
        env = {'SERMON_AUTOMATION_TELEGRAM_TOKEN': 'unused',
               'SERMON_AUTOMATION_TELEGRAM_CHAT_ID': '-42'}
        with self.assertRaisesRegex(ValueError, 'explicit_approvers'):
            tr.Bot(env)
        bot = tr.Bot(dict(env, SERMON_TELEGRAM_REVIEW_APPROVER_IDS='7,8'))
        row = self.ready()
        callback = self.callback(row)
        callback['message']['chat'] = {'id': -42, 'type': 'supergroup'}
        callback['from']['id'] = 7
        row['chatId'] = '-42'
        self.assertTrue(bot.authorized(callback, row))
        callback['from']['id'] = 42
        self.assertFalse(bot.authorized(callback, row))

    def test_snapshot_is_immutable_and_nonidentical_site_payload_rejected(self):
        tr.enqueue(self.store, self.item)
        self.controller.tick()
        item = dict(self.item, reviewHash=self.hash)
        original = (rr.folder(item, self.jobs) / 'input.json').read_bytes()
        write(self.jobs / item['id'] / 'manifest.json', {'title': 'edited'})
        with self.assertRaisesRegex(ValueError, 'input_changed'):
            rr.stage(item, os.getuid(), os.getgid(), self.queue, self.jobs)
        self.assertEqual((rr.folder(item, self.jobs) / 'input.json').read_bytes(), original)
        snapshot = self.queue / item['id'] / 'telegram-review' / item['preparationId'] / 'snapshot.json'
        snapshot.unlink()
        snapshot.symlink_to(self.jobs / item['id'] / 'manifest.json')
        with self.assertRaises(OSError):
            rr.read_snapshot(item, self.queue)

    def test_deleted_project_callback_and_edited_message_are_rejected(self):
        row = self.ready()
        callback = self.callback(row)
        callback['message']['edit_date'] = 1001
        self.deliver(callback)
        self.assertEqual(self.row()['state'], 'awaiting-approval')
        self.bridge_state = 'stale'
        self.deliver(self.callback(row), update=11)
        self.assertEqual(self.row()['state'], 'stale')
        self.assertFalse(any(call[0] == 'telegram-approve' for call in self.bridge_calls))

    def test_crash_before_confirmation_recovers_once(self):
        self.ready()
        ledger = tr.load(self.store)
        ledger['reviews'][self.key]['state'] = 'approved'
        self.store.save(tr.RECEIPTS, ledger)
        self.controller.tick()
        self.controller.tick()
        self.assertEqual(sum(call[0] == 'sendMessage' for call in self.bot.calls), 1)

    def test_native_caption_side_input_is_frozen_and_path_traversal_is_rejected(self):
        job = self.jobs / self.item['id']
        captions = job / 'candidate-1.srt'
        captions.write_text('1\n00:00:00,000 --> 00:00:01,000\nsaved caption\n')
        write(job / 'candidates.json', [{'id': '1', 'subtitles': str(captions)}])
        item = dict(self.item, reviewHash=self.hash)
        target = rr.stage(item, os.getuid(), os.getgid(), self.queue, self.jobs)
        self.assertEqual(json.loads((target / 'input.json').read_text())['subtitles'], captions.read_text())
        captions.write_text('edited after snapshot')
        self.assertIn('saved caption', json.loads((target / 'input.json').read_text())['subtitles'])
        write(job / 'candidates.json', [{'id': '1', 'subtitles': str(job / '..' / 'outside.srt')}])
        with self.assertRaises(ValueError):
            rr.stage(item, os.getuid(), os.getgid(), self.queue, self.jobs)

    def test_unique_resource_bounded_unit_never_kills_shared_unit(self):
        calls = []
        row = dict(self.item, token='x' * 32)
        rr.launch(row, 123, 456, runner=lambda command, **kwargs: calls.append(command))
        command = calls[0]
        self.assertIn('--collect', command)
        self.assertIn('CPUQuota=150%', command)
        self.assertIn('MemoryMax=3G', command)
        self.assertIn('PrivateNetwork=yes', command)
        self.assertIn('ProtectHome=read-only', command)
        self.assertIn('ReadWritePaths=' + str(rr.JOBS / self.item['id'])
                      + ' /home/ubuntu/.sermon-shorts-render.lock', command)
        self.assertIn('RuntimeMaxSec=1200', command)
        self.assertNotIn('kill', command)
        self.assertIn(self.item['preparationId'], next(value for value in command if value.startswith('--unit=')))


class VideoTransportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.video = self.root / 'review.mp4'
        self.video.write_bytes(b'fixture-mp4-binary-payload')
        self.bot = tr.Bot({'SERMON_AUTOMATION_TELEGRAM_TOKEN': 'private-fixture-token',
                           'SERMON_AUTOMATION_TELEGRAM_CHAT_ID': '42'})
        self.connection = Mock()
        self.connection.getresponse.return_value.status = 200
        self.connection.getresponse.return_value.read.return_value = json.dumps({
            'ok': True, 'result': {'message_id': 1}}).encode()
        transport = patch('telegram_review.http.client.HTTPSConnection', return_value=self.connection)
        transport.start()
        self.addCleanup(transport.stop)

    def test_send_video_is_real_multipart_binary_not_a_link(self):
        result = self.bot.request('sendVideo', {'chat_id': '42', 'supports_streaming': True,
            'reply_markup': {'inline_keyboard': []}}, video=self.video)
        self.assertEqual(result['message_id'], 1)
        body = self.connection.request.call_args.kwargs['body']
        self.assertIn(self.video.read_bytes(), body)
        self.assertIn(b'Content-Type: video/mp4', body)
        self.assertIn(b'name="video"; filename="project-review.mp4"', body)
        self.assertIn(b'name="supports_streaming"\r\n\r\ntrue\r\n', body)
        self.assertIn(b'name="reply_markup"', body)

    def test_missing_symlinked_and_oversized_video_never_sends(self):
        self.video.unlink()
        with self.assertRaises(tr.TelegramError):
            self.bot.request('sendVideo', {'chat_id': '42'}, video=self.video)
        target = self.root / 'other.mp4'
        target.write_bytes(b'not-a-reviewed-file')
        self.video.symlink_to(target)
        with self.assertRaises(tr.TelegramError):
            self.bot.request('sendVideo', {'chat_id': '42'}, video=self.video)
        self.video.unlink()
        with self.video.open('wb') as handle:
            handle.truncate(rr.MAX_BYTES)
        with self.assertRaises(ValueError):
            self.bot.request('sendVideo', {'chat_id': '42'}, video=self.video)
        self.connection.request.assert_not_called()

    def test_transport_errors_do_not_disclose_tokens_or_hijack_webhooks(self):
        self.connection.request.side_effect = OSError('private-fixture-token in unsafe upstream URL')
        with self.assertRaises(tr.TelegramError) as error:
            self.bot.request('getUpdates', {})
        self.assertEqual(str(error.exception), 'telegram_transport')
        with self.assertRaisesRegex(ValueError, 'invalid_telegram_method'):
            self.bot.request('deleteWebhook', {})


class FrozenStoryboardTests(unittest.TestCase):
    def test_private_and_final_use_identical_saved_design_captions_speed_and_music(self):
        from candidate_pipeline import final_manifest
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            job = Path(temporary)
            review = job / 'private'
            review.mkdir()
            candidates = [{'id': '1', 'startSeconds': 10, 'durationSeconds': 30}]
            design = {'title': '저장한 제목', 'endingTexts': ['첫 마무리', '두 번째 마무리'],
                      'endingTitles': ['제목 하나', '제목 둘'], 'introEnabled': True,
                      'introDurationSeconds': 3.2, 'endingDurations': [2.7, 4.1],
                      'introFontId': 'nanum-myeongjo', 'fontId': 'nanum-gothic',
                      'bodyTitleFontSize': 90, 'bodyCaptionFontSize': 70,
                      'storyboardOrder': ['intro', 'body', 'ending-1', 'ending-0']}
            selection = {'candidateId': '1', 'speed': 1.2, 'removeSilence': False,
                         'backgroundId': 'sky', 'musicId': 'cc0-test',
                         'musicStartSeconds': 5, 'musicVolume': 0.15,
                         'autoUploadYoutube': False, 'design': design,
                         'candidateOverrides': [{'id': '1', 'captionsRevision': 2,
                           'captions': [{'start': 0, 'end': 2, 'text': '교정한 자막'}]}]}
            manifest = {'title': '이전 제목', 'endingTexts': ['이전 마무리'],
                        'clip': {'source': '/retained/native/source.mp4'}}
            with patch('music_catalog._CACHE', {'cc0-test': {'label': 'Test'}}):
                with patch('candidate_pipeline.final_preview', side_effect=AssertionError('mutable side input')):
                    private = final_manifest(job, manifest, candidates, selection, review_dir=review)
                final = final_manifest(job, manifest, candidates, selection)
            private_srt = Path(private['clip'].pop('subtitles')).read_text()
            final_srt = Path(final['clip'].pop('subtitles')).read_text()
            self.assertEqual(private, final)
            self.assertEqual(private_srt, final_srt)
            self.assertIn('교정한 자막', private_srt)
            self.assertEqual(private['storyboardOrder'], design['storyboardOrder'])
            self.assertEqual((private['speed'], private['musicStartSeconds'], private['musicVolume']), (1.2, 5, 0.15))
            self.assertEqual(private['bodyCaptionFontSize'], 70)


class ReviewRenderProfileTests(unittest.TestCase):
    setUp = render_tests.RenderExecutionTests.setUp
    encoder = render_tests.RenderExecutionTests.encoder

    def test_review_profile_retains_timing_and_never_final_completion(self):
        from render import render
        info = copy.deepcopy(self.info)
        info['streams'][0].update(width=1080, height=1920)
        with patch('render.probe', return_value=info), \
                patch('render.subprocess.run', side_effect=self.encoder), \
                patch('render.korean_font', return_value=self.source), \
                patch('render.Path.home', return_value=self.root), \
                patch('render.persist_completion', side_effect=AssertionError('final receipt forbidden')):
            metrics = render(self.job, self.output, review=True)
        self.assertEqual(metrics['renderPurpose'], 'telegram-review')
        self.assertIsNone(metrics['completedAt'])
        self.assertEqual(metrics['durationSeconds'], 31)
        self.assertNotIn('scale=720:1280', self.command[self.command.index('-filter_complex') + 1])
        self.assertFalse(self.output.with_suffix('.completion.json').exists())
        self.assertTrue(self.output.exists())


if __name__ == '__main__':
    unittest.main()
