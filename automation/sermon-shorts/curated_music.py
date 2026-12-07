"""Bounded creator-hosted CC0 shortlist, not a keyword-based bulk crawl.

Selection is based on the composer's descriptions, not an audition guarantee.
The original per-track license declaration is checked again on every discovery.
"""
import hashlib
import html
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlparse
import urllib.request


def fetch_creator(url):
    def validate(value):
        parsed = urlparse(value)
        if (parsed.scheme != 'https' or parsed.hostname not in {
                'www.johnbartmann.com', 'johnbartmann.com', 'track.johnbartmann.com'}
                or parsed.port not in (None, 443) or parsed.username or parsed.password):
            raise ValueError('Unexpected creator download origin')
    class Redirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            validate(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)
    validate(url)
    limit = 20 * 1024 * 1024
    request = urllib.request.Request(url, headers={'User-Agent': 'SermonShortsCC0Audit/1.0'})
    with urllib.request.build_opener(Redirect()).open(request, timeout=30) as response:
        validate(response.geturl())
        if int(response.headers.get('Content-Length', '0')) > limit:
            raise ValueError('Creator file too large')
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Creator file too large')
    return data

PAGE = 'https://www.johnbartmann.com/music'
ORIGIN = 'https://www.johnbartmann.com'
AUDIO = 'https://track.johnbartmann.com/'
SLUGS = (
    'on-a-breeze', 'winter-rain', 'autumn-wind', 'poetic-love-letter',
    'precious-cargo', 'final-forgiveness', 'one-more-footstep', 'above-the-clouds',
)


def records_from_script(script):
    decoder = json.JSONDecoder()
    records = {}
    for match in re.finditer(r'\{"title":', script):
        try:
            row, _ = decoder.raw_decode(script[match.start():])
        except ValueError:
            continue
        slug = row.get('url_slug')
        if slug in SLUGS and row.get('lictype') == 'CC0':
            records[slug] = row
    return records


def discover(root, fetch):
    page = fetch(PAGE).decode('utf-8')
    paths = re.findall(r'<script[^>]+src="([^"]+)"', page)
    paths = [p for p in paths if re.fullmatch(
        r'/_next/static/chunks/app/music/page-[a-f0-9]+\.js', p)]
    if len(paths) != 1:
        raise OSError('Creator metadata currently unavailable')
    url = urljoin(ORIGIN, paths[0])
    script = fetch(url)
    records = records_from_script(script.decode('utf-8'))
    if not records:
        raise OSError('No verified shortlist metadata available')
    evidence = Path(root) / 'creator-evidence'
    evidence.mkdir(exist_ok=True)
    digest = hashlib.sha256(script).hexdigest()
    source_file = evidence / (digest + '.js')
    if not source_file.exists():
        source_file.write_bytes(script)
    return [
        {'slug': 'jb-' + slug, 'label': records[slug]['title'],
         'provider': 'john-bartmann', 'creatorRecord': records[slug],
         'evidenceFile': str(source_file), 'evidenceSha256': digest,
         'source': PAGE, 'metadataSource': url,
         'audio': AUDIO + slug + '-master.mp3'}
        for slug in SLUGS if slug in records
    ]


def collect_one(root, source, fetch, atomic):
    slug = source['slug'].removeprefix('jb-')
    row = source['creatorRecord']
    if (slug not in SLUGS or row.get('url_slug') != slug or row.get('lictype') != 'CC0'
            or source['audio'] != AUDIO + slug + '-master.mp3'):
        raise ValueError('Unverified creator track')
    evidence = Path(source['evidenceFile']).read_bytes()
    if hashlib.sha256(evidence).hexdigest() != source['evidenceSha256']:
        raise ValueError('Creator evidence changed')
    track_id = 'cc0-jb-' + slug
    audio = fetch(source['audio'])
    if len(audio) < 100000 or audio.lstrip().startswith((b'<', b'{')):
        raise ValueError('Invalid audio response')
    filename = track_id + '.mp3'
    temporary = Path(root) / (filename + '.part')
    temporary.write_bytes(audio)
    temporary.replace(Path(root) / filename)
    license_file = track_id + '.license.html'
    proof = ('Source: ' + PAGE + '\nMetadata: ' + source['metadataSource']
             + '\nCC0 license: https://creativecommons.org/publicdomain/zero/1.0/\n'
             + json.dumps(row, ensure_ascii=False, indent=2)
             + '\nOriginal metadata SHA256: ' + source['evidenceSha256'] + '\n').encode()
    proof = ('<!doctype html><meta charset="utf-8"><title>CC0 track evidence</title><pre>'
             + html.escape(proof.decode()) + '</pre>').encode()
    (Path(root) / license_file).write_bytes(proof)
    result = {
        'id': track_id, 'file': filename, 'label': row['title'],
        'creator': 'John Bartmann', 'source': PAGE, 'download': source['audio'],
        'license': 'CC0-1.0',
        'licenseUrl': 'https://creativecommons.org/publicdomain/zero/1.0/',
        'attributionRequired': False, 'attribution': '',
        'licenseEvidence': license_file,
        'licenseEvidenceSha256': hashlib.sha256(proof).hexdigest(),
        'sha256': hashlib.sha256(audio).hexdigest(), 'bytes': len(audio),
        'description': row.get('desc', ''),
        'curation': 'Creator-described piano/ambient shortlist; individual audition pending',
    }
    atomic(Path(root) / (track_id + '.json'), result)
    return result
