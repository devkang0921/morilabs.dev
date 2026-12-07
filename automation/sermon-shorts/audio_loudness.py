"""Bounded native integrated-LUFS analysis, never a loudness-changing filter.

Only speech before padding/delay and the complete licensed music file are measured.
The final mixer keeps one constant gain, global edge fades and its existing limiter.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import selectors
import subprocess
import tempfile
import time

from body_edit import trim_filters, validate_ranges
from media_root import media_root
from music_catalog import normalize_music_volume, normalize_speed
from project_lifecycle import check_execution_cancelled

ANALYSIS_VERSION = 1
ANALYSIS_TIMEOUT = 180
MAX_GAIN = 4.0
TARGET_OFFSET_DB = -3


def finite_loudness(value):
    try:
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value))
    except OverflowError:
        return False


def normalization(speech_loudness, music_loudness, music_volume=0.25):
    """Shared public formula; absent/invalid measurements never amplify assets."""
    manual = normalize_music_volume({'musicVolume': music_volume})
    available = finite_loudness(speech_loudness) and finite_loudness(music_loudness)
    gain = manual
    if available and manual:
        # Log-space clamping also handles extreme finite inputs without overflow.
        decibels = speech_loudness + TARGET_OFFSET_DB - music_loudness
        log_gain = decibels / 20 + math.log10(manual / 0.25)
        gain = MAX_GAIN if log_gain >= math.log10(MAX_GAIN) else 10 ** log_gain
    return {'available': available, 'status': 'normalized' if available else 'unavailable',
            'effectiveGain': gain, 'musicVolume': manual,
            'speechLoudnessDb': speech_loudness if finite_loudness(speech_loudness) else None,
            'loudnessDb': music_loudness if finite_loudness(music_loudness) else None,
            'targetOffsetDb': TARGET_OFFSET_DB, 'maxGain': MAX_GAIN}


def speech_filter(speed):
    """Same audible speech processing for analysis and the final renderer."""
    normalize_speed({'speed': speed})
    return f'asetpts=PTS-STARTPTS,atempo={speed}'


def _run_analysis(command, timeout=ANALYSIS_TIMEOUT):
    """Bound CPU/threads, wall time and captured output; honor project cancellation."""
    check_execution_cancelled()
    began = time.monotonic()
    output = bytearray()
    with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as process:
        selector = selectors.DefaultSelector()
        selector.register(process.stderr, selectors.EVENT_READ)
        try:
            while True:
                check_execution_cancelled()
                if time.monotonic() - began >= timeout:
                    raise subprocess.TimeoutExpired(command, timeout)
                ready = selector.select(timeout=0.2)
                if ready:
                    chunk = os.read(process.stderr.fileno(), 65536)
                    if not chunk:
                        break
                    output.extend(chunk)
                    del output[:-65536]
                elif process.poll() is not None:
                    break
            process.wait(timeout=max(0.1, timeout - (time.monotonic() - began)))
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, command)
        finally:
            selector.close()
            if process.poll() is None:
                process.kill()
            process.wait()
    return output.decode('utf-8', errors='replace')


def parse_loudness(report):
    """loudnorm input_i is integrated input LUFS, not its normalized output value."""
    try:
        start = report.rindex('{')
        measured = json.JSONDecoder().raw_decode(report[start:])[0]
        raw = measured['input_i']
        if isinstance(raw, bool):
            return None
        value = float(raw)
        # EBU absolute gate: silence/sub-gate audio is not an audible reference.
        return value if finite_loudness(value) and value > -70 else None
    except (ValueError, TypeError, KeyError, OverflowError):
        return None


def measure_loudness(source, *, start=None, duration=None, ranges=None, speed=1):
    """None means unavailable/silent; cancellation is deliberately not swallowed."""
    if start is not None or duration is not None:
        if (not finite_loudness(start) or not finite_loudness(duration)
                or not 0 <= start <= 86400 or not 0 < duration <= 86400):
            raise ValueError('Invalid speech analysis interval')
    elif ranges is not None:
        raise ValueError('Speech ranges need a bounded interval')
    normalize_speed({'speed': speed})
    if ranges is not None:
        ranges = validate_ranges(ranges, duration)
    source = Path(source)
    if not source.is_file() or source.is_symlink():
        return None
    command = ['ffmpeg', '-hide_banner', '-nostdin', '-nostats', '-v', 'info',
               '-threads', '2', '-filter_threads', '1', '-filter_complex_threads', '1']
    if start is not None:
        command += ['-ss', str(start), '-t', str(duration)]
    command += ['-i', str(source)]
    filters = trim_filters(ranges, video=False) if ranges is not None else []
    label = '[bodya]' if ranges is not None else '[0:a:0]'
    # Native analysis only. loudnorm output is discarded, never used as media.
    filters.append(label + speech_filter(speed) +
                   ',loudnorm=I=-24:TP=-2:LRA=7:print_format=json[measured]')
    command += ['-filter_complex', ';'.join(filters), '-map', '[measured]',
                '-vn', '-sn', '-dn', '-f', 'null', '-']
    try:
        return parse_loudness(_run_analysis(command))
    except (OSError, subprocess.SubprocessError):
        return None


def source_sha256(source):
    digest = hashlib.sha256()
    with Path(source).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            check_execution_cancelled()
            digest.update(chunk)
    return digest.hexdigest()


def atomic_json(path, value):
    """Private atomic report/cache publication; no licensed file is rewritten."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError('Refusing symlink output')
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.stat() if path.exists() else None
    if existing is not None and os.geteuid() not in (0, existing.st_uid):
        raise PermissionError('Run metadata maintenance as the existing file owner')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent,
                                         prefix='.' + path.name, delete=False) as handle:
            temporary = Path(handle.name)
            if existing is not None:
                os.fchmod(handle.fileno(), existing.st_mode & 0o777)
                if os.geteuid() == 0:
                    os.fchown(handle.fileno(), existing.st_uid, existing.st_gid)
            json.dump(value, handle, ensure_ascii=False, allow_nan=False, indent=2)
            handle.write('\n')
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def measured_music(source, *, cache_dir=None):
    """Reusable values keyed to actual SHA, not IDs, offsets, mtimes or filenames."""
    source = Path(source)
    try:
        if not source.is_file() or source.is_symlink():
            return None
        digest = source_sha256(source)
        cache = Path(cache_dir) if cache_dir is not None else media_root() / '.loudness-cache'
        path = cache / (digest + '.json')
        try:
            row = json.loads(path.read_text()) if not path.is_symlink() else {}
            if (isinstance(row, dict) and row.get('version') == ANALYSIS_VERSION
                    and row.get('fileSha256') == digest and 'loudnessDb' in row
                    and (row['loudnessDb'] is None or finite_loudness(row['loudnessDb']))):
                return row['loudnessDb']
        except (OSError, ValueError):
            pass
        value = measure_loudness(source)
        # Do not memoize a failed process as permanent silence. A later run retries.
        if value is not None and source_sha256(source) == digest:
            try:
                atomic_json(path, {'version': ANALYSIS_VERSION, 'fileSha256': digest,
                                   'loudnessDb': value})
            except OSError:
                pass  # Read-only cache must not prevent a measured render.
            return value
        return None
    except OSError:
        return None
