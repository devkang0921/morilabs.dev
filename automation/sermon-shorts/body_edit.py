"""Bounded deterministic body edits shared by processed previews and final renders."""
import math
from pathlib import Path
import re
import subprocess

REVISION = re.compile(r'[0-9a-f]{32}\Z')
MAX_REVISIONS = 20


def normalize_silence(record):
    value = record.get('removeSilence', False)
    if not isinstance(value, bool):
        raise ValueError('removeSilence must be boolean')
    return value


def validate_ranges(ranges, duration):
    if not isinstance(ranges, list) or not 1 <= len(ranges) <= 128:
        raise ValueError('Invalid retained speech ranges')
    previous = 0
    result = []
    for pair in ranges:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError('Invalid retained speech range')
        start, end = pair
        if any(isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n)
               for n in pair) or not previous <= start < end <= duration + 0.001:
            raise ValueError('Invalid retained speech range bounds')
        result.append([float(start), min(float(end), duration)])
        previous = end
    if sum(end - start for start, end in result) < 0.25:
        raise ValueError('Not enough speech remains after silence removal')
    return result


def ranges_from_detection(stderr, duration):
    """Remove >=0.4s silences at -35dB, retaining 120ms speech-edge padding."""
    intervals = []
    opened = None
    for kind, text in re.findall(r'silence_(start|end):\s*(-?\d+(?:\.\d+)?)', stderr):
        position = max(0.0, min(duration, float(text)))
        if kind == 'start':
            opened = position
        elif opened is not None:
            intervals.append((opened, position))
            opened = None
    if opened is not None:
        intervals.append((opened, duration))
    kept, cursor = [], 0.0
    for start, end in intervals:
        left = start + (0.12 if start > 0 else 0)
        right = end - (0.12 if end < duration else 0)
        if right <= left:
            continue
        if left > cursor:
            kept.append([cursor, left])
        cursor = max(cursor, right)
    if cursor < duration:
        kept.append([cursor, duration])
    return validate_ranges(kept, duration)


def detect_ranges(source, start, duration):
    result = subprocess.run(
        ['ffmpeg', '-nostdin', '-hide_banner', '-threads', '2', '-ss', str(start),
         '-t', str(duration), '-i', str(source), '-map', '0:a:0', '-vn', '-sn', '-dn',
         '-af', 'asetpts=PTS-STARTPTS,silencedetect=noise=-35dB:d=0.4', '-f', 'null', '-'],
        capture_output=True, text=True, check=True, timeout=180)
    return ranges_from_detection(result.stderr, duration)


def trim_filters(ranges, *, video):
    """Build synchronized AV trims; never concatenate audio without matching video."""
    filters = []
    count = len(ranges)
    for kind in (('v', 'a') if video else ('a',)):
        # Input seeking can retain a nonzero first timestamp. Detection and all
        # retained ranges use the clip-local clock, never the container clock.
        pts = 'setpts' if kind == 'v' else 'asetpts'
        filters.append(f'[0:{kind}:0]{pts}=PTS-STARTPTS[local{kind}]')
        labels = ''.join(f'[cut{kind}{i}]' for i in range(count))
        if count > 1:
            split = 'split' if kind == 'v' else 'asplit'
            filters.append(f'[local{kind}]{split}={count}{labels}')
        for index, (start, end) in enumerate(ranges):
            source = f'[cut{kind}{index}]' if count > 1 else f'[local{kind}]'
            trim = 'trim' if kind == 'v' else 'atrim'
            pts = 'setpts' if kind == 'v' else 'asetpts'
            filters.append(f'{source}{trim}=start={start}:end={end},{pts}=PTS-STARTPTS[{kind}part{index}]')
        parts = ''.join(f'[{kind}part{i}]' for i in range(count))
        filters.append(parts + f'concat=n={count}:v={int(kind == "v")}:a={int(kind == "a")}[body{kind}]')
    return filters


def retime_srt(source, target, ranges, speed):
    def seconds(value):
        h, m, s, ms = map(int, re.split(r'[:,]', value))
        return h * 3600 + m * 60 + s + ms / 1000

    def stamp(value):
        value = round(value * 1000)
        return f'{value // 3600000:02}:{value // 60000 % 60:02}:{value // 1000 % 60:02},{value % 1000:03}'

    result = []
    pattern = re.compile(r'(\d{2}:\d{2}:\d{2},\d{3})\s+-->\s+(\d{2}:\d{2}:\d{2},\d{3})')
    for block in re.split(r'\n\s*\n', Path(source).read_text(encoding='utf-8-sig').strip()):
        lines = block.splitlines()
        if not lines:
            continue
        match = pattern.fullmatch(lines[1].strip()) if len(lines) >= 3 else None
        if match is None:
            raise ValueError('Invalid SRT subtitle timing')
        start, end = map(seconds, match.groups())
        elapsed = 0.0
        for left, right in ranges:
            first, last = max(start, left), min(end, right)
            if last > first:
                result.append(f'{len(result) + 1}\n{stamp((elapsed + first - left) / speed)} --> '
                              f'{stamp((elapsed + last - left) / speed)}\n' + '\n'.join(lines[2:]) + '\n')
            elapsed += right - left
    Path(target).write_text('\n'.join(result), encoding='utf-8')
