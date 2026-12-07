"""Disabled-by-default, serial, receipt-aware sermon automation controller.

No deployment, provisioning, backfill, remote deletion or credential output occurs here.
"""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
import http.client
import json
import math
import os
from pathlib import Path
import pwd
import re
import shutil
import stat
import subprocess
import unicodedata
from zoneinfo import ZoneInfo

from automation_discovery import CHANNEL, VIDEO, discover, eligibility, inspect_video, timestamp
from automation_pipeline import PipelineFailure, QueuePipeline, SHARED_OWNER, identities, review_url
from queue_worker import atomic_json, read_json
from review_handoff import open_dir

ROOT = Path('/home/xn--9d0b27ilqohhkr7l/shorts-automation')
SETTINGS = {'speed': 1, 'musicId': 'none', 'musicStartSeconds': 0, 'musicVolume': 0.25,
            'backgroundId': 'sky', 'introEnabled': True, 'endingEnabled': True, 'removeSilence': False}
DEFAULT_CONFIG = {'version': 1, 'enabled': False, 'pollIntervalMinutes': 10,
                  'daysOfWeek': list(range(7)), 'settings': SETTINGS}
TERMINAL = {'completed', 'failed', 'baseline', 'skipped'}


def iso(now):
    return now.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def validate_config(value):
    if (not isinstance(value, dict) or set(value) != set(DEFAULT_CONFIG) or
            type(value['version']) is not int or value['version'] != 1 or
            type(value['enabled']) is not bool or type(value['pollIntervalMinutes']) is not int or
            not 1 <= value['pollIntervalMinutes'] <= 60):
        raise ValueError('invalid_config')
    days = value['daysOfWeek']
    if (not isinstance(days, list) or not 1 <= len(days) <= 7 or
            any(type(day) is not int or not 0 <= day <= 6 for day in days) or len(set(days)) != len(days)):
        raise ValueError('invalid_days')
    settings = value['settings']
    if not isinstance(settings, dict) or set(settings) != set(SETTINGS):
        raise ValueError('invalid_settings')
    if any(type(settings[key]) is not bool for key in ('introEnabled', 'endingEnabled', 'removeSilence')):
        raise ValueError('invalid_settings')
    speed = settings['speed']
    if (type(speed) not in (int, float) or not math.isfinite(speed) or
            not 1 <= speed <= 1.8 or abs(speed * 10 - round(speed * 10)) > 1e-8):
        raise ValueError('invalid_speed')
    from ending_slide import normalize_background
    from music_catalog import normalize_music, normalize_music_start, normalize_music_volume
    normalize_background(settings)
    normalize_music(settings)
    start = settings['musicStartSeconds']
    if type(start) not in (int, float) or not math.isfinite(start) or not 0 <= start <= 3600:
        raise ValueError('invalid_music_start')
    normalize_music_start(settings)
    normalize_music_volume(settings)
    return value


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate_json_key')
        result[key] = value
    return result


class Store:
    def __init__(self, root=ROOT, uid=None, gid=None):
        self.root = Path(root)
        self.uid = os.getuid() if uid is None else uid
        self.gid = os.getgid() if gid is None else gid
        self.fd = open_dir(root)

    def close(self):
        os.close(self.fd)

    @contextmanager
    def lock(self, name, nonblocking=False):
        fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=self.fd)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError('invalid_lock')
            if name == '.lock':
                # Root-owned stable inode; PHP group can flock but cannot replace it
                # in the provisioned sticky shared directory.
                os.fchown(fd, os.getuid(), self.gid)
                os.fchmod(fd, 0o660)
            fcntl.flock(fd, fcntl.LOCK_EX | (fcntl.LOCK_NB if nonblocking else 0))
            yield
        finally:
            os.close(fd)

    def config(self):
        from review_handoff import regular
        with self.lock('.lock'):
            with os.fdopen(regular(self.fd, 'config.json', 16384)) as stream:
                return validate_config(json.load(stream, object_pairs_hook=unique_object))

    def load(self, name, default):
        try:
            return read_json(self.fd, name, 128 * 1024 * 1024)
        except FileNotFoundError:
            return default

    def save(self, name, value, public=False):
        with self.lock('.lock'):
            atomic_json(self.fd, name, value, os.getuid(), self.gid if public else os.getgid())
            if public:
                descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=self.fd)
                try:
                    os.fchmod(descriptor, 0o640)
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
            os.fsync(self.fd)


def telegram_configured(env=os.environ):
    token = env.get('SERMON_AUTOMATION_TELEGRAM_TOKEN', '')
    chat = env.get('SERMON_AUTOMATION_TELEGRAM_CHAT_ID', '')
    return bool(re.fullmatch(r'\d+:[A-Za-z0-9_-]{20,200}', token) and
                re.fullmatch(r'-?\d{1,24}', chat))


def readiness(config, env=os.environ, root=ROOT):
    """Local checks only. Does not contact OAuth/AI/Telegram or print credentials."""
    result = dict(oauth=False, telegram=False, pipeline=False, discovery=False, storage=False)
    try:
        from youtube_oauth import configured
        result['oauth'] = configured()
    except (OSError, ValueError, TypeError):
        pass
    result['telegram'] = telegram_configured(env)
    result['discovery'] = bool(CHANNEL.fullmatch(env.get('SERMON_AUTOMATION_CHANNEL_ID', '')) and
                               result['oauth'])
    try:
        import ai_provider as ai
        from ai_design import catalogs
        from ending_slide import BACKGROUND_PATHS, FONT_OPTIONS, FONT_DIRECTORY
        from project_lifecycle import OWNER
        ai.require_configured()
        backgrounds = catalogs()['backgrounds']
        review_url(env.get('SERMON_AUTOMATION_REVIEW_ORIGIN', ''), 'readiness')
        result['pipeline'] = bool(
            env.get('SERMON_AUTOMATION_APPROVED') == '1' and backgrounds and
            re.fullmatch(r'[A-Za-z0-9_-]{16,256}', env.get('RAPIDAPI_KEY', '')) and
            env.get('SERMON_AUTOMATION_OWNER', SHARED_OWNER) == SHARED_OWNER and
            BACKGROUND_PATHS[config['settings']['backgroundId']].is_file() and
            all((FONT_DIRECTORY / filename).is_file() for filename, _ in FONT_OPTIONS.values()) and
            all(shutil.which(tool) for tool in ('ffmpeg', 'ffprobe', 'systemd-run')) and
            all((Path('/usr/local/lib/sermon-shorts-review') / name).is_file()
                for name in ('pipeline_entry.py', 'automation_rank_entry.py', 'automation_worker.py')))
    except (OSError, ValueError, TypeError, KeyError, ImportError):
        pass
    try:
        from queue_worker import JOBS, QUEUE
        from review_handoff import REVIEW
        paths = (Path(root), Path(root) / 'queue', JOBS, QUEUE, REVIEW)
        result['storage'] = all(path.is_dir() and not path.is_symlink() and
                                os.access(path, os.W_OK | os.X_OK) for path in paths)
        result['storage'] &= shutil.disk_usage(JOBS).free >= 8 * 1024 ** 3
    except OSError:
        pass
    result['ready'] = all(result.values())
    return result


def telegram_send(text, env=os.environ):
    connection = http.client.HTTPSConnection('api.telegram.org', timeout=20)
    try:
        body = json.dumps({'chat_id': env['SERMON_AUTOMATION_TELEGRAM_CHAT_ID'], 'text': text[:3900],
                           'disable_web_page_preview': True}).encode()
        connection.request('POST', '/bot' + env['SERMON_AUTOMATION_TELEGRAM_TOKEN'] + '/sendMessage',
                           body=body, headers={'Content-Type': 'application/json'})
        response = connection.getresponse()
        data = response.read(65537)
        if len(data) > 65536:
            return {'status': 'ambiguous'}
        value = json.loads(data)
        if response.status == 200 and value.get('ok') is True:
            message_id = value.get('result', {}).get('message_id')
            if type(message_id) is int:
                return {'status': 'sent', 'messageId': message_id}
        if response.status == 429 and value.get('ok') is False:
            delay = value.get('parameters', {}).get('retry_after')
            if type(delay) is int and 1 <= delay <= 86400:
                return {'status': 'retry', 'delay': delay}
        # Unknown send outcome is NOT safely retryable: Telegram has no idempotency key.
        return {'status': 'ambiguous'}
    except (OSError, ValueError, KeyError, http.client.HTTPException):
        return {'status': 'ambiguous'}
    finally:
        connection.close()


class Worker:
    def __init__(self, store, pipeline, channel, origin, ready=readiness,
                 discovery=discover, metadata=inspect_video, notify=telegram_send,
                 clock=lambda: datetime.now(timezone.utc)):
        self.store, self.pipeline, self.channel, self.origin = store, pipeline, channel, origin
        self.ready, self.discovery, self.metadata, self.notify, self.clock = ready, discovery, metadata, notify, clock
        self.ledger = None
        self.last_heartbeat = None
        self.notification_budget = 0
        self.checks = dict(oauth=False, telegram=False, pipeline=False, discovery=False, storage=False, ready=False)

    def persist(self):
        self.store.save('ledger.json', self.ledger)

    def state(self, status, active=None, error=None):
        ledger = self.ledger or {}
        value = {'version': 1, 'updatedAt': iso(self.clock()), 'status': status, 'readiness': self.checks,
                 'activeSourceVideoId': active['sourceVideoId'] if active else None,
                 'activeTitle': active['title'] if active else None,
                 'stage': active.get('stage') if active else None, 'error': error,
                 'lastPollAt': ledger.get('lastPollAt'), 'lastCompletedAt': ledger.get('lastCompletedAt')}
        self.store.save('state.json', value, public=True)
        return value

    def notification(self, record, event):
        receipts = record.setdefault('notifications', {})
        receipt = receipts.get(event)
        now = self.clock()
        if receipt:
            if receipt['status'] == 'sending':
                receipt['status'] = 'ambiguous'
                self.persist()
                return
            if receipt['status'] != 'retry' or timestamp(receipt['retryAt']) > now or receipt['attempts'] >= 3:
                return
        if self.notification_budget <= 0:
            return
        self.notification_budget -= 1
        attempts = (receipt or {}).get('attempts', 0) + 1
        receipts[event] = {'status': 'sending', 'attempts': attempts, 'attemptedAt': iso(now)}
        self.persist()  # Durable before HTTP; a lost reply must never produce a duplicate send.
        label = {'start': '새 설교 영상 감지 · 쇼츠 제작 준비',
                 'analysis': '설교 쇼츠 AI 분석 완료 · 후보 3개 준비',
                 'completion': '설교 쇼츠 비공개 업로드 완료',
                 'failure': '설교 쇼츠 자동 제작 실패'}[event]
        text = f"{label}\n{record['title']}\nhttps://www.youtube.com/watch?v={record['sourceVideoId']}"
        if record.get('reviewUrl'):
            text += '\n' + record['reviewUrl']
        if event == 'completion':
            text += '\nhttps://www.youtube.com/watch?v=' + record['youtubeVideoId']
        if event == 'failure':
            text += '\n' + record.get('error', 'pipeline_failed')
        response = self.notify(text)
        result = dict(receipts[event], status=response['status'])
        if response['status'] == 'retry':
            result['retryAt'] = iso(now + timedelta(seconds=response['delay']))
        elif response['status'] == 'sent':
            result['messageId'] = response['messageId']
        receipts[event] = result
        self.persist()

    def history(self):
        # Rebuild from permanent completion ledger; crash between ledger/history is harmless.
        rows = []
        for record in self.ledger['records'].values():
            if record['status'] != 'completed':
                continue
            rows.append({key: record[key] for key in (
                'id', 'sourceVideoId', 'title', 'status', 'startedAt', 'completedAt',
                'youtubeVideoId', 'reviewUrl', 'youtubeUrl')})
        rows.sort(key=lambda row: (timestamp(row['completedAt']), row['id']))
        self.store.save('history.json', rows[-50:], public=True)

    def poll(self, config):
        now = self.clock()
        records = self.ledger['records']
        due = (not self.ledger['lastPollAt'] or
               now >= timestamp(self.ledger['lastPollAt']) + timedelta(minutes=config['pollIntervalMinutes']))
        if due:
            try:
                found = self.discovery(self.channel)
            except (OSError, ValueError, TypeError, http.client.HTTPException):
                return self.state('failed', error='discovery_unavailable')
            if self.ledger['baselineAt'] is None:
                self.ledger['baselineAt'] = iso(now)
                for row in found:
                    records[row['sourceVideoId']] = dict(row, status='baseline')
            else:
                generated = {r['youtubeVideoId'] for r in records.values() if r.get('youtubeVideoId')}
                for row in found:
                    identity = row['sourceVideoId']
                    if identity in records and records[identity]['status'] != 'deferred':
                        continue
                    record = dict(row, id=identities(identity)['jobId'], status='pending')
                    record['title'] = ''.join(c for c in row['title'] if not unicodedata.category(c).startswith('C'))[:200]
                    if timestamp(row['publishedAt']) <= timestamp(self.ledger['baselineAt']):
                        record['status'] = 'baseline'
                    elif ((timestamp(row['publishedAt']).astimezone(ZoneInfo('Asia/Seoul')).weekday() + 1) % 7
                          not in config['daysOfWeek']):
                        record.update(status='skipped', reason='publication_day')
                    else:
                        try:
                            info = self.metadata(identity)
                            reason = eligibility(info, self.channel, generated)
                        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
                            reason = 'metadata_unavailable'
                        if reason:
                            record.update(status='deferred' if reason in ('metadata_unavailable', 'live_or_unavailable') else 'skipped',
                                          reason=reason)
                        else:
                            record.update(settings=dict(config['settings']), stage='queued',
                                          reviewUrl=None)
                    records[identity] = record
            self.ledger['lastPollAt'] = iso(now)
            self.persist()
            for record in records.values():
                if record['status'] == 'pending':
                    self.notification(record, 'start')

    def heartbeat(self, active, stage):
        now = self.clock()
        if self.last_heartbeat and now < self.last_heartbeat + timedelta(seconds=60):
            return
        self.last_heartbeat = now
        active['stage'] = {'final': 'render', 'preview': 'body_preview',
                           'ai-design': 'ai_design'}.get(stage, stage)
        error = None
        try:
            config = self.store.config()
            if config['enabled']:
                self.poll(config)
            else:
                error = 'disabled_waiting_for_current_stage'
        except (OSError, ValueError, TypeError, KeyError):
            error = 'discovery_or_config_unavailable'
        self.state('running', active, error)

    def tick(self):
        with self.store.lock('.worker.lock', nonblocking=True):
            self.notification_budget = 3
            try:
                config = self.store.config()
            except (OSError, ValueError, TypeError, KeyError):
                return self.state('not_ready', error='config_missing_or_invalid')
            self.checks = self.ready(config)
            self.ledger = self.store.load('ledger.json', {'version': 1, 'channelId': self.channel,
                                                        'baselineAt': None, 'lastPollAt': None,
                                                        'lastCompletedAt': None, 'records': {}})
            if (not isinstance(self.ledger, dict) or self.ledger.get('version') != 1 or
                    self.ledger.get('channelId') != self.channel or not isinstance(self.ledger.get('records'), dict)):
                return self.state('not_ready', error='ledger_or_channel_mismatch')
            self.history()
            if not config['enabled']:
                return self.state('disabled')
            if not self.checks.get('ready'):
                return self.state('not_ready', error='dependencies_not_ready')
            now = self.clock()
            records = self.ledger['records']
            try:
                self.poll(config)
            except (OSError, ValueError, TypeError):
                return self.state('failed', error='discovery_unavailable')
            # Recover a crash after terminal ledger persistence but before a send receipt.
            # Also reconcile bounded explicit 429 retries after history-list pruning.
            for record in records.values():
                terminal_event = {'completed': 'completion', 'failed': 'failure'}.get(record['status'])
                if terminal_event and terminal_event not in record.get('notifications', {}):
                    self.notification(record, terminal_event)
                for event, receipt in list(record.get('notifications', {}).items()):
                    if event == 'analysis' and not record.get('analysisCompletedAt'):
                        continue
                    if receipt['status'] in ('sending', 'retry'):
                        self.notification(record, event)
            self.notification_budget += 3  # Discovery, analysis and terminal receipts.
            active = next((row for row in records.values() if row['status'] == 'running'), None)
            if active is None:
                active = next((row for row in records.values() if row['status'] == 'pending'), None)
            if active is None:
                failed = next((row for row in reversed(list(records.values())) if row['status'] == 'failed'), None)
                return self.state('failed' if failed else 'idle', failed, failed.get('error') if failed else None)
            # A settings disable is an admission gate; never cancel/delete a paid in-flight operation.
            if not self.store.config()['enabled']:
                return self.state('disabled', active)
            if active['status'] == 'pending':
                active.update(status='running', startedAt=iso(now))
                self.persist()
            self.notification(active, 'start')
            if active.get('analysisCompletedAt'):
                self.notification(active, 'analysis')
            self.state('running', active)
            try:
                if isinstance(self.pipeline, QueuePipeline):
                    self.pipeline.on_progress = lambda stage: self.heartbeat(active, stage)
                outcome = self.pipeline.step(active)
                active['stage'] = outcome['stage']
                if outcome.get('analysisCompleted') is True:
                    active.setdefault('analysisCompletedAt', iso(self.clock()))
                    self.persist()
                    # Separate durable receipts preserve both notifications.
                    self.notification(active, 'analysis')
                if outcome['stage'] == 'completed':
                    if not VIDEO.fullmatch(outcome.get('youtubeVideoId', '')):
                        raise PipelineFailure('upload_confirmation_invalid')
                    active.update(status='completed', completedAt=iso(self.clock()),
                                  youtubeVideoId=outcome['youtubeVideoId'],
                                  reviewUrl=review_url(self.origin, outcome['reviewOutputId']),
                                  youtubeUrl='https://www.youtube.com/watch?v=' + outcome['youtubeVideoId'])
                    self.ledger['lastCompletedAt'] = active['completedAt']
                self.persist()
            except BlockingIOError:
                return self.state('running', active, 'manual_queue_busy')
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
                code = str(exc) if isinstance(exc, PipelineFailure) else 'pipeline_failed'
                if not re.fullmatch(r'[a-z_]{1,64}', code):
                    code = 'pipeline_failed'
                active.update(status='failed', error=code)
                self.persist()
                self.notification(active, 'failure')
                return self.state('failed', active, code)
            if active['status'] == 'completed':
                self.history()
                self.notification(active, 'completion')
                return self.state('completed', active)
            return self.state('running', active)


def manual_observers(store, site, renderer):
    """Independent opt-in prep/notice ticks; never gated by automatic config/OAuth."""
    from review_preparation import Bridge, Preparation, process as prepare_reviews
    from analysis_notifications import process as notify_analyses
    notifier = telegram_send if telegram_configured() else None
    outcomes = {}
    try:
        with store.lock('.review-preparation.lock', nonblocking=True):
            preparation = Preparation(Bridge(site.pw_uid, site.pw_gid), renderer.pw_uid, renderer.pw_gid)
            outcomes['preparation'] = prepare_reviews(store, preparation, notifier)
    except BlockingIOError:
        outcomes['preparation'] = 'busy'
    except Exception as error:
        import traceback
        # Code locations only: never log provider payloads, tokens or project text.
        trace = traceback.extract_tb(error.__traceback__)
        location = trace[-1] if trace else None
        print('manual-review error: ' + type(error).__name__ +
              (f' {Path(location.filename).name}:{location.lineno}' if location else ''))
        outcomes['preparation'] = 'not_ready'
    if notifier is not None:
        try:
            with store.lock('.analysis-notifications.lock', nonblocking=True):
                outcomes['analysis'] = notify_analyses(store, notifier)
        except BlockingIOError:
            outcomes['analysis'] = 'busy'
        except Exception:
            outcomes['analysis'] = 'not_ready'
    return outcomes


def main():
    # Fixed paths only. Environment is operator-owned /etc/sermon-shorts/automation.env.
    site = pwd.getpwnam('xn--9d0b27ilqohhkr7l')
    renderer = pwd.getpwnam('ubuntu')
    store = Store(ROOT, site.pw_uid, site.pw_gid)
    try:
        # An observer failure must not suppress independent automatic production.
        try:
            observed = manual_observers(store, site, renderer)
        except Exception:
            observed = {'preparation': 'not_ready'}
        if observed.get('preparation') in ('not_ready', 'busy'):
            print('manual-review: ' + observed['preparation'])
        if Path('/etc/sermon-shorts/music-maintenance.enabled').is_file():
            try:
                from music_maintenance import process as maintain_music
                with store.lock('.worker.lock', nonblocking=True):
                    maintain_music()
            except BlockingIOError:
                pass
            except Exception as error:
                print('music-maintenance: ' + type(error).__name__)
        owner = os.environ.get('SERMON_AUTOMATION_OWNER', SHARED_OWNER)
        pipeline = QueuePipeline(ROOT, owner, site.pw_uid, site.pw_gid,
                                 renderer.pw_uid, renderer.pw_gid) if owner else None
        worker = Worker(store, pipeline, os.environ.get('SERMON_AUTOMATION_CHANNEL_ID', ''),
                        os.environ.get('SERMON_AUTOMATION_REVIEW_ORIGIN', ''))
        try:
            result = worker.tick()
        except BlockingIOError:
            print('automation: busy')
            return 0
        except (OSError, ValueError, TypeError, KeyError):
            worker.state('not_ready', error='automation_storage_or_config_invalid')
            print('automation: not_ready')
            return 1
        print('automation: ' + result['status'])
        return 0
    finally:
        store.close()


if __name__ == '__main__':
    raise SystemExit(main())
