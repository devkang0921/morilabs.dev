import copy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import automation_discovery as discovery
import automation_worker as automation
from automation_pipeline import PipelineFailure, identities, review_url

HERE = Path(__file__).parent
CHANNEL = 'UC' + 'a' * 22
OLD, NEW, OUTPUT = 'oldvideo001', 'newvideo001', 'output00001'
READY = dict(oauth=True, telegram=True, pipeline=True, discovery=True, storage=True, ready=True)


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False))


def metadata(identity=NEW, **changes):
    return dict({'id': identity, 'channel_id': CHANNEL, 'duration': 1800,
                 'width': 1920, 'height': 1080, 'live_status': 'not_live',
                 'availability': 'public', 'title': '주일 말씀'}, **changes)


class ConfigTests(unittest.TestCase):
    def test_default_disabled_and_strict_fields(self):
        config = copy.deepcopy(automation.DEFAULT_CONFIG)
        self.assertFalse(automation.validate_config(config)['enabled'])
        for key, value in [('version', True), ('enabled', 1), ('pollIntervalMinutes', 0),
                           ('pollIntervalMinutes', 61), ('pollIntervalMinutes', 1.5),
                           ('daysOfWeek', []), ('daysOfWeek', [0, 0]), ('daysOfWeek', [True]),
                           ('daysOfWeek', [7]), ('unexpected', 'value')]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                automation.validate_config(dict(config, **{key: value}))
        for key, value in [('speed', 1.05), ('speed', True), ('speed', float('nan')),
                           ('musicVolume', 1.1), ('musicVolume', False), ('musicStartSeconds', -1),
                           ('musicStartSeconds', 3601), ('backgroundId', '../sky'),
                           ('musicId', '../secret'), ('introEnabled', 'true'),
                           ('endingEnabled', None), ('removeSilence', 0), ('unexpected', True)]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                automation.validate_config(dict(config, settings=dict(config['settings'], **{key: value})))
        for days in ([0], list(range(7))):
            self.assertEqual(automation.validate_config(dict(config, daysOfWeek=days))['daysOfWeek'], days)

    def test_authenticated_review_url(self):
        self.assertEqual(review_url('https://church.example', 'auto-123-analysis'),
                         'https://church.example/DKEngine/shorts-review.php?action=video&id=auto-123-analysis')
        for origin in ('http://church.example', 'https://user:password@church.example',
                       'https://church.example/untrusted', 'https://church.example?secret=1'):
            with self.assertRaises(ValueError):
                review_url(origin, 'job')


class DiscoveryTests(unittest.TestCase):
    def test_feed_channel_and_duplicates(self):
        entry = f'<entry><yt:videoId>{NEW}</yt:videoId><yt:channelId>{CHANNEL}</yt:channelId>' \
                '<title>말씀</title><published>2026-06-28T01:00:00Z</published></entry>'
        xml = (f'<feed xmlns="http://www.w3.org/2005/Atom" '
               f'xmlns:yt="http://www.youtube.com/xml/schemas/2015"><yt:channelId>{CHANNEL}</yt:channelId>'
               + entry * 2 + '</feed>').encode()
        self.assertEqual(len(discovery.parse_feed(xml, CHANNEL)), 1)
        with self.assertRaises(ValueError):
            discovery.parse_feed(xml, 'UC' + 'b' * 22)
        with self.assertRaises(ValueError):
            discovery.parse_feed(xml.replace(b'2026-06-28T01:00:00Z', b'bad'), CHANNEL)
        with self.assertRaises(ValueError):
            discovery.parse_feed(b'x' * (1024 * 1024 + 1), CHANNEL)

    def test_eligibility_guards_normal_missing_invalid_shorts_live_generated(self):
        self.assertIsNone(discovery.eligibility(metadata(), CHANNEL))
        self.assertIsNone(discovery.eligibility(metadata(live_status='was_live'), CHANNEL))
        cases = [dict(channel_id='UC' + 'b' * 22), dict(duration=180), dict(duration=None),
                 dict(duration=True), dict(duration=float('inf')), dict(width=None), dict(height=1920),
                 dict(live_status=None), dict(live_status='is_upcoming'), dict(is_live=True),
                 dict(availability='private'), dict(title='Message #Shorts'),
                 dict(title='[sermon-automation] generated'), dict(webpage_url='https://youtube.com/shorts/' + NEW)]
        for changes in cases:
            with self.subTest(changes=changes):
                self.assertIsNotNone(discovery.eligibility(metadata(**changes), CHANNEL))
        self.assertEqual(discovery.eligibility(metadata(), CHANNEL, [NEW]), 'generated_video')

    def test_owner_metadata_normal_missing_invalid(self):
        value = {'items': [{'id': NEW, 'snippet': {'channelId': CHANNEL, 'title': '설교',
                 'liveBroadcastContent': 'none'}, 'contentDetails': {'duration': 'PT24M49S'},
                 'status': {'privacyStatus': 'public'},
                 'fileDetails': {'videoStreams': [{'widthPixels': 1920, 'heightPixels': 1080}]}}]}
        result = discovery.metadata_from_api(value, NEW)
        self.assertEqual(result['duration'], 1489)
        self.assertIsNone(discovery.eligibility(result, CHANNEL))
        del value['items'][0]['fileDetails']
        self.assertEqual(discovery.eligibility(discovery.metadata_from_api(value, NEW), CHANNEL),
                         'unverified_dimensions')
        for invalid in ({}, {'items': []}, {'items': [{'id': OLD}]}):
            with self.assertRaises(ValueError):
                discovery.metadata_from_api(invalid, NEW)
        with self.assertRaises(ValueError):
            discovery.inspect_video('../../secret')


class WorkerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = copy.deepcopy(automation.DEFAULT_CONFIG)
        write(self.root / 'config.json', self.config)
        self.store = automation.Store(self.root)
        self.addCleanup(self.store.close)
        self.now = datetime(2026, 6, 28, 1, 0, tzinfo=timezone.utc)
        self.feed = [{'sourceVideoId': OLD, 'title': '기존 말씀',
                      'publishedAt': automation.iso(self.now - timedelta(days=1))}]
        self.discovery = Mock(side_effect=lambda _: copy.deepcopy(self.feed))
        self.metadata = Mock(side_effect=lambda identity: metadata(identity))
        self.notify = Mock(return_value={'status': 'sent', 'messageId': 123})
        self.pipeline = Mock()
        self.pipeline.step.return_value = {'stage': 'download'}
        self.ready = Mock(return_value=READY)
        self.worker = self.make_worker()

    def make_worker(self):
        return automation.Worker(self.store, self.pipeline, CHANNEL, 'https://church.example',
                                 ready=self.ready, discovery=self.discovery, metadata=self.metadata,
                                 notify=self.notify, clock=lambda: self.now)

    def save_config(self, **changes):
        self.config.update(changes)
        write(self.root / 'config.json', self.config)

    def enable(self):
        self.save_config(enabled=True)
        self.assertEqual(self.worker.tick()['status'], 'idle')

    def enqueue(self, identity=NEW):
        self.now += timedelta(minutes=11)
        self.feed.append({'sourceVideoId': identity, 'title': '새 말씀',
                          'publishedAt': automation.iso(self.now - timedelta(minutes=1))})
        return self.worker.tick()

    def ledger(self):
        return json.loads((self.root / 'ledger.json').read_text())

    def test_disabled_and_missing_dependencies_never_network_or_pipeline(self):
        self.assertEqual(self.worker.tick()['status'], 'disabled')
        self.discovery.assert_not_called()
        self.save_config(enabled=True)
        self.ready.return_value = dict(READY, oauth=False, ready=False)
        result = self.worker.tick()
        self.assertEqual(result['status'], 'not_ready')
        self.discovery.assert_not_called()
        self.pipeline.step.assert_not_called()
        self.notify.assert_not_called()

    def test_missing_invalid_symlink_config_and_duplicate_keys_fail_closed(self):
        path = self.root / 'config.json'
        path.unlink()
        self.assertEqual(self.worker.tick()['status'], 'not_ready')
        path.write_text('{"enabled":true,"enabled":false}')
        self.assertEqual(self.worker.tick()['error'], 'config_missing_or_invalid')
        path.unlink()
        (self.root / 'other.json').write_text('{}')
        path.symlink_to(self.root / 'other.json')
        self.assertEqual(self.worker.tick()['status'], 'not_ready')
        self.pipeline.step.assert_not_called()

    def test_first_enable_baseline_no_backfill_even_late_feed_entry(self):
        self.enable()
        self.assertEqual(self.ledger()['records'][OLD]['status'], 'baseline')
        self.pipeline.step.assert_not_called()
        self.metadata.assert_not_called()
        self.now += timedelta(minutes=11)
        self.feed.append({'sourceVideoId': NEW, 'title': '뒤늦게 발견한 과거 영상',
                          'publishedAt': automation.iso(self.now - timedelta(days=2))})
        self.worker.tick()
        self.assertEqual(self.ledger()['records'][NEW]['status'], 'baseline')
        self.pipeline.step.assert_not_called()

    def test_discovery_interval_new_video_and_immutable_settings(self):
        self.enable()
        self.worker.tick()
        self.assertEqual(self.discovery.call_count, 1)
        self.assertEqual(self.enqueue()['stage'], 'download')
        record = self.ledger()['records'][NEW]
        self.assertEqual(record['status'], 'running')
        self.assertEqual(record['settings']['speed'], 1)
        self.config['settings']['speed'] = 1.8
        self.save_config()
        self.worker.tick()
        self.assertEqual(self.pipeline.step.call_args.args[0]['settings']['speed'], 1)
        self.assertEqual(self.notify.call_count, 1)
        self.assertIn('새 설교 영상 감지', self.notify.call_args.args[0])
        self.pipeline.step.return_value = {'stage': 'analysis', 'analysisCompleted': True}
        self.worker.tick()
        self.assertEqual(self.notify.call_count, 2)
        self.assertIn('AI 분석 완료', self.notify.call_args.args[0])
        self.assertIn('analysisCompletedAt', self.ledger()['records'][NEW])
        self.worker = self.make_worker()
        self.worker.tick()
        self.assertEqual(self.notify.call_count, 2)

    def test_restart_same_source_dedup_and_single_completion(self):
        self.enable()
        self.enqueue()
        self.worker = self.make_worker()
        self.pipeline.step.return_value = {'stage': 'completed', 'youtubeVideoId': OUTPUT,
                                          'reviewOutputId': identities(NEW)['jobId'],
                                          'analysisCompleted': True}
        result = self.worker.tick()
        self.assertEqual(result['status'], 'completed')
        history = json.loads((self.root / 'history.json').read_text())
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]['youtubeVideoId'], OUTPUT)
        self.assertIn('/DKEngine/shorts-review.php?action=video&id=', history[0]['reviewUrl'])
        self.now += timedelta(minutes=11)
        self.worker.tick()
        self.assertEqual(self.pipeline.step.call_count, 2)
        self.assertEqual(self.notify.call_count, 3)
        self.assertIn('비공개 업로드 완료', self.notify.call_args.args[0])
        self.assertIn(OUTPUT, self.notify.call_args.args[0])

    def test_render_is_not_uploaded_completion(self):
        self.enable()
        self.pipeline.step.return_value = {'stage': 'render', 'analysisCompleted': True}
        self.assertEqual(self.enqueue()['status'], 'running')
        self.assertEqual(json.loads((self.root / 'history.json').read_text()), [])
        self.assertEqual(self.notify.call_count, 2)
        self.pipeline.step.return_value = {'stage': 'completed', 'youtubeVideoId': 'invalid'}
        self.assertEqual(self.worker.tick()['status'], 'failed')
        self.assertEqual(json.loads((self.root / 'history.json').read_text()), [])

    def test_failure_safe_no_provider_secret_or_blind_retry(self):
        self.enable()
        self.pipeline.step.side_effect = ValueError('API_KEY=never-log-this')
        result = self.enqueue()
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['error'], 'pipeline_failed')
        self.worker = self.make_worker()
        self.now += timedelta(minutes=11)
        self.worker.tick()
        self.assertEqual(self.pipeline.step.call_count, 1)
        self.assertEqual(self.notify.call_count, 2)  # Discovery + failure, no false analysis success.
        self.assertNotIn('analysisCompletedAt', self.ledger()['records'][NEW])
        self.assertNotIn('AI 분석 완료', self.notify.call_args.args[0])
        for path in self.root.glob('*.json'):
            self.assertNotIn('never-log-this', path.read_text())
        self.assertNotIn('never-log-this', str(self.notify.call_args_list))

    def test_pause_drain_no_delete_no_restart_charge(self):
        self.enable()
        self.enqueue()
        self.save_config(enabled=False)
        self.assertEqual(self.worker.tick()['status'], 'disabled')
        self.assertEqual(self.pipeline.step.call_count, 1)
        self.assertEqual(self.ledger()['records'][NEW]['status'], 'running')
        self.save_config(enabled=True)
        self.worker = self.make_worker()
        self.worker.tick()
        self.assertEqual(self.pipeline.step.call_count, 2)
        self.assertEqual(self.notify.call_count, 1)

    def test_manual_queue_busy_does_not_fail_or_retry_start_notification(self):
        self.enable()
        self.pipeline.step.side_effect = BlockingIOError()
        self.assertEqual(self.enqueue()['error'], 'manual_queue_busy')
        self.assertEqual(self.worker.tick()['status'], 'running')
        self.assertEqual(self.notify.call_count, 1)

    def test_discovery_retry_and_analysis_have_independent_receipts(self):
        self.enable()
        self.enqueue()
        data = self.ledger()
        data['records'][NEW]['notifications'] = {'start': {
            'status': 'retry', 'attempts': 1,
            'retryAt': (self.now - timedelta(minutes=1)).isoformat()}}
        (self.root / 'ledger.json').write_text(json.dumps(data))
        self.worker = self.make_worker()
        self.worker.tick()
        self.assertEqual(self.notify.call_count, 2)  # Initial + explicit retry.
        self.pipeline.step.return_value = {'stage': 'analysis', 'analysisCompleted': True}
        self.worker.tick()
        self.assertEqual(self.notify.call_count, 3)  # Independent analysis notice.
        self.worker = self.make_worker()
        self.worker.tick()
        self.assertEqual(self.notify.call_count, 3)  # Independent analysis notice.

    def test_legacy_delivered_initial_receipt_is_not_reissued_after_analysis(self):
        self.enable()
        self.enqueue()
        data = self.ledger()
        data['records'][NEW]['notifications'] = {'start': {'status': 'sent', 'messageId': 42}}
        (self.root / 'ledger.json').write_text(json.dumps(data))
        self.worker = self.make_worker()
        self.pipeline.step.return_value = {'stage': 'analysis', 'analysisCompleted': True}
        self.worker.tick()
        self.assertEqual(self.notify.call_count, 2)
        self.assertIn('AI 분석 완료', self.notify.call_args.args[0])
        self.worker.tick()
        self.assertEqual(self.notify.call_count, 2)
        self.assertIn('analysisCompletedAt', self.ledger()['records'][NEW])

    def test_channel_change_fails_closed(self):
        self.enable()
        self.worker.channel = 'UC' + 'b' * 22
        self.assertEqual(self.worker.tick()['error'], 'ledger_or_channel_mismatch')
        self.pipeline.step.assert_not_called()

    def test_sunday_filter_uses_source_date_korea_not_current_day(self):
        self.save_config(daysOfWeek=[0])
        self.enable()
        self.now += timedelta(days=1)
        self.assertEqual(self.enqueue()['status'], 'idle')
        self.assertEqual(self.ledger()['records'][NEW]['reason'], 'publication_day')
        self.pipeline.step.assert_not_called()

    def test_live_is_deferred_then_ended_can_be_processed(self):
        self.enable()
        self.metadata.return_value = metadata(is_live=True, live_status='is_live')
        self.metadata.side_effect = None
        self.enqueue()
        self.assertEqual(self.ledger()['records'][NEW]['status'], 'deferred')
        self.pipeline.step.assert_not_called()
        self.metadata.return_value = metadata(live_status='was_live')
        self.now += timedelta(minutes=11)
        self.assertEqual(self.worker.tick()['status'], 'running')

    def test_history_only_latest_fifty_oldest_first_permanent_ledger_and_files(self):
        self.enable()
        ledger = self.ledger()
        for i in range(55):
            identity = f'video{i:06d}'
            completed = automation.iso(self.now + timedelta(minutes=i))
            ledger['records'][identity] = dict(id=identities(identity)['jobId'], sourceVideoId=identity,
                title='완료', status='completed', startedAt=completed, completedAt=completed,
                youtubeVideoId=OUTPUT, reviewUrl='https://church.example/review', youtubeUrl='https://youtube.com')
        write(self.root / 'ledger.json', ledger)
        (self.root / 'source').write_bytes(b'never delete source')
        (self.root / 'preview.mp4').write_bytes(b'never delete output')
        self.worker.tick()
        history = json.loads((self.root / 'history.json').read_text())
        self.assertIsInstance(history, list)
        self.assertEqual(len(history), 50)
        self.assertEqual(history[0]['sourceVideoId'], 'video000005')
        self.assertEqual(history[-1]['sourceVideoId'], 'video000054')
        self.assertEqual(len(self.ledger()['records']), 56)
        self.assertEqual((self.root / 'source').read_bytes(), b'never delete source')
        self.assertTrue((self.root / 'preview.mp4').exists())
        self.assertEqual(os.stat(self.root / 'ledger.json').st_mode & 0o777, 0o600)

    def test_telegram_lost_reply_never_resends_but_explicit_429_bounded_retry(self):
        self.enable()
        self.notify.return_value = {'status': 'ambiguous'}
        self.pipeline.step.return_value = {'stage': 'download'}
        self.enqueue()
        self.worker = self.make_worker()
        self.worker.tick()
        self.assertEqual(self.notify.call_count, 1)
        ledger = self.ledger()
        ledger['records'][NEW]['notifications']['start'] = {
            'status': 'retry', 'attempts': 1, 'retryAt': automation.iso(self.now + timedelta(minutes=1))}
        write(self.root / 'ledger.json', ledger)
        self.worker.tick()
        self.assertEqual(self.notify.call_count, 1)
        self.now += timedelta(minutes=2)
        self.notify.return_value = {'status': 'retry', 'delay': 1}
        self.worker.tick()
        self.now += timedelta(minutes=1)
        self.worker.tick()
        self.now += timedelta(minutes=1)
        self.worker.tick()
        self.assertEqual(self.notify.call_count, 3)

    def test_crash_after_sending_receipt_is_ambiguous_not_retried(self):
        self.enable()
        self.pipeline.step.return_value = {'stage': 'download'}
        self.enqueue()
        ledger = self.ledger()
        ledger['records'][NEW]['notifications']['start']['status'] = 'sending'
        write(self.root / 'ledger.json', ledger)
        self.worker = self.make_worker()
        self.worker.tick()
        self.assertEqual(self.notify.call_count, 1)
        self.assertEqual(self.ledger()['records'][NEW]['notifications']['start']['status'], 'ambiguous')

    def test_worker_lock_serializes(self):
        with self.store.lock('.worker.lock', nonblocking=True):
            with self.assertRaises(BlockingIOError):
                self.worker.tick()


if __name__ == '__main__':
    unittest.main()
