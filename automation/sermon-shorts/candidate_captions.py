"""Validated clip-relative captions and immutable queue correction snapshots."""
import math
import os
from pathlib import Path
import re

from review_handoff import child_dir


def validate_captions(captions, duration):
    if (isinstance(duration, bool) or not isinstance(duration, (int, float)) or
            not math.isfinite(duration) or duration <= 0):
        raise ValueError('Invalid candidate duration')
    if not isinstance(captions, list) or len(captions) > 512:
        raise ValueError('Expected at most 512 caption cues')
    result, previous, total = [], 0, 0
    for cue in captions:
        if not isinstance(cue, dict) or set(cue) != {'start', 'end', 'text'}:
            raise ValueError('Invalid caption fields')
        start, end, text = cue['start'], cue['end'], cue['text']
        if (any(isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n)
                for n in (start, end)) or not previous <= start < end <= duration):
            raise ValueError('Caption times must be sorted and bounded by candidate duration')
        if (not isinstance(text, str) or not text.strip() or len(text) > 2000 or
                any(ord(c) < 32 and c not in '\n\t' for c in text)):
            raise ValueError('Invalid caption text')
        total += len(text)
        if total > 100000:
            raise ValueError('Caption text exceeds limit')
        result.append({'start': start, 'end': end, 'text': text})
        previous = start
    return result


def validate_overrides(record, candidates, identities):
    overrides = record.get('candidateOverrides', [])
    if not isinstance(overrides, list) or len(overrides) > len(identities):
        raise ValueError('Invalid candidate caption overrides')
    result, seen = [], set()
    for override in overrides:
        if not isinstance(override, dict) or set(override) != {'id', 'captions', 'captionsRevision'}:
            raise ValueError('Invalid candidate caption override fields')
        identity = override['id']
        if not isinstance(identity, str) or identity not in identities or identity in seen:
            raise ValueError('Caption override must identify a selected candidate once')
        revision = override['captionsRevision']
        if isinstance(revision, bool) or not isinstance(revision, int) or not 0 <= revision <= 2147483647:
            raise ValueError('Invalid captions revision')
        candidate = next(row for row in candidates if row['id'] == identity)
        result.append({'id': identity, 'captionsRevision': revision,
                       'captions': validate_captions(override['captions'], candidate['durationSeconds'])})
        seen.add(identity)
    return result


def snapshot_corrections(request, record, candidates):
    """Validate mutable private queue corrections ONLY before the first durable snapshot."""
    from queue_worker import read_json
    identities = record.get('candidateIds', [record.get('candidateId')])
    overrides = validate_overrides(record, candidates, identities)
    by_id = {row['id']: row for row in overrides}
    try:
        folder = child_dir(request, 'candidate-captions')
    except FileNotFoundError:
        folder = None
    try:
        for identity in identities:
            try:
                saved = read_json(folder, identity + '.json') if folder is not None else None
            except FileNotFoundError:
                saved = None
            proposed = by_id.get(identity)
            if saved is None:
                if proposed is not None:
                    candidate = next(row for row in candidates if row['id'] == identity)
                    if proposed['captionsRevision'] != 0 or proposed['captions'] != candidate.get('captions', []):
                        raise ValueError('Caption correction revision is stale')
                continue
            if (not isinstance(saved, dict) or set(saved) != {'candidateId', 'captions', 'captionsRevision'} or
                    saved['candidateId'] != identity):
                raise ValueError('Invalid saved candidate captions')
            expected = validate_overrides({'candidateOverrides': [
                {'id': identity, 'captions': saved['captions'], 'captionsRevision': saved['captionsRevision']}
            ]}, candidates, identities)[0]
            if proposed != expected:
                raise ValueError('Caption correction changed; resubmit the latest saved captions')
    finally:
        if folder is not None:
            os.close(folder)
    return record


def captions_from_transcript(transcript, candidate):
    start = candidate['startSeconds']
    duration = candidate['durationSeconds']
    cues = []
    for segment in transcript:
        left, right = max(start, segment['start']), min(start + duration, segment['end'])
        if right > left:
            cues.append({'start': max(0, left - start), 'end': min(duration, right - start),
                         'text': segment['text']})
    return validate_captions(cues, duration)


def read_srt(path, duration):
    def seconds(stamp):
        h, m, s, ms = map(int, re.split(r'[:,]', stamp))
        return h * 3600 + m * 60 + s + ms / 1000
    cues = []
    for block in re.split(r'\n\s*\n', Path(path).read_text(encoding='utf-8-sig').strip()):
        if not block:
            continue
        lines = block.splitlines()
        if len(lines) < 3:
            raise ValueError('Invalid candidate SRT')
        match = re.fullmatch(r'(\d{2}:\d{2}:\d{2},\d{3})\s+-->\s+(\d{2}:\d{2}:\d{2},\d{3})', lines[1])
        if not match:
            raise ValueError('Invalid candidate SRT timing')
        left, right = map(seconds, match.groups())
        if min(duration, right) > left:
            cues.append({'start': left, 'end': min(duration, right), 'text': '\n'.join(lines[2:])})
    return validate_captions(cues, duration)


def write_srt(path, captions):
    def srt_time(seconds):
        value = round(seconds * 1000)
        return f'{value // 3600000:02}:{value // 60000 % 60:02}:{value // 1000 % 60:02},{value % 1000:03}'

    content = ''.join(f'{index}\n{srt_time(cue["start"])} --> {srt_time(cue["end"])}\n'
                      + '\n'.join(line for line in cue['text'].splitlines() if line.strip()) + '\n\n'
                      for index, cue in enumerate(captions, 1))
    Path(path).write_text(content, encoding='utf-8')
    Path(path).chmod(0o600)


def apply_captions(clip, candidate, record, target):
    override = next((row for row in record.get('candidateOverrides', [])
                     if row['id'] == candidate['id']), None)
    if override is not None:
        cues = validate_captions(override['captions'], candidate['durationSeconds'])
        clip.pop('subtitles', None)
        if cues:
            write_srt(target, cues)
            clip['subtitles'] = str(target)
    elif candidate.get('subtitles'):
        clip['subtitles'] = candidate['subtitles']
    elif candidate.get('captions'):
        write_srt(target, validate_captions(candidate['captions'], candidate['durationSeconds']))
        clip['subtitles'] = str(target)
