"""Opt-in private uploads for newly snapshotted outputs; no legacy backfill.

Receipts live beside immutable selections, not in web status. Lost initiation
responses are terminal: videos.insert has no idempotency key. A known session is
always queried before sending bytes again; an expired session is never replaced.
"""
from contextlib import contextmanager
import hashlib
import json
import os
import re
import time

from review_handoff import (MAX_VIDEO, child_dir, deletion_requested, open_dir,
                            read_record, regular, stamp, utcnow)
import youtube_oauth as oauth

INTENT = 'youtube-upload.intent.json'
RECEIPT = 'youtube-upload.receipt.json'
CHUNK = 8 * 1024 * 1024  # Multiple of YouTube's required 256 KiB.
VIDEO_ID = re.compile(r'[A-Za-z0-9_-]{11}\Z')


def digest(record):
    return hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode()).hexdigest()


def enroll(local, selection):
    """Only called when a new immutable snapshot is first created by this worker."""
    if selection.get('autoUploadYoutube') is True:
        durable(local, INTENT, {'version': 1, 'selectionSha256': digest(selection)})


def durable(folder, filename, record):
    from queue_worker import atomic_json
    # Receipts/session URLs never belong to the site or a browser status response.
    atomic_json(folder, filename, record, os.getuid(), os.getgid())
    os.fsync(folder)


def state(selection, eligible=True):
    if selection.get('autoUploadYoutube') is not True:
        return {'status': 'disabled', 'privacyStatus': 'private'}
    if not eligible:
        return {'status': 'disabled', 'privacyStatus': 'private', 'errorCode': 'legacy_not_enrolled'}
    return {'status': 'pending' if oauth.configured() else 'not_configured',
            'privacyStatus': 'private'}


def public(receipt):
    result = {'status': receipt['status'], 'privacyStatus': 'private'}
    for key in ('videoId', 'uploadedAt', 'errorCode', 'retryAt'):
        if key in receipt:
            result[key] = receipt[key]
    if 'videoId' in result:
        result['url'] = 'https://www.youtube.com/watch?v=' + result['videoId']
    return result


@contextmanager
def output(local, identity, review_path):
    """Only renderer-verified files or their matching retained review copies."""
    completion = read_record(local, 'preview.completion.json', identity)
    root = bundle = video = None
    try:
        try:
            root = open_dir(review_path)
        except FileNotFoundError:
            pass
        try:
            video = regular(local, 'preview.mp4', MAX_VIDEO)
        except FileNotFoundError:
            if root is None:
                raise
            bundle = child_dir(root, identity)
            if read_record(bundle, 'review.json', identity) != completion:
                raise oauth.UploadError('output_completion_mismatch')
            video = regular(bundle, 'preview.mp4', MAX_VIDEO)
        yield video, root, completion
    finally:
        for fd in (video, bundle, root):
            if fd is not None:
                os.close(fd)


def cancel_check(request, parent, local, identity, parent_id, review, video=None):
    from project_lifecycle import guard, guard_local
    guard(request)
    guard_local(parent)
    guard_local(local)
    if review is not None and (deletion_requested(review, identity)
                               or deletion_requested(review, parent_id)):
        raise oauth.UploadError('output_deleted')
    if video is not None and os.fstat(video).st_nlink != 1:
        raise oauth.UploadError('output_removed')



def fingerprint(video, cancel):
    before = os.fstat(video)
    hashed = hashlib.sha256()
    os.lseek(video, 0, os.SEEK_SET)
    while True:
        cancel()
        chunk = os.read(video, 1024 * 1024)
        if not chunk:
            break
        hashed.update(chunk)
    after = os.fstat(video)
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise oauth.UploadError('output_changed')
    return {'size': before.st_size, 'sha256': hashed.hexdigest()}


def response(receipt, status, headers, data, size):
    if status in (200, 201):
        record = oauth.decode(data)
        identity = record.get('id')
        if (not isinstance(identity, str) or not VIDEO_ID.fullmatch(identity)
                or record.get('status', {}).get('privacyStatus') != 'private'):
            raise oauth.UploadError('unverified_upload_completion')
        receipt.update(status='uploaded', videoId=identity, uploadedAt=stamp(utcnow()))
        receipt.pop('errorCode', None)
        receipt.pop('retryAt', None)
        return size
    if status == 308:
        value = headers.get('range')
        match = re.fullmatch(r'bytes=0-(\d+)', value) if isinstance(value, str) else None
        if value is not None and not match:
            raise oauth.UploadError('invalid_upload_range')
        offset = int(match.group(1)) + 1 if match else 0
        if offset >= size:
            raise oauth.UploadError('uncertain_upload_completion')
        receipt.update(status='uploading', offset=offset)
        return offset
    if status in (404, 410):
        raise oauth.UploadError('upload_session_expired_no_reinsert')
    raise oauth.UploadError('upload_http_' + str(status), status in (401, 408, 429) or status >= 500)


def advance(local, request, parent, identity, parent_id, selection, review_path):
    """One status probe + at most one chunk per tick. All failures are upload-only."""
    from queue_worker import read_json
    receipt = None
    try:
        try:
            receipt = read_json(local, RECEIPT)
        except FileNotFoundError:
            pass
        if receipt is not None:
            if not isinstance(receipt, dict) or receipt.get('version') != 1:
                raise oauth.UploadError('invalid_upload_receipt')
            if receipt.get('status') == 'uploaded':
                return public(receipt), False
            if receipt.get('status') == 'failed' and not receipt.get('retryable'):
                return public(receipt), False
            if receipt.get('retryAt', 0) > time.time():
                return public(receipt), False
            if receipt.get('phase') == 'initiating' and not receipt.get('session'):
                raise oauth.UploadError('upload_initiation_uncertain_no_reinsert')
        if not oauth.configured():
            return state(selection), False
        with output(local, identity, review_path) as (video, review, completion):
            original = os.fstat(video)

            def cancel():
                cancel_check(request, parent, local, identity, parent_id, review, video)
                current = os.fstat(video)
                if (current.st_size, current.st_mtime_ns) != (original.st_size, original.st_mtime_ns):
                    raise oauth.UploadError('output_changed')

            cancel()
            binding = fingerprint(video, cancel)
            size = binding['size']
            if receipt is None:
                receipt = {'version': 1, 'status': 'pending', 'file': binding,
                           'selectionSha256': digest(selection), 'attempts': 0}
            if receipt.get('file') != binding or receipt.get('selectionSha256') != digest(selection):
                raise oauth.UploadError('upload_snapshot_changed')
            with oauth.authorized(cancel) as (auth, channel):
                if receipt.get('channelId', channel) != channel:
                    raise oauth.UploadError('upload_channel_changed')
                receipt.update(channelId=channel, attempts=receipt.get('attempts', 0) + 1)
                if not receipt.get('session'):
                    # Persist BEFORE POST: a crash/lost Location must never lead to another insert.
                    receipt.update(status='uploading', phase='initiating')
                    durable(local, RECEIPT, receipt)
                    title = selection.get('design', {}).get('title', completion.get('title', 'Sermon short'))
                    title = ''.join(c for c in title if ord(c) >= 32 and c not in '<>')[:100].strip()
                    body = json.dumps({'snippet': {'title': title or 'Sermon short',
                                                  'description': completion.get('musicAttribution', '')[:4500]},
                                       'status': {'privacyStatus': 'private'}}, ensure_ascii=False).encode()
                    cancel()
                    code, headers, data = oauth.request('POST', oauth.INSERT_URL,
                        dict(auth, **{'Content-Type': 'application/json; charset=UTF-8',
                                      'X-Upload-Content-Length': str(size), 'X-Upload-Content-Type': 'video/mp4'}), body)
                    if code not in (200, 201):
                        raise oauth.UploadError('upload_initiation_failed_no_reinsert')
                    receipt.update(session=oauth.session_url(headers.get('location')), phase='transferring')
                    durable(local, RECEIPT, receipt)
                session = oauth.session_url(receipt['session'])
                cancel()
                code, headers, data = oauth.request('PUT', session,
                    dict(auth, **{'Content-Length': '0', 'Content-Range': 'bytes */' + str(size)}))
                offset = response(receipt, code, headers, data, size)
                durable(local, RECEIPT, receipt)
                if receipt['status'] != 'uploaded':
                    cancel()
                    os.lseek(video, offset, os.SEEK_SET)
                    chunk = os.read(video, min(CHUNK, size - offset))
                    if len(chunk) != min(CHUNK, size - offset):
                        raise oauth.UploadError('output_changed')
                    cancel()
                    code, headers, data = oauth.request('PUT', session,
                        dict(auth, **{'Content-Type': 'video/mp4', 'Content-Length': str(len(chunk)),
                                      'Content-Range': f'bytes {offset}-{offset + len(chunk) - 1}/{size}'}), chunk)
                    response(receipt, code, headers, data, size)
                    receipt.pop('errorCode', None)
                    receipt.pop('retryAt', None)
                    durable(local, RECEIPT, receipt)
            return public(receipt), True
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        code = exc.code if isinstance(exc, oauth.UploadError) else 'upload_unavailable'
        if receipt is None or not isinstance(receipt, dict):
            receipt = {'version': 1, 'attempts': 0}
        retryable = (isinstance(exc, oauth.UploadError) and exc.retryable
                     and receipt.get('attempts', 0) < 10
                     and (receipt.get('session') or receipt.get('phase') != 'initiating'))
        receipt.update(status='failed', errorCode=code, retryable=bool(retryable))
        receipt.pop('retryAt', None)
        if retryable:
            receipt['retryAt'] = time.time() + min(3600, 30 * 2 ** min(receipt.get('attempts', 0), 7))
        durable(local, RECEIPT, receipt)
        return public(receipt), True


def process_completed(request, local, jobs, job_id, status, site_uid, site_gid, review_path):
    """Completed rendering remains completed even when OAuth/upload fails."""
    from pipeline_queue import selected_job_id
    from project_lifecycle import guard
    from queue_worker import atomic_json, read_json
    guard(request)
    try:
        selection = read_json(local, 'selection.snapshot.json')
    except FileNotFoundError:
        return False
    eligible = False
    try:
        intent = read_json(local, INTENT)
        eligible = intent == {'version': 1, 'selectionSha256': digest(selection)}
    except FileNotFoundError:
        pass
    opted = selection.get('autoUploadYoutube') is True
    if not opted:
        return False  # Preserve existing disabled completion records byte-for-byte.
    changed, worked = dict(status), False
    identities = selection.get('candidateIds')
    if identities is None:
        identities = [selection.get('candidateId')]
    results = [dict(row) for row in status.get('results', [])]
    states = []
    for candidate in identities:
        identity = selected_job_id(job_id, candidate) if 'candidateIds' in selection else job_id
        child = None
        try:
            if not opted or not eligible:
                value = state(selection, eligible)
            elif worked:
                value = next((row.get('youtubeUpload', state(selection)) for row in results
                              if row.get('id') == identity), state(selection))
            else:
                child = child_dir(jobs, identity) if identity != job_id else os.dup(local)
                value, attempted = advance(child, request, local, identity, job_id, selection, review_path)
                worked = worked or attempted
            states.append(value)
            for row in results:
                if row.get('id') == identity:
                    row['youtubeUpload'] = value
        except (OSError, ValueError, TypeError):
            states.append({'status': 'failed', 'privacyStatus': 'private', 'errorCode': 'upload_unavailable'})
        finally:
            if child is not None:
                os.close(child)
    if results:
        changed['results'] = results
    # Multi-output parent is uploaded only when every requested output is uploaded.
    priorities = ('uploading', 'pending', 'failed', 'not_configured', 'disabled', 'uploaded')
    changed['youtubeUpload'] = next((s for kind in priorities for s in states if s['status'] == kind),
                                    state(selection, False))
    guard(request)  # Never overwrite a racing project deletion with completed status.
    if changed != status:
        atomic_json(request, 'status.json', changed, site_uid, site_gid)
    return worked
