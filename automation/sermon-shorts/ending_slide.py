"""Plain-text ending slide contract shared by intake and renderer."""
from datetime import date
import json
import re
import subprocess
import unicodedata
from pathlib import Path
from media_root import media_root

MAX_CHARACTERS = 300
MAX_LINES = 16
LINE_UNITS = 30
BACKGROUND_PATHS = {
    name: media_root() / 'backgrounds' / f'{name}.jpg'
    for name in (
    'lighting-001',
    'lighting-002',
    'lighting-003',
    'lighting-004',
    'lighting-005',
    'lighting-006',
    'lighting-007',
    'sky', 'mountains', 'forest', 'river', 'sea', 'light', 'prayer', 'bible',
    'sky-003',
    'sky-004',
    'sky-005',
    'sky-007',
    'sky-008',
    'sky-009',
    'sky-011',
    'sky-012',
    'sky-013',
    'sky-014',
    'sky-015',
    'sky-020',
    'sky-021',
    'sky-023',
    'sky-024',
    'sky-026',
    'sky-027',
    'sky-028',
    'sky-029',
    'sky-030',
    'sky-031',
    'sky-032',
    'mountains-002',
    'mountains-005',
    'mountains-006',
    'mountains-007',
    'mountains-008',
    'mountains-009',
    'mountains-027',
    'mountains-028',
    'mountains-030',
    'mountains-031',
    'forest-001',
    'forest-002',
    'forest-003',
    'forest-006',
    'forest-007',
    'forest-008',
    'forest-010',
    'forest-014',
    'forest-015',
    'forest-016',
    'forest-017',
    'forest-018',
    'forest-019',
    'forest-020',
    'forest-021',
    'forest-022',
    'forest-024',
    'forest-025',
    'forest-026',
    'forest-027',
    'forest-028',
    'forest-029',
    'forest-030',
    'forest-031',
    'forest-032',
    'river-023',
    'river-024',
    'river-025',
    'river-027',
    'sea-002',
    'sea-003',
    'sea-005',
    'sea-007',
    'sea-008',
    'sea-009',
    'sea-010',
    'sea-017',
    'sea-018',
    'sea-021',
    'sea-024',
    'sea-026',
    'sea-027',
    'light-001',
    'light-002',
    'light-003',
    'light-004',
    'light-006',
    'light-007',
    'light-008',
    'light-018',
    'light-020',
    'light-021',
    'light-023',
    'light-024',
    'light-026',
    'light-027',
)
}


FONT_OPTIONS = {
    'nanum-gothic': ('NanumGothic.ttf', 'NanumGothic'),
    'nanum-myeongjo': ('NanumMyeongjo.ttf', 'NanumMyeongjo'),
    'nanum-square-round': ('NanumSquareRoundR.ttf', 'NanumSquareRound'),
    'nanum-barun-gothic': ('NanumBarunGothic.ttf', 'NanumBarunGothic'),
    'nanum-square': ('NanumSquareR.ttf', 'NanumSquare'),
    'nanum-gothic-coding': ('NanumGothicCoding.ttf', 'NanumGothicCoding'),
}
FONT_DIRECTORY = Path('/usr/share/fonts/truetype/nanum')


def normalize_font(job):
    value = job.get('fontId', 'nanum-gothic')
    if not isinstance(value, str) or value not in FONT_OPTIONS:
        raise ValueError('fontId must be one of: ' + ', '.join(FONT_OPTIONS))
    return value


def normalize_ending_backgrounds(job):
    """Validate against RAW texts, then skip precisely the same blank indices."""
    normalize_endings(job)
    if 'endingBackgroundIds' not in job:
        return None
    texts = job.get('endingTexts')
    values = job['endingBackgroundIds']
    if (not isinstance(texts, list) or not isinstance(values, list) or
            len(values) != len(texts)):
        raise ValueError('endingBackgroundIds must parallel raw endingTexts')
    for value in values:
        if value is not None:
            normalize_background({'backgroundId': value})
    return [background for (heading, body), background in zip(normalize_ending_parts(job), values)
            if heading or body]


def normalize_font_size(value, *, intro=False):
    maximum = 200 if intro else 120
    if type(value) is not int or not 32 <= value <= maximum:
        raise ValueError(f'Slide font size must be an integer from 32 to {maximum}')
    return value


def normalize_ending_alignment(job):
    value = job.get('endingTextAlign', 'center')
    if value not in ('left', 'center'):
        raise ValueError('endingTextAlign must be left or center')
    return value


def normalize_slide_options(job):
    """Keep inheritance markers; validate arrays before filtering blank endings."""
    normalize_endings(job)
    options = {'introFontId': job.get('introFontId'),
               'introFontSize': normalize_font_size(job.get('introFontSize', 90), intro=True),
               'introBackgroundId': job.get('introBackgroundId')}
    alignment = normalize_ending_alignment(job)
    if 'endingTextAlign' in job:
        options['endingTextAlign'] = alignment
    if options['introFontId'] is not None:
        normalize_font({'fontId': options['introFontId']})
    if options['introBackgroundId'] is not None:
        normalize_background({'backgroundId': options['introBackgroundId']})
    backgrounds = normalize_ending_backgrounds(job)
    if backgrounds is not None:
        options['endingBackgroundIds'] = backgrounds
    for key in ('endingFontIds', 'endingFontSizes'):
        if key not in job:
            continue
        texts, values = job.get('endingTexts'), job[key]
        if (not isinstance(texts, list) or not isinstance(values, list) or
                len(texts) != len(values)):
            raise ValueError(f'{key} must parallel raw endingTexts')
        for value in values:
            if value is not None:
                if key == 'endingFontIds':
                    normalize_font({'fontId': value})
                else:
                    normalize_font_size(value)
        options[key] = [value for (heading, body), value in zip(normalize_ending_parts(job), values)
                        if heading or body]
    return options


def normalize_source_published_date(job):
    """An optional calendar date, never a timestamp or locale-dependent date."""
    value = job.get('sourcePublishedDate', '')
    if not isinstance(value, str):
        raise ValueError('sourcePublishedDate must be YYYY-MM-DD or empty')
    if value == '':
        return value
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        raise ValueError('sourcePublishedDate must be YYYY-MM-DD or empty')
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError('sourcePublishedDate must be a valid calendar date') from exc
    return value


def normalize_intro(job):
    """Only explicit booleans opt in; old manifests keep their original timeline."""
    value = job.get('introEnabled', False)
    if not isinstance(value, bool):
        raise ValueError('introEnabled must be a boolean')
    return value


def normalize_ending_enabled(job):
    """Endings are enabled for legacy manifests; explicit values must be boolean."""
    value = job.get('endingEnabled', True)
    if not isinstance(value, bool):
        raise ValueError('endingEnabled must be a boolean')
    return value


def normalize_background(job):
    """Missing legacy selection defaults to sky; paths/URLs never enter resolution."""
    value = job.get('backgroundId', 'sky')
    if not isinstance(value, str) or value not in BACKGROUND_PATHS:
        raise ValueError('backgroundId must be one of: ' + ', '.join(BACKGROUND_PATHS))
    return value


def normalize_text(value):
    if not isinstance(value, str):
        raise ValueError('endingText must be a string')
    value = value.replace('\r\n', '\n').replace('\r', '\n')
    if len(value) > MAX_CHARACTERS:
        raise ValueError('endingText must be at most 300 characters')
    if any(unicodedata.category(char).startswith('C') and char != '\n' for char in value):
        raise ValueError('endingText contains unsupported control characters')
    value = value.strip()
    if len(wrap_text(value).splitlines()) > MAX_LINES:
        raise ValueError('endingText needs more than 16 lines')
    return value


def normalize_storyboard(job):
    """Validate a permutation of raw slide identities, including blank endings."""
    normalize_ending_enabled(job)
    endings = normalize_raw_endings(job)
    expected = (['intro'] if normalize_intro(job) else []) + ['body']
    expected += [f'ending-{index}' for index in range(len(endings))]
    if 'storyboardOrder' not in job:
        return expected
    order = job['storyboardOrder']
    if (not isinstance(order, list) or any(not isinstance(token, str) for token in order)
            or len(order) != len(expected) or set(order) != set(expected)):
        raise ValueError('storyboardOrder must contain body, enabled intro, and every raw ending exactly once')
    return list(order)


def normalize_storyboard_snapshot(job):
    """Persist raw arrays so repeated normalization cannot renumber slide tokens."""
    from slide_timing import normalize_timing
    from body_fonts import normalize_body_fonts
    options = normalize_slide_options(job)
    options.update(normalize_body_fonts(job))
    options['sourcePublishedDate'] = normalize_source_published_date(job)
    options['introChurchName'] = normalize_intro_church(job)
    options.update(normalize_timing(job))
    options['endingEnabled'] = normalize_ending_enabled(job)
    options['endingTexts'] = normalize_raw_endings(job)
    if 'endingTitles' in job:
        options['endingTitles'] = [heading for heading, _ in normalize_ending_parts(job)]
    options['storyboardOrder'] = normalize_storyboard(job)
    for key in ('endingBackgroundIds', 'endingFontIds', 'endingFontSizes'):
        if key in job:
            options[key] = list(job[key])
    return options


def normalize_ending_parts(job):
    """Raw-index heading/body view; never rewrite legacy persisted text."""
    bodies = normalize_raw_endings(job)
    if 'endingTitles' in job:
        titles = job['endingTitles']
        if (not isinstance(job.get('endingTexts'), list) or not isinstance(titles, list)
                or len(titles) != len(bodies)):
            raise ValueError('endingTitles must parallel raw endingTexts')
        normalized = []
        for title in titles:
            if not isinstance(title, str) or len(title) > 100:
                raise ValueError('endingTitles must contain strings of at most 100 characters')
            title = title.replace('\r\n', '\n').replace('\r', '\n')
            if any(unicodedata.category(char).startswith('C') and char != '\n' for char in title):
                raise ValueError('endingTitles contains unsupported control characters')
            normalized.append(title.strip())
        return list(zip(normalized, bodies))
    parts = []
    for body in bodies:
        split = re.split(r'\n[ \t]*\n', body, maxsplit=1)
        if len(split) == 2 and split[0].strip() and '\n' not in split[0]:
            # Old combined strings are valid without regeneration/migration.
            parts.append((split[0].strip(), split[1].strip()))
        else:
            parts.append(('', body))
    return parts


def normalize_endings(job):
    """Compact presence/text view, including title-only slides."""
    return ['\n\n'.join(value for value in pair if value)
            for pair in normalize_ending_parts(job) if any(pair)]


def normalize_raw_endings(job):
    """Explicit array wins over the legacy singleton; retain raw index alignment."""
    if 'endingTexts' in job:
        values = job['endingTexts']
        if not isinstance(values, list) or len(values) > 10:
            raise ValueError('endingTexts must be an array of at most 10 strings')
    else:
        values = [job['endingText']] if 'endingText' in job else []
    return [normalize_text(value) for value in values]


def text_width_units(char, wide_latin=False):
    if unicodedata.combining(char):
        return 0
    if unicodedata.east_asian_width(char) in 'WF':
        return 2
    # Bold Latin capitals can approach a full em in the provisioned fonts.
    if wide_latin and (char.isascii() and char.isupper() or char in 'mw@%&'):
        return 2
    return 1


def wrap_text(value, line_units=LINE_UNITS, *, wide_latin=False):
    # Explicit title/intro line breaks survive width wrapping on every platform.
    value = unicodedata.normalize('NFC', value).replace('\r\n', '\n').replace('\r', '\n')
    lines = []
    for paragraph in value.split('\n'):
        line, width = '', 0
        for word in paragraph.split():
            word_width = sum(text_width_units(char, wide_latin) for char in word)
            if line and width + 1 + word_width > line_units:
                lines.append(line.rstrip())
                line, width = '', 0
            if line:
                line += ' '
                width += 1
            # Only words wider than the entire line may break internally.
            for char in word:
                units = text_width_units(char, wide_latin)
                if width + units > line_units:
                    lines.append(line.rstrip())
                    line, width = '', 0
                line += char
                width += units
        lines.append(line.rstrip())
    return '\n'.join(lines)


def read_settings(path, job_id=None, requested_at=None):
    raw = Path(path).read_bytes()
    if len(raw) > 16384:
        raise ValueError('Ending settings are too large')
    record = json.loads(raw)
    if not isinstance(record, dict) or 'endingText' not in record:
        raise ValueError('Missing endingText in settings')
    if 'error' in record:
        raise ValueError('Admin ending settings invalid: ' + str(record['error']))
    if job_id is not None:
        from datetime import datetime, timezone
        if record.get('id') != job_id:
            raise ValueError('Settings snapshot belongs to another job')
        values = [requested_at, record.get('synchronizedAt')]
        if any(not isinstance(value, str) or not value.endswith('Z') for value in values):
            raise ValueError('Settings snapshot/request needs UTC timestamps')
        requested, synchronized = [datetime.fromisoformat(value[:-1] + '+00:00')
                                   for value in values]
        if synchronized < requested or synchronized > datetime.now(timezone.utc):
            raise ValueError('Settings snapshot is stale or from the future')
    return normalize_text(record['endingText'])


def escape_ass(text):
    """Prevent plain text from introducing ASS overrides or escape sequences."""
    return text.replace('\\', '＼').replace('{', '｛').replace('}', '｝').replace('\n', r'\N')


DEFAULT_CHURCH_NAME = '라이트하우스 순천 더교회'
DEFAULT_ENDING_SIZE = 76


def normalize_intro_church(job):
    value = job.get('introChurchName', DEFAULT_CHURCH_NAME)
    if not isinstance(value, str) or len(value) > 30 or re.search(r'[\x00-\x1f\x7f]', value):
        raise ValueError('introChurchName must be single-line text up to 30 characters')
    return value.strip()


def date_event(source_published_date):
    value = normalize_source_published_date({'sourcePublishedDate': source_published_date})
    if not value:
        return ''
    return ('Dialogue: 1,0:00:00.00,0:10:00.00,Default,,0,0,0,,'
            + r'{\an3\pos(984,170)\fs48\bord0\shad0}' + escape_ass(value.replace("-", ".")) + '\n')


def intro_footer_events(source_published_date, church_name=DEFAULT_CHURCH_NAME):
    event = 'Dialogue: 1,0:00:00.00,0:10:00.00,Default,,0,0,0,,'
    # Fixed 1080x1920 geometry, independent of the configurable title size.
    events = []
    for y in (70, 220):
        events.append(event + rf'{{\an7\pos(80,{y})\bord0\shad0\p1}}'
                      'm 0 0 l 920 0 920 1 0 1{\\p0}\n')
    return ''.join(events) + header_events(source_published_date, church_name)


def header_events(source_published_date, church_name):
    date = date_event(source_published_date)
    name = normalize_intro_church({'introChurchName': church_name})
    if not name:
        return date
    # Keep the 48px baseline shared with the date. Reserve 320px for the
    # date and gutter; compress only overlong names, never wrap into the title.
    width = sum(16 if c.isspace() else 48 for c in name)
    available = 568 if date else 888
    scale = rf'\fscx{100 * available // width}' if width > available else ''
    return ('Dialogue: 1,0:00:00.00,0:10:00.00,Default,,0,0,0,,'
            + rf'{{\an1\pos(96,170)\fs48\bord0\shad0{scale}}}' + escape_ass(name) + '\n' + date)


def write_ass(path, text, *, title=False, intro=False, font_id='nanum-gothic',
              font_size=None, source_published_date='', intro_church_name=DEFAULT_CHURCH_NAME,
              content_width=920):
    """Use libass for Unicode shaping; Ubuntu ARM drawtext truncates Korean."""
    footer = intro_footer_events(source_published_date, intro_church_name) if intro else ''
    alignment, margin, size = (5, 0, 180) if title else (5, 0, 90 if intro else 54)
    if font_size is not None:
        if title:
            from body_fonts import normalize_body_fonts
            size = normalize_body_fonts({'bodyTitleFontSize': font_size})['bodyTitleFontSize']
        else:
            size = normalize_font_size(font_size, intro=intro)
    # Fit actual normalized syllables, not NFD jamo. Explicit newlines survive.
    # Conservative em widths leave room for all provisioned Korean fonts.
    available_height = 480 if title else 1300
    if title:
        footer = header_events(source_published_date, intro_church_name)
        if footer:
            available_height = 356
        # User-entered hard breaks are deliberate; only unbroken headings prefer
        # one line. Fit the longest explicit line, never collapse it into a space.
        text = unicodedata.normalize('NFC', text).replace('\r\n', '\n').replace('\r', '\n')
        text = '\n'.join(re.sub(r'[^\S\n]+', ' ', line).strip()
                         for line in text.split('\n')).strip()
        lines = text.split('\n')
        units = max(sum(0 if unicodedata.combining(char) else
                        (2 if unicodedata.east_asian_width(char) in 'WF' else 1)
                        for char in line) for line in lines)
        fitted_size = size
        while fitted_size > 24 and (units * fitted_size * .55 > 920 or
                                    len(lines) * fitted_size * 1.3 > available_height):
            fitted_size -= 2
        if units * fitted_size * .55 <= 920:
            size = fitted_size
    while True:
        fitted = wrap_text(text, line_units=max(4, int(content_width / (size * .55))))
        if len(fitted.splitlines()) * size * 1.3 <= available_height or size <= 24:
            break
        size -= 2
    safe = escape_ass(fitted)
    if title:
        center = 388 if footer else 326
        safe = rf'{{\an5\pos(540,{center})}}' + safe
    family = FONT_OPTIONS[normalize_font({'fontId': font_id})][1]
    path.write_text(
        '[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n'
        'WrapStyle: 2\n[V4+ Styles]\n'
        'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, '
        'BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, '
        'BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n'
        f'Style: Default,{family},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,'
        f'&H00000000,0,0,0,0,100,100,0,0,1,0,0,{alignment},30,30,{margin},1\n'
        '[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
        f'Dialogue: 0,0:00:00.00,0:10:00.00,Default,,0,0,0,,{safe}\n' + footer,
        encoding='utf-8',
    )


def ending_layout(heading, body, font_size=DEFAULT_ENDING_SIZE):
    """1080x1920 geometry shared with the editor; sizes are in native pixels."""
    size = normalize_font_size(font_size)
    # Canonical editor contract: 980px content width, 50px side margins.
    # A heading shrinks independently to 24px before it may wrap; body size
    # changes only for the existing 1300px overall vertical safety bound.
    heading = re.sub(r'\s+', ' ', unicodedata.normalize('NFC', heading)).strip()
    units = sum(text_width_units(char, True) for char in heading)
    while True:
        heading_size = int(size * 1.25 + .5)
        while heading_size > 24 and units * heading_size * .55 > 980:
            heading_size = max(24, heading_size - 2)
        title_lines = (wrap_text(heading, max(4, int(980 / (heading_size * .55))),
                                 wide_latin=True).split('\n') if heading else [])
        body_lines = (wrap_text(body, max(4, int(980 / (size * .55))),
                               wide_latin=True).split('\n') if body else [])
        gap = 48 if heading and body else 0
        height = len(title_lines) * heading_size * 1.3 + len(body_lines) * size * 1.3 + gap
        if height <= 1300 or size <= 24:
            break
        size = max(24, size - 2)
    y = 960 - height / 2
    lines = []
    for values, pixels, bold in ((title_lines, heading_size, True), (body_lines, size, False)):
        if not bold and values and title_lines:
            y += gap
        for text in values:
            lines.append({'text': text, 'size': pixels, 'bold': bold,
                          'y': y + pixels * 1.3 / 2})
            y += pixels * 1.3
    return lines


def write_ending_ass(path, heading, body, *, font_id='nanum-gothic', font_size=DEFAULT_ENDING_SIZE,
                     explicit=False, text_align='center'):
    # Preserve only missing-field body-only legacy output. All explicit pairs
    # use editor-matched line geometry, even with an intentionally empty title.
    text_align = normalize_ending_alignment({'endingTextAlign': text_align})
    write_ass(path, body, font_id=font_id, font_size=font_size, content_width=980)
    if not heading and not explicit and text_align == 'center':
        return
    header = path.read_text(encoding='utf-8').split('Dialogue:', 1)[0]
    event = 'Dialogue: 0,0:00:00.00,0:10:00.00,Default,,0,0,0,,'
    events = []
    for line in ending_layout(heading, body, font_size):
        alignment, x = (4, 50) if text_align == 'left' else (5, 540)
        override = (rf'{{\an{alignment}\pos({x},{line["y"]:.2f})\fs{line["size"]}'
                    rf'\b{1 if line["bold"] else 0}}}')
        events.append(event + override + escape_ass(line['text']) + '\n')
    path.write_text(header + ''.join(events), encoding='utf-8')


def korean_font(font_id='nanum-gothic'):
    """Resolve only the selected installed font; never silently substitute."""
    filename, _ = FONT_OPTIONS[normalize_font({'fontId': font_id})]
    selected = FONT_DIRECTORY / filename
    result = subprocess.check_output(
        ['fc-list', ':lang=ko', '--format=%{file}\n'], text=True)
    if str(selected) in result.splitlines() and selected.is_file():
        return selected
    raise ValueError(f'Install/provision selected Korean font: {selected}')
