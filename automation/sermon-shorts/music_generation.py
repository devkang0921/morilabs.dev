"""One explicit OpenRouter/Lyria attempt per revision; no automatic paid retries.

Called only under music_maintenance's existing library/publication locks. No URLs,
models, prompts, or credentials are accepted from browser requests.
"""
import base64
import binascii
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import wave

from ai_provider import ProviderError, credentials
from music_license import GENERATED_LICENSE, GOOGLE_TERMS, MODEL, TERMS_URLS, licensed

ENDPOINT = 'https://openrouter.ai/api/v1/chat/completions'
ENABLED = Path('/etc/sermon-shorts/music-generation.enabled')
MAX_AUDIO = 64 * 1024 * 1024
MAX_RESPONSE = 96 * 1024 * 1024
MAX_SECONDS = 300
TIMEOUT = 300
PROMPT = (
    'Compose one original 90 to 120 second instrumental background music track for '
    'spoken Christian sermon shorts. Bright, warm, hopeful, uplifting and modern. '
    'Gentle contemporary piano with airy ambient textures, restrained warm bass, '
    '80 to 100 BPM, unobtrusive consistent dynamics and room for spoken words. '
    'Instrumental only: absolutely no vocals, singing, humming, choir, spoken words '
    'or lyrics. No melancholy, sadness, dark drama, retro sound, heavy drums or '
    'aggressive percussion. A clean gentle opening and resolved soft ending. '
    'Do not imitate any existing artist, recording, melody or copyrighted work.'
)
PROMPT_HASH = hashlib.sha256(PROMPT.encode()).hexdigest()


class GenerationError(ValueError):
    """Safe public error; never contains raw provider output or credentials."""


class UnsupportedAudio(GenerationError):
    """Retain a bounded response privately without making another paid call."""
    def __init__(self, data, provider_id):
        super().__init__('공급자가 요청한 WAV 형식과 다른 응답을 반환했습니다. 자동 재시도하지 않습니다.')
        self.data = data
        self.provider_id = provider_id


def configured():
    if not ENABLED.is_file() or ENABLED.is_symlink() or not shutil.which('ffmpeg'):
        return False
    try:
        credentials('openrouter')
        return True
    except (ProviderError, OSError, ValueError):
        return False


def _durable(path, value, *, exclusive=False):
    path = Path(path)
    if path.is_symlink():
        raise GenerationError('안전하지 않은 음악 생성 기록입니다.')
    owner = path.stat() if path.exists() else path.parent.stat()
    if exclusive:
        temporary = path
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_EXCL, 0o600)
    else:
        fd, name = tempfile.mkstemp(prefix='.generation-', dir=path.parent)
        temporary = Path(name)
    try:
        with os.fdopen(fd, 'w') as stream:
            os.fchmod(stream.fileno(), stat.S_IMODE(owner.st_mode) & 0o666 or 0o600)
            if os.geteuid() == 0:
                os.fchown(stream.fileno(), owner.st_uid, owner.st_gid)
            json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        if not exclusive:
            os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if not exclusive:
            temporary.unlink(missing_ok=True)


def _write_bytes(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward the API credential to a redirect destination.


def _request_audio(key, prompt=PROMPT):
    payload = {'model': MODEL, 'messages': [{'role': 'user', 'content': prompt}],
               'modalities': ['text', 'audio'], 'audio': {'format': 'wav'}, 'stream': True,
               'provider': {'only': ['google-ai-studio'], 'allow_fallbacks': False}}
    request = urllib.request.Request(ENDPOINT, data=json.dumps(payload).encode(), headers={
        'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json',
        'Accept': 'text/event-stream'})
    try:
        # No retry adapter, provider fallback or second request on ambiguous failure.
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=90) as response:
            if response.status != 200:
                raise GenerationError('음악 공급자가 요청을 거절했습니다. 자동 재시도하지 않습니다.')
            return decode_stream(response)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GenerationError('음악 생성 응답을 확인하지 못했습니다. 과금 가능성이 있어 자동 재시도하지 않습니다.') from exc


def decode_stream(response):
    """Official SSE choices[0].delta.audio.data contract, bounded in time/bytes.

    Base64 fragments are concatenated before strict decoding (the documented
    protocol may split quartets). Require terminal DONE; never follow media URLs.
    """
    start = time.monotonic()
    line_parts = []
    fragments = []
    encoded_size = total = 0
    provider_id = None
    done = False
    event_lines = []

    def event(data):
        nonlocal encoded_size, provider_id, done
        if data == b'[DONE]':
            done = True
            return
        try:
            chunk = json.loads(data)
            if not isinstance(chunk, dict) or chunk.get('error'):
                raise ValueError()
            if 'id' in chunk:
                candidate = chunk['id']
                if not isinstance(candidate, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', candidate):
                    raise ValueError()
                if provider_id is not None and candidate != provider_id:
                    raise ValueError()
                provider_id = candidate
            choices = chunk.get('choices', [])
            if not isinstance(choices, list) or len(choices) > 1:
                raise ValueError()
            if not choices:
                return
            delta = choices[0].get('delta', {})
            if not isinstance(delta, dict):
                raise ValueError()
            # Citations require a separate rights review; do not publish as no-attribution.
            if delta.get('annotations') or delta.get('citations') or chunk.get('citations'):
                raise ValueError()
            audio = delta.get('audio') or {}
            if not isinstance(audio, dict):
                raise ValueError()
            value = audio.get('data')
            if value is not None:
                if not isinstance(value, str) or not value or not re.fullmatch(r'[A-Za-z0-9+/=]+', value):
                    raise ValueError()
                encoded_size += len(value)
                if encoded_size > (MAX_AUDIO + 2) // 3 * 4:
                    raise ValueError()
                fragments.append(value)
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
            raise GenerationError('음악 생성 응답 형식이 올바르지 않거나 검토가 필요합니다.') from exc

    while not done:
        if time.monotonic() - start > TIMEOUT:
            raise GenerationError('음악 생성 응답 시간 제한을 초과했습니다. 자동 재시도하지 않습니다.')
        chunk = response.read1(65536) if hasattr(response, 'read1') else response.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_RESPONSE:
            raise GenerationError('음악 생성 응답 크기 제한을 초과했습니다.')
        # Split only the new bytes: one large base64 event must not cause
        # quadratic scans/copies of an ever-growing line buffer.
        lines = chunk.split(b'\n')
        for index, part in enumerate(lines):
            line_parts.append(part)
            if index == len(lines) - 1:
                break
            line = b''.join(line_parts).rstrip(b'\r')
            line_parts = []
            if not line:
                if event_lines:
                    event(b'\n'.join(event_lines))
                    event_lines = []
            elif line.startswith(b'data:'):
                event_lines.append(line[5:].lstrip(b' '))
            if done:
                break
    if not done or not fragments:
        raise GenerationError('완료된 음악 응답이 없습니다. 과금 가능성이 있어 자동 재시도하지 않습니다.')
    try:
        data = base64.b64decode(''.join(fragments), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise GenerationError('음악 응답 인코딩이 잘못되었습니다.') from exc
    if not data or len(data) > MAX_AUDIO:
        raise GenerationError('음악 응답 크기가 허용 범위를 벗어났습니다.')
    if data[:4] != b'RIFF' or data[8:12] != b'WAVE':
        raise UnsupportedAudio(data, provider_id)
    return data, provider_id


def _recover_mp3(stage, identity, receipt):
    """Recover a retained provider MP3 locally; never repeat the paid request."""
    source = stage / 'unsupported-response.bin'
    if (source.is_symlink() or not source.is_file() or
            not 0 < source.stat().st_size <= MAX_AUDIO):
        raise GenerationError('보관된 음악 응답을 확인하지 못했습니다.')
    data = source.read_bytes()
    if (hashlib.sha256(data).hexdigest() != receipt.get('responseSha256') or
            len(data) != receipt.get('responseBytes')):
        raise GenerationError('보관된 음악 응답의 체크섬이 다릅니다.')
    target = stage / (identity + '.wav')
    try:
        probe = subprocess.run([
            'ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe',
            '-f', 'mp3', '-show_entries',
            'format=duration:stream=codec_name,codec_type', '-of', 'json', str(source)
        ], check=True, capture_output=True, text=True, timeout=30)
        info = json.loads(probe.stdout)
        seconds = float(info['format']['duration'])
        streams = info.get('streams', [])
        if (not math.isfinite(seconds) or not 5 <= seconds <= MAX_SECONDS or
                len(streams) != 1 or streams[0].get('codec_name') != 'mp3' or
                streams[0].get('codec_type') != 'audio'):
            raise GenerationError('지원하는 단일 MP3 음악 응답이 아닙니다.')
        subprocess.run([
            'ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-threads', '2',
            '-protocol_whitelist', 'file,pipe', '-f', 'mp3', '-i', str(source),
            '-map', '0:a:0', '-map_metadata', '-1', '-ac', '2', '-ar', '44100',
            '-t', str(MAX_SECONDS + 1), '-c:a', 'pcm_s16le', '-y', str(target)
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
        os.chmod(target, 0o600)
        with target.open('rb') as handle:
            os.fsync(handle.fileno())
        receipt.update(state='received', sourceFormat='mp3',
                       audioSha256=hashlib.sha256(target.read_bytes()).hexdigest())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        raise GenerationError('보관된 MP3 음악의 변환 검증에 실패했습니다.') from exc


def _native_verify(source, stage, existing):
    """Full bounded decode, actual duration/PCM identity, finite integrated LUFS."""
    from audio_loudness import measure_loudness
    decoded = stage / 'decoded.wav'
    command = ['ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-threads', '2', '-filter_threads', '1',
               '-protocol_whitelist', 'file,pipe', '-f', 'wav', '-i', str(source), '-vn', '-sn', '-dn', '-map', '0:a:0', '-ac', '1', '-ar', '16000',
               '-t', str(MAX_SECONDS + 1), '-c:a', 'pcm_s16le', '-y', str(decoded)]
    try:
        subprocess.run(command, check=True, timeout=90, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with wave.open(str(decoded), 'rb') as audio:
            seconds = audio.getnframes() / audio.getframerate()
            if not 5 <= seconds <= MAX_SECONDS:
                raise GenerationError('생성 음악의 실제 길이가 허용 범위를 벗어났습니다.')
            digest = hashlib.sha256()
            while frames := audio.readframes(16000):
                digest.update(frames)
        pcm_hash = digest.hexdigest()
        if any(isinstance(value, dict) and value.get('pcmSha256') == pcm_hash
               for value in existing.values()):
            raise GenerationError('이미 보관한 음악과 동일한 생성 결과입니다.')
        loudness = measure_loudness(source)
        if not isinstance(loudness, (int, float)) or isinstance(loudness, bool) or not math.isfinite(loudness):
            raise GenerationError('생성 음악의 LUFS를 검증하지 못했습니다.')
        return {'fileSha256': hashlib.sha256(source.read_bytes()).hexdigest(),
                'pcmSha256': pcm_hash, 'durationSeconds': round(seconds, 3),
                'loudnessDb': loudness, 'decoder': 'ffmpeg'}
    except (OSError, subprocess.SubprocessError, wave.Error) as exc:
        raise GenerationError('생성 음악의 네이티브 디코딩에 실패했습니다.') from exc
    finally:
        decoded.unlink(missing_ok=True)


def generate_track(root, operation, publish, revision, progress=None, *, arrangement=None):
    prompt = PROMPT
    if arrangement is not None:
        prompt = ('Compose an original 120 second instrumental underscore for a Korean sermon. '
                  'Warm, restrained, modern, gently hopeful, neither cheerful nor mournful. '
                  'Sparse melody and steady dynamics behind speech. No vocals, humming, choir, '
                  'spoken words, lyrics, heavy drums, dramatic changes or artist imitation. '
                  'Soft beginning and ending. ' + arrangement)
    prompt_hash = hashlib.sha256(prompt.encode()).hexdigest()
    from music_maintenance import read, write
    if not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{32}', revision):
        raise GenerationError('잘못된 음악 생성 요청입니다.')
    root, operation = Path(root), Path(operation)
    identity = 'ai-lyria-' + revision
    receipt_path = operation / 'generation.json'
    stage = operation / '.generation'
    if root.is_symlink() or operation.is_symlink() or stage.is_symlink():
        raise GenerationError('안전하지 않은 음악 생성 경로입니다.')
    root.mkdir(parents=True, exist_ok=True)
    stage.mkdir(mode=0o700, exist_ok=True)
    metadata = read(root / 'metadata.json') if (root / 'metadata.json').exists() else {'tracks': []}
    report = (read(root / 'decode-report.json') if (root / 'decode-report.json').exists()
              else {'verified': {}, 'failed': {}})
    receipt = read(receipt_path) if receipt_path.exists() else None
    if (not isinstance(metadata, dict) or not isinstance(metadata.get('tracks'), list) or
            any(not isinstance(row, dict) for row in metadata['tracks']) or
            not isinstance(report, dict) or not isinstance(report.get('verified', {}), dict)):
        raise GenerationError('기존 음악 보관함 기록을 안전하게 확인하지 못했습니다.')
    recovered = receipt is not None
    if receipt is None:
        if not configured():
            raise GenerationError('OpenRouter 음악 생성 키, FFmpeg 또는 관리자 활성화 설정이 없습니다.')
        key = credentials('openrouter')[2]
        receipt = {'version': 1, 'revision': revision, 'state': 'attempted', 'model': MODEL,
                   'promptSha256': prompt_hash, 'attemptedAt': time.time(), 'attempts': 1}
        # This durable, exclusive write precedes the only possible paid request.
        _durable(receipt_path, receipt, exclusive=True)
        if progress:
            progress({'phase': 'generating', 'attempted': 1, 'planned': 1, 'added': 0})
        try:
            audio, provider_id = (_request_audio(key, prompt) if arrangement else _request_audio(key))
            _write_bytes(stage / (identity + '.wav'), audio)
            receipt.update(state='received', providerRequestId=provider_id,
                           audioSha256=hashlib.sha256(audio).hexdigest())
            _durable(receipt_path, receipt)
        except UnsupportedAudio as error:
            _write_bytes(stage / 'unsupported-response.bin', error.data)
            receipt.update(state='unsupported', providerRequestId=error.provider_id,
                           responseSha256=hashlib.sha256(error.data).hexdigest(),
                           responseBytes=len(error.data))
            _durable(receipt_path, receipt)
        except GenerationError:
            raise
        except Exception:
            # The pre-call receipt intentionally remains: even timeout/error cannot replay it.
            raise GenerationError('음악 생성 결과를 저장하지 못했습니다. 과금 가능성이 있어 자동 재시도하지 않습니다.') from None
    if (not isinstance(receipt, dict) or receipt.get('revision') != revision or receipt.get('model') != MODEL or
            receipt.get('promptSha256') != prompt_hash or receipt.get('attempts') != 1):
        raise GenerationError('음악 생성 기록이 요청과 일치하지 않습니다.')
    if receipt.get('state') == 'unsupported':
        _recover_mp3(stage, identity, receipt)
        _durable(receipt_path, receipt)
    if receipt.get('state') not in ('received', 'verified', 'published'):
        raise GenerationError('이 요청은 이미 전송되었습니다. 과금 가능성이 있어 자동 재시도하지 않습니다.')
    if receipt['state'] == 'received':
        source = stage / (identity + '.wav')
        if (not source.is_file() or source.is_symlink() or source.stat().st_size > MAX_AUDIO or
                hashlib.sha256(source.read_bytes()).hexdigest() != receipt.get('audioSha256')):
            raise GenerationError('생성 음악 응답 파일을 검증하지 못했습니다.')
        measured = _native_verify(source, stage, report.get('verified', {}))
        provenance = {'type': 'ai-generated', 'provider': 'openrouter', 'model': MODEL,
                      'revision': revision, 'promptSha256': prompt_hash, 'termsUrls': TERMS_URLS}
        evidence = ('<!doctype html><meta charset="utf-8"><title>AI music provenance</title>'
                    '<h1>OpenRouter / Google Lyria generated music</h1>'
                    '<p>Provider terms apply. Not CC0; not a copyright-clearance guarantee. '
                    'Generated content may not be unique. Review before publication.</p><pre>' +
                    html.escape(json.dumps({'provenance': provenance,
                                            'providerRequestId': receipt.get('providerRequestId'),
                                            'audioSha256': receipt['audioSha256'],
                                            'prompt': prompt}, ensure_ascii=False, indent=2)) + '</pre>').encode()
        evidence_path = stage / (identity + '.license.html')
        if evidence_path.exists():
            if evidence_path.is_symlink() or evidence_path.read_bytes() != evidence:
                raise GenerationError('음악 생성 증빙 파일이 일치하지 않습니다.')
        else:
            _write_bytes(evidence_path, evidence)
        row = {'id': identity, 'file': identity + '.wav', 'label': 'AI · Bright Warm Piano ' + revision[:8],
               'description': 'Original bright warm hopeful modern ambient piano instrumental sermon background',
               'category': 'ambient', 'genre': 'modern ambient piano', 'mood': 'bright warm hopeful',
               'license': GENERATED_LICENSE, 'licenseUrl': GOOGLE_TERMS, 'attributionRequired': False,
               'licenseEvidence': evidence_path.name,
               'licenseEvidenceSha256': hashlib.sha256(evidence).hexdigest(),
               'sha256': receipt['audioSha256'], 'provenance': provenance,
               'durationSeconds': measured['durationSeconds'], 'loudnessDb': measured['loudnessDb']}
        if arrangement:
            row.update(label='AI · Sermon Piano ' + revision[:8], description=arrangement,
                       mood='warm reflective hopeful')
        receipt.update(state='verified', track=row, measured=measured)
        _durable(receipt_path, receipt)
    row, measured = receipt.get('track'), receipt.get('measured')
    if (not isinstance(row, dict) or not licensed(row) or row['id'] != identity or
            row.get('file') != identity + '.wav' or row.get('licenseEvidence') != identity + '.license.html' or
            not isinstance(measured, dict) or measured.get('fileSha256') != row.get('sha256')):
        raise GenerationError('검증된 음악 생성 기록이 올바르지 않습니다.')
    # Resume individual file moves and publication after interruption without another API call.
    for filename, digest in ((row['file'], row['sha256']),
                             (row['licenseEvidence'], row['licenseEvidenceSha256'])):
        destination = root / filename
        source = destination if destination.exists() else stage / filename
        if (not source.is_file() or source.is_symlink() or source.stat().st_size > MAX_AUDIO or
                hashlib.sha256(source.read_bytes()).hexdigest() != digest):
            raise GenerationError('생성 음악 게시 파일이 검증된 결과와 일치하지 않습니다.')
        if source != destination:
            owner = root.stat()
            os.chmod(source, stat.S_IMODE(owner.st_mode) & 0o666 or 0o644)
            if os.geteuid() == 0:
                os.chown(source, owner.st_uid, owner.st_gid)
            os.replace(source, destination)
    existing = next((item for item in metadata['tracks'] if item.get('id') == identity), None)
    if existing is not None and existing != row:
        raise GenerationError('동일한 음악 ID가 다른 결과를 가리킵니다.')
    if existing is None:
        metadata['tracks'].append(row)
    report.setdefault('verified', {})[identity] = measured
    report.setdefault('failed', {}).pop(identity, None)
    _durable(root / 'decode-report.json', report)
    _durable(root / 'metadata.json', metadata)
    publish()
    receipt['state'] = 'published'
    _durable(receipt_path, receipt)
    result = {'added': 1, 'addedIds': [identity], 'requested': 1, 'partial': False,
              'attempted': 1, 'recovered': recovered, 'durationSeconds': measured['durationSeconds']}
    write(operation / 'result.json', result)
    return result
