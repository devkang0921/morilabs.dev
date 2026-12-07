"""Opt-in manual review preparation. PHP alone owns drafts, context locks and quota.

This observer recommends at most one scene per tick, reserves the existing design
queue, waits without its lock, applies through PHP, then notifies. It never creates
selection.json and cannot render, finalize, upload, discover or backfill projects.
"""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import time
import unicodedata

from ai_design import encoded, context as design_context
from ai_design_queue import immutable, mkdir, read_json
from automation_pipeline import SHARED_OWNER
from automation_rank import validate_result
from candidate_captions import snapshot_corrections, validate_overrides
from project_lifecycle import PROJECT, deletion_pending, exists, guard_local
from queue_worker import JOBS, QUEUE, atomic_json
from review_handoff import child_dir, open_dir

HELPER = '/usr/local/lib/sermon-shorts-review/review-bridge.php'
RECEIPTS = 'manual-review-preparations.json'
STATES = {'analysis', 'recommendation', 'design', 'ready', 'failed', 'stale', 'cancelled'}
FIELDS = {'state', 'projectId', 'id', 'title', 'preparationId'}
ADMIN_URL = 'https://xn--9d0b27ilqohhkr7l.org/admin'
ERRORS = {'recommendation_failed', 'design_failed'}


def identity(item):
    return {key: item[key] for key in ('projectId', 'id', 'preparationId')}


def validate_item(item):
    if (not isinstance(item, dict) or set(item) != FIELDS or
            not isinstance(item.get('state'), str) or item['state'] not in STATES or
            any(not isinstance(item.get(key), str) or not PROJECT.fullmatch(item[key])
                for key in ('projectId', 'id', 'preparationId')) or
            not isinstance(item.get('title'), str) or len(item['title']) > 500):
        raise ValueError('invalid_preparation_receipt')
    return item


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('duplicate_bridge_key')
        value[key] = item
    return value


class Bridge:
    """Only a fixed, root-installed helper and allowlisted verbs, as the site UID.

    stdout is strictly capped while streaming; stderr is never published. Killing
    this private PHP child on timeout cannot stop the shared renderer/other workers.
    """
    def __init__(self, uid, gid):
        self.uid, self.gid = uid, gid

    def __call__(self, command, item=None, **fields):
        if command not in {'scan', 'reserve', 'apply', 'fail',
                            'telegram-snapshot', 'telegram-approve', 'telegram-reject',
                            'telegram-music-list', 'telegram-music-change'}:
            raise ValueError('invalid_bridge_command')
        body = b''
        if command != 'scan':
            validate_item(item)
            if ((command == 'reserve' and (set(fields) != {'candidateId'} or
                                          fields['candidateId'] not in ('1', '2', '3'))) or
                    (command == 'apply' and fields) or
                    (command == 'fail' and (set(fields) != {'error'} or fields['error'] not in ERRORS))):
                raise ValueError('invalid_bridge_fields')
            if command.startswith('telegram-'):
                expected = set() if command == 'telegram-snapshot' else {'reviewHash'}
                if command == 'telegram-music-change':
                    expected |= {'musicId', 'requestId', 'expiresAt'}
                    if 'excludeMusicId' in fields:
                        expected.add('excludeMusicId')
                if (set(fields) != expected or ('reviewHash' in fields and
                        (not isinstance(fields['reviewHash'], str) or
                         not re.fullmatch(r'[a-f0-9]{64}', fields['reviewHash'])))):
                    raise ValueError('invalid_bridge_fields')
                if command == 'telegram-music-change':
                    from telegram_review import MUSIC_ID
                    excluded = fields.get('excludeMusicId')
                    if (('excludeMusicId' in fields and (
                            not isinstance(excluded, str) or len(excluded) > 100 or
                            not re.fullmatch(r'(?:cc0|ai-lyria)-[a-z0-9]+(?:-[a-z0-9]+)*', excluded) or
                            excluded == fields.get('musicId'))) or
                            not isinstance(fields['musicId'], str) or
                            not MUSIC_ID.fullmatch(fields['musicId']) or
                            not isinstance(fields['requestId'], str) or
                            not re.fullmatch(r'[a-f0-9]{32}', fields['requestId']) or
                            type(fields['expiresAt']) is not int or fields['expiresAt'] <= 0):
                        raise ValueError('invalid_bridge_fields')
            body = encoded(dict(identity(item), **fields))
        elif item is not None or fields:
            raise ValueError('invalid_bridge_fields')
        process = subprocess.Popen(
            ['/usr/bin/php', HELPER, command], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, cwd='/', close_fds=True, start_new_session=True,
            env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'},
            user=self.uid, group=self.gid, extra_groups=[])
        try:
            process.stdin.write(body)
            process.stdin.close()
            output, deadline = bytearray(), time.monotonic() + 15
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise ValueError('bridge_timeout')
                    chunk = os.read(process.stdout.fileno(), 8192)
                    if not chunk:
                        break
                    output.extend(chunk)
                    if len(output) > 65536:
                        raise ValueError('bridge_output_limit')
            if process.wait(timeout=max(.1, deadline - time.monotonic())) != 0:
                raise ValueError('bridge_failed')
            result = json.loads(output, object_pairs_hook=unique_object)
            if command == 'scan':
                if (not isinstance(result, dict) or set(result) != {'items'} or
                        not isinstance(result['items'], list) or len(result['items']) > 256):
                    raise ValueError('invalid_bridge_scan')
                seen = set()
                for row in result['items']:
                    validate_item(row)
                    key = (row['projectId'], row['preparationId'])
                    if key in seen:
                        raise ValueError('duplicate_bridge_receipt')
                    seen.add(key)
            else:
                if command.startswith('telegram-'):
                    from telegram_review import (validate_receipt, validate_music_catalog,
                                                 validate_music_change)
                    validator = {'telegram-music-list': validate_music_catalog,
                                 'telegram-music-change': validate_music_change}.get(command, validate_receipt)
                    validator(result, item)
                else:
                    validate_item(result)
                if identity(result) != identity(item):
                    raise ValueError('bridge_identity_changed')
            return result
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)
            process.stdout.close()
            if not process.stdin.closed:
                process.stdin.close()


def run_recommendation(job_id, preparation_id):
    if not all(isinstance(value, str) and PROJECT.fullmatch(value) for value in (job_id, preparation_id)):
        raise ValueError('invalid_preparation_identity')
    command = [
        '/usr/bin/systemd-run', '--unit=sermon-shorts-review-rank-' + preparation_id,
        '--wait', '--collect', '--uid=ubuntu', '--gid=ubuntu', '--setenv=HOME=/home/ubuntu',
        '-p', 'EnvironmentFile=-/etc/sermon-shorts/ai.env', '-p', 'CPUQuota=200%',
        '-p', 'MemoryMax=3G', '-p', 'TasksMax=64', '-p', 'Nice=15',
        '-p', 'RuntimeMaxSec=240', '-p', 'UMask=0077', '-p', 'NoNewPrivileges=yes',
        '-p', 'PrivateTmp=yes', '/usr/bin/python3', '-I',
        '/usr/local/lib/sermon-shorts-review/review_preparation_entry.py', job_id, preparation_id]
    # No shared unit, stop operation, command supplied by JSON, or shell.
    return subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          timeout=340, check=False).returncode


class Preparation:
    def __init__(self, bridge, render_uid, render_gid, queue=QUEUE, jobs=JOBS, runner=run_recommendation):
        self.bridge, self.uid, self.gid = bridge, render_uid, render_gid
        self.queue, self.jobs, self.runner = Path(queue), Path(jobs), runner

    def fresh(self, item):
        return next((row for row in self.bridge('scan')['items']
                     if identity(row) == identity(item)), None)

    @contextmanager
    def folders(self, item, lock=False):
        roots, opened = [], []
        try:
            roots.append(open_dir(self.queue))
            if lock:
                fcntl.flock(roots[0], fcntl.LOCK_EX | fcntl.LOCK_NB)
            roots.append(open_dir(self.jobs))
            opened.append(child_dir(roots[0], item['id']))
            opened.append(child_dir(roots[1], item['id']))
            request, local = opened
            if deletion_pending(request):
                raise ValueError('preparation_deleted')
            guard_local(local)
            public, manifest = read_json(request, 'request.json'), read_json(local, 'manifest.json')
            if (public.get('id') != item['id'] or public.get('projectId') != item['projectId'] or
                    manifest.get('projectId') != item['projectId'] or
                    public.get('owner') != SHARED_OWNER or manifest.get('owner') != SHARED_OWNER or
                    exists(request, 'selection.json') or exists(local, 'selection.snapshot.json') or
                    read_json(request, 'status.json').get('status') != 'awaiting_selection' or
                    read_json(local, 'pipeline-state.json').get('status') != 'awaiting_selection'):
                raise ValueError('preparation_stale')
            yield request, local
        finally:
            for descriptor in reversed(opened + roots):
                os.close(descriptor)

    def recommend(self, item):
        root = receipt = None
        # Lock only the finite local snapshot; never hold it while waiting on AI/PHP.
        with self.folders(item, lock=True) as (request, local):
            try:
                candidates = read_json(local, 'candidates.json')
                if (not isinstance(candidates, list) or
                        [row.get('id') for row in candidates if isinstance(row, dict)] != ['1', '2', '3']):
                    raise ValueError('three_candidates_required')
                overrides = []
                if exists(request, 'candidate-captions'):
                    captions = child_dir(request, 'candidate-captions')
                    try:
                        for candidate in candidates:
                            if exists(captions, candidate['id'] + '.json'):
                                row = read_json(captions, candidate['id'] + '.json')
                                if row.get('candidateId') != candidate['id']:
                                    raise ValueError('preparation_stale')
                                overrides.append({'id': candidate['id'], 'captions': row['captions'],
                                                  'captionsRevision': row['captionsRevision']})
                    finally:
                        os.close(captions)
                transcript = design_context(
                    read_json(local, 'transcript.source.json', 32 * 1024 * 1024),
                    candidates[0], overrides)['fullOriginalSermon']
                snapshot = dict(identity(item), owner=SHARED_OWNER,
                                candidateIds=['1', '2', '3'], candidateOverrides=overrides,
                                candidatesSha256=hashlib.sha256(encoded(candidates)).hexdigest(),
                                transcriptSha256=hashlib.sha256(encoded(transcript)).hexdigest())
                validate_overrides(snapshot, candidates, ['1', '2', '3'])
                snapshot_corrections(request, snapshot, candidates)
                root = mkdir(local, 'review-preparation', self.uid, self.gid)
                receipt = mkdir(root, item['preparationId'], self.uid, self.gid)
                immutable(receipt, 'request.json', snapshot, self.uid, self.gid)
            finally:
                for descriptor in (receipt, root):
                    if descriptor is not None:
                        os.close(descriptor)
        fresh = self.fresh(item)
        if fresh is None or fresh['state'] != 'recommendation':
            return None
        code = self.runner(item['id'], item['preparationId'])
        if code == 75:
            return None  # Job lock busy: defer to next timer tick; no paid receipt yet.
        with self.folders(item) as (request, local):
            root = child_dir(local, 'review-preparation')
            try:
                receipt = child_dir(root, item['preparationId'])
                try:
                    snapshot_corrections(request, snapshot, candidates)
                    # The renderer verifies/replays its paid receipt, never re-spends.
                    return validate_result(read_json(receipt, 'result.json'), candidates)
                finally:
                    os.close(receipt)
            finally:
                os.close(root)

    def design_state(self, item):
        with self.folders(item) as (_, local):
            pass
        root = open_dir(self.queue)
        request = design = revision = None
        try:
            request = child_dir(root, item['id'])
            design = child_dir(request, 'ai-design')
            revision = child_dir(design, item['preparationId'])
            record = read_json(revision, 'request.json')
            if record.get('projectId') != item['projectId'] or record.get('revision') != item['preparationId']:
                raise ValueError('preparation_stale')
            try:
                status = read_json(revision, 'status.json')
            except FileNotFoundError:
                return 'queued'
            if status.get('revision') != item['preparationId'] or status.get('status') not in {
                    'queued', 'processing', 'completed', 'failed'}:
                raise ValueError('invalid_design_status')
            return status['status']
        finally:
            for descriptor in (revision, design, request, root):
                if descriptor is not None:
                    os.close(descriptor)


def explicit_telegram_request(item):
    """Only a fresh authenticated send action can enroll an already-ready draft."""
    from queue_worker import QUEUE
    import stat
    try:
        validate_item(item)
        path = QUEUE / item['id'] / 'telegram-review-request.json'
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 1024:
                return False
            data = json.loads(os.read(fd, 1025), object_pairs_hook=unique_object)
        finally:
            os.close(fd)
        return data == identity(item)
    except (OSError, ValueError, TypeError, KeyError):
        return False


def notify_receipt(store, ledger, item, notify, now, *, newly_ready=False):
    if item['state'] not in {'ready', 'failed'}:
        return False
    key = item['projectId'] + ':' + item['preparationId'] + ':' + item['state']
    prior = ledger['receipts'].get(key, {})
    if prior.get('status') == 'sending':
        ledger['receipts'][key] = dict(prior, status='ambiguous')
        store.save(RECEIPTS, ledger)
        return False
    if prior and prior.get('status') != 'telegram_pending':
        if prior.get('status') != 'retry' or prior.get('attempts', 3) >= 3:
            return False
        try:
            if datetime.fromisoformat(prior['retryAt']) > now:
                return False
        except (ValueError, TypeError, KeyError):
            return False
    from telegram_review import enabled, enqueue
    if item['state'] == 'ready' and enabled():
        # Existing ready rows are never bulk backfilled; --enqueue-current is explicit.
        if (not newly_ready and prior.get('status') != 'telegram_pending'
                and not explicit_telegram_request(item)):
            return False
        # Queue only: rendering/network never run under this observer's lock.
        queued = enqueue(store, item)
        ledger['receipts'][key] = {'status': 'telegram_queued' if queued else 'telegram_pending',
                                  'state': 'ready'}
        # process() already holds .review-preparation.lock. No global/music lock wait.
        atomic_json(store.fd, RECEIPTS, ledger, store.uid, store.gid)
        return False
    if notify is None:
        return False  # Preparation never depends on Telegram readiness or OAuth.
    receipt = {'status': 'sending', 'state': item['state'],
               'attemptedAt': now.isoformat(), 'attempts': prior.get('attempts', 0) + 1}
    ledger['receipts'][key] = receipt
    store.save(RECEIPTS, ledger)  # Write-ahead delivery receipt: unknown outcomes never retry.
    title = ''.join(c for c in item['title'] if not unicodedata.category(c).startswith('C'))[:200]
    if item['state'] == 'ready':
        text = (f'설교 쇼츠 검수 준비 완료\n{title}\n선택 장면의 디자인·엔딩을 저장했습니다. '
                f'내용을 검수한 뒤 직접 최종 렌더를 요청해 주세요. 자동 렌더·업로드는 하지 않았습니다.\n'
                f'{ADMIN_URL}?projectId={item["projectId"]}')
    else:
        phase = ledger.get('failures', {}).get(item['projectId'] + ':' + item['preparationId'], 'preparation_failed')
        summary = {'recommendation_failed': 'AI 장면 추천을 완료하지 못했습니다.',
                   'design_failed': '디자인·엔딩 생성 또는 저장을 완료하지 못했습니다.',
                   'preparation_failed': '분석 또는 검수 준비를 완료하지 못했습니다.'}.get(
                       phase, '검수 준비를 완료하지 못했습니다.')
        text = (f'설교 쇼츠 검수 준비 실패\n{title}\n{summary} '
                f'자동 렌더·업로드는 하지 않았습니다. 관리페이지에서 상태를 확인해 주세요.\n'
                f'{ADMIN_URL}?projectId={item["projectId"]}')
    try:
        response = notify(text)
        if not isinstance(response, dict) or response.get('status') not in {'sent', 'retry', 'failed', 'ambiguous'}:
            raise ValueError('invalid_notification_result')
        receipt['status'] = response['status']
        if response['status'] == 'retry':
            delay = response.get('delay')
            if type(delay) not in (int, float) or not 1 <= delay <= 86400:
                raise ValueError('invalid_notification_retry')
            receipt['retryAt'] = (now + timedelta(seconds=delay)).isoformat()
        elif response['status'] == 'sent':
            receipt['messageId'] = response.get('messageId')
    except Exception:
        receipt['status'] = 'ambiguous'
    store.save(RECEIPTS, ledger)
    return receipt['status'] == 'sent'


def process(store, preparation, notify=None, now=None):
    """One finite tick; call under its own .review-preparation.lock, not automation lock."""
    now = now or datetime.now(timezone.utc)
    ledger = store.load(RECEIPTS, {'version': 1, 'receipts': {}})
    if (not isinstance(ledger, dict) or ledger.get('version') != 1 or
            not isinstance(ledger.get('receipts'), dict) or not isinstance(ledger.get('failures', {}), dict) or
            any(not isinstance(row, dict) for row in ledger['receipts'].values())):
        raise ValueError('invalid_preparation_ledger')
    outcomes, rank_budget = [], 1
    for original in preparation.bridge('scan')['items']:
        item = validate_item(original)
        if item['state'] == 'analysis':
            continue
        try:
            if item['state'] == 'recommendation':
                if not rank_budget:
                    continue
                rank_budget -= 1
                result = preparation.recommend(item)
                if result is None:
                    continue
                item = preparation.bridge('reserve', item, candidateId=result['candidateId'])
            if item['state'] == 'design':
                state = preparation.design_state(item)
                if state == 'completed':
                    item = preparation.bridge('apply', item)
                elif state == 'failed':
                    ledger.setdefault('failures', {})[item['projectId'] + ':' + item['preparationId']] = 'design_failed'
                    store.save(RECEIPTS, ledger)
                    item = preparation.bridge('fail', item, error='design_failed')
        except BlockingIOError:
            continue
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            try:
                failure = 'recommendation_failed' if item['state'] == 'recommendation' else 'design_failed'
                ledger.setdefault('failures', {})[item['projectId'] + ':' + item['preparationId']] = failure
                store.save(RECEIPTS, ledger)
                item = preparation.bridge('fail', item, error=failure)
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
                # A bridge interruption is not a ready receipt. Next scan reconciles.
                continue
        if item['state'] in {'ready', 'failed'}:
            # Recheck before delivery: a saved result may have been edited/deleted.
            fresh = preparation.fresh(item)
            if fresh is None or fresh['state'] != item['state']:
                continue
            notify_receipt(store, ledger, item, notify, now,
                           newly_ready=original['state'] != 'ready' and item['state'] == 'ready')
        outcomes.append(item['state'])
    return outcomes
