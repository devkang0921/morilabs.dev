import fcntl
import io
import json
import os
from email.message import Message
from pathlib import Path
import socket
import tempfile
import traceback
import unittest
from unittest.mock import Mock, patch

import rapidapi_youtube as rapid
from youtube_source import YouTubeIngestionError, canonical_url, download

VIDEO = 'https://youtu.be/dQw4w9WgXcQ'
CANONICAL = canonical_url(VIDEO)
PROGRESS = 'https://p.savenow.to/api/progress?id=PRIVATE_SIGNED_TOKEN'
MEDIA = 'https://pauline27.savenow.to/file.mp4?token=PRIVATE_SIGNED_TOKEN'
KEY = 'SECRET_KEY_1234567890'


class Response:
    def __init__(self, body=b'', status=200, headers=None):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        self.body = io.BytesIO(body)
        self.status = status
        self.headers = Message()
        for key, value in (headers or {}).items():
            self.headers[key] = str(value)
        self.closed = False

    def getheader(self, key, default=None):
        return self.headers.get(key, default)

    def read1(self, size):
        return self.body.read(size)

    def close(self):
        self.closed = True


class RapidAPITests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.env = patch.dict(os.environ, {'YOUTUBE_DOWNLOAD_PROVIDER': 'rapidapi',
                                          'RAPIDAPI_KEY': KEY,
                                          'RAPIDAPI_YOUTUBE_HOST': 'wrong-service.invalid'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.events = []

    def progress(self, stage, value):
        self.events.append((stage, value))

    def receipt(self, state='preparing'):
        value = {'version': 1, 'provider': 'rapidapi', 'url': CANONICAL,
                 'state': state, 'progress_url': PROGRESS}
        if state == 'ready':
            value['download_url'] = MEDIA
        rapid.save_receipt(self.work, value)
        return value

    def assert_safe(self, error):
        for secret in (KEY, 'PRIVATE_SIGNED_TOKEN', 'savenow.to', 'Traceback'):
            self.assertNotIn(secret, str(error))

    def transport(self, responses):
        connections = []
        iterator = iter(responses)
        def connect(host, deadline):
            connection = Mock()
            connection.getresponse.side_effect = lambda: next(iterator)
            connections.append((host, connection))
            return connection
        return patch.object(rapid, 'PinnedHTTPSConnection', side_effect=connect), connections

    def test_normal_submission_poll_download_headers_progress_and_receipt(self):
        def submitted():
            # Intent is on disk before the first request can be billed.
            receipt = json.loads((self.work / rapid.RECEIPT).read_text())
            self.assertEqual(receipt['state'], 'submitting')
            return {'progress_url': PROGRESS}
        connections = []
        calls = iter([submitted, lambda: {'progress': 250},
                      lambda: {'progress': 1000, 'download_url': MEDIA}])
        def factory_call(host, deadline):
            connection = Mock()
            if len(connections) < 3:
                connection.getresponse.side_effect = lambda: Response(next(calls)())
            else:
                connection.getresponse.return_value = Response(
                    b'media', headers={'Content-Length': 5, 'Content-Type': 'video/mp4'})
            connections.append((host, connection))
            return connection
        with patch.object(rapid, 'PinnedHTTPSConnection', side_effect=factory_call), \
                patch.object(rapid.time, 'sleep'):
            download(VIDEO, self.work, self.progress)
        self.assertEqual((self.work / 'source').read_bytes(), b'media')
        self.assertEqual([host for host, _ in connections],
                         [rapid.API_HOST, 'p.savenow.to', 'p.savenow.to', 'pauline27.savenow.to'])
        request = connections[0][1].request.call_args
        self.assertEqual(request.args[0], 'GET')
        self.assertIn('/ajax/download.php?format=1080&url=https%3A%2F%2Fwww.youtube.com', request.args[1])
        self.assertEqual(request.kwargs['headers']['x-rapidapi-key'], KEY)
        self.assertEqual(request.kwargs['headers']['x-rapidapi-host'], rapid.API_HOST)
        for _, connection in connections[1:]:
            headers = connection.request.call_args.kwargs['headers']
            self.assertNotIn('x-rapidapi-key', headers)
            self.assertNotIn('x-rapidapi-host', headers)
        self.assertIn(('preparing_source', 25), self.events)
        self.assertIn(('preparing_source', 100), self.events)
        self.assertIn(('downloading_source', 100), self.events)
        self.assertFalse(any(stage == 'reading_captions' for stage, _ in self.events))
        receipt = json.loads((self.work / rapid.RECEIPT).read_text())
        self.assertEqual(receipt['state'], 'ready')
        self.assertNotIn(KEY, json.dumps(receipt))
        self.assertEqual((self.work / rapid.RECEIPT).stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.work / 'source').stat().st_mode & 0o777, 0o600)

    def test_preparing_and_ready_receipts_reused_without_submission(self):
        for state in ('preparing', 'ready'):
            with self.subTest(state=state):
                self.receipt(state)
                with patch.object(rapid, 'request_json', return_value={
                        'progress': 1000, 'download_url': MEDIA}) as request, \
                        patch.object(rapid, 'fetch_source') as fetch:
                    download(VIDEO, self.work)
                self.assertEqual(request.call_count, int(state == 'preparing'))
                if request.called:
                    self.assertEqual(request.call_args.args[0], PROGRESS)
                    self.assertNotIn('key', request.call_args.kwargs)
                fetch.assert_called_once_with(MEDIA, self.work, None)

    def test_uncertain_submission_never_automatically_resubmits(self):
        for error in (TimeoutError('PRIVATE_SIGNED_TOKEN'), OSError(KEY),
                      YouTubeIngestionError('youtube_provider_failed')):
            with self.subTest(error=type(error).__name__):
                (self.work / rapid.RECEIPT).unlink(missing_ok=True)
                with patch.object(rapid, 'request_json', side_effect=error) as request:
                    for _ in range(2):
                        with self.assertRaises(YouTubeIngestionError) as caught:
                            download(VIDEO, self.work)
                        self.assertEqual(caught.exception.code, 'youtube_submission_uncertain')
                        self.assert_safe(caught.exception)
                    self.assertEqual(request.call_count, 1)

    def test_missing_invalid_configuration_and_links_do_not_submit(self):
        with patch.object(rapid, 'request_json') as request:
            for key in ('', 'short', KEY + '\n', 'https://secret.invalid', 'x' * 257):
                with self.subTest(key_length=len(key)), patch.dict(os.environ, {'RAPIDAPI_KEY': key}):
                    with self.assertRaises(YouTubeIngestionError) as caught:
                        download(VIDEO, self.work)
                    self.assertEqual(caught.exception.code, 'youtube_provider_config')
            for provider in ('', 'RapidAPI', 'other'):
                with patch.dict(os.environ, {'YOUTUBE_DOWNLOAD_PROVIDER': provider}):
                    with self.assertRaises(YouTubeIngestionError) as caught:
                        download(VIDEO, self.work)
                    self.assertEqual(caught.exception.code, 'youtube_provider_config')
            for url in (None, '', 'http://youtu.be/dQw4w9WgXcQ', 'https://evil.test/watch?v=dQw4w9WgXcQ'):
                with self.assertRaises(YouTubeIngestionError):
                    download(url, self.work)
            request.assert_not_called()
        self.assertFalse((self.work / rapid.RECEIPT).exists())

    def test_url_allowlist(self):
        for url in (PROGRESS, MEDIA, 'https://savenow.to/a'):
            rapid.validate_url(url)
        for url in (None, '', 42, 'http://savenow.to/a', 'https://evil.test/a',
                    'https://savenow.to.evil.test/a', 'https://evilsavenow.to/a',
                    'https://user:pass@savenow.to/a', 'https://savenow.to:443/a',
                    'https://savenow.to/a#fragment', 'https://127.0.0.1/a',
                    'https://savenow.to/a\nX: bad', 'https://savenow.to./a',
                    'https://savenow.to/a' + 'a' * 8192):
            with self.subTest(url_type=type(url).__name__), self.assertRaises(YouTubeIngestionError):
                rapid.validate_url(url)
        with self.assertRaises(YouTubeIngestionError):
            rapid.validate_url(PROGRESS, api=True)

    def test_private_mixed_and_mapped_dns_rejected(self):
        for ip in ('127.0.0.1', '10.0.0.1', '169.254.169.254', '192.168.1.1',
                   '0.0.0.0', '224.0.0.1', '::1', 'fc00::1', 'fe80::1', '::ffff:8.8.8.8'):
            family = socket.AF_INET6 if ':' in ip else socket.AF_INET
            records = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443)),
                       (family, socket.SOCK_STREAM, 6, '', (ip, 443))]
            with self.subTest(ip=ip), patch.object(socket, 'getaddrinfo', return_value=records):
                with self.assertRaises(YouTubeIngestionError) as caught:
                    rapid.public_addresses('savenow.to', rapid.time.monotonic() + 10)
                self.assertEqual(caught.exception.code, 'youtube_unsafe_response')

    def test_pinned_connect_preserves_tls_hostname_without_second_resolution(self):
        records = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))]
        context = Mock()
        raw = Mock()
        with patch.object(rapid.ssl, 'create_default_context', return_value=context), \
                patch.object(rapid.socket, 'getaddrinfo', return_value=records) as dns, \
                patch.object(rapid.socket, 'socket', return_value=raw):
            connection = rapid.PinnedHTTPSConnection('savenow.to', rapid.time.monotonic() + 10)
            connection.connect()
        self.assertEqual(dns.call_count, 1)
        raw.connect.assert_called_once_with(('8.8.8.8', 443))
        context.wrap_socket.assert_called_once_with(raw, server_hostname='savenow.to')
        connection.expire()
        context.wrap_socket.return_value.shutdown.assert_called_once_with(socket.SHUT_RDWR)
        connection.finish()

    def test_redirects_denied_for_api_and_unsafe_media_destinations(self):
        for target, key in ((MEDIA, KEY), ('https://evil.test/a', None),
                            ('http://savenow.to/a', None), ('https://127.0.0.1/a', None),
                            ('https://u:p@savenow.to/a', None)):
            response = Response(status=302, headers={'Location': target})
            transport, connections = self.transport([response])
            with self.subTest(target=target), transport:
                with self.assertRaises(YouTubeIngestionError) as caught:
                    rapid.open_response('https://' + rapid.API_HOST + '/ajax/download.php' if key else MEDIA,
                                        rapid.time.monotonic() + 10, key=key)
                self.assertEqual(len(connections), 1)
                self.assert_safe(caught.exception)
                connections[0][1].finish.assert_called()

    def test_allowed_redirect_has_no_auth_and_redirect_count_is_bounded(self):
        transport, connections = self.transport([
            Response(status=302, headers={'Location': 'https://other.savenow.to/file'}), Response(b'video')])
        with transport:
            connection, response = rapid.open_response(MEDIA, rapid.time.monotonic() + 10)
            response.close()
            connection.close()
        self.assertEqual([host for host, _ in connections], ['pauline27.savenow.to', 'other.savenow.to'])
        for _, connection in connections:
            self.assertNotIn('x-rapidapi-key', connection.request.call_args.kwargs['headers'])
        transport, connections = self.transport([
            Response(status=302, headers={'Location': MEDIA}) for _ in range(5)])
        with transport, self.assertRaises(YouTubeIngestionError):
            rapid.open_response(MEDIA, rapid.time.monotonic() + 10)
        self.assertEqual(len(connections), rapid.REDIRECT_LIMIT + 1)

    def test_provider_http_and_json_errors_are_sanitized(self):
        for status in (400, 401, 403, 429, 500, 503):
            transport, _ = self.transport([Response(KEY.encode(), status=status)])
            with self.subTest(status=status), transport:
                with self.assertRaises(YouTubeIngestionError) as caught:
                    rapid.request_json('https://' + rapid.API_HOST + '/ajax/download.php',
                                       rapid.time.monotonic() + 10, key=KEY)
                self.assert_safe(caught.exception)
        for body in ({'error': KEY}, {'success': False, 'message': KEY}, {'status': 'failed', 'url': MEDIA}):
            transport, _ = self.transport([Response(body)])
            with transport, self.assertRaises(YouTubeIngestionError) as caught:
                rapid.request_json(PROGRESS, rapid.time.monotonic() + 10)
            self.assert_safe(caught.exception)

    def test_json_bounds_truncation_and_invalid_poll_progress(self):
        for response in (Response(b'[]'), Response(b'{}', headers={'Content-Length': 5}),
                         Response(b'{}', headers={'Content-Length': rapid.JSON_LIMIT + 1}),
                         Response(b'{' + b' ' * rapid.JSON_LIMIT)):
            transport, _ = self.transport([response])
            with transport, self.assertRaises(YouTubeIngestionError):
                rapid.request_json(PROGRESS, rapid.time.monotonic() + 10)
        for value in (None, True, '1000', -1, 1001, float('nan'), float('inf')):
            self.receipt()
            with patch.object(rapid, 'request_json', return_value={'progress': value}), \
                    self.assertRaises(YouTubeIngestionError) as caught:
                download(VIDEO, self.work)
            self.assertEqual(caught.exception.code, 'youtube_unsafe_response')

    def test_poll_timeout_preserves_receipt_and_does_not_resubmit(self):
        receipt = self.receipt()
        with patch.object(rapid, 'request_json', side_effect=TimeoutError(MEDIA)) as request:
            for _ in range(2):
                with self.assertRaises(YouTubeIngestionError) as caught:
                    download(VIDEO, self.work)
                self.assertEqual(caught.exception.code, 'youtube_timeout')
                self.assert_safe(caught.exception)
            self.assertEqual(request.call_count, 2)
            self.assertTrue(all(call.args[0] == PROGRESS for call in request.call_args_list))
        self.assertEqual(json.loads((self.work / rapid.RECEIPT).read_text()), receipt)
        with patch.object(rapid.time, 'monotonic', return_value=20), \
                patch.object(rapid, 'request_json') as request, \
                self.assertRaises(YouTubeIngestionError) as caught:
            rapid.prepare(CANONICAL, self.work, KEY, None, 10)
        self.assertEqual(caught.exception.code, 'youtube_timeout')
        request.assert_not_called()

    def test_download_truncation_limits_unknown_length_and_atomicity(self):
        self.receipt('ready')
        original = self.work / 'source'
        original.write_bytes(b'original')
        for response in (Response(b'abc', headers={'Content-Length': 5}),
                         Response(b'abc', headers={'Content-Length': rapid.LIMIT + 1}),
                         Response(b''), Response(b'html', headers={'Content-Type': 'text/html'}),
                         Response(b'abc', headers={'Content-Length': '-1'}),
                         Response(b'abc', headers={'Content-Encoding': 'gzip'}),
                         Response(b'abc', headers={'Content-Length': 3, 'Transfer-Encoding': 'chunked'})):
            transport, _ = self.transport([response])
            with transport, self.assertRaises(YouTubeIngestionError):
                download(VIDEO, self.work, self.progress)
            self.assertEqual(original.read_bytes(), b'original')
            self.assertFalse(list(self.work.glob('*.part')))
        transport, _ = self.transport([Response(b'12345')])
        with transport, patch.object(rapid, 'LIMIT', 4), self.assertRaises(YouTubeIngestionError):
            download(VIDEO, self.work)
        self.assertEqual(original.read_bytes(), b'original')
        self.events.clear()
        transport, _ = self.transport([Response(b'video')])
        with transport:
            download(VIDEO, self.work, self.progress)
        self.assertEqual(original.read_bytes(), b'video')
        self.assertEqual([value for stage, value in self.events if stage == 'downloading_source'], [None])

    def test_bad_receipts_fail_closed(self):
        for receipt in ({}, [], {'state': 'submitting'},
                        dict(self.receipt(), url='https://www.youtube.com/watch?v=aaaaaaaaaaa'),
                        dict(self.receipt(), progress_url='https://evil.test/a')):
            (self.work / rapid.RECEIPT).write_text(json.dumps(receipt))
            with patch.object(rapid, 'request_json') as request, self.assertRaises(YouTubeIngestionError):
                download(VIDEO, self.work)
            request.assert_not_called()
        (self.work / rapid.RECEIPT).unlink()
        target = self.work / 'private'
        target.write_text('{}')
        (self.work / rapid.RECEIPT).symlink_to(target)
        with patch.object(rapid, 'request_json') as request, self.assertRaises(YouTubeIngestionError):
            download(VIDEO, self.work)
        request.assert_not_called()

    def test_dns_timeout_poll_deadline_and_download_timeout(self):
        with patch.object(rapid.threading, 'Thread'), \
                patch.object(rapid.queue.Queue, 'get', side_effect=rapid.queue.Empty), \
                self.assertRaises(YouTubeIngestionError) as caught:
            rapid.public_addresses('savenow.to', rapid.time.monotonic() + 10)
        self.assertEqual(caught.exception.code, 'youtube_timeout')
        self.receipt()
        clock = [0]
        def advance(seconds):
            clock[0] += seconds
        with patch.object(rapid.time, 'monotonic', side_effect=lambda: clock[0]), \
                patch.object(rapid.time, 'sleep', side_effect=advance), \
                patch.object(rapid, 'request_json', return_value={'progress': 10}), \
                self.assertRaises(YouTubeIngestionError) as caught:
            rapid.prepare(CANONICAL, self.work, KEY, None, 5)
        self.assertEqual(caught.exception.code, 'youtube_timeout')
        self.assertEqual(clock[0], 5)
        self.receipt('ready')
        (self.work / 'source').write_bytes(b'original')
        response = Response(b'video')
        response.read1 = Mock(side_effect=[b'vi', TimeoutError(MEDIA + KEY)])
        transport, _ = self.transport([response])
        with transport, self.assertRaises(YouTubeIngestionError) as caught:
            download(VIDEO, self.work)
        self.assertEqual(caught.exception.code, 'youtube_timeout')
        self.assertEqual((self.work / 'source').read_bytes(), b'original')
        self.assertFalse(list(self.work.glob('*.part')))
        self.assert_safe(''.join(traceback.format_exception(
            type(caught.exception), caught.exception, caught.exception.__traceback__)))

    def test_deadline_watchdog_interrupts_detached_socket_reader(self):
        # Native socket I/O, no network or provider calls. Model http.client's
        # close-delimited response: its file retains the socket after close().
        left, right = socket.socketpair()
        records = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))]
        context = Mock()
        context.wrap_socket.return_value = left
        began = rapid.time.monotonic()
        try:
            with patch.object(rapid.ssl, 'create_default_context', return_value=context), \
                    patch.object(rapid, 'public_addresses', return_value=records), \
                    patch.object(rapid.socket, 'socket', return_value=Mock()):
                connection = rapid.PinnedHTTPSConnection('savenow.to', began + .05)
                connection.connect()
            reader = left.makefile('rb')
            try:
                connection.close()
                self.assertEqual(reader.read(1), b'')
                self.assertLess(rapid.time.monotonic() - began, 1.5)
            finally:
                reader.close()
                connection.finish()
        finally:
            left.close()
            right.close()

    def test_concurrent_submission_and_corrupt_receipts_fail_closed(self):
        lock = os.open(self.work / '.youtube-download.lock', os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch.object(rapid, 'request_json') as request, self.assertRaises(YouTubeIngestionError):
                download(VIDEO, self.work)
            request.assert_not_called()
        finally:
            os.close(lock)
        for body in (b'{', b'\xff', b' ' * (rapid.JSON_LIMIT + 1)):
            (self.work / rapid.RECEIPT).write_bytes(body)
            with patch.object(rapid, 'request_json') as request, self.assertRaises(YouTubeIngestionError):
                download(VIDEO, self.work)
            request.assert_not_called()

    def test_completed_file_boundary_and_duplicate_length(self):
        self.receipt('ready')
        response = Response(b'1234', headers={'Content-Length': 4})
        response.headers['Content-Length'] = '4'
        transport, _ = self.transport([response])
        with transport, self.assertRaises(YouTubeIngestionError):
            download(VIDEO, self.work)
        self.assertFalse((self.work / 'source').exists())
        transport, _ = self.transport([Response(b'1234', headers={'Content-Length': 4})])
        with transport, patch.object(rapid, 'LIMIT', 4):
            download(VIDEO, self.work)
        self.assertEqual((self.work / 'source').read_bytes(), b'1234')

    def test_pipeline_rapidapi_stage_and_safe_failure(self):
        from candidate_pipeline import execute
        (self.work / 'manifest.json').write_text(json.dumps({
            'sourceType': 'youtube', 'youtubeUrl': VIDEO, 'backgroundId': 'sky'}))
        with patch('candidate_pipeline.require_configured'), \
                patch.object(rapid, 'request_json', side_effect=TimeoutError(KEY)):
            with self.assertRaises(YouTubeIngestionError):
                execute(self.work, 'analyze')
        state = json.loads((self.work / 'pipeline-state.json').read_text())
        self.assertEqual(state['failedStage'], 'preparing_source')
        self.assertEqual(state['errorCode'], 'youtube_submission_uncertain')
        self.assertIsNone(state['progress'])
        self.assert_safe(state)


if __name__ == '__main__':
    unittest.main()
