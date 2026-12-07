"""Use observed transcript boundaries without replacing reviewed caption text.

Sidecars declare clock=source (absolute media seconds) or clock=clip (before
silence removal/speed/intro). Missing/coarse/mismatched timing stays explicitly
approximate for legacy jobs; requireCaptionTiming makes it a render error.
"""
import json
import math
import shutil
import unicodedata
from pathlib import Path

from candidate_captions import read_srt, write_srt
from caption_layout import LINE_UNITS, MAX_LINES, pages
from ending_slide import wrap_text


def text_index(text):
    text = unicodedata.normalize('NFC', text)
    indices = [i for i, char in enumerate(text)
               if not char.isspace() and not unicodedata.category(char).startswith('P')]
    return text, ''.join(text[i] for i in indices), indices


def timing_units(value, clip_start, duration):
    """Validate explicit clocks; never guess whether a timestamp is absolute."""
    if not isinstance(value, dict) or value.get('clock') not in ('source', 'clip'):
        raise ValueError('Caption timing requires clock=source or clock=clip')
    rows = value.get('words', value.get('segments'))
    if not isinstance(rows, list) or len(rows) > 200000:
        raise ValueError('Caption timing requires a bounded words/segments array')
    flattened = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Invalid caption timing segment')
        nested = row.get('words')
        if nested is not None:
            if not isinstance(nested, list):
                raise ValueError('Invalid caption timing words')
            flattened.extend(nested)
        else:
            flattened.append(row)
        if len(flattened) > 200000:
            raise ValueError('Too many caption timing units')
    result, previous = [], -1
    offset = clip_start if value['clock'] == 'source' else 0
    for row in flattened:
        if not isinstance(row, dict):
            raise ValueError('Invalid caption timing unit')
        start, end = row.get('start'), row.get('end')
        text = row.get('text', row.get('word'))
        if (any(type(t) not in (int, float) or not math.isfinite(t) for t in (start, end))
                or not 0 <= start < end or start < previous
                or not isinstance(text, str) or not text.strip()):
            raise ValueError('Invalid caption timing timestamps/text')
        previous = end
        left, right = max(0, start - offset), min(duration, end - offset)
        if right > left:
            result.append(dict(start=left, end=right, text=text))
    return result


def timed_pages(cue, units, line_units=LINE_UNITS):
    """Return pages only when every text boundary has an observed timing unit.

    Punctuation/spacing changes are safe: the displayed slices always come from
    the manual text. Lexical edits require freshly aligned timing, not guessed
    offsets or proportional redistribution.
    """
    selected = [row for row in units if row['end'] > cue['start']
                and row['start'] < cue['end']]
    text, key, indices = text_index(cue['text'])
    keys = [text_index(row['text'])[1] for row in selected]
    if not key or not selected or any(not item for item in keys) or ''.join(keys) != key:
        return None
    pieces, cursor = [], 0
    for i, (row, item) in enumerate(zip(selected, keys)):
        left = 0 if i == 0 else indices[cursor]
        cursor += len(item)
        right = len(text) if i == len(selected) - 1 else indices[cursor]
        piece = text[left:right]
        if len(wrap_text(piece, line_units).splitlines()) > MAX_LINES:
            return None  # Segment is too coarse; do not invent word timestamps.
        pieces.append(dict(start=max(cue['start'], row['start']),
                           end=min(cue['end'], row['end']), text=piece))
    result, group = [], None
    for piece in pieces:
        combined = group['text'] + piece['text'] if group is not None else ''
        if group is not None and len(wrap_text(combined, line_units).splitlines()) <= MAX_LINES:
            group['end'] = piece['end']
            group['text'] += piece['text']
        else:
            if group is not None:
                result.append(dict(group, text=wrap_text(group['text'], line_units)))
            group = dict(piece)
    if group is not None:
        result.append(dict(group, text=wrap_text(group['text'], line_units)))
    return result


def prepare_captions(source, target, duration, *, clip_start=0, timing_path=None,
                     cached_transcript=None, require_timing=False, font_size=78):
    from body_fonts import caption_line_units
    line_units = caption_line_units(font_size)
    if type(require_timing) is not bool:
        raise ValueError('requireCaptionTiming must be a boolean')
    units, origin = [], None
    if timing_path is not None:
        origin = 'explicit'
        units = timing_units(json.loads(Path(timing_path).read_text()), clip_start, duration)
    elif cached_transcript is not None and Path(cached_transcript).is_file():
        origin = 'source-transcript'
        try:
            observed = Path(cached_transcript).with_name('caption-timing.json')
            if observed.is_file():
                document = json.loads(observed.read_text())
            else:
                rows = json.loads(Path(cached_transcript).read_text())
                document = dict(clock='source', segments=rows)
            units = timing_units(document, clip_start, duration)
        except (ValueError, OSError):
            # Older source caches allow overlapping segments. An opportunistic
            # cache lookup must not break legacy renders or invent boundaries.
            origin = 'source-transcript-unusable'
    result, approximate, observed = [], 0, 0
    original = read_srt(source, duration)
    for cue in original:
        aligned = timed_pages(cue, units, line_units) if units else None
        if aligned is not None:
            result.extend(aligned)
            observed += 1
        elif len(wrap_text(cue['text'], line_units).splitlines()) <= MAX_LINES:
            # No new boundaries: original SRT timestamps remain authoritative.
            result.append(dict(cue, text=wrap_text(cue['text'], line_units)))
        else:
            approximate += 1
            if require_timing:
                raise ValueError('Caption timing is missing, mismatched, or too coarse; '
                                 'provide word/short-segment alignment for the reviewed text')
            result.extend(pages(cue, line_units))
    if result == original:
        shutil.copyfile(source, target)
    else:
        write_srt(target, result)
    return {'mode': 'approximate' if approximate else 'timestamp-backed',
            'source': origin or 'srt', 'alignedCues': observed,
            'approximateCues': approximate, 'pages': len(result)}
