"""Opt-in, restart-safe Telegram video review and single-consumer approval gate.

Only the site PHP bridge can publish final selection. Delivery ambiguity is terminal:
Telegram has no client idempotency key, so an uncertain send is never retried.
"""
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import time
import unicodedata

from review_preparation import identity, validate_item

RECEIPTS = 'telegram-reviews.json'
CONSUMER = 'telegram-review-consumer.json'
LOCK = '.telegram-review-consumer.lock'
HASH = re.compile(r'[a-f0-9]{64}')
TOKEN = re.compile(r'[A-Za-z0-9_-]{32}')
TERMINAL = {'approved', 'rejected', 'stale', 'expired', 'failed', 'delivery-unknown',
            'music-changed'}
MUSIC_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,99}')
RECEIPT_FIELDS = {'state', 'projectId', 'id', 'preparationId', 'title', 'reviewHash'}


def enabled(env=os.environ):
    return env.get('SERMON_TELEGRAM_REVIEW_ENABLED') == '1'


def validate_receipt(value, item):
    if (not isinstance(value, dict) or set(value) != {
            'state', 'projectId', 'id', 'preparationId', 'title', 'reviewHash'} or
            value.get('state') not in {'snapshot-ready', 'approved', 'rejected', 'stale'} or
            identity(value) != identity(item) or not isinstance(value.get('title'), str) or
            len(value['title']) > 500 or not isinstance(value.get('reviewHash'), str) or
            not HASH.fullmatch(value['reviewHash'])):
        raise ValueError('invalid_telegram_bridge_receipt')
    return value


def validate_music_catalog(value, item):
    """PHP supplies only current verified local tracks, never media paths or URLs."""
    if not isinstance(value, dict) or set(value) != RECEIPT_FIELDS | {'tracks', 'musicId'}:
        raise ValueError('invalid_music_catalog')
    validate_receipt({key: value[key] for key in RECEIPT_FIELDS}, item)
    if (not isinstance(value['tracks'], list) or len(value['tracks']) > 500 or
            not isinstance(value['musicId'], str) or not MUSIC_ID.fullmatch(value['musicId'])):
        raise ValueError('invalid_music_catalog')
    seen = set()
    for track in value['tracks']:
        if (not isinstance(track, dict) or set(track) != {'id', 'label'} or
                not isinstance(track['id'], str) or not MUSIC_ID.fullmatch(track['id']) or
                track['id'] == 'none' or track['id'] in seen or
                not isinstance(track['label'], str) or not track['label'].strip() or
                len(track['label']) > 120 or re.search(r'[\x00-\x1f\x7f]', track['label'])):
            raise ValueError('invalid_music_catalog')
        seen.add(track['id'])
    return value


def validate_music_change(value, item):
    if not isinstance(value, dict) or set(value) != RECEIPT_FIELDS | {'replacement'}:
        raise ValueError('invalid_music_change')
    receipt = {key: value[key] for key in RECEIPT_FIELDS}
    if receipt['state'] == 'music-changed':
        validate_receipt(dict(receipt, state='snapshot-ready'), item)
        replacement = validate_item(value['replacement'])
        if (replacement['state'] != 'ready' or replacement['projectId'] != item['projectId'] or
                replacement['id'] != item['id'] or
                replacement['preparationId'] == item['preparationId']):
            raise ValueError('invalid_music_replacement')
    else:
        validate_receipt(receipt, item)
        if receipt['state'] != 'stale' or value['replacement'] is not None:
            raise ValueError('invalid_music_change')
    return value


def review_keyboard(row):
    return {'inline_keyboard': [
        [{'text': '승인하고 제작', 'callback_data': 'rv:a:' + row['token']}],
        [{'text': '배경음악 변경', 'callback_data': 'rv:m:' + row['token']}],
        [{'text': '이 배경음악 제거하고 변경', 'callback_data': 'rv:x:' + row['token']}]]}


def review_caption(row):
    title = ''.join(c for c in row['item']['title']
                    if not unicodedata.category(c).startswith('C'))[:200]
    return '검토용 영상 · 아직 최종 제작/업로드 전입니다.\n' + title


def load(store):
    value = store.load(RECEIPTS, {'version': 1, 'reviews': {}})
    if (not isinstance(value, dict) or value.get('version') != 1 or
            not isinstance(value.get('reviews'), dict)):
        raise ValueError('invalid_telegram_review_ledger')
    for key, row in value['reviews'].items():
        validate_item(row['item'])
        if (key != row['item']['projectId'] + ':' + row['item']['preparationId'] or
                not TOKEN.fullmatch(row.get('token', '')) or
                row.get('state') not in TERMINAL | {'queued', 'launching', 'rendering',
                    'sending', 'awaiting-approval', 'approving', 'rejecting', 'music-changing'}):
            raise ValueError('invalid_telegram_review_row')
    return value


def save(store, name, value):
    """Caller holds LOCK; never wait behind the global automation/music lock."""
    from queue_worker import atomic_json
    if name not in {RECEIPTS, CONSUMER}:
        raise ValueError('invalid_review_state_file')
    atomic_json(store.fd, name, value, store.uid, store.gid)


def enqueue(store, item, *, explicit=False, clock=time.time):
    validate_item(item)
    if item['state'] != 'ready':
        raise ValueError('review_not_ready')
    try:
        with store.lock(LOCK, nonblocking=True):
            ledger = load(store)
            key = item['projectId'] + ':' + item['preparationId']
            if key not in ledger['reviews']:
                token = secrets.token_urlsafe(24)
                if not TOKEN.fullmatch(token) or any(row['token'] == token for row in ledger['reviews'].values()):
                    raise ValueError('review_callback_id_collision')
                ledger['reviews'][key] = {
                    'item': dict(item), 'token': token,
                    'state': 'queued', 'createdAt': clock(), 'explicit': explicit}
                save(store, RECEIPTS, ledger)
            return True
    except BlockingIOError:
        return False  # Next finite observer tick retries enqueue, not a send.


class TelegramError(ValueError):
    def __init__(self, code='transport'):
        self.code = code
        super().__init__('telegram_' + str(code))  # Never include URL/token/API body.


class Bot:
    def __init__(self, env=os.environ):
        self.token = env['SERMON_AUTOMATION_TELEGRAM_TOKEN']
        self.chat = env['SERMON_AUTOMATION_TELEGRAM_CHAT_ID']
        if not re.fullmatch(r'-?[1-9][0-9]*', self.chat):
            raise ValueError('invalid_review_chat')
        self.approvers = set()
        raw = env.get('SERMON_TELEGRAM_REVIEW_APPROVER_IDS', '')
        if raw:
            if not re.fullmatch(r'[1-9][0-9]*(,[1-9][0-9]*)*', raw):
                raise ValueError('invalid_review_approvers')
            self.approvers = {int(value) for value in raw.split(',')}
        if int(self.chat) < 0 and not self.approvers:
            raise ValueError('group_review_requires_explicit_approvers')

    def request(self, method, payload, video=None):
        if method not in {'getWebhookInfo', 'getUpdates', 'sendVideo',
                          'sendMessage', 'answerCallbackQuery', 'editMessageReplyMarkup'}:
            raise ValueError('invalid_telegram_method')
        connection = http.client.HTTPSConnection('api.telegram.org', timeout=45 if video is not None else 10)
        try:
            if video is None:
                body = json.dumps(payload).encode()
                content_type = 'application/json'
            else:
                from telegram_review_render import video_bytes
                content = video_bytes(video)
                boundary = 'review-' + secrets.token_hex(16)
                parts = []
                for key, value in payload.items():
                    text = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list, bool)) else str(value)
                    parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"'
                                  f'\r\n\r\n{text}\r\n').encode())
                parts.extend([(f'--{boundary}\r\nContent-Disposition: form-data; name="video"; '
                               'filename="project-review.mp4"\r\nContent-Type: video/mp4\r\n\r\n').encode(),
                              content, f'\r\n--{boundary}--\r\n'.encode()])
                body = b''.join(parts)
                content_type = 'multipart/form-data; boundary=' + boundary
            connection.request('POST', '/bot' + self.token + '/' + method, body=body,
                               headers={'Content-Type': content_type})
            response = connection.getresponse()
            data = response.read(1024 * 1024 + 1)
            if len(data) > 1024 * 1024:
                raise TelegramError('response_limit')
            value = json.loads(data)
            if response.status != 200 or value.get('ok') is not True:
                raise TelegramError(response.status)
            return value['result']
        except (OSError, http.client.HTTPException, KeyError, json.JSONDecodeError):
            raise TelegramError() from None
        finally:
            connection.close()

    def authorized(self, callback, row):
        message, sender = callback.get('message', {}), callback.get('from', {})
        if not isinstance(message, dict) or not isinstance(sender, dict):
            return False
        chat, author, video = message.get('chat'), message.get('from'), message.get('video')
        if not all(isinstance(value, dict) for value in (chat, author, video)):
            return False
        if (type(chat.get('id')) is not int or str(chat['id']) != self.chat or
                row.get('chatId') != self.chat or
                type(sender.get('id')) is not int or sender.get('is_bot') is not False or
                type(message.get('message_id')) is not int or
                message.get('message_id') != row.get('messageId') or
                type(message.get('date')) is not int or message['date'] <= 0 or
                row.get('keyboardStatus') == 'editing' or
                row.get('keyboardStatus') == 'unknown' or
                message.get('edit_date') != row.get('keyboardEditDate') or
                ('keyboardCaption' in row and message.get('caption') != row['keyboardCaption']) or
                ('keyboardEntities' in row and message.get('caption_entities', []) != row['keyboardEntities']) or
                type(author.get('id')) is not int or author['id'] != row.get('botId') or
                message.get('from', {}).get('is_bot') is not True or
                message.get('video', {}).get('file_unique_id') != row.get('videoUniqueId')):
            return False
        if int(self.chat) > 0:
            return chat.get('type') == 'private' and sender['id'] == int(self.chat)
        return chat.get('type') in {'group', 'supergroup'} and sender['id'] in self.approvers


class Controller:
    def __init__(self, store, bridge, uid, gid, bot, *, env=os.environ,
                 queue=None, jobs=None, clock=time.time, launcher=None, is_active=None):
        from telegram_review_render import launch, active
        from queue_worker import JOBS, QUEUE
        self.store, self.bridge, self.uid, self.gid, self.bot = store, bridge, uid, gid, bot
        self.env, self.clock = env, clock
        self.queue, self.jobs = queue or QUEUE, jobs or JOBS
        self.launcher, self.is_active = launcher or launch, is_active or active
        self.ledger = None

    def save(self):
        save(self.store, RECEIPTS, self.ledger)

    def snapshot(self, row):
        receipt = validate_receipt(self.bridge('telegram-snapshot', row['item']), row['item'])
        if receipt['state'] != 'snapshot-ready':
            raise ValueError('review_stale')
        if row.get('reviewHash') and row['reviewHash'] != receipt['reviewHash']:
            raise ValueError('review_stale')
        row['reviewHash'] = receipt['reviewHash']
        return dict(row['item'], reviewHash=receipt['reviewHash'], token=row['token'])

    def message_once(self, row, key, text):
        if row.get(key):
            return
        row[key] = 'sending'
        self.save()
        try:
            result = self.bot.request('sendMessage', {'chat_id': self.bot.chat, 'text': text})
            row[key] = {'state': 'sent', 'messageId': result['message_id']}
        except Exception:
            row[key] = 'delivery-unknown'
        self.save()

    def decision(self, row):
        action = 'approve' if row['state'] == 'approving' else 'reject'
        try:
            receipt = validate_receipt(self.bridge('telegram-' + action, row['item'],
                                                   reviewHash=row['reviewHash']), row['item'])
        except Exception:
            # Local PHP publication is idempotent. Keep durable intent for recovery;
            # never claim approval if publication outcome was not confirmed.
            row['decisionError'] = 'bridge_unconfirmed'
            self.save()
            return
        expected = 'approved' if action == 'approve' else 'rejected'
        if receipt['reviewHash'] != row['reviewHash'] or receipt['state'] != expected:
            row['state'] = 'stale'
        else:
            row['state'] = expected
            row['decidedAt'] = self.clock()
        self.save()
        if row['state'] == expected:
            self.message_once(row, 'confirmation', '승인되었습니다. 최종 제작을 시작합니다.'
                              if action == 'approve' else '제작을 보류했습니다. 프로젝트에서 수정해 주세요.')

    def edit_keyboard(self, row, keyboard):
        # Ambiguous edits never authorize callbacks. A subsequent explicit
        # maintenance refresh can safely replace a keyboard, but never a video.
        row['keyboardStatus'] = 'editing'
        self.save()
        try:
            result = self.bot.request('editMessageReplyMarkup', {
                'chat_id': row['chatId'], 'message_id': row['messageId'], 'reply_markup': keyboard})
            if (not isinstance(result, dict) or result.get('message_id') != row['messageId'] or
                    str(result.get('chat', {}).get('id')) != row['chatId'] or
                    result.get('from', {}).get('id') != row['botId'] or
                    result.get('from', {}).get('is_bot') is not True or
                    result.get('video', {}).get('file_unique_id') != row['videoUniqueId'] or
                    result.get('caption') != review_caption(row) or
                    result.get('caption_entities', []) != [] or
                    (result.get('edit_date') is not None and
                     (type(result['edit_date']) is not int or result['edit_date'] <= 0))):
                raise ValueError('invalid_keyboard_receipt')
            row['keyboardEditDate'] = result.get('edit_date')
            row['keyboardCaption'] = result['caption']
            row['keyboardEntities'] = result.get('caption_entities', [])
            row['keyboardStatus'] = 'ready'
        except Exception:
            row['keyboardStatus'] = 'unknown'
        self.save()
        return row['keyboardStatus'] == 'ready'

    def music_alternative(self, row):
        """The bridge ranks verified suitable tracks; never guess from a label."""
        catalog = validate_music_catalog(self.bridge('telegram-music-list', row['item'],
                                         reviewHash=row['reviewHash']), row['item'])
        if catalog['state'] != 'snapshot-ready' or catalog['reviewHash'] != row['reviewHash']:
            row['state'] = 'stale'
            self.save()
            raise ValueError('music_review_stale')
        used = set(row.get('musicHistory', [])) | {catalog['musicId']}
        alternative = next((track['id'] for track in catalog['tracks']
                            if track['id'] not in used), None)
        if alternative is None:
            raise ValueError('no_eligible_music_alternative')
        return catalog['musicId'], alternative

    def music_confirmation(self, row, sender):
        current, _ = self.music_alternative(row)
        if current == 'none':
            raise ValueError('no_current_music_to_exclude')
        mapping, buttons = {}, []
        for label, action in (('제거 확인 · 앞으로 자동 선택에서 제외', 'exclude'), ('취소', 'cancel')):
            token = secrets.token_urlsafe(24)
            if token in mapping or not TOKEN.fullmatch(token):
                raise ValueError('music_callback_id_collision')
            mapping[token] = {'action': action}
            buttons.append([{'text': label, 'callback_data': 'rv:s:' + token}])
        row['musicMenu'] = {'senderId': sender, 'callbacks': mapping,
                            'excludeMusicId': current}
        self.save()
        return self.edit_keyboard(row, {'inline_keyboard': buttons})

    def begin_music_change(self, row, sender, query_id, *, exclude=False):
        current, alternative = self.music_alternative(row)
        if exclude and (current == 'none' or
                        row.get('musicMenu', {}).get('excludeMusicId') != current):
            raise ValueError('music_exclusion_target_changed')
        intent = {'musicId': alternative, 'requestId': secrets.token_hex(16),
                  'senderId': sender, 'callbackId': query_id, 'requestedAt': self.clock()}
        if exclude:
            intent['excludeMusicId'] = current
        row['musicHistory'] = sorted(set(row.get('musicHistory', [])) | {current, alternative})
        row['musicIntent'] = intent
        row['state'] = 'music-changing'
        self.save()  # Durable exact intent precedes the authoritative PHP transaction.
        self.music_change(row)

    def music_change(self, row):
        # Replay the SAME intent even after PHP has invalidated the old snapshot.
        # PHP must replay its committed receipt before checking current draft state.
        try:
            intent = row['musicIntent']
            optional = ({'excludeMusicId': intent['excludeMusicId']}
                        if 'excludeMusicId' in intent else {})
            result = validate_music_change(self.bridge('telegram-music-change', row['item'],
                reviewHash=row['reviewHash'], musicId=intent['musicId'],
                requestId=intent['requestId'], expiresAt=int(row['expiresAt']), **optional), row['item'])
            if result['reviewHash'] != row['reviewHash']:
                raise ValueError('music_review_hash_changed')
        except Exception:
            row['musicError'] = 'bridge_unconfirmed'
            self.save()
            return
        if result['state'] == 'stale':
            row['state'] = 'stale'
            self.save()
            return
        replacement = result['replacement']
        key = replacement['projectId'] + ':' + replacement['preparationId']
        if key not in self.ledger['reviews']:
            token = secrets.token_urlsafe(24)
            if any(other['token'] == token for other in self.ledger['reviews'].values()):
                raise ValueError('review_callback_id_collision')
            self.ledger['reviews'][key] = {
                'item': dict(replacement), 'token': token, 'state': 'queued',
                'createdAt': self.clock(), 'explicit': True, 'replaces': row['item']['preparationId'],
                'musicHistory': list(row.get('musicHistory', []))}
        row.update(state='music-changed', replacementKey=key, changedAt=self.clock())
        row.pop('musicMenu', None)
        self.save()  # New queue entry and invalidated old review are one atomic write.
        self.message_once(row, 'musicNotice', '배경음악을 변경했습니다. 새 검토 영상을 준비합니다. '
                          '새 영상에서 다시 승인하기 전에는 최종 제작하지 않습니다.')

    def refresh_keyboard(self, project_id):
        """Explicit one-project maintenance only; no polling/render/send/approval."""
        from project_lifecycle import PROJECT
        if not isinstance(project_id, str) or not PROJECT.fullmatch(project_id):
            raise ValueError('invalid_project_id')
        if not enabled(self.env) or self.env.get('SERMON_TELEGRAM_REVIEW_CONSUMER_CONFIRMED') != '1':
            return 'disabled'
        try:
            with self.store.lock(LOCK, nonblocking=True):
                if self.store.load(CONSUMER, {}).get('conflict'):
                    return 'consumer_conflict'
                webhook = self.bot.request('getWebhookInfo', {})
                if not isinstance(webhook, dict) or webhook.get('url') != '':
                    return 'consumer_conflict'
                self.ledger = load(self.store)
                matches = [row for row in self.ledger['reviews'].values()
                           if row['item']['projectId'] == project_id and
                           row['state'] == 'awaiting-approval' and
                           row.get('chatId') == self.bot.chat and self.clock() < row['expiresAt']]
                if len(matches) != 1:
                    return 'pending_review_not_unique'
                row = matches[0]
                self.snapshot(row)
                row.pop('musicMenu', None)
                # Rotate baseline opaque callbacks so an edit retry is not a
                # Telegram "message is not modified" ambiguity.
                token = secrets.token_urlsafe(24)
                if any(other['token'] == token for other in self.ledger['reviews'].values()):
                    raise ValueError('review_callback_id_collision')
                row['token'] = token
                self.save()
                return 'keyboard-updated' if self.edit_keyboard(row, review_keyboard(row)) else 'keyboard-unknown'
        except BlockingIOError:
            return 'busy'

    def request_weekday(self, callback, token):
        from queue_worker import atomic_json
        invalid = '유효하지 않은 제작 요청입니다.'
        message, sender = callback.get('message'), callback.get('from')
        if not isinstance(message, dict) or not isinstance(sender, dict):
            return invalid
        chat, author = message.get('chat'), message.get('from')
        if not isinstance(chat, dict) or not isinstance(author, dict):
            return invalid
        chat_id = int(self.bot.chat)
        if (chat.get('id') != chat_id or sender.get('is_bot') is not False or
                type(sender.get('id')) is not int or author.get('is_bot') is not True or
                str(author.get('id')) != self.bot.token.partition(':')[0] or
                type(message.get('message_id')) is not int or message.get('edit_date')):
            return invalid
        if chat_id > 0:
            if chat.get('type') != 'private' or sender['id'] != chat_id:
                return invalid
        elif chat.get('type') not in {'group', 'supergroup'} or sender['id'] not in self.bot.approvers:
            return invalid
        records = self.store.load('ledger.json', {}).get('records', {})
        record = next((r for r in records.values() if r.get('offerToken') == token), None)
        if not record or record.get('delivery') != 'telegram':
            return invalid
        receipt = record.get('notifications', {}).get('offer', {})
        if receipt.get('status') != 'sent' or receipt.get('messageId') != message['message_id']:
            return invalid
        duplicate = '이미 접수한 영상입니다. 중복 제작하지 않습니다.'
        if record['status'] != 'offered':
            return duplicate
        if not self.store.config()['enabled']:
            return '자동화가 꺼져 있어 제작을 시작할 수 없습니다.'
        intent = {'token': token, 'id': record['id'], 'messageId': receipt['messageId']}
        try:
            atomic_json(self.store.fd, 'weekday-' + token + '.json', intent,
                        os.getuid(), os.getgid(), replace=False)
        except FileExistsError:
            return duplicate
        return '쇼츠 제작 요청을 접수했습니다. 진행 상황을 알려드릴게요.'

    def callback(self, callback):
        answer = '유효하지 않거나 만료된 검토 요청입니다.'
        data = callback.get('data')
        match = re.fullmatch(r'rv:([armxs]):([A-Za-z0-9_-]{32})', data) if isinstance(data, str) else None
        weekday = re.fullmatch(r'make:([0-9a-f]{32})', data) if isinstance(data, str) else None
        if weekday:
            try:
                answer = self.request_weekday(callback, weekday[1])
            except (OSError, ValueError, KeyError, TypeError):
                answer = '접수 상태를 확인할 수 없습니다. 잠시 후 다시 눌러주세요.'
        row, choice = None, None
        if match:
            if match[1] == 's':
                for candidate in self.ledger['reviews'].values():
                    choice = candidate.get('musicMenu', {}).get('callbacks', {}).get(match[2])
                    if choice:
                        row = candidate
                        break
            else:
                row = next((item for item in self.ledger['reviews'].values()
                            if secrets.compare_digest(item['token'], match[2])), None)
        if row and self.bot.authorized(callback, row):
            query_id = callback.get('id')
            if not isinstance(query_id, str) or not 0 < len(query_id) <= 256:
                return
            # A durable chat acknowledgement precedes potentially slow bridge work.
            # Hash Telegram's event ID: retries cannot duplicate the chat message.
            event_key = hashlib.sha256(query_id.encode()).hexdigest()
            self.message_once(row, 'received:' + event_key,
                              '요청을 받았습니다. 현재 상태를 확인하고 처리하겠습니다.')
            menu = row.get('musicMenu')
            menu_authorized = not menu or (match[1] == 's' and
                                           menu['senderId'] == callback['from']['id'])
            if row['state'] in {'approved', 'rejected', 'music-changed'}:
                answer = '이미 처리한 검토 요청입니다.'
            elif row['state'] in {'approving', 'rejecting', 'music-changing'}:
                answer = '이미 요청을 처리 중입니다. 완료되면 알려드리겠습니다.'
            elif (row['state'] == 'awaiting-approval' and menu_authorized and
                  callback.get('id') not in row.get('handledMenuQueries', [])):
                if self.clock() >= row['expiresAt']:
                    row['state'] = 'expired'
                    self.save()
                else:
                    try:
                        self.snapshot(row)  # Recheck edits/captions/deletion on every menu action.
                    except Exception:
                        row['state'] = 'stale'
                        self.save()
                    else:
                        action = choice['action'] if choice else match[1]
                        if action not in {'a', 'r'}:
                            query_id = callback.get('id')
                            if not isinstance(query_id, str) or not 0 < len(query_id) <= 256:
                                return
                            row['handledMenuQueries'] = (row.get('handledMenuQueries', []) + [query_id])[-64:]
                            self.save()
                        if action in {'m', 'x', 'exclude'}:
                            try:
                                if action == 'x':
                                    if self.music_confirmation(row, callback['from']['id']):
                                        answer = '이 음악을 앞으로 자동 선택에서 제외할까요? 기존 영상은 유지됩니다.'
                                else:
                                    self.begin_music_change(row, callback['from']['id'],
                                                            callback['id'], exclude=action == 'exclude')
                                    answer = '음악 변경 요청을 처리하고 있습니다.'
                            except ValueError as error:
                                if str(error) == 'no_eligible_music_alternative':
                                    answer = '적합한 다른 음악이 없어 변경하지 않았습니다. 현재 설정을 유지합니다.'
                                elif str(error) == 'no_current_music_to_exclude':
                                    answer = '현재 배경음악이 없어 제거할 수 없습니다. 설정을 유지합니다.'
                                else:
                                    answer = '음악 목록을 확인하지 못했습니다. 현재 설정을 유지합니다.'
                            except Exception:
                                answer = '음악 목록을 확인하지 못했습니다. 현재 설정을 유지합니다.'
                        elif action == 'cancel':
                            row.pop('musicMenu', None)
                            self.save()
                            if self.edit_keyboard(row, review_keyboard(row)):
                                answer = '음악 변경을 취소했습니다.'
                        elif action in {'a', 'r'}:
                            row['state'] = 'approving' if action == 'a' else 'rejecting'
                            row['callbackId'] = callback.get('id')
                            row['decisionAt'] = self.clock()
                            self.save()
                            self.decision(row)
                            answer = ('요청을 처리했습니다.' if row['state'] in {'approved', 'rejected'}
                                      else '처리 결과를 아직 확인하지 못했습니다. 서버에서 다시 확인 중입니다.')
            if row['state'] == 'music-changing' and row.get('musicError'):
                answer = '음악 변경 결과를 아직 확인하지 못했습니다. 서버에서 다시 확인 중입니다.'
            # Successful decisions already send their own durable confirmation;
            # all other outcomes (including no alternatives/stale/cancel) need a
            # persistent chat reply, not just a transient callback toast.
            if row['state'] not in {'approved', 'rejected', 'music-changed'}:
                self.message_once(row, 'response:' + event_key, answer)
        query_id = callback.get('id')
        if isinstance(query_id, str) and 0 < len(query_id) <= 256:
            try:
                self.bot.request('answerCallbackQuery', {'callback_query_id': query_id, 'text': answer})
            except TelegramError:
                pass

    def final_outcome(self, row):
        from telegram_review_render import final_status
        try:
            status = final_status(row['item'], self.queue, self.jobs)
        except (OSError, ValueError, TypeError, KeyError):
            return  # Deleted/changed context is never reported as final success.
        if status.get('status') == 'failed':
            self.message_once(row, 'finalNotification', '승인한 프로젝트의 최종 제작에 실패했습니다. '
                              '관리페이지에서 상태를 확인해 주세요.')
            row['finalFailed'] = True
            self.save()
        elif status.get('status') == 'completed':
            self.message_once(row, 'finalNotification', '승인한 프로젝트의 최종 영상 제작이 완료되었습니다.')
            upload = status.get('youtubeUpload', {})
            if isinstance(upload, dict) and upload.get('status') == 'uploaded':
                self.message_once(row, 'uploadNotification', '승인한 프로젝트의 YouTube 비공개 업로드가 완료되었습니다.')
            elif isinstance(upload, dict) and upload.get('status') in {'failed', 'not_configured'}:
                self.message_once(row, 'uploadNotification', '최종 영상은 제작되었지만 YouTube 업로드를 완료하지 못했습니다. '
                                  '관리페이지에서 상태를 확인해 주세요.')

    def observe(self, row):
        from telegram_review_render import folder, stage, render_status, video_bytes, MAX_BYTES
        state = row['state']
        if state == 'music-changing':
            self.music_change(row)
            return
        if state == 'music-changed':
            self.message_once(row, 'musicNotice', '배경음악을 변경했습니다. 새 검토 영상을 준비합니다. '
                              '새 영상에서 다시 승인하기 전에는 최종 제작하지 않습니다.')
            return
        if state in {'approving', 'rejecting'}:
            self.decision(row)
            return
        if state == 'sending':
            row['state'] = 'delivery-unknown'
            self.save()
            return
        if state == 'awaiting-approval' and self.clock() >= row['expiresAt']:
            row['state'] = 'expired'
            self.save()
            return
        if state in {'approved', 'rejected'}:
            self.message_once(row, 'confirmation', '승인되었습니다. 최종 제작을 시작합니다.'
                              if state == 'approved' else '제작을 보류했습니다. 프로젝트에서 수정해 주세요.')
            return
        if state in {'failed', 'delivery-unknown'}:
            self.message_once(row, 'failureNotice', '검토 영상 준비/전송을 확인하지 못했습니다. '
                              '승인·최종 제작은 실행하지 않았습니다. 관리자에서 확인해 주세요.')
            return
        if state in TERMINAL | {'awaiting-approval'}:
            return
        try:
            if state == 'queued':
                item = self.snapshot(row)
                stage(item, self.uid, self.gid, self.queue, self.jobs)
                from telegram_review_render import read_snapshot
                row['autoUploadYoutube'] = read_snapshot(item, self.queue)['selection'].get('autoUploadYoutube', False)
                row['state'] = 'launching'
                self.save()
                row['unit'] = self.launcher(item, self.uid, self.gid)
                row['state'] = 'rendering'
                self.save()
                return
            if state == 'launching':
                raise ValueError('review_launch_unconfirmed')  # Never kill/relaunch another unit.
            target = folder(row['item'], self.jobs)
            status = render_status(row['item'], self.jobs)
            if status.get('state') != 'ready':
                if status.get('state') == 'failed' or not self.is_active(row['unit']):
                    raise ValueError('review_render_failed')
                return
            if status.get('reviewHash') != row['reviewHash']:
                raise ValueError('review_stale')
            self.snapshot(row)  # The saved draft/captions must still match exactly.
            output = target / 'review.mp4'
            content = video_bytes(output)
            if (not 0 < len(content) < MAX_BYTES or len(content) != status.get('bytes') or
                    hashlib.sha256(content).hexdigest() != status.get('sha256')):
                raise ValueError('invalid_review_video')
            row['state'] = 'sending'
            row['attemptedAt'] = self.clock()
            self.save()
            result = self.bot.request('sendVideo', {
                'chat_id': self.bot.chat, 'supports_streaming': True,
                'caption': review_caption(row),
                'reply_markup': review_keyboard(row)}, video=output)
            if (type(result.get('message_id')) is not int or
                    str(result.get('chat', {}).get('id')) != self.bot.chat or
                    type(result.get('from', {}).get('id')) is not int or
                    result.get('from', {}).get('is_bot') is not True or
                    not isinstance(result.get('video', {}).get('file_unique_id'), str) or
                    not result['video']['file_unique_id']):
                raise TelegramError('invalid_delivery_receipt')
            row.update(state='awaiting-approval', chatId=self.bot.chat, messageId=result['message_id'],
                       botId=result['from']['id'], videoUniqueId=result['video']['file_unique_id'],
                       sentAt=self.clock(), expiresAt=self.clock() + 48 * 3600)
            self.save()
        except Exception as error:
            row['state'] = 'delivery-unknown' if row['state'] == 'sending' else (
                'stale' if str(error) == 'review_stale' else 'failed')
            row['error'] = 'review_delivery_unconfirmed' if row['state'] == 'delivery-unknown' else 'review_failed'
            self.save()
            self.message_once(row, 'failureNotice', '검토 영상 준비/전송을 확인하지 못했습니다. '
                              '승인·최종 제작은 실행하지 않았습니다. 관리자에서 확인해 주세요.')

    def tick(self):
        if not enabled(self.env):
            return 'disabled'
        if self.env.get('SERMON_TELEGRAM_REVIEW_CONSUMER_CONFIRMED') != '1':
            return 'consumer_not_confirmed'
        try:
            with self.store.lock(LOCK, nonblocking=True):
                consumer = self.store.load(CONSUMER, {'version': 1, 'offset': 0})
                if consumer.get('conflict'):
                    return 'consumer_conflict'
                if type(consumer.get('offset')) is not int or consumer['offset'] < 0:
                    raise ValueError('invalid_consumer_offset')
                try:
                    webhook = self.bot.request('getWebhookInfo', {})
                    if not isinstance(webhook, dict) or webhook.get('url') != '':
                        consumer['conflict'] = 'webhook_configured'
                        save(self.store, CONSUMER, consumer)
                        return 'consumer_conflict'
                    # No deleteWebhook/setWebhook, ever. Parent must inspect other consumers.
                    updates = self.bot.request('getUpdates', {
                        'offset': consumer['offset'], 'limit': 10, 'timeout': 0,
                        'allowed_updates': ['callback_query']})
                except TelegramError as error:
                    if error.code == 409:
                        consumer['conflict'] = 'another_consumer'
                        save(self.store, CONSUMER, consumer)
                        return 'consumer_conflict'
                    return 'telegram_unavailable'
                if not isinstance(updates, list) or len(updates) > 10:
                    raise ValueError('invalid_updates')
                self.ledger = load(self.store)
                for update in updates:
                    update_id = update.get('update_id')
                    if type(update_id) is not int or update_id < 0:
                        raise ValueError('invalid_update_id')
                    if update_id < consumer['offset']:
                        continue
                    if isinstance(update.get('callback_query'), dict):
                        self.callback(update['callback_query'])
                    consumer['offset'] = update_id + 1
                    save(self.store, CONSUMER, consumer)
                # One active render/send per tick, bounded and independent of global worker.
                rows = list(self.ledger['reviews'].values())
                active = next((row for row in rows if row['state'] in {
                    'launching', 'rendering', 'sending', 'approving', 'rejecting', 'music-changing'}), None)
                pending_notice = next((row for row in rows if (
                    row['state'] in {'approved', 'rejected'} and not row.get('confirmation') or
                    row['state'] == 'music-changed' and not row.get('musicNotice') or
                    row['state'] in {'failed', 'delivery-unknown'} and not row.get('failureNotice'))), None)
                selected = active or pending_notice or next((row for row in rows if row['state'] == 'queued'), None)
                if selected:
                    self.observe(selected)
                for row in rows:
                    if row['state'] == 'awaiting-approval' and self.clock() >= row['expiresAt']:
                        row['state'] = 'expired'
                        self.save()
                watching = [row for row in rows if row['state'] == 'approved' and not row.get('finalFailed') and (
                    not row.get('finalNotification') or
                    row.get('autoUploadYoutube') and not row.get('uploadNotification'))]
                if watching:
                    cursor = consumer.get('finalCursor', 0)
                    if type(cursor) is not int or cursor < 0:
                        raise ValueError('invalid_final_observer_cursor')
                    self.final_outcome(watching[cursor % len(watching)])
                    consumer['finalCursor'] = cursor + 1
                    save(self.store, CONSUMER, consumer)
                return 'observed'
        except BlockingIOError:
            return 'busy'
