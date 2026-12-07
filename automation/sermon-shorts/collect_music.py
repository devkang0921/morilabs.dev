"""Resumable collection of >=50 distinct calm CC0 compositions, never CC-BY.

External private destination by default. Scoped staging is an operator override.
Each source page's explicit CC0 grant is checked; one audio file per composition,
identical hashes/title variants rejected. Metadata curation still needs listening.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import re
import time
from urllib.parse import urlencode
import urllib.request
from media_root import media_root

LICENSE = 'https://creativecommons.org/publicdomain/zero/1.0/'
ORIGIN = 'https://opengameart.org'
MAX_FILE = 20 * 1024 * 1024
POSITIVE = re.compile(r'calm|peace|piano|ambient|relax|soft|gentle|acoustic|meditat|serene|dream|warm|quiet|sooth|contempl|reflect|hope|cello|harp|lullaby', re.I)
NEGATIVE = re.compile(r'heavy|hip-hop|hip hop|techno|trance|percussion|horror|dark|scary|battle|combat|epic|dramatic|vocal|chiptune|8bit|8-bit|metal|rock|retro|driving|energetic|tragic|creepy|suspense|intense|eerie|aggressive|sci-fi|drum|dnb|d.n.b|glitch|haunting|vampire', re.I)


def fetch(url, maximum):
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={'User-Agent': 'SermonShortsCC0Audit/1.0'})
            with urllib.request.urlopen(request, timeout=12) as response:
                if not response.geturl().startswith(ORIGIN + '/'):
                    raise ValueError('Unexpected download origin')
                if int(response.headers.get('Content-Length', '0')) > maximum:
                    raise ValueError('Download exceeds bounded limit')
                data = response.read(maximum + 1)
            if len(data) > maximum:
                raise ValueError('Download exceeds bounded limit')
            return data
        except (OSError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def atomic(path, value):
    temporary = path.with_name('.' + path.name)
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    temporary.replace(path)


def discover(root):
    from curated_music import discover as creator_shortlist, fetch_creator
    return creator_shortlist(root, fetch_creator)


def discover_legacy(root):
    """Old keyword search is no longer used for new library additions."""
    cache = root / 'discovery.json'
    state = json.loads(cache.read_text()) if cache.exists() else {'queries': [], 'sources': []}
    known = {row['slug'] for row in state['sources']}
    for query in ('piano', 'ambient', 'acoustic', 'peaceful', 'relaxing'):
        if query in state['queries']:
            continue
        params = {'keys': query, 'field_art_type_tid[]': '12', 'field_art_licenses_tid[]': '4',
                  'items_per_page': '144'}
        page = fetch(ORIGIN + '/art-search-advanced?' + urlencode(params), 4 * 1024 * 1024).decode()
        for slug, label in re.findall(r'class="art-preview-title"><a href="/content/([a-z0-9-]+)">(.*?)</a>', page):
            label = html.unescape(re.sub('<[^>]*>', '', label)).strip()
            if slug in known or not POSITIVE.search(label) or NEGATIVE.search(label):
                continue
            if len(slug) > 60:
                continue
            state['sources'].append({'slug': slug, 'label': label})
            known.add(slug)
        state['queries'].append(query)
        atomic(cache, state)
        print(f'Discovery {query}: {len(state["sources"])} candidate pages', flush=True)
    return state['sources']


def collect_one(root, source):
    if source.get('provider') == 'john-bartmann':
        from curated_music import collect_one as collect_creator, fetch_creator
        return collect_creator(root, source, fetch_creator, atomic)
    slug, label = source['slug'], source['label']
    if NEGATIVE.search(label):
        raise ValueError('Excluded unsuitable title')
    identity = 'cc0-' + slug
    cached = root / ('.verified-' + identity + '.json')
    if cached.exists():
        row = json.loads(cached.read_text())
        if (root / row['file']).is_file() and hashlib.sha256((root / row['file']).read_bytes()).hexdigest() == row['sha256']:
            return row
    page = ORIGIN + '/content/' + slug
    evidence_name = identity + '.license.html'
    evidence_path = root / evidence_name
    evidence = evidence_path.read_bytes() if evidence_path.exists() else fetch(page, 2 * 1024 * 1024)
    text = evidence.decode('utf-8')
    section = text.split('field-name-field-art-licenses', 1)[1].split('field-name-collect', 1)[0]
    if ('creativecommons.org/publicdomain/zero/1.0/' not in section or
            not re.search(r"class=['\"]license-name['\"]>CC0<", section)):
        raise ValueError('Individual source page does not explicitly declare CC0')
    # Scope suitability to the work's fields, not sidebar/forum suggestions.
    tags = text.split('field-name-field-art-tags', 1)[-1].split('field-name-field-art-licenses', 1)[0]
    body = text.split('field-name-body', 1)[-1].split('field-name-field-art-files', 1)[0]
    description = html.unescape(re.sub('<[^>]+>', ' ', body))
    tempos = re.findall(r'\b(\d{2,3})\s*bpm\b', description, re.I)
    if any(int(tempo) > 120 for tempo in tempos):
        raise ValueError('Tempo exceeds calm music threshold')
    if NEGATIVE.search(label + ' ' + re.sub('<[^>]+>', ' ', tags) + ' ' + description):
        raise ValueError('Excluded unsuitable/vocal/intense theme')
    if re.search(r'(must|required|mandatory).{0,30}(attribut|credit)|(attribut|credit).{0,30}(must|required|mandatory)', description, re.I):
        raise ValueError('Ambiguous mandatory attribution statement despite CC0')
    file_section = text.split('field-name-field-art-files', 1)[1].split('<ul class="links', 1)[0]
    files = re.findall(r'href="(https://opengameart\.org/sites/default/files/[^"?]+\.(?:mp3|ogg|wav))"', file_section, re.I)
    if not files:
        raise ValueError('No direct audio file (archives/MIDI unsupported)')
    # One original composition per source page, not stems/variants or multiple encodes.
    files = sorted(set(files), key=lambda url: (not url.lower().endswith('.mp3'), not url.lower().endswith('.ogg'), url))
    download = html.unescape(files[0])
    data = fetch(download, MAX_FILE)
    extension = '.' + download.rsplit('.', 1)[1].lower()
    valid = (extension == '.ogg' and data.startswith(b'OggS') or
             extension == '.wav' and data.startswith(b'RIFF') and data[8:12] == b'WAVE' or
             extension == '.mp3' and (data.startswith(b'ID3') or
             (len(data) > 2 and data[0] == 255 and data[1] & 224 == 224)))
    if not valid:
        raise ValueError('Downloaded file signature does not match audio format')
    filename = identity + extension
    temporary = root / ('.' + filename)
    temporary.write_bytes(data)
    temporary.replace(root / filename)
    evidence_path.write_bytes(evidence)
    author_field = text.split('field-name-author-submitter', 1)[-1].split('field-name-post-date', 1)[0]
    author_match = re.search(r"<span class=['\"]username['\"]>(.*?)</span>", author_field, re.S)
    author = html.unescape(re.sub('<[^>]+>', '', author_match.group(1))).strip() if author_match else 'See source page'
    record = {'id': identity, 'label': label, 'file': filename, 'author': author,
              'license': 'CC0-1.0', 'licenseUrl': LICENSE, 'attributionRequired': False,
              'attribution': '', 'sourcePage': page, 'downloadUrl': download,
              'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data),
              'licenseEvidence': evidence_name, 'licenseEvidenceSha256': hashlib.sha256(evidence).hexdigest(),
              'retrievedAt': datetime.now(timezone.utc).isoformat(),
              'curation': 'calm instrumental source metadata; not individually auditioned or natively decoded'}
    atomic(cached, record)
    return record


def collect(destination=None, target=50, batch=12, progress=None):
    if type(target) is not int or not 1 <= target <= 200 or type(batch) is not int or not 1 <= batch <= 24:
        raise ValueError('target must be 1–200 and batch 1–24')
    root = Path(destination) if destination else media_root() / 'music'
    root.mkdir(parents=True, exist_ok=True)
    metadata_path = root / 'metadata.json'
    existing = json.loads(metadata_path.read_text()).get('tracks', []) if metadata_path.exists() else []
    records = [row for row in existing if row.get('license') == 'CC0-1.0' and row.get('attributionRequired') is False
               and not NEGATIVE.search(row.get('label', ''))
               and (root / row['file']).is_file()
               and hashlib.sha256((root / row['file']).read_bytes()).hexdigest() == row['sha256']]
    atomic(metadata_path, {'tracks': records, 'policy': 'CC0 only; distinct calm compositions', 'targetMinimum': target})
    rejected_path = root / 'rejected.json'
    rejected = json.loads(rejected_path.read_text()) if rejected_path.exists() else {}
    # Legacy transport failures must not permanently blacklist CC0 compositions.
    rejected = {key: reason for key, reason in rejected.items()
                if not re.search(r'timed out|HTTP Error (?:429|5\d\d)|urlopen error|connection',
                                 str(reason), re.I)}
    known = {row['id'] for row in records}
    hashes = {row['sha256'] for row in records}
    def title_key(value):
        return re.sub(r'\b(loop|version|variant|mix|edit|ogg|mp3|wav)\b|[^a-z0-9]', '', value.lower())
    titles = {title_key(row['label']) for row in records}
    sources = discover(root)
    pending = [source for source in sources if 'cc0-' + source['slug'] not in known and source['slug'] not in rejected]
    pending = pending[:min(batch, max(0, target - len(records)))]
    initial = len(records)
    added_ids, failures = [], []
    completed = 0
    def report_progress():
        if progress:
            progress({'phase': 'collecting', 'attempted': completed, 'planned': len(pending),
                      'added': len(added_ids), 'addedIds': list(added_ids),
                      'failed': len(failures), 'failures': list(failures)})
    report_progress()
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(collect_one, root, source): source for source in pending}
        for future in as_completed(futures):
            source = futures[future]
            try:
                row = future.result()
                if row['sha256'] in hashes or title_key(row['label']) in titles:
                    raise ValueError('Duplicate composition/hash/title variant excluded')
                records.append(row)
                added_ids.append(row['id'])
                hashes.add(row['sha256'])
                titles.add(title_key(row['label']))
                atomic(metadata_path, {'tracks': records, 'policy': 'CC0 only; distinct calm compositions', 'targetMinimum': target})
                print(f'{len(records)}/{target} {row["id"]}: {row["bytes"]} bytes; CC0', flush=True)
            except (OSError, ValueError, IndexError) as exc:
                transient = isinstance(exc, OSError)
                code = 'source_unavailable' if transient else 'source_rejected'
                failures.append({'id': 'cc0-' + source['slug'], 'reason': code})
                # A finite network failure is retryable on a later explicit operation;
                # it must not permanently blacklist a valid CC0 composition.
                if not transient:
                    rejected[source['slug']] = str(exc)[:180]
                    atomic(rejected_path, rejected)
                print('Excluded ' + source['slug'] + ': ' + code, flush=True)
            finally:
                completed += 1
                report_progress()
    report = {'downloaded': len(records), 'initial': initial, 'added': len(added_ids),
              'addedIds': added_ids, 'attempted': completed, 'planned': len(pending),
              'failed': len(failures), 'failures': failures,
              'state': 'added' if added_ids else 'no-additions',
              'targetMinimum': target, 'license': 'CC0-1.0',
              'discovered': len(sources), 'excluded': len(rejected)}
    atomic(root / 'collection-report.json', report)
    print(json.dumps(report), flush=True)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination', type=Path)
    parser.add_argument('--target', type=int, default=50)
    parser.add_argument('--batch', type=int, default=12)
    args = parser.parse_args()
    if not 1 <= args.target <= 200 or not 1 <= args.batch <= 24:
        parser.error('target must be 1–200 and batch 1–24')
    result = collect(args.destination, args.target, args.batch)
    if not result['added'] and result['downloaded'] < args.target:
        raise SystemExit(2)  # Exhaustion is not a successful addition operation.
