"""A single private generation receipt per automatic source, independent of retries."""
import hashlib
import unicodedata

from automation_discovery import VIDEO
from music_generation import generate_track
from music_maintenance import lock, media_root, publish_catalog

# No transcript, project data or user-supplied instructions go to the music provider.
ARRANGEMENTS = {
    'prayer': 'Contemplative felt piano and soft low strings, breathing space, 68 BPM.',
    'comfort': 'Reassuring piano, warm cello and a subtle airy pad, 66 BPM.',
    'gratitude': 'Calm piano and fingerpicked nylon guitar with a gentle pulse, 74 BPM.',
    'reflection': 'Intimate piano, subdued strings and soft Rhodes chords, 70 BPM.',
}


def arrangement_for(design, candidate):
    text = unicodedata.normalize('NFC', ' '.join([
        design['title'], *design['endingTitles'], *design['endingTexts'],
        *(cue['text'] for cue in candidate.get('captions', []))]))
    for profile, keywords in [('comfort', ('위로', '눈물', '상처', '고난')),
                              ('prayer', ('기도', '간구', '묵상')),
                              ('gratitude', ('감사', '기쁨', '찬양'))]:
        if any(word in text for word in keywords):
            return profile
    return 'reflection'


def compose_once(root, queue, record):
    # Worker.tick holds .worker.lock, also required by the maintenance writer.
    video = record['sourceVideoId']
    if not VIDEO.fullmatch(video):
        raise ValueError('invalid source')
    revision = hashlib.sha256(('automatic-score-v1:' + video).encode()).hexdigest()[:32]
    operation = root / 'queue' / ('.score-' + revision)
    operation.mkdir(mode=0o700, exist_ok=True)
    music = media_root() / 'music'
    with lock(queue / 'music-maintenance' / '.lock'):
        def refresh():
            # Serialize only the capabilities write with the manual queue, not the API call.
            with lock(queue):
                publish_catalog(queue, music)
        result = generate_track(music, operation, refresh, revision,
                                arrangement=ARRANGEMENTS[record['musicArrangement']])
    identity = 'ai-lyria-' + revision
    if result.get('addedIds') != [identity]:
        raise ValueError('invalid generated track')
    return identity
