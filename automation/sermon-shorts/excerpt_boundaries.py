"""Conservative, timestamp-backed sentence boundaries for new AI excerpts.

Never infer a word timestamp by interpolating text inside a transcription chunk.
Existing cached choices remain immutable; this contract is for new selections.
"""
import math
import re

# Sentence punctuation alone is insufficient for Korean ASR (e.g. "시대에..").
KOREAN_END = re.compile(r'(?:다|요|죠|까|네|라|자|오|니다)[.!?。！？…]*[\s\"\'”’」)]*$')
PUNCTUATION_END = re.compile(r'[.!?。！？][\s\"\'”’」)]*$')
CONTINUATION = re.compile(r'^(?:라는|라고|이라[는고]|다고|다는|하며|하면서|하고\s|것을|것이|때문에)')


def complete(text):
    text = text.strip()
    if re.search('[가-힣]', text):
        return bool(KOREAN_END.search(text))
    return bool(PUNCTUATION_END.search(text))


def windows(segments, duration):
    """Return complete segment spans of 36–120 seconds, without guessed cuts."""
    if (isinstance(duration, bool) or not isinstance(duration, (int, float))
            or not math.isfinite(duration) or duration <= 0):
        raise ValueError('Invalid source duration')
    if not isinstance(segments, list) or not segments:
        raise ValueError('문장 경계를 확인할 수 있는 시간 정보 대본이 없습니다.')
    previous_start = -1
    for segment in segments:
        if not isinstance(segment, dict):
            raise ValueError('Invalid transcript segment')
        start, end, text = (segment.get(k) for k in ('start', 'end', 'text'))
        if (any(isinstance(v, bool) or not isinstance(v, (int, float))
                or not math.isfinite(v) for v in (start, end))
                or not 0 <= start < end <= duration + .05
                or start < previous_start or not isinstance(text, str) or not text.strip()):
            raise ValueError('Invalid transcript segment')
        previous_start = start
    # A boundary is safe only if no overlapping segment crosses it, the prior
    # sentence is complete, and the next segment is not a quotation continuation.
    boundaries = []
    furthest_end = 0
    for i, segment in enumerate(segments):
        furthest_end = max(furthest_end, segment['end'])
        following = segments[i + 1] if i + 1 < len(segments) else None
        safe = (complete(segment['text']) and furthest_end <= segment['end']
                and (following is None or (following['start'] >= furthest_end
                     and not CONTINUATION.match(following['text'].strip()))))
        boundaries.append(safe)
    result = []
    for i, segment in enumerate(segments):
        if i and not boundaries[i - 1]:
            continue
        if CONTINUATION.match(segment['text'].strip()):
            continue
        for j in range(i, len(segments)):
            length = segments[j]['end'] - segment['start']
            if length > 120:
                break
            if length >= 36 and boundaries[j]:
                result.append({'startSeconds': segment['start'],
                               'durationSeconds': round(length, 6)})
    return result


def align(items, allowed, duration, segments):
    """Reject guessed timestamps; never extend past the last complete sentence.

    ASR gaps are not proof of silence: omitted words can start the next thought.
    Keep the timestamp-backed sentence end, even when the next cue is far away.
    """
    result = []
    for item in items:
        match = next((w for w in allowed
                      if abs(w['startSeconds'] - item['startSeconds']) <= .02
                      and abs(w['durationSeconds'] - item['durationSeconds']) <= .02), None)
        if match is None:
            raise ValueError('AI가 문장 중간의 구간을 선택했습니다. 문장 경계가 확인된 구간만 사용할 수 있습니다.')
        start = match['startSeconds']
        end = start + match['durationSeconds']
        previous = max((s['end'] for s in segments if s['end'] <= start), default=0)
        lead = min(.1, max(0, start - previous) / 2)
        # Respect the source-excerpt ceiling without truncating speech.
        room = max(0, 120 - (end - start))
        lead = min(lead, room)
        result.append(dict(item, startSeconds=round(start - lead, 6),
                           durationSeconds=round(end - start + lead, 6)))
    return result
