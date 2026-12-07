"""Stage CC0 Commons nature photos for human review; never publish automatically."""
import hashlib
import io
import json
from pathlib import Path
import time
import urllib.parse
import urllib.request

from PIL import Image, ImageDraw
from media_root import media_root

DEST = media_root() / 'background-candidates'
QUERIES = [('sky', 'sky clouds'), ('mountains', 'mountain landscape'),
           ('forest', 'forest trees'), ('river', 'river landscape'),
           ('sea', 'sea ocean'), ('light', 'sunlight sunset')]
HEADERS = {'User-Agent': 'MoriLabsBackgroundCatalog/1.0 (manual editorial review)'}


def request(url):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=45) as response:
                return response.read()
        except Exception:
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    manifest = DEST / 'candidates.json'
    records = json.loads(manifest.read_text()) if manifest.exists() else []
    seen = {r['source'] for r in records}
    for category, words in QUERIES:
        count = sum(r['category'] == category for r in records)
        for offset in range(0, 200, 40):
            if count >= 32:
                break
            params = dict(action='query', generator='search', gsrsearch=f'incategory:"CC-Zero" {words}',
                          gsrnamespace=6, gsrlimit=40, gsroffset=offset, prop='imageinfo',
                          iiprop='url|extmetadata|size', iiurlwidth=1280, format='json')
            data = json.loads(request('https://commons.wikimedia.org/w/api.php?' + urllib.parse.urlencode(params)))
            for page in data.get('query', {}).get('pages', {}).values():
                if count >= 32:
                    break
                info = page.get('imageinfo', [{}])[0]
                meta = info.get('extmetadata', {})
                source = info.get('descriptionurl', '')
                title = page['title'].lower()
                if source in seen or meta.get('LicenseShortName', {}).get('value') != 'CC0':
                    continue
                if not title.endswith(('.jpg', '.jpeg')) or any(s in title for s in (
                    'map', 'diagram', 'nude', 'statue', 'rosary', 'madonna', 'cemetery', 'painting', 'portrait')):
                    continue
                if min(info.get('width', 0), info.get('height', 0)) < 1080:
                    continue
                try:
                    raw = request(info.get('thumburl', info['url']))
                    image = Image.open(io.BytesIO(raw)); image.load()
                    if image.format != 'JPEG':
                        continue
                except Exception as error:
                    print('SKIP', page['title'], str(error), flush=True)
                    continue
                count += 1
                photo_id = f'{category}-{count:03d}'
                (DEST / f'{photo_id}.jpg').write_bytes(raw)
                records.append(dict(id=photo_id, category=category, source=source,
                                    author=meta.get('Artist', {}).get('value', ''), license='CC0',
                                    licenseUrl='https://creativecommons.org/publicdomain/zero/1.0/',
                                    downloadUrl=info.get('thumburl', info['url']),
                                    sha256=hashlib.sha256(raw).hexdigest(), width=image.width, height=image.height))
                seen.add(source)
                manifest.write_text(json.dumps(records, ensure_ascii=False, indent=2))
                print('STAGED', len(records), photo_id, flush=True)
                time.sleep(1)
    for start in range(0, len(records), 24):
        sheet = Image.new('RGB', (1200, 1080), 'white')
        draw = ImageDraw.Draw(sheet)
        for i, record in enumerate(records[start:start + 24]):
            image = Image.open(DEST / (record['id'] + '.jpg'))
            image.thumbnail((195, 235))
            x, y = (i % 6) * 200, (i // 6) * 270
            sheet.paste(image, (x, y)); draw.text((x, y + 240), record['id'], fill='black')
        sheet.save(DEST / f'contact-{start // 24 + 1:02d}.jpg')
    print('STAGED_TOTAL', len(records), 'REQUIRES_VISUAL_REVIEW', flush=True)


if __name__ == '__main__':
    main()
