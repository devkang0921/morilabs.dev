"""Optional public YouTube ingestion; no cookies, playlists or arbitrary URLs."""
import json
import math
import os
from pathlib import Path
import re
import resource
import subprocess
import tempfile
from urllib.parse import parse_qs, urlsplit


class YouTubeIngestionError(ValueError):
    """Public allowlisted message; never include subprocess output or arguments."""
    def __init__(self, code):
        self.code = code
        messages = {
            'youtube_bot_restricted': 'YouTube가 서버의 자동 다운로드를 제한했습니다. 잠시 후 재시도하거나 다른 공개 YouTube 영상 링크를 입력해 주세요.',
            'youtube_unavailable': '삭제·비공개 또는 시청 제한으로 영상을 가져올 수 없습니다. 다른 공개 YouTube 영상 링크를 입력해 주세요.',
            'youtube_timeout': 'YouTube 응답 또는 다운로드 시간이 초과되었습니다. 잠시 후 다시 시도해 주세요.',
            'youtube_tool_config': 'YouTube 다운로드 도구를 실행할 수 없거나 서버 설정을 확인해야 합니다. 관리자에게 문의해 주세요.',
            'youtube_invalid_source': '지원하지 않는 YouTube 링크 또는 영상입니다. 실시간 영상이 아닌 108초~4시간의 공개 영상 링크를 입력해 주세요.',
            'youtube_download_failed': 'YouTube 영상을 가져오지 못했습니다. 잠시 후 재시도하거나 다른 공개 YouTube 영상 링크를 입력해 주세요.',
            'youtube_provider_config': '영상 다운로드 서비스 설정 또는 인증을 확인해야 합니다. 관리자에게 문의해 주세요.',
            'youtube_provider_failed': '영상 다운로드 서비스가 요청을 처리하지 못했습니다. 관리자에게 문의하거나 잠시 후 다시 시도해 주세요.',
            'youtube_unsafe_response': '영상 다운로드 서비스의 응답을 안전하게 확인할 수 없습니다. 관리자에게 문의해 주세요.',
            'youtube_source_too_large': '원본 영상이 허용된 다운로드 크기(2GiB)를 초과했습니다. 더 작은 공개 영상을 입력해 주세요.',
            'youtube_submission_uncertain': '영상 준비 요청의 처리 여부를 확인해야 합니다. 중복 과금을 방지하기 위해 자동 재요청하지 않았습니다. 관리자에게 문의해 주세요.',
        }
        super().__init__(messages[code])


def download_error(exc):
    if isinstance(exc, YouTubeIngestionError):
        return exc
    if isinstance(exc, subprocess.TimeoutExpired):
        code = 'youtube_timeout'
    elif isinstance(exc, OSError):
        code = 'youtube_tool_config'
    elif isinstance(exc, subprocess.CalledProcessError):
        diagnostic = exc.stderr
        if isinstance(diagnostic, bytes):
            diagnostic = diagnostic[:65536].decode('utf-8', errors='replace')
        text = diagnostic[:65536].lower() if isinstance(diagnostic, str) else ''
        if any(marker in text for marker in ("not a bot", 'confirm you’re not a bot', 'automated requests', 'http error 429')):
            code = 'youtube_bot_restricted'
        elif any(marker in text for marker in ('private video', 'video unavailable', 'video is unavailable',
                                               'has been removed', 'not available in your country',
                                               'sign in to confirm your age', 'members-only', 'requires payment')):
            code = 'youtube_unavailable'
        elif any(marker in text for marker in ('timed out', 'timeout')):
            code = 'youtube_timeout'
        elif any(marker in text for marker in ('no such option', 'ffmpeg is not installed', 'unsupported url')):
            code = 'youtube_tool_config'
        else:
            code = 'youtube_download_failed'
    elif isinstance(exc, (ValueError, TypeError)):
        code = 'youtube_invalid_source'
    else:
        code = 'youtube_download_failed'
    return YouTubeIngestionError(code)


def run_download(command, **kwargs):
    # Keep diagnostics off the queue/logs and out of an unbounded in-memory pipe.
    # yt-dlp is trusted, time-bounded and --no-progress; only inspect a small prefix.
    with tempfile.TemporaryFile() as diagnostic:
        try:
            return subprocess.run(command, stderr=diagnostic, check=True, **kwargs)
        except subprocess.CalledProcessError as exc:
            diagnostic.seek(0)
            captured = diagnostic.read(65536)
            if captured:
                exc.stderr = captured
            raise download_error(exc) from None


VIDEO_ID = re.compile(r'[A-Za-z0-9_-]{11}\Z')
LIMIT = 2 * 1024 * 1024 * 1024
EXECUTABLE = '/usr/local/bin/yt-dlp'


def canonical_url(value):
    if not isinstance(value, str) or len(value) > 500:
        raise ValueError('Invalid YouTube URL')
    parsed = urlsplit(value)
    if parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port:
        raise ValueError('Only HTTPS public YouTube video URLs are supported')
    query = parse_qs(parsed.query)
    if 'list' in query or parsed.fragment:
        raise ValueError('Playlists/fragments are not supported')
    if parsed.hostname == 'youtu.be':
        video = parsed.path.lstrip('/')
    elif parsed.hostname in ('youtube.com', 'www.youtube.com', 'm.youtube.com'):
        if parsed.path == '/watch':
            video = query.get('v', [''])[0]
        elif parsed.path.startswith('/shorts/'):
            video = parsed.path[len('/shorts/'):]
        else:
            raise ValueError('Use a YouTube watch or shorts video URL')
    else:
        raise ValueError('Only youtube.com and youtu.be are supported')
    if not VIDEO_ID.fullmatch(video):
        raise ValueError('Invalid YouTube video ID')
    return 'https://www.youtube.com/watch?v=' + video


def download(url, directory, progress=None):
    try:
        url = canonical_url(url)
    except ValueError:
        raise YouTubeIngestionError('youtube_invalid_source') from None
    provider = os.environ.get('YOUTUBE_DOWNLOAD_PROVIDER', 'yt-dlp')
    if provider == 'rapidapi':
        from rapidapi_youtube import download as rapidapi_download
        return rapidapi_download(url, directory, progress=progress)
    if provider != 'yt-dlp':
        raise YouTubeIngestionError('youtube_provider_config')
    tool = Path(EXECUTABLE)
    try:
        if (not tool.is_file() or tool.is_symlink() or tool.stat().st_uid != 0 or
                tool.stat().st_mode & 0o022 or not os.access(tool, os.X_OK)):
            raise YouTubeIngestionError('youtube_tool_config')
    except OSError:
        raise YouTubeIngestionError('youtube_tool_config') from None
    base = [str(tool), '--ignore-config', '--no-playlist', '--no-cookies', '--no-cache-dir',
            '--no-update', '--socket-timeout', '30', '--retries', '2', '--fragment-retries', '2',
            '--concurrent-fragments', '1', '--limit-rate', '4M', '--max-filesize', str(LIMIT),
            '--match-filters', 'duration <= 14400 & !is_live', '--no-progress']
    try:
        metadata = run_download(base + ['--skip-download', '--dump-single-json', url],
                                stdout=subprocess.PIPE, timeout=120)
        if len(metadata.stdout) > 8 * 1024 * 1024:
            raise ValueError('YouTube metadata too large')
        info = json.loads(metadata.stdout)
        if not isinstance(info, dict):
            raise ValueError('Invalid YouTube metadata')
        if info.get('is_live') or info.get('live_status') in ('is_live', 'is_upcoming'):
            raise ValueError('Live/upcoming streams are not supported')
        duration = info.get('duration')
        if not isinstance(duration, (int, float)) or not 108 <= duration <= 14400:
            raise ValueError('YouTube duration must be 108 seconds to four hours')
        # File-size rlimit also caps streams with unknown Content-Length.
        def limits():
            resource.setrlimit(resource.RLIMIT_FSIZE, (LIMIT, LIMIT))
        run_download(base + ['-f', 'b[height<=720]/ba',
                             '-o', str(directory / 'youtube-source.%(ext)s'), url],
                     stdout=subprocess.DEVNULL, timeout=1200, preexec_fn=limits)
        files = [p for p in directory.glob('youtube-source.*')
                 if p.suffix not in ('.json3', '.part', '.ytdl') and not p.is_symlink()]
        if len(files) != 1 or not 0 < files[0].stat().st_size <= LIMIT:
            raise ValueError('YouTube download did not produce one bounded source')
        # Captions are optional and language failures are independent. A blocked
        # Korean track must not prevent English captions or the ASR fallback.
        if progress:
            progress('reading_captions', None)
        for language in ('ko', 'en'):
            try:
                subprocess.run(base + ['--skip-download', '--write-subs', '--write-auto-subs',
                                      '--sub-langs', language, '--sub-format', 'json3',
                                      '-o', str(directory / 'youtube-source.%(ext)s'), url],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               check=True, timeout=120, preexec_fn=limits)
            except (subprocess.SubprocessError, OSError):
                pass
        os.replace(files[0], directory / 'source')
    except (subprocess.SubprocessError, OSError, ValueError, TypeError) as exc:
        raise download_error(exc) from None


def finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def captions(directory, duration):
    if not finite_number(duration) or duration <= 0:
        return None
    for language in ('ko', 'en'):
        path = directory / f'youtube-source.{language}.json3'
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
                continue
            data = json.loads(path.read_text())
            if not isinstance(data, dict) or not isinstance(data.get('events'), list):
                continue
            segments = []
            for event in data['events']:
                if not isinstance(event, dict):
                    raise ValueError('Invalid caption event')
                # JSON3 also contains window/layout events without spoken text.
                pieces = event.get('segs', [])
                if not isinstance(pieces, list) or any(
                        not isinstance(piece, dict) or not isinstance(piece.get('utf8'), str)
                        for piece in pieces):
                    raise ValueError('Invalid caption text')
                text = ''.join(piece['utf8'] for piece in pieces).strip()
                if not text:
                    continue
                start_ms, length_ms = event.get('tStartMs'), event.get('dDurationMs')
                if not finite_number(start_ms) or not finite_number(length_ms):
                    raise ValueError('Invalid caption timestamp')
                start = start_ms / 1000
                end = min(duration, start + length_ms / 1000)
                if start < 0 or length_ms <= 0:
                    raise ValueError('Invalid caption interval')
                if start < end:
                    segments.append({'start': start, 'end': end, 'text': text})
            if segments and max(s['end'] for s in segments) >= duration * .8:
                return sorted(segments, key=lambda segment: segment['start'])
        except (OSError, ValueError, TypeError, OverflowError):
            continue
    return None
