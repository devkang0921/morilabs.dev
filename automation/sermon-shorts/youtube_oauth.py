"""Fixed private OAuth contract; stdlib HTTPS only, never log provider bodies/secrets."""
from contextlib import contextmanager
import fcntl
import http.client
import json
import math
import os
from pathlib import Path
import re
import stat
import time
from urllib.parse import urlencode, urlsplit

from review_handoff import open_dir, regular

OAUTH_ROOT = Path('/home/xn--9d0b27ilqohhkr7l/youtube-oauth')
TOKEN_URL = 'https://oauth2.googleapis.com/token'
CHANNEL_URL = 'https://www.googleapis.com/youtube/v3/channels?part=id,snippet&mine=true'
INSERT_URL = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status'
CHANNEL_ID = re.compile(r'UC[A-Za-z0-9_-]{22}\Z')
LIMIT = 1024 * 1024


class UploadError(ValueError):
    def __init__(self, code, retryable=False):
        super().__init__(code)
        self.code, self.retryable = code, retryable


def session_url(url):
    if not isinstance(url, str) or len(url) > 16384 or any(ord(c) < 33 for c in url):
        raise UploadError('invalid_upload_endpoint')
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or parsed.netloc not in ('www.googleapis.com', 'youtube.googleapis.com')
            or parsed.path != '/upload/youtube/v3/videos' or not parsed.query or parsed.fragment):
        raise UploadError('invalid_upload_endpoint')
    return url


def request(method, url, headers=None, body=b''):
    """No redirects, proxies, user-provided hosts, unbounded bodies or error text."""
    if url not in (TOKEN_URL, CHANNEL_URL, INSERT_URL):
        session_url(url)
    parsed = urlsplit(url)
    connection = http.client.HTTPSConnection(parsed.hostname, timeout=30)
    try:
        connection.request(method, parsed.path + '?' + parsed.query if parsed.query else parsed.path,
                           body=body, headers=headers or {})
        response = connection.getresponse()
        data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise UploadError('provider_response_too_large')
        return response.status, {k.lower(): v for k, v in response.getheaders()}, data
    except (OSError, http.client.HTTPException):
        raise UploadError('provider_connection_interrupted', True) from None
    finally:
        connection.close()


def decode(data):
    try:
        value = json.loads(data)
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (ValueError, UnicodeError):
        raise UploadError('invalid_provider_response') from None


def secret_file(folder, name):
    fd = regular(folder, name, 65536)
    try:
        info = os.fstat(fd)
        if stat.S_IMODE(info.st_mode) != 0o600:
            raise UploadError('oauth_file_permissions')
        with os.fdopen(os.dup(fd), 'rb') as stream:
            return decode(stream.read()), info
    finally:
        os.close(fd)


def text(value, limit=8192):
    return isinstance(value, str) and 0 < len(value) <= limit and not any(ord(c) < 32 for c in value)


def credentials(folder):
    config, _ = secret_file(folder, 'config.json')
    tokens, info = secret_file(folder, 'tokens.json')
    if (not all(text(config.get(k)) for k in ('client_id', 'client_secret', 'redirect_uri'))
            or not CHANNEL_ID.fullmatch(str(config.get('expected_channel_id', '')))
            or not text(tokens.get('refresh_token'))
            or tokens.get('channel_id') != config['expected_channel_id']
            or not isinstance(tokens.get('channel_title'), str)
            or len(tokens['channel_title']) > 1000
            or not isinstance(tokens.get('access_token'), str)
            or (tokens['access_token'] and not text(tokens['access_token']))
            or isinstance(tokens.get('expires_at'), bool)
            or not isinstance(tokens.get('expires_at'), (int, float))
            or not math.isfinite(tokens['expires_at']) or tokens['expires_at'] < 0):
        raise UploadError('oauth_not_configured')
    return config, tokens, info


@contextmanager
def locked():
    folder = open_dir(OAUTH_ROOT)
    lock = None
    try:
        if stat.S_IMODE(os.fstat(folder).st_mode) & 0o022:
            raise UploadError('oauth_directory_permissions')
        lock = os.open('.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                       0o600, dir_fd=folder)
        info = os.fstat(lock)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
            raise UploadError('oauth_lock_permissions')
        # PHP and the worker must lock this same stable inode, never replace it.
        # A worker-created lock must remain accessible to the site account.
        os.fchown(lock, os.fstat(folder).st_uid, os.fstat(folder).st_gid)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield folder
    finally:
        if lock is not None:
            os.close(lock)
        os.close(folder)


def configured():
    try:
        with locked() as folder:
            credentials(folder)
        return True
    except (OSError, ValueError, TypeError, OverflowError):
        return False


def save_tokens(folder, tokens, info):
    from queue_worker import atomic_json
    atomic_json(folder, 'tokens.json', tokens, info.st_uid, info.st_gid)
    os.fsync(folder)


@contextmanager
def authorized(cancel):
    """One bounded upload transaction shares PHP's refresh/disconnect lock."""
    try:
        with locked() as folder:
            cancel()
            config, tokens, info = credentials(folder)
            if not tokens['access_token'] or tokens['expires_at'] <= time.time() + 60:
                body = urlencode({'client_id': config['client_id'], 'client_secret': config['client_secret'],
                                  'refresh_token': tokens['refresh_token'], 'grant_type': 'refresh_token'}).encode()
                status, _, data = request('POST', TOKEN_URL,
                                          {'Content-Type': 'application/x-www-form-urlencoded'}, body)
                if status != 200:
                    raise UploadError('oauth_refresh_failed', status == 429 or status >= 500)
                refreshed = decode(data)
                lifetime = refreshed.get('expires_in')
                if (not text(refreshed.get('access_token')) or isinstance(lifetime, bool)
                        or not isinstance(lifetime, (int, float)) or not 60 <= lifetime <= 86400):
                    raise UploadError('invalid_oauth_refresh')
                tokens.update(access_token=refreshed['access_token'], expires_at=time.time() + lifetime)
                if 'refresh_token' in refreshed:
                    if not text(refreshed['refresh_token']):
                        raise UploadError('invalid_oauth_refresh')
                    tokens['refresh_token'] = refreshed['refresh_token']
                cancel()
                save_tokens(folder, tokens, info)
            cancel()
            headers = {'Authorization': 'Bearer ' + tokens['access_token']}
            status, _, data = request('GET', CHANNEL_URL, headers)
            if status != 200:
                if status == 401:
                    tokens['expires_at'] = 0
                    save_tokens(folder, tokens, info)
                raise UploadError('channel_verification_failed', status == 401 or status == 429 or status >= 500)
            items = decode(data).get('items')
            if (not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict)
                    or items[0].get('id') != config['expected_channel_id']):
                raise UploadError('channel_mismatch')
            cancel()
            yield headers, config['expected_channel_id']
    except BlockingIOError:
        raise UploadError('oauth_busy', True) from None
    except (FileNotFoundError, PermissionError):
        raise UploadError('oauth_not_configured') from None
