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
import review_handoff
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
        shortened = xml.replace(CHANNEL.encode(), CHANNEL[2:].encode(), 1)
        self.assertEqual(discovery.parse_feed(shortened, CHANNEL), discovery.parse_feed(xml, CHANNEL))
        with self.assertRaises(ValueError):
            discovery.parse_feed(shortened.replace(CHANNEL.encode(), b'UC' + b'b' * 22), CHANNEL)

        badge = {'text': '25:58', 'badgeStyle': 'THUMBNAIL_OVERLAY_BADGE_STYLE_DEFAULT'}
        item = {'contentId': NEW, 'contentType': 'LOCKUP_CONTENT_TYPE_VIDEO',
                'metadata': {'lockupMetadataViewModel': {'title': {'content': '말씀'}, 'channelId': CHANNEL}},
                'contentImage': {'thumbnailViewModel': {'overlays': [{'thumbnailBottomOverlayViewModel': {
                    'badges': [{'thumbnailBadgeViewModel': badge}]}}]}}}
        def parse_playlist():
            return discovery.playlist_metadata(json.dumps({'lockupViewModel': item}), NEW, CHANNEL)
        self.assertEqual(parse_playlist()['duration'], 1558)
        self.assertIsNone(discovery.eligibility(parse_playlist(), CHANNEL))
        badge['text'] = '0:59'
        self.assertEqual(discovery.eligibility(parse_playlist(), CHANNEL), 'short_or_invalid_duration')
        for text in ('LIVE', '', '25:99'):
            badge['text'] = text
            with self.assertRaises(ValueError):
                parse_playlist()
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


class TelegramTests(unittest.TestCase):
    def test_public_watch_metadata(self):
        player = {'videoDetails': {'channelId': CHANNEL, 'videoId': NEW, 'title': 'Sunday', 'lengthSeconds': '900'},
                  'playabilityStatus': {'status': 'OK'},
                  'microformat': {'playerMicroformatRenderer': {'isUnlisted': False}},
                  'streamingData': {'formats': [{'mimeType': 'video/mp4', 'width': 1920, 'height': 1080}]}}
        def data():
            return ('var ytInitialPlayerResponse = ' + json.dumps(player) + ';').encode()
        info = discovery.public_metadata(data(), NEW)
        self.assertIsNone(discovery.eligibility(info, CHANNEL))
        self.assertEqual(discovery.eligibility(info, CHANNEL, {NEW}), 'generated_video')
        with self.assertRaises(ValueError):
            discovery.public_metadata(data(), OLD)
        player['videoDetails']['isLiveContent'] = True
        with self.assertRaises(ValueError):
            discovery.public_metadata(data(), NEW)

    def test_send_actual_multipart_without_keyboard(self):
        with patch('http.client.HTTPSConnection') as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"ok":true,"result":{"message_id":123}}'
            result = automation.telegram_send('Complete', {'SERMON_AUTOMATION_TELEGRAM_CHAT_ID': '123',
                'SERMON_AUTOMATION_TELEGRAM_TOKEN': 'fixture'}, video=b'movie-data')
            self.assertEqual(result['status'], 'sent')
            request = connect.return_value.request.call_args
            self.assertTrue(request.args[1].endswith('/sendVideo'))
            self.assertIn(b'video/mp4\r\n\r\nmovie-data', request.kwargs['body'])
            self.assertNotIn(b'reply_markup', request.kwargs['body'])

    def test_shared_video_keyboard(self):
        link = 'https://church.example/DKEngine/shorts-public.php?id=a070feed' + 'b'*24 + '&key=' + 'a'*48
        with patch('http.client.HTTPSConnection') as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"ok":true,"result":{"message_id":123}}'
            automation.telegram_send('Done\n' + link, {'SERMON_AUTOMATION_TELEGRAM_CHAT_ID': '123',
                'SERMON_AUTOMATION_TELEGRAM_TOKEN': 'fixture'}, video=b'movie-data')
            body = connect.return_value.request.call_args.kwargs['body']
            self.assertIn(b'reply_markup', body)
            self.assertIn((link + '&download=1').encode(), body)

    def test_real_readiness_without_oauth(self):
        env = dict(SERMON_AUTOMATION_DELIVERY='telegram', SERMON_AUTOMATION_APPROVED='1',
                   SERMON_AUTOMATION_CHANNEL_ID=CHANNEL, SERMON_AUTOMATION_REVIEW_ORIGIN='https://example.org',
                   SERMON_AUTOMATION_TELEGRAM_TOKEN='1:' + 'a' * 30, SERMON_AUTOMATION_TELEGRAM_CHAT_ID='123',
                   YOUTUBE_DOWNLOAD_PROVIDER='rapidapi', RAPIDAPI_KEY='r' * 30)
        with patch('youtube_oauth.configured', side_effect=AssertionError('oauth')), \
             patch('ai_provider.require_configured'), patch('shutil.which', return_value=True), \
             patch('ai_design.catalogs', return_value={'backgrounds': ['sky'], 'music': [{'id': 'test'}]}), \
             patch.object(Path, 'is_file', return_value=True), patch.object(Path, 'is_dir', return_value=True), \
             patch.object(Path, 'is_symlink', return_value=False), patch('os.access', return_value=True), \
             patch('shutil.disk_usage', return_value=Mock(free=2**35)):
            checks = automation.readiness(automation.DEFAULT_CONFIG, env)
            self.assertFalse(checks['oauth'])
            self.assertTrue(checks['ready'], checks)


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

    def test_background_is_persisted_before_step_and_survives_completion(self):
        self.enable()
        pipeline = automation.QueuePipeline(self.root, automation.SHARED_OWNER, 0, 0, 0, 0,
                                            jobs=self.root, review=self.root, manual_queue=self.root)
        self.worker.pipeline = pipeline
        seen = []

        def step(record):
            seen.append(self.ledger()['records'][NEW]['slideBackgroundId'])
            self.assertEqual(seen[-1], record['slideBackgroundId'])
            if len(seen) == 1:
                return {'stage': 'analysis'}
            return {'stage': 'completed', 'youtubeVideoId': OUTPUT, 'reviewOutputId': record['id']}

        pipeline.step = step
        self.enqueue()
        self.worker.tick()
        completed = self.ledger()['records'][NEW]
        self.assertEqual(completed['status'], 'completed')
        self.assertEqual(seen, [completed['slideBackgroundId']] * 2)

    def telegram_setup(self):
        self.save_config(enabled=True, daysOfWeek=[0])
        self.pipeline.review = self.root / 'review'
        self.worker = automation.Worker(self.store, self.pipeline, CHANNEL, 'https://church.example',
            delivery='telegram', ready=self.ready, discovery=self.discovery, metadata=self.metadata,
            notify=self.notify, clock=lambda: self.now)
        self.feed.append(dict(sourceVideoId=automation.CATCHUP, title='Sunday', publishedAt='2026-06-27T15:01:00Z'))
        self.assertEqual(self.worker.tick()['delivery'], 'telegram')
        self.metadata.assert_not_called()
        self.pipeline.step.assert_not_called()
        self.worker.catchup = automation.CATCHUP
        identity = identities(automation.CATCHUP, True)['jobId']
        folder = self.pipeline.review / identity
        folder.mkdir(parents=True)
        write(folder / 'review.json', review_handoff.metadata(identity, 'Sunday'))
        (folder / 'preview.mp4').write_bytes(b'final')
        self.pipeline.step.return_value = dict(stage='completed', reviewOutputId=identity, analysisCompleted=True)
        return identity

    def test_idle_offers_skip_missing_intent_reads_and_unchanged_history_writes(self):
        self.telegram_setup()
        self.worker.catchup = None
        self.now += timedelta(days=1)
        self.enqueue()
        history = self.root / 'history.json'
        with patch.object(automation, 'read_json', wraps=automation.read_json) as reads, \
                patch.object(self.store, 'save', wraps=self.store.save) as writes:
            self.assertEqual(self.worker.tick()['status'], 'idle')
            self.assertFalse(any(c.args[1].startswith('weekday-') for c in reads.call_args_list))
            self.assertNotIn('history.json', [c.args[0] for c in writes.call_args_list])
            self.assertIn('state.json', [c.args[0] for c in writes.call_args_list])
        token = self.ledger()['records'][NEW]['offerToken']
        (self.root / f'weekday-{token}.json').write_text('{')
        history.write_text('{')
        self.assertEqual(self.worker.tick()['status'], 'idle')
        self.assertEqual(json.loads(history.read_text()), [])
        self.pipeline.step.assert_not_called()

    def test_weekday_button_is_authorized_durable_and_single_use(self):
        from telegram_review import Bot, Controller
        self.telegram_setup()
        self.worker.catchup = None
        self.now = datetime(2026, 6, 28, 15, 1, tzinfo=timezone.utc)  # Monday KST
        self.pipeline.step.return_value = {'stage': 'download'}
        with patch('http.client.HTTPSConnection') as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"ok":true,"result":{"message_id":321}}'
            env = {'SERMON_AUTOMATION_TELEGRAM_CHAT_ID': '123',
                   'SERMON_AUTOMATION_TELEGRAM_TOKEN': '456:fixture'}
            self.worker.notify = lambda text, **kw: automation.telegram_send(text, env, **kw)
            self.assertEqual(self.enqueue()['status'], 'idle')
            payload = json.loads(connection.return_value.request.call_args.kwargs['body'])
            button = payload['reply_markup']['inline_keyboard'][0][0]
            self.assertIn('쇼츠 제작하기', button['text'])
            self.assertIn(NEW, payload['text'])
            self.now += timedelta(minutes=11)
            self.worker.tick()
            connection.return_value.request.assert_called_once()
        self.worker.notify = self.notify
        self.pipeline.step.assert_not_called()
        bot = Bot(env)
        bot.request = Mock()
        controller = Controller(self.store, None, 0, 0, bot)
        callback = {'id': 'q', 'data': button['callback_data'], 'from': {'id': 123, 'is_bot': False},
                    'message': {'chat': {'type': 'private', 'id': 123}, 'message_id': 321,
                                'from': {'id': 456, 'is_bot': True}}}
        def click(data):
            controller.callback(data)
            return bot.request.call_args.args[1]['text']
        for change in [{'from': {'id': 124, 'is_bot': False}}, {'message': {}},
                       {'message': dict(callback['message'], message_id=322)}, {'data': 'make:invalid'}]:
            self.assertIn('유효하지', click({**callback, **change}))
        self.save_config(enabled=False)
        self.assertIn('꺼져', click(callback))
        self.assertFalse(list(self.root.glob('weekday-*.json')))
        self.save_config(enabled=True)
        self.assertIn('접수했습니다', click(callback))
        self.assertIn('이미', click(callback))
        self.assertEqual(self.worker.tick()['status'], 'running')
        self.pipeline.step.assert_called_once()
        self.assertEqual(self.pipeline.step.call_args.args[0]['sourceVideoId'], NEW)
        self.assertIn('이미', click(callback))
        self.assertEqual(len(list(self.root.glob('weekday-*.json'))), 1)

    def test_sunday_automatic_and_weekday_short_skipped(self):
        self.telegram_setup()
        self.worker.catchup = None
        self.now += timedelta(days=1)
        self.metadata.side_effect = lambda key: metadata(key, duration=50 if key == NEW else 900)
        self.feed.append(dict(sourceVideoId=OUTPUT, title='Sunday', publishedAt='2026-06-28T14:59:59Z'))
        self.pipeline.step.return_value = {'stage': 'download'}
        self.enqueue()
        self.assertEqual(self.ledger()['records'][NEW]['status'], 'skipped')
        self.assertEqual(self.ledger()['records'][OUTPUT]['status'], 'running')
        self.assertFalse(any('offer_token' in call.kwargs for call in self.notify.call_args_list))

    def test_telegram_baselines_after_legacy_mode_and_filters_late_history(self):
        self.enable()
        self.now += timedelta(days=7)
        self.telegram_setup()
        self.worker.catchup = None
        self.feed.append(dict(sourceVideoId=NEW, title='Late', publishedAt=automation.iso(self.now - timedelta(hours=1))))
        self.now += timedelta(minutes=11)
        self.worker.tick()
        self.assertEqual(self.ledger()['records'][NEW]['status'], 'baseline')
        self.metadata.assert_not_called()
        self.pipeline.step.assert_not_called()

    def test_telegram_exact_catchup_and_history(self):
        identity = self.telegram_setup()
        self.worker.catchup = OLD
        self.assertEqual(self.worker.tick()['error'], 'invalid_catchup')
        self.worker.catchup = automation.CATCHUP
        self.pipeline.step.side_effect = [dict(stage='download'), dict(stage='analysis'),
            dict(stage='choose_best', analysisCompleted=True), dict(stage='ai_design'),
            dict(stage='music_generation'), dict(stage='music_ready'), dict(stage='render'),
            self.pipeline.step.return_value]
        for _ in range(7):
            self.assertEqual(self.worker.tick()['status'], 'running')
        self.assertEqual(self.worker.tick()['status'], 'completed')
        self.assertEqual(self.worker.tick()['status'], 'idle')
        self.assertEqual(self.ledger()['records'][OLD]['status'], 'baseline')
        record = self.ledger()['records'][automation.CATCHUP]
        self.assertEqual(set(record['notifications']), {'start', 'download', 'analysis', 'design', 'music', 'render'})
        self.assertEqual(self.notify.call_count, 7)
        self.assertEqual(self.notify.call_args.kwargs['video'], b'final')
        self.assertIn('/DKEngine/shorts-public.php?id=' + identity + '&key=', self.notify.call_args.args[0])
        row, = json.loads((self.root / 'history.json').read_text())
        self.assertEqual(row['delivery'], 'telegram')
        archive = self.root / 'telegram-archive.json'
        self.assertEqual(json.loads(archive.read_text()), [identity])
        for i in range(55):
            copy = dict(record, id='a070feed' + f'{i:024x}',
                        completedAt=automation.iso(self.now + timedelta(minutes=i+1)))
            self.worker.ledger['records'][str(i)] = copy
        copy['videoReceipt'] = {'status': 'sending'}
        self.worker.history()
        self.assertEqual(json.loads(archive.read_text()),
                         ['a070feed' + f'{i:024x}' for i in reversed(range(54))] + [identity])
        self.assertEqual(len(json.loads((self.root / 'history.json').read_text())), 50)
        self.assertIsNone(row['youtubeVideoId'])
        self.assertIsNone(row['youtubeUrl'])
        self.assertTrue(row['reviewUrl'].endswith('action=video&id=' + identity))

    def test_telegram_size_guard_and_failed_notice(self):
        self.telegram_setup()
        with patch.object(automation, 'VIDEO_LIMIT', 5):
            self.assertEqual(self.worker.tick()['error'], 'telegram_video_size_or_file_invalid')
        self.worker.tick()
        self.assertFalse(any('video' in call.kwargs for call in self.notify.call_args_list))
        self.assertIn('실패', self.notify.call_args.args[0])
        self.pipeline.step.assert_called_once()

    def test_telegram_video_429_then_lost_reply_never_repeated(self):
        self.telegram_setup()
        responses = iter([{'status': 'retry', 'delay': 60}, {'status': 'ambiguous'}])
        self.notify.side_effect = lambda text, **kwargs: next(responses) if kwargs else {'status': 'sent', 'messageId': 1}
        self.assertEqual(self.worker.tick()['error'], 'telegram_rate_limited')
        self.worker.tick()
        self.now += timedelta(seconds=61)
        self.assertEqual(self.worker.tick()['error'], 'telegram_video_ambiguous')
        self.worker.tick()
        self.assertEqual(sum('video' in c.kwargs for c in self.notify.call_args_list), 2)
        self.pipeline.step.assert_called_once()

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
        self.assertTrue(record['freshMusic'])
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
        self.assertIn('중단 단계:', self.notify.call_args.args[0])
        self.assertNotIn('pipeline_failed', self.notify.call_args.args[0])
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
