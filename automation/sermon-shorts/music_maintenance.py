"""Authenticated music maintenance; serialized against draft and render publishers.

Called by the automation worker while holding its .worker.lock. No caller URLs.
All reference scans fail closed. Media and proof files stay outside the web root.
"""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile

from media_root import media_root
from music_generation import GenerationError, generate_track
from music_license import valid_id

SITE = Path('/home/xn--9d0b27ilqohhkr7l')
QUEUE = SITE / 'shorts-queue'
AUTOMATION = SITE / 'shorts-automation'
JOBS = Path('/home/ubuntu/sermon-shorts-private/jobs')
SHARED = hashlib.sha256(b'church-shorts-shared-v1').hexdigest()


class MaintenanceError(ValueError):
    pass


def read(path, limit=8 * 1024 * 1024):
    with path.open('rb') as handle:
        info = os.fstat(handle.fileno())
        if path.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise MaintenanceError('보관함 상태를 안전하게 확인하지 못했습니다.')
        return json.loads(handle.read())


def write(path, value):
    owner = path.stat() if path.exists() else path.parent.stat()
    fd, name = tempfile.mkstemp(prefix='.maintenance-', dir=path.parent)
    try:
        os.fchmod(fd, stat.S_IMODE(owner.st_mode) & 0o666 or 0o600)
        if os.geteuid() == 0:
            os.fchown(fd, owner.st_uid, owner.st_gid)
        with os.fdopen(fd, 'w') as handle:
            json.dump(value, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@contextlib.contextmanager
def lock(path):
    directory = path.is_dir() and not path.is_symlink()
    flags = os.O_RDONLY | os.O_DIRECTORY if directory else os.O_CREAT | os.O_RDWR
    fd = os.open(path, flags | os.O_NOFOLLOW, 0o600)
    try:
        if not directory and (not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_nlink != 1):
            raise MaintenanceError('잠금 파일을 확인하지 못했습니다.')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def uses(value, music_id):
    if isinstance(value, dict):
        if value.get('musicId') == music_id:
            return True
        return any(uses(item, music_id) for item in value.values())
    return isinstance(value, list) and any(uses(item, music_id) for item in value)


def assert_unused(music_id, roots):
    count = 0
    for root in roots:
        if not root.is_dir() or root.is_symlink():
            raise MaintenanceError('사용 중인 프로젝트를 확인하지 못해 삭제하지 않았습니다.')
        for folder, dirs, files in os.walk(root, followlinks=False):
            base = Path(folder)
            if any((base / name).is_symlink() for name in dirs):
                raise MaintenanceError('사용 여부를 안전하게 확인하지 못했습니다.')
            dirs[:] = [name for name in dirs if name != 'music-maintenance']
            for name in files:
                if not name.endswith('.json') or name == 'capabilities.json':
                    continue
                # AI inputs contain the entire catalogue, not just the chosen track.
                # Other immutable inputs (including Telegram reviews) ARE references.
                if name in {'input.json', 'response.private.json'} and 'ai-design' in base.parts:
                    continue
                count += 1
                if count > 12000:
                    raise MaintenanceError('사용 여부 검사 한도를 초과했습니다.')
                value = read(base / name)
                # An in-flight design may select any catalog entry from its frozen input.
                if name == 'status.json' and 'ai-design' in base.parts and value.get('status') in {'queued', 'processing'}:
                    raise MaintenanceError('AI 디자인 작업 중에는 음악을 삭제할 수 없습니다.')
                if uses(value, music_id):
                    raise MaintenanceError('프로젝트 또는 완성 영상에서 사용하는 음악은 삭제할 수 없습니다.')


def publish_catalog(queue, music):
    import music_catalog
    music_catalog._CACHE = None
    capabilities = read(queue / 'capabilities.json')
    capabilities['music'] = music_catalog.catalog()
    capabilities['musicMaintenanceConfigured'] = True
    capabilities['musicDeleteConfigured'] = True
    from music_generation import configured
    capabilities['musicGenerationConfigured'] = configured()
    write(queue / 'capabilities.json', capabilities)


def delete_track(music_id, music, reference_roots, publish, journal=None):
    assert_unused(music_id, reference_roots)
    metadata = read(music / 'metadata.json')
    rows = metadata.get('tracks')
    if not isinstance(rows, list):
        raise MaintenanceError('음악 목록을 확인하지 못했습니다.')
    track = next((row for row in rows if row.get('id') == music_id), None)
    if track is None and journal is not None and journal.exists():
        track = read(journal)
    if track is None:
        return False  # Nothing was physically deleted by this operation.
    filename = track.get('file')
    if (not isinstance(filename, str) or filename not in {
            music_id + extension for extension in ('.mp3', '.ogg', '.wav')} or
            any(row.get('file') == filename and row.get('id') != music_id for row in rows)):
        raise MaintenanceError('잘못된 음악 파일입니다.')
    path = music / filename
    if not path.exists() and all(row.get('id') != music_id for row in rows):
        publish()
        return True  # Durable deletion journal proves this operation's prior removal.
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise MaintenanceError('음악 파일을 안전하게 확인하지 못했습니다.')
    if hashlib.sha256(path.read_bytes()).hexdigest() != track.get('sha256'):
        raise MaintenanceError('음악 파일 검증에 실패했습니다.')
    if journal is not None and not journal.exists():
        write(journal, track)
    report = read(music / 'decode-report.json')
    metadata['tracks'] = [row for row in rows if row.get('id') != music_id]
    report.get('verified', {}).pop(music_id, None)
    # Withdraw before unlink, under all publishers' locks. No new job can select it.
    write(music / 'metadata.json', metadata)
    write(music / 'decode-report.json', report)
    publish()
    path.unlink()
    # Keep tiny license evidence for audit, never serve it as a selectable track.
    return True


def collect_tracks(music, operation, publish, progress=None):
    from collect_music import collect
    from verify_music import verify
    from audio_loudness import finite_loudness, measure_loudness
    progress = progress or (lambda value: None)
    receipt = operation / 'collection.json'
    initial = read(receipt)['ids'] if receipt.exists() else None
    if initial is None:
        initial = [row['id'] for row in read(music / 'metadata.json')['tracks']]
        write(receipt, {'ids': initial})
    current = read(music / 'metadata.json')
    journal = read(receipt)
    expected = set(journal.get('addedIds', []))
    recovered = sorted(set(row['id'] for row in current['tracks']) & expected)
    if expected and set(recovered) == expected:
        publish()
        result = {'added': len(recovered), 'addedIds': recovered, 'requested': 3,
                  'partial': len(recovered) < 3, 'recovered': True}
        write(operation / 'result.json', result)
        return result
    if recovered:
        raise MaintenanceError('이 작업에서 추가한 음악의 상태가 변경되어 자동 재실행하지 않았습니다.')
    # Approved CC0 provider and bounded target only. Never ingest a user URL.
    with tempfile.TemporaryDirectory(prefix='.collect-', dir=music.parent) as staging:
        stage = Path(staging)
        shutil.copytree(music, stage / 'music')
        output = stage / 'music'
        progress({'phase': 'discovering', 'added': len(recovered), 'addedIds': recovered,
                  'requested': 3, 'attempted': 0})
        try:
            collection = collect(output, target=min(200, len(current['tracks']) + 3), batch=3,
                                 progress=progress)
        except OSError:
            raise MaintenanceError('CC0 공급처 연결에 실패했습니다. 추가된 곡은 없으며 잠시 뒤 다시 시도할 수 있습니다.') from None
        write(operation / 'collection-report.json', collection)
        rows = read(output / 'metadata.json')['tracks']
        new = [row for row in rows if row['id'] not in {item['id'] for item in current['tracks']}]
        if not new:
            raise MaintenanceError('추가할 수 있는 검증된 CC0 후보가 없습니다. 새 추천곡을 준비한 뒤 다시 이용해 주세요.')
        if len(new) > 3 or len({row['id'] for row in new}) != len(new):
            raise MaintenanceError('추가 곡 수 또는 식별자 검증에 실패했습니다.')
        progress({'phase': 'verifying', 'added': 0, 'candidateIds': [row['id'] for row in new],
                  'requested': 3, 'attempted': collection.get('attempted', 0)})
        verify(output)
        report = read(output / 'decode-report.json')
        for row in new:
            identity = row.get('id', '')
            if (not re.fullmatch(r'cc0-[a-z0-9][a-z0-9-]{1,63}', identity) or
                    row.get('license') != 'CC0-1.0' or row.get('attributionRequired') is not False or
                    row.get('licenseUrl') != 'https://creativecommons.org/publicdomain/zero/1.0/' or
                    row.get('file') not in {identity + ext for ext in ('.mp3', '.ogg', '.wav')} or
                    row.get('licenseEvidence') != identity + '.license.html'):
                raise MaintenanceError('새 음악의 CC0 라이선스 증빙을 확인하지 못했습니다.')
            evidence = output / row['licenseEvidence']
            if (evidence.is_symlink() or not evidence.is_file() or
                    hashlib.sha256(evidence.read_bytes()).hexdigest() != row.get('licenseEvidenceSha256')):
                raise MaintenanceError('새 음악의 CC0 라이선스 증빙을 확인하지 못했습니다.')
            measured = report.get('verified', {}).get(row['id'], {})
            if (measured.get('fileSha256') != row['sha256'] or
                    not isinstance(measured.get('durationSeconds'), (int, float)) or
                    not 5 <= measured['durationSeconds'] <= 3600):
                raise MaintenanceError('새 음악의 실제 오디오 검증에 실패했습니다.')
            if not finite_loudness(measured.get('loudnessDb')):
                measured['loudnessDb'] = measure_loudness(output / row['file'])
            if not finite_loudness(measured.get('loudnessDb')):
                raise MaintenanceError('새 음악의 네이티브 음량(LUFS) 측정에 실패해 공개하지 않았습니다.')
            if hashlib.sha256((output / row['file']).read_bytes()).hexdigest() != row['sha256']:
                raise MaintenanceError('새 음악의 체크섬 검증에 실패했습니다.')
            for name in (row['file'], row['licenseEvidence']):
                source = output / name
                if source.is_symlink() or not source.is_file() or source.parent not in (output, output / 'license-evidence'):
                    raise MaintenanceError('새 음악 경로 검증에 실패했습니다.')
                target = music / name
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(source, target)
                os.chmod(target, 0o644)
        current['tracks'].extend(new)
        old_report = read(music / 'decode-report.json')
        old_report.setdefault('verified', {}).update({row['id']: report['verified'][row['id']] for row in new})
        added = sorted(row['id'] for row in new)
        # Write ahead the exact IDs: unrelated imports after a restart cannot be
        # counted as successful additions for this operation.
        write(receipt, dict(journal, addedIds=added))
        write(music / 'decode-report.json', old_report)
        write(music / 'metadata.json', current)
        publish()
        result = {'added': len(added), 'addedIds': added, 'requested': 3,
                  'partial': len(added) < 3, 'attempted': collection.get('attempted', 0),
                  'failed': collection.get('failed', 0),
                  'message': f'검증된 CC0 음악 {len(added)}곡을 추가했습니다. (요청: 3곡)'}
        write(operation / 'result.json', result)
        return result


def process():
    root = QUEUE / 'music-maintenance'
    if not root.is_dir() or not (root / 'active.json').is_file():
        return {'status': 'idle'}
    try:
        with contextlib.ExitStack() as stack:
            for path in (root / '.lock', QUEUE,
                         QUEUE / '.drafts' / SHARED / '.lock', AUTOMATION / '.lock'):
                stack.enter_context(lock(path))
            request = read(root / 'active.json')
            revision = request.get('revision')
            if not isinstance(revision, str) or not re.fullmatch('[a-f0-9]{32}', revision):
                raise MaintenanceError('잘못된 보관함 작업입니다.')
            operation = root / revision
            if operation.is_symlink() or read(operation / 'request.json') != request:
                raise MaintenanceError('보관함 작업이 일치하지 않습니다.')
            status = operation / 'status.json'
            if status.exists() and read(status).get('status') in {'completed', 'failed'}:
                return {'status': 'idle'}
            write(status, {'status': 'processing', 'revision': revision, 'phase': 'validating'})
            result = {}
            progress = lambda value: write(status, dict(value, status='processing', revision=revision))
            try:
                music = media_root() / 'music'
                publish = lambda: publish_catalog(QUEUE, music)
                if request.get('action') == 'delete' and set(request) == {'revision', 'action', 'musicId'}:
                    if not valid_id(request['musicId']):
                        raise MaintenanceError('잘못된 음악입니다.')
                    deleted = delete_track(request['musicId'], music,
                                 (QUEUE, JOBS, AUTOMATION, SITE / 'shorts-review'), publish,
                                 journal=operation / 'deletion.json')
                    result = {'deleted': int(deleted),
                              'deletedIds': [request['musicId']] if deleted else []}
                elif (request.get('action') == 'collect' and set(request) == {'revision', 'action', 'limit'}
                      and type(request['limit']) is int and request['limit'] == 3):
                    result = collect_tracks(music, operation, publish, progress=progress)
                elif (request.get('action') == 'generate' and set(request) == {'revision', 'action', 'limit'}
                      and type(request['limit']) is int and request['limit'] == 1):
                    result = generate_track(music, operation, publish, revision, progress=progress)
                else:
                    raise MaintenanceError('지원하지 않는 보관함 작업입니다.')
                write(status, dict(result, status='completed', revision=revision, phase='completed'))
            except Exception as error:
                message = str(error) if isinstance(error, (MaintenanceError, GenerationError)) else '음악 처리에 실패했습니다. 기존 프로젝트는 유지됩니다.'
                previous = read(status)
                write(status, dict(previous, status='failed', revision=revision, error=message))
            return read(status)
    except BlockingIOError:
        return {'status': 'busy'}
