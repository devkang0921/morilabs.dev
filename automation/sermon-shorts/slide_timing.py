"""Strict raw-aligned timing contract and outgoing video transition timeline."""
import math

TRANSITIONS = ('none', 'fade', 'slideleft', 'slideright',
               'slideup', 'slidedown', 'wipeleft', 'wiperight')
OVERLAP_SECONDS = 0.4


def duration(value):
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or
            not math.isfinite(value) or not 0.8 <= value <= 15):
        raise ValueError('Slide duration must be a finite number from 0.8 to 15')
    return value


def transition(value):
    if not isinstance(value, str) or value not in TRANSITIONS:
        raise ValueError('Transition must be one of: ' + ', '.join(TRANSITIONS))
    return value


def normalize_timing(job):
    """Resolve missing durations while preserving explicit timing and raw slots.

    Null durations inherit explicit global durations. Endings default to five
    seconds regardless of transition; explicit saved durations stay unchanged.
    """
    global_effect = transition(job.get('transitionEffect', 'none'))
    intro_effect = job.get('introTransition')
    if intro_effect is not None:
        transition(intro_effect)
    intro_seconds = job.get('introDurationSeconds')
    ending_seconds = job.get('endingDurationSeconds')
    options = {
        'introDurationSeconds': (2 if (intro_effect or global_effect) == 'none' else 2.8)
        if intro_seconds is None else duration(intro_seconds),
        'endingDurationSeconds': 5 if ending_seconds is None else duration(ending_seconds),
        'transitionEffect': global_effect,
        'introTransition': intro_effect,
    }
    for key, validator in (('endingDurations', duration), ('endingTransitions', transition)):
        if key not in job:
            continue
        texts, values = job.get('endingTexts'), job[key]
        if not isinstance(texts, list) or not isinstance(values, list) or len(texts) != len(values):
            raise ValueError(f'{key} must parallel raw endingTexts')
        for value in values:
            if value is not None:
                validator(value)
        options[key] = list(values)
    return options


def timeline(order, raw_endings, options, body_duration):
    """Return rendered (token, duration, outgoing effect), starts, and total."""
    items = []
    global_effect = options['transitionEffect']
    for token in order:
        if token == 'intro':
            seconds = options['introDurationSeconds']
            effect = options['introTransition'] or global_effect
        elif token == 'body':
            seconds, effect = body_duration, global_effect
        else:
            index = int(token.split('-')[1])
            if not raw_endings[index]:
                continue
            durations = options.get('endingDurations', [None] * len(raw_endings))
            effects = options.get('endingTransitions', [None] * len(raw_endings))
            seconds = durations[index] if durations[index] is not None else options['endingDurationSeconds']
            effect = effects[index] or global_effect
        items.append((token, seconds, effect))
    starts, total = {}, 0
    for index, (token, seconds, effect) in enumerate(items):
        starts[token] = total
        total += seconds
        if index < len(items) - 1 and effect != 'none':
            total -= OVERLAP_SECONDS
    return items, starts, total


def video_graph(items, labels):
    """Use concat for hard cuts and xfade for fixed 0.4-second overlaps."""
    if all(effect == 'none' for _, _, effect in items[:-1]):
        return [''.join(labels) + f'concat=n={len(labels)}:v=1:a=0[v]']
    filters = []
    for index, label in enumerate(labels):
        filters.append(f'{label}fps=30,settb=AVTB,setpts=PTS-STARTPTS[timed{index}]')
    current, elapsed = '[timed0]', items[0][1]
    for index in range(1, len(items)):
        effect = items[index - 1][2]
        output = '[v]' if index == len(items) - 1 else f'[joined{index}]'
        if effect == 'none':
            filters.append(f'{current}[timed{index}]concat=n=2:v=1:a=0{output}')
        else:
            elapsed -= OVERLAP_SECONDS
            filters.append(f'{current}[timed{index}]xfade=transition={effect}:'
                           f'duration={OVERLAP_SECONDS}:offset={elapsed:.9f}{output}')
        # concat uses a microsecond clock; xfade inputs must share it.
        if index < len(items) - 1:
            normalized = f'[clock{index}]'
            filters.append(f'{output}fps=30,settb=AVTB,setpts=PTS-STARTPTS{normalized}')
            current = normalized
        elapsed += items[index][1]
    return filters
