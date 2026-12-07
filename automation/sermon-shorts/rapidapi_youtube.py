"""Bounded RapidAPI ingestion. Receipts and signed URLs stay in the private job."""
import fcntl
import http.client
import ipaddress
import json
import os
from pathlib import Path
import queue
import re
import socket
import ssl
import stat
import tempfile
import threading
import time
from urllib.parse import urlencode, urljoin, urlsplit

from youtube_source import LIMIT, YouTubeIngestionError

API_HOST = 'youtube-info-download-api.p.rapidapi.com'
RECEIPT = 'youtube-preparation.json'
JSON_LIMIT = 1024 * 1024
PREPARE_SECONDS = 1200
DOWNLOAD_SECONDS = 1200
SOCKET_SECONDS = 30
POLL_SECONDS = 3
REDIRECT_LIMIT = 3


def fail(code='youtube_download_failed'):
    raise YouTubeIngestionError(code) from None


def remaining(deadline):
    value = deadline - time.monotonic()
    if value <= 0:
        fail('youtube_timeout')
    return min(SOCKET_SECONDS, value)


def validate_url(value, api=False):
    if not isinstance(value, str) or not value or len(value) > 8192:
        fail('youtube_unsafe_response')
    if any(ord(char) <= 32 or ord(char) >= 127 for char in value):
        fail('youtube_unsafe_response')
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ''
        allowed = host == API_HOST if api else (
            host == 'savenow.to' or host.endswith('.savenow.to'))
        if (parsed.scheme != 'https' or not allowed or parsed.username is not None or
                parsed.password is not None or parsed.port is not None or parsed.fragment or
                not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)*', host)):
            fail('youtube_unsafe_response')
    except ValueError:
        fail('youtube_unsafe_response')
    return parsed


def public_addresses(host, deadline):
    # getaddrinfo itself has no timeout. A daemon bounds even a stuck OS resolver.
    result = queue.Queue(maxsize=1)
    def resolve():
        try:
            result.put(socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM))
        except Exception:
            result.put(None)
    threading.Thread(target=resolve, daemon=True).start()
    try:
        records = result.get(timeout=remaining(deadline))
    except queue.Empty:
        fail('youtube_timeout')
    if not records:
        fail()
    for family, socktype, proto, _, address in records:
        ip = ipaddress.ip_address(address[0])
        # Reject mixed public/private DNS answers as well as mapped IPv6 tricks.
        if (family not in (socket.AF_INET, socket.AF_INET6) or not ip.is_global or
                ip.is_multicast or ip.is_reserved or
                getattr(ip, 'ipv4_mapped', None) is not None or
                getattr(ip, 'sixtofour', None) is not None or getattr(ip, 'teredo', None) is not None):
            fail('youtube_unsafe_response')
    return records


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, deadline):
        super().__init__(host, timeout=remaining(deadline), context=ssl.create_default_context())
        self.deadline = deadline
        self._deadline_timer = None
        self._network_socket = None

    def expire(self):
        # Socket inactivity timeouts alone cannot stop a slow-drip header/body.
        # Retain this reference even when http.client detaches a close-delimited
        # response socket; shutdown also interrupts its outstanding file reader.
        if self._network_socket is not None:
            try:
                self._network_socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def finish(self):
        if self._deadline_timer is not None:
            self._deadline_timer.cancel()
        self.close()

    def connect(self):
        records = public_addresses(self.host, self.deadline)
        # Connect to the validated numeric address, never resolve again. TLS still
        # verifies the original allowlisted hostname, including SNI.
        family, socktype, proto, _, address = records[0]
        raw = socket.socket(family, socktype, proto)
        try:
            raw.settimeout(remaining(self.deadline))
            raw.connect(address)
            raw.settimeout(remaining(self.deadline))
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
            self._network_socket = self.sock
            self._deadline_timer = threading.Timer(max(0, self.deadline - time.monotonic()), self.expire)
            self._deadline_timer.daemon = True
            self._deadline_timer.start()
        except BaseException:
            raw.close()
            raise


def open_response(url, deadline, key=None):
    api = key is not None
    for attempt in range(REDIRECT_LIMIT + 1):
        parsed = validate_url(url, api=api)
        headers = {'Accept': 'application/json' if api else '*/*',
                   'Accept-Encoding': 'identity', 'User-Agent': 'sermon-shorts/1'}
        if api:
            headers.update({'x-rapidapi-key': key, 'x-rapidapi-host': API_HOST})
        connection = PinnedHTTPSConnection(parsed.hostname, deadline)
        response = None
        try:
            target = parsed.path or '/'
            if parsed.query:
                target += '?' + parsed.query
            connection.request('GET', target, headers=headers)
            connection.sock.settimeout(remaining(deadline))
            response = connection.getresponse()
            remaining(deadline)
            if response.status in (301, 302, 303, 307, 308):
                # Even same-host authenticated redirects are denied. Signed CDN
                # redirects are allowed only after validating each new host/DNS.
                if api or attempt == REDIRECT_LIMIT:
                    fail('youtube_unsafe_response')
                location = response.getheader('Location')
                if not location:
                    fail('youtube_unsafe_response')
                url = urljoin(url, location)
                validate_url(url)
                response.close()
                connection.finish()
                continue
            if response.status != 200:
                if api and response.status in (401, 403):
                    fail('youtube_provider_config')
                fail('youtube_provider_failed')
            return connection, response
        except BaseException:
            if response is not None:
                response.close()
            connection.finish()
            remaining(deadline)
            raise
    fail()


def content_length(response, limit):
    lengths = response.headers.get_all('Content-Length', [])
    encoding = response.getheader('Content-Encoding', 'identity').lower()
    transfer = response.getheader('Transfer-Encoding')
    if encoding != 'identity' or (transfer and transfer.lower() != 'chunked'):
        fail('youtube_unsafe_response')
    if len(lengths) > 1 or (lengths and transfer):
        fail('youtube_unsafe_response')
    if not lengths:
        return None
    value = lengths[0]
    if not re.fullmatch(r'[0-9]{1,12}', value):
        fail('youtube_unsafe_response')
    length = int(value)
    if not 0 < length <= limit:
        fail('youtube_source_too_large' if length > limit else 'youtube_download_failed')
    return length


def chunks(connection, response, deadline, limit):
    total = 0
    while True:
        remaining(deadline)
        if connection.sock is not None:
            connection.sock.settimeout(remaining(deadline))
        try:
            chunk = response.read1(min(64 * 1024, limit - total + 1))
        finally:
            remaining(deadline)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            fail('youtube_source_too_large')
        yield chunk


def request_json(url, deadline, key=None):
    connection, response = open_response(url, deadline, key=key)
    try:
        length = content_length(response, JSON_LIMIT)
        body = b''.join(chunks(connection, response, deadline, JSON_LIMIT))
        if length is not None and len(body) != length:
            fail()
        data = json.loads(body)
        if not isinstance(data, dict):
            fail('youtube_unsafe_response')
        if (data.get('error') or data.get('success') is False or
                data.get('status') in ('error', 'failed', 'fail')):
            fail('youtube_provider_failed')
        return data
    finally:
        response.close()
        connection.finish()


def sync_directory(directory):
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def save_receipt(directory, receipt):
    descriptor, name = tempfile.mkstemp(prefix='.youtube-receipt-', dir=directory)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            json.dump(receipt, stream, ensure_ascii=True, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, directory / RECEIPT)
        sync_directory(directory)
    finally:
        Path(name).unlink(missing_ok=True)


def load_receipt(directory, url):
    try:
        descriptor = os.open(directory / RECEIPT, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > JSON_LIMIT:
            fail('youtube_submission_uncertain')
        receipt = json.load(stream)
    if (not isinstance(receipt, dict) or receipt.get('version') != 1 or
            receipt.get('provider') != 'rapidapi' or receipt.get('url') != url or
            receipt.get('state') not in ('preparing', 'ready')):
        fail('youtube_submission_uncertain')
    validate_url(receipt.get('progress_url'))
    if receipt['state'] == 'ready':
        validate_url(receipt.get('download_url'))
    return receipt


def prepare(url, directory, key, progress, deadline):
    receipt = load_receipt(directory, url)
    if receipt is None:
        receipt = {'version': 1, 'provider': 'rapidapi', 'url': url, 'state': 'submitting'}
        # Durable intent BEFORE any billable request. A timeout/crash from here
        # until the response is persisted requires operator reconciliation.
        save_receipt(directory, receipt)
        endpoint = 'https://' + API_HOST + '/ajax/download.php?' + urlencode({'format': '1080', 'url': url})
        try:
            response = request_json(endpoint, deadline, key=key)
            validate_url(response.get('progress_url'))
            receipt.update(state='preparing', progress_url=response['progress_url'])
            save_receipt(directory, receipt)
        except Exception:
            fail('youtube_submission_uncertain')
    if receipt['state'] == 'ready':
        if progress:
            progress('preparing_source', 100)
        return receipt['download_url']
    while True:
        remaining(deadline)
        response = request_json(receipt['progress_url'], deadline)
        value = response.get('progress')
        if type(value) not in (int, float) or not 0 <= value <= 1000:
            fail('youtube_unsafe_response')
        if progress:
            progress('preparing_source', value / 10)
        if value == 1000 and response.get('download_url'):
            validate_url(response['download_url'])
            receipt.update(state='ready', download_url=response['download_url'])
            save_receipt(directory, receipt)
            return response['download_url']
        time.sleep(min(POLL_SECONDS, remaining(deadline)))


def fetch_source(url, directory, progress):
    deadline = time.monotonic() + DOWNLOAD_SECONDS
    if progress:
        progress('downloading_source', None)
    connection, response = open_response(url, deadline)
    temporary = None
    try:
        length = content_length(response, LIMIT)
        media_type = response.getheader('Content-Type', '').split(';')[0].strip().lower()
        if media_type.startswith('text/') or media_type in ('application/json', 'application/xml'):
            fail('youtube_unsafe_response')
        descriptor, temporary = tempfile.mkstemp(prefix='.youtube-source-', suffix='.part', dir=directory)
        count = 0
        with os.fdopen(descriptor, 'wb') as stream:
            for chunk in chunks(connection, response, deadline, LIMIT):
                count += len(chunk)
                stream.write(chunk)
                if length and progress:
                    progress('downloading_source', min(100, count * 100 / length))
            if count == 0 or (length is not None and count != length):
                fail()
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, directory / 'source')
        sync_directory(directory)
    finally:
        response.close()
        connection.finish()
        if temporary:
            Path(temporary).unlink(missing_ok=True)


def download(url, directory, progress=None):
    # Neither the old service's host env nor any request-provided host is used.
    key = os.environ.get('RAPIDAPI_KEY', '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{16,256}', key):
        fail('youtube_provider_config')
    if progress:
        progress('preparing_source', None)
    try:
        lock = os.open(directory / '.youtube-download.lock',
                       os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        with os.fdopen(lock, 'wb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                fail('youtube_submission_uncertain')
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            link = prepare(url, directory, key, progress, time.monotonic() + PREPARE_SECONDS)
            fetch_source(link, directory, progress)
    except YouTubeIngestionError:
        raise
    except (TimeoutError, socket.timeout):
        fail('youtube_timeout')
    except Exception:
        # Never expose upstream JSON, HTTP exceptions, signed URLs or credentials.
        fail()
