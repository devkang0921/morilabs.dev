"""Offline fixed-asset allowlist; only fully downloaded, checksum-verified music."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat

from media_root import media_root
from music_license import licensed, valid_id

ROOT = media_root() / 'music'
UNAVAILABLE_REASON = '검증된 무료 라이선스 음악이 캐시되지 않았습니다. 현재 음악 없음만 지원합니다.'
_CACHE = None


class _Catalog(dict):
    def __init__(self, signature):
        super().__init__()
        self.signature = signature


def _signature():
    values = [str(ROOT)]
    for name in ('metadata.json', 'decode-report.json'):
        try:
            info = (ROOT / name).lstat()
            values.append((info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
        except FileNotFoundError:
            values.append(None)
    return tuple(values)


def tracks():
    global _CACHE
    signature = _signature()
    if _CACHE is None or isinstance(_CACHE, _Catalog) and _CACHE.signature != signature:
        _CACHE = _Catalog(signature)
        metadata = ROOT / 'metadata.json'
        if metadata.is_file() and not metadata.is_symlink():
            for row in json.loads(metadata.read_text()).get('tracks', []):
                identity = row.get('id', '')
                if not valid_id(identity):
                    continue
                filename = row.get('file', '')
                if filename not in tuple(identity + ext for ext in ('.mp3', '.ogg', '.wav')):
                    continue
                path = ROOT / filename
                if (not licensed(row) or not path.is_file() or path.is_symlink() or
                        identity.startswith('ai-lyria-') and filename != identity + '.wav'):
                    continue
                if hashlib.sha256(path.read_bytes()).hexdigest() != row.get('sha256'):
                    continue
                evidence = ROOT / (identity + '.license.html')
                if (row.get('licenseEvidence') != evidence.name or not evidence.is_file() or
                        evidence.is_symlink() or evidence.stat().st_size > 2 * 1024 * 1024 or
                        hashlib.sha256(evidence.read_bytes()).hexdigest() != row.get('licenseEvidenceSha256')):
                    continue
                _CACHE[identity] = dict(row)
        report_path = ROOT / 'decode-report.json'
        try:
            report = (json.loads(report_path.read_text()) if report_path.is_file()
                      and not report_path.is_symlink() else {})
        except (OSError, ValueError):
            report = {}
        verified = report.get('verified', {}) if isinstance(report, dict) else {}
        for identity, row in _CACHE.items():
            # verify_music.py binds native decoded duration to the exact file hash.
            measured = verified.get(identity, {}) if isinstance(verified, dict) else {}
            seconds = measured.get('durationSeconds') if isinstance(measured, dict) else None
            row.pop('durationSeconds', None)
            # Never trust collection metadata for native measurements.
            row.pop('loudnessDb', None)
            loudness = measured.get('loudnessDb') if isinstance(measured, dict) else None
            try:
                valid_loudness = (isinstance(loudness, (int, float))
                                  and not isinstance(loudness, bool) and math.isfinite(loudness))
            except OverflowError:
                valid_loudness = False
            if valid_loudness and measured.get('fileSha256') == row['sha256']:
                row['loudnessDb'] = loudness
            try:
                valid_duration = (isinstance(seconds, (int, float)) and not isinstance(seconds, bool)
                                  and math.isfinite(seconds) and seconds > 0)
            except OverflowError:
                valid_duration = False
            if valid_duration and measured.get('fileSha256') == row['sha256']:
                row['durationSeconds'] = seconds
        # Generated assets have no legacy exemption: both native measurements
        # must remain bound to the exact bytes before playback or selection.
        for identity in list(_CACHE):
            row = _CACHE[identity]
            if (identity.startswith('ai-lyria-') and
                    ('durationSeconds' not in row or 'loudnessDb' not in row)):
                del _CACHE[identity]
    return _CACHE


def excluded_ids(queue=None):
    """Read PHP's atomic exclusion ledger without reacquiring its writer lock.

    Maintenance publishes catalogs while already holding the library lock.
    A single descriptor reads either complete ledger; missing is legacy-safe,
    while corrupt/unsafe ledgers fail closed. Assets are never removed here.
    """
    if queue is None:
        from music_maintenance import QUEUE
        queue = QUEUE
    folder = Path(queue) / 'music-maintenance'
    if folder.is_symlink():
        raise ValueError('invalid_music_exclusion_ledger')
    try:
        fd = os.open(folder / 'excluded.json', os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return set()
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 2_000_000:
            raise ValueError('invalid_music_exclusion_ledger')
        value = json.load(stream)
    return validate_exclusions(value)


def validate_exclusions(value):
    if (not isinstance(value, dict) or set(value) != {'version', 'excluded'} or
            type(value['version']) is not int or value['version'] != 1 or
            not isinstance(value['excluded'], list) or
            any(not valid_id(identity) for identity in value['excluded']) or
            value['excluded'] != sorted(set(value['excluded']))):
        raise ValueError('invalid_music_exclusion_ledger')
    return set(value['excluded'])


NEGATIVE_MOOD = re.compile(
    r'\b(?:sad|sorrow|melanchol[a-z]*|dark|ominous|tense|tension|dramatic|aggressive|'
    r'epic|horror|funeral|mourning|vocals?|singing(?![- ]bowl\b)|choir|drums?|percussion|rock|metal|'
    r'8-bit|chiptune|retro)\b', re.I)
POSITIVE_MOOD = re.compile(
    r'\b(?:warm|gentle|hopeful|uplifting|peaceful|soothing|calm(?:ing)?|tender|bright|optimistic)\b', re.I)


def suitability_rank(identity, row):
    """Conservative source metadata evidence, never a claim of audition."""
    text = ' '.join(row.get(key, '') for key in ('description', 'category', 'genre', 'mood')
                    if isinstance(row.get(key), str))
    if (not re.search(r'\b(?:piano|ambient)\b', text, re.I) or
            not POSITIVE_MOOD.search(text) or NEGATIVE_MOOD.search(text)):
        return None
    tempos = [int(value) for value in re.findall(r'\b(\d{2,3})\s*bpm\b', text, re.I)]
    for key in ('tempoBpm', 'bpm'):
        if key in row:
            value = row[key]
            if (isinstance(value, bool) or not isinstance(value, (int, float)) or
                    not 0 < value <= 120):
                return None
            tempos.append(value)
    if any(value > 120 for value in tempos):
        return None
    return (not identity.startswith('cc0-jb-'),
            not bool(re.search(r'\b(?:modern|contemporary)\b', text, re.I)),
            not bool(re.search(r'\b(?:warm|hopeful|uplifting)\b', text, re.I)),
            not bool(re.search(r'\bpiano\b', text, re.I)), identity)


def eligible_tracks(queue=None, *, exclusion_snapshot=None):
    excluded = (excluded_ids(queue) if exclusion_snapshot is None
                else validate_exclusions(exclusion_snapshot))
    ranked = []
    for identity, row in tracks().items():
        if identity in excluded:
            continue
        rank = suitability_rank(identity, row)
        seconds = row.get('durationSeconds')  # tracks binds native decode to file SHA256.
        if (rank is None or isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or
                not math.isfinite(seconds) or seconds <= 0):
            continue
        ranked.append((rank, identity, row))
    return {identity: row for _, identity, row in sorted(ranked)}


def catalog():
    return [{'id': 'none', 'label': '음악 없음'}] + [
        {key: row[key] for key in (('id', 'label', 'license', 'licenseUrl',
                                   'attributionRequired', 'durationSeconds', 'loudnessDb') +
                                  (('provenance', 'licenseEvidence', 'licenseEvidenceSha256')
                                   if row['id'].startswith('ai-lyria-') else ())) if key in row}
        for row in eligible_tracks().values()]


DEFAULT_MUSIC_VOLUME = 0.25


def normalize_music_volume(record):
    """Manual linear BGM gain; missing legacy values use the current default."""
    value = record.get('musicVolume', DEFAULT_MUSIC_VOLUME)
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or
            not 0 <= value <= 1 or not math.isfinite(value)):
        raise ValueError('musicVolume must be a finite number between 0 and 1')
    return float(value)


def normalize_music_start(record, duration=None):
    value = record.get('musicStartSeconds', 0)
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or
            not 0 <= value <= 86400 or not math.isfinite(value)):
        raise ValueError('musicStartSeconds must be a finite number from 0 to 86400')
    if duration is not None and value >= duration:
        raise ValueError('musicStartSeconds must be before the end of the selected music track')
    return value


def normalize_music(record):
    value = record.get('musicId', 'none')
    if not isinstance(value, str) or (value != 'none' and value not in tracks()):
        raise ValueError('Selected music is unavailable; choose a cached catalog track or none')
    duration = None if value == 'none' else tracks()[value].get('durationSeconds')
    normalize_music_start(record, duration)
    normalize_music_volume(record)
    return value


def music_path(record):
    identity = normalize_music(record)
    return None if identity == 'none' else ROOT / tracks()[identity]['file']


def attribution(record):
    identity = normalize_music(record)
    return ''  # Only verified no-attribution CC0/provider-terms records enter the catalog.


def normalize_speed(record):
    value = record.get('speed', 1.2)
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or
            value not in tuple(step / 10 for step in range(10, 19))):
        raise ValueError('Speed must be 1.0 through 1.8 in 0.1 steps')
    return value
