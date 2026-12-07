"""Render-only caption pagination; never rewrite editable source captions."""
import re
import unicodedata

from candidate_captions import read_srt
from ending_slide import escape_ass, wrap_text

LINE_UNITS = 22
MAX_LINES = 3
FONT_SIZE = 78


def pages(cue, line_units=LINE_UNITS):
    """Legacy approximate pagination; not a speech-alignment algorithm."""
    text = unicodedata.normalize('NFC', cue['text'])
    text = re.sub(r'\s+', ' ', text).strip()
    sentences = re.findall(r'.+?(?:[.!?。！？]+(?:\s+|$)|$)', text)
    chunks = []
    for sentence in sentences:
        lines = wrap_text(sentence.strip(), line_units=line_units).splitlines()
        chunks.extend('\n'.join(lines[i:i + MAX_LINES])
                      for i in range(0, len(lines), MAX_LINES))
    weights = [len(re.sub(r'\s', '', text)) for text in chunks]
    total = sum(weights)
    elapsed = 0
    result = []
    for text, weight in zip(chunks, weights):
        start = cue['start'] + (cue['end'] - cue['start']) * elapsed / total
        elapsed += weight
        end = cue['start'] + (cue['end'] - cue['start']) * elapsed / total
        result.append(dict(start=start, end=end, text=text))
    return result


def ass_time(seconds):
    ticks = round(seconds * 100)
    return f'{ticks // 360000}:{ticks // 6000 % 60:02}:{ticks // 100 % 60:02}.{ticks % 100:02}'


def write_caption_ass(source, target, duration, family, *, pre_paged=False, font_size=FONT_SIZE):
    from body_fonts import caption_line_units
    line_units = caption_line_units(font_size)
    cues = read_srt(source, duration)
    header = (
        '[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n'
        'WrapStyle: 2\n[V4+ Styles]\n'
        'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, '
        'BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, '
        'BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n'
        f'Style: Default,{family},{font_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,'
        '0,0,0,0,100,100,0,0,1,1,0,5,54,54,0,1\n'
        '[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
    )
    events = []
    for cue in cues:
        for page in ([cue] if pre_paged else pages(cue, line_units)):
            events.append(f'Dialogue: 0,{ass_time(page["start"])},{ass_time(page["end"])},'
                          'Default,,0,0,0,,{\\an5\\pos(540,1594)}'
                          + escape_ass(page['text']) + '\n')
    target.write_text(header + ''.join(events), encoding='utf-8')
