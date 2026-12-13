"""Fixed-path private admin handoff/retention worker; no shell or user arguments.

Install root-owned and invoke via the supplied service. Only generated preview.mp4
files are removed from jobs; original/card/subtitle/manifest files are retained.
"""
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import stat
import tempfile
from datetime import datetime, timedelta, timezone

JOBS = Path('/home/ubuntu/sermon-shorts-private/jobs')
REVIEW = Path('/home/xn--9d0b27ilqohhkr7l/shorts-review')
SITE_USER = 'xn--9d0b27ilqohhkr7l'
SETTINGS = Path('/home/xn--9d0b27ilqohhkr7l/admin-auth/shorts-settings.json')
RETENTION = timedelta(days=7)  # Incomplete temporary files only; never completed outputs.
MAX_COMPLETED = 20
# Reserved autonomous jobs have a separate controller and history-only retention.
# Never include them in manual latest-20 eviction or incomplete-video cleanup.
TELEGRAM_JOB = re.compile(r'a070feed[0-9a-f]{24}\Z')
AUTOMATION_ID = re.compile(r'(?:auto-[0-9a-f]{24}-(?:source|analysis)|a070feed[0-9a-f]{24})\Z')
MAX_VIDEO = 1024 * 1024 * 1024
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z')


def utcnow():
    return datetime.now(timezone.utc)


def stamp(value):
    return value.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def metadata(job_id, title, now=None):
    if not ID.fullmatch(job_id) or not isinstance(title, str) or len(title) > 2000:
        raise ValueError('Invalid review id/title')
    completed = now or utcnow()
    return {'id': job_id, 'title': title, 'completedAt': stamp(completed),
            'expiresAt': None}


def validate_record(record, job_id):
    if not isinstance(record, dict):
        raise ValueError('Invalid completion record')
    expected = metadata(job_id, record.get('title'))
    if record.get('id') != expected['id']:
        raise ValueError('Completion id mismatch')
    if 'sourceJobId' in record and (not isinstance(record['sourceJobId'], str) or
                                   not ID.fullmatch(record['sourceJobId'])):
        raise ValueError('Invalid review source job ID')
    from music_catalog import normalize_music_start, normalize_music_volume
    normalize_music_start(record)
    normalize_music_volume(record)
    value = record.get('completedAt')
    if not isinstance(value, str) or not value.endswith('Z'):
        raise ValueError('Expected UTC completion timestamp')
    completed = datetime.fromisoformat(value[:-1] + '+00:00')
    # Legacy expiry is accepted as metadata but never used as an access cutoff.
    return completed, None


def persist_completion(output, title, extra=None):
    """Called only after ffprobe verification; retries reuse the original clock."""
    output = Path(output)
    target = output.with_suffix('.completion.json')
    record = metadata(output.parent.name, title)
    if extra:
        record.update({key: extra[key] for key in ('musicId', 'musicAttribution') if key in extra})
        from music_catalog import normalize_music_start, normalize_music_volume
        record['musicStartSeconds'] = normalize_music_start(extra)
        record['musicVolume'] = normalize_music_volume(extra)
        source_id = extra.get('sourceJobId')
        if source_id is not None:
            if not isinstance(source_id, str) or not ID.fullmatch(source_id):
                raise ValueError('Invalid source job ID')
            record['sourceJobId'] = source_id
    if target.exists():
        record = json.loads(target.read_text())
        validate_record(record, output.parent.name)
        return record
    fd, name = tempfile.mkstemp(prefix='.completion-', dir=output.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(record, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(name, target)  # Never replace an existing completion clock.
    finally:
        os.unlink(name)
    return record


def open_dir(path):
    """Walk every component without symlinks (including ubuntu-owned parents)."""
    path = Path(path).absolute()
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for index, part in enumerate(path.parts[1:]):
            # Intermediate directories require traversal, not directory listing.
            # Linux /home may intentionally be execute-only to other users.
            access = (getattr(os, 'O_PATH', os.O_RDONLY)
                      if index < len(path.parts) - 2 else os.O_RDONLY)
            next_fd = os.open(part, access | os.O_DIRECTORY | os.O_NOFOLLOW,
                              dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def child_dir(parent, name):
    return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)


def regular(parent, name, limit):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= limit:
        os.close(fd)
        raise ValueError('Not a bounded, single-link regular file')
    return fd


def backfill_source_job(job, root, job_id, record):
    """Expose legacy multi-result parent mapping without changing video or clock."""
    if 'sourceJobId' in record:
        return record
    from queue_worker import atomic_json, read_json
    try:
        manifest = read_json(job, 'manifest.json')
    except FileNotFoundError:
        return record
    if not isinstance(manifest, dict):
        raise ValueError('Invalid legacy review manifest')
    parent = manifest.get('parentId')
    if parent is None:
        return record
    if not isinstance(parent, str) or not ID.fullmatch(parent):
        raise ValueError('Invalid legacy review parent ID')
    enriched = dict(record, sourceJobId=parent)
    bundle = None
    try:
        try:
            bundle = child_dir(root, job_id)
        except FileNotFoundError:
            pass
        if bundle is not None:
            saved = read_record(bundle, 'review.json', job_id)
            if saved not in (record, enriched):
                raise ValueError('Conflicting legacy review completion')
            if saved != enriched:
                info = os.stat('review.json', dir_fd=bundle, follow_symlinks=False)
                atomic_json(bundle, 'review.json', enriched, info.st_uid, info.st_gid)
        info = os.stat('preview.completion.json', dir_fd=job, follow_symlinks=False)
        atomic_json(job, 'preview.completion.json', enriched, info.st_uid, info.st_gid)
        return enriched
    finally:
        if bundle is not None:
            os.close(bundle)


def read_record(parent, name, job_id):
    with os.fdopen(regular(parent, name, 16384), 'r') as stream:
        record = json.loads(stream.read(16385))
    validate_record(record, job_id)
    return record


def remove_video(parent, name='preview.mp4'):
    # Unlink does not follow symlinks; never recursively remove job directories.
    try:
        os.unlink(name, dir_fd=parent)
    except FileNotFoundError:
        pass


DELETE_PREFIX = '.deleted-'
DELETE_MARKER = b'deleted\n'
GENERATED_VIDEOS = ('preview.mp4', 'final.mp4', 'preview-1.mp4',
                    'preview-2.mp4', 'preview-3.mp4')


def deletion_requested(root, job_id):
    """Permanent site-owned tombstone; malformed markers fail closed."""
    try:
        fd = regular(root, DELETE_PREFIX + job_id, len(DELETE_MARKER))
    except FileNotFoundError:
        return False
    with os.fdopen(fd, 'rb') as stream:
        if stream.read() != DELETE_MARKER:
            raise ValueError('Invalid deletion marker')
    return True


def delete_generated(parent, scratch=False):
    """Only reserved output names, never originals, metadata or receipts."""
    for filename in GENERATED_VIDEOS:
        remove_video(parent, filename)
    if scratch:
        for name in os.listdir(parent):
            if not name.startswith('shorts-'):
                continue
            child = child_dir(parent, name)
            try:
                for filename in GENERATED_VIDEOS:
                    remove_video(child, filename)
            finally:
                os.close(child)


def expire_review(root, name, now):
    """Compatibility hook: count-based retention is performed globally by process."""
    return None


def publish(job, root, job_id, record, uid, gid, blocked=None):
    """Copy from a no-follow fd; expose both files together by atomic rename."""
    if blocked is not None and blocked():
        return
    if deletion_requested(root, job_id):
        delete_generated(job, scratch=True)
        return
    try:
        existing = child_dir(root, job_id)
    except FileNotFoundError:
        existing = None
    if existing is not None:
        try:
            if read_record(existing, 'review.json', job_id) != record:
                raise ValueError('Conflicting completed bundle')
            video = regular(existing, 'preview.mp4', MAX_VIDEO)
            os.close(video)
        finally:
            os.close(existing)
        remove_video(job)
        return
    source = regular(job, 'preview.mp4', MAX_VIDEO)
    source_info = os.fstat(source)
    staging = '.pending-' + job_id
    stage = None
    try:
        os.mkdir(staging, 0o700, dir_fd=root)
        stage = child_dir(root, staging)
        out = os.open('preview.mp4', os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                      0o600, dir_fd=stage)
        with os.fdopen(out, 'wb') as stream:
            remaining = MAX_VIDEO
            while True:
                block = os.read(source, min(1024 * 1024, remaining + 1))
                if not block:
                    break
                remaining -= len(block)
                if remaining < 0:
                    raise ValueError('Video exceeded size limit')
                stream.write(block)
            after = os.fstat(source)
            if (MAX_VIDEO - remaining != source_info.st_size or
                    after.st_size != source_info.st_size or
                    after.st_mtime_ns != source_info.st_mtime_ns):
                raise ValueError('Generated video changed during handoff')
            stream.flush()
            os.fsync(stream.fileno())
            os.fchown(stream.fileno(), uid, gid)
        out = os.open('review.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                      0o600, dir_fd=stage)
        with os.fdopen(out, 'w') as stream:
            json.dump(record, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
            os.fchown(stream.fileno(), uid, gid)
        os.fchown(stage, uid, gid)
        os.fsync(stage)
        if blocked is not None and blocked():
            delete_generated(stage)
            remove_video(stage, 'review.json')
            os.rmdir(staging, dir_fd=root)
            return
        if deletion_requested(root, job_id):
            delete_generated(stage)
            remove_video(stage, 'review.json')
            os.rmdir(staging, dir_fd=root)
            delete_generated(job, scratch=True)
            return
        os.rename(staging, job_id, src_dir_fd=root, dst_dir_fd=root)
        os.fsync(root)
        if blocked is not None and blocked():
            delete_generated(stage)
            remove_video(stage, 'review.json')
            os.rmdir(job_id, dir_fd=root)
            return
        if deletion_requested(root, job_id):
            delete_generated(stage)
        remove_video(job)
    finally:
        os.close(source)
        if stage is not None:
            os.close(stage)


def clear_pending(root):
    # Interrupted exports are never visible to admin; only our two fixed files.
    errors = []
    for name in os.listdir(root):
        if not name.startswith('.pending-') or not ID.fullmatch(name[9:]):
            continue
        fd = None
        try:
            fd = child_dir(root, name)
            remove_video(fd)
            remove_video(fd, 'review.json')
            os.rmdir(name, dir_fd=root)
        except OSError as exc:
            errors.append(f'staging {name}: {exc}')
        finally:
            if fd is not None:
                os.close(fd)
    return errors


def snapshot_settings(job, settings, now, job_id):
    """Only a new admin-driven job gets a settings read, never a cached default."""
    from ending_slide import normalize_text
    try:
        with os.fdopen(regular(job, 'manifest.json', 65536)) as stream:
            manifest = json.load(stream)
    except FileNotFoundError:
        return
    if not isinstance(manifest, dict):
        raise ValueError('Manifest must be an object')
    if not manifest.get('useAdminEndingText'):
        return
    try:
        info = os.stat('ending-settings.json', dir_fd=job, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('Invalid settings snapshot')
        return  # Immutable per-job selection, including explicit errors.
    except FileNotFoundError:
        pass
    record = {'id': job_id, 'endingText': '', 'synchronizedAt': stamp(now)}
    parent = None
    try:
        parent = open_dir(Path(settings).parent)
        with os.fdopen(regular(parent, Path(settings).name, 16384)) as stream:
            source = json.load(stream)
        if not isinstance(source, dict) or 'endingText' not in source:
            raise ValueError('Missing endingText')
        record['endingText'] = normalize_text(source['endingText'])
    except FileNotFoundError:
        pass  # Genuine source absence means no ending.
    except (OSError, ValueError, TypeError) as exc:
        record['error'] = str(exc)
    finally:
        if parent is not None:
            os.close(parent)
    import uuid
    temporary = '.ending-settings-' + uuid.uuid4().hex
    out = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644, dir_fd=job)
    try:
        with os.fdopen(out, 'w') as stream:
            json.dump(record, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
            os.fchmod(stream.fileno(), 0o644)  # Root worker runs with umask 0077.
        os.link(temporary, 'ending-settings.json', src_dir_fd=job, dst_dir_fd=job)
    finally:
        os.unlink(temporary, dir_fd=job)


def cleanup_old_video(parent, now):
    try:
        info = os.stat('preview.mp4', dir_fd=parent, follow_symlinks=False)
        if datetime.fromtimestamp(info.st_mtime, timezone.utc) + RETENTION <= now:
            remove_video(parent)
    except FileNotFoundError:
        pass


def process(jobs=JOBS, review=REVIEW, uid=None, gid=None, now=None, settings=SETTINGS,
            queue=None):
    """Keep the newest twenty distinct completed IDs across every output location."""
    now = now or utcnow()
    uid = os.getuid() if uid is None else uid
    gid = os.getgid() if gid is None else gid
    jobs_fd, root = open_dir(jobs), open_dir(review)
    queue_fd = None
    errors = []
    records = {}
    try:
        fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
        errors.extend(clear_pending(root))
        if queue is not None:
            try:
                queue_fd = open_dir(queue)
            except FileNotFoundError:
                pass
        for directory, filename in ((jobs_fd, 'preview.completion.json'), (root, 'review.json')):
            for name in os.listdir(directory):
                if not ID.fullmatch(name) or AUTOMATION_ID.fullmatch(name):
                    continue
                fd = None
                try:
                    fd = child_dir(directory, name)
                    if directory == jobs_fd:
                        from project_lifecycle import handoff_blocked
                        if handoff_blocked(fd, queue_fd, name):
                            continue
                        snapshot_settings(fd, settings, now, name)
                        for temp in os.listdir(fd):
                            if temp.startswith('shorts-'):
                                child = child_dir(fd, temp)
                                try:
                                    cleanup_old_video(child, now)
                                finally:
                                    os.close(child)
                    try:
                        record = read_record(fd, filename, name)
                    except FileNotFoundError:
                        if directory == jobs_fd:
                            cleanup_old_video(fd, now)
                        continue
                    completed, _ = validate_record(record, name)
                    if completed > now:
                        raise ValueError('Completion is in the future')
                    if name in records and records[name]['completedAt'] != record['completedAt']:
                        raise ValueError('Conflicting completion clocks')
                    if directory == jobs_fd:
                        record = backfill_source_job(fd, root, name, record)
                    records[name] = record
                except (OSError, ValueError, TypeError) as exc:
                    errors.append(f'completion {name}: {exc}')
                    if fd is not None and directory == jobs_fd:
                        cleanup_old_video(fd, now)
                finally:
                    if fd is not None:
                        os.close(fd)
        ordered = sorted(records, key=lambda name: (validate_record(records[name], name)[0], name),
                         reverse=True)
        keep = set(ordered[:MAX_COMPLETED])
        # Include requests whose bundle/metadata is already missing. Retain the
        # completion ordering above: manual deletion must not resurrect evictions.
        requested = {name[len(DELETE_PREFIX):] for name in os.listdir(root)
                     if name.startswith(DELETE_PREFIX)
                     and ID.fullmatch(name[len(DELETE_PREFIX):])
                     and not AUTOMATION_ID.fullmatch(name[len(DELETE_PREFIX):])}
        for name in dict.fromkeys(ordered + sorted(requested)):
            for directory in (jobs_fd, root, queue_fd):
                if directory is None:
                    continue
                fd = None
                try:
                    # Recheck for each location, including after publishing, so
                    # requests racing a handoff are cleaned on this or next tick.
                    deleted = deletion_requested(root, name)
                    fd = child_dir(directory, name)
                    if deleted:
                        delete_generated(fd, scratch=directory == jobs_fd)
                        continue
                    # Keep private candidate caches for re-edit; only redundant
                    # public copies can go. Explicit deletion still cleans all.
                    if directory != jobs_fd:
                        for candidate in ('preview-1.mp4', 'preview-2.mp4', 'preview-3.mp4'):
                            remove_video(fd, candidate)
                    if name not in keep:
                        for filename in ('preview.mp4', 'final.mp4'):
                            remove_video(fd, filename)
                        if directory == jobs_fd:
                            for temp in os.listdir(fd):
                                if temp.startswith('shorts-'):
                                    child = child_dir(fd, temp)
                                    try:
                                        remove_video(child)
                                    finally:
                                        os.close(child)
                    elif directory == jobs_fd:
                        try:
                            from project_lifecycle import handoff_blocked
                            publish(fd, root, name, records[name], uid, gid,
                                    blocked=lambda: handoff_blocked(fd, queue_fd, name))
                        except FileNotFoundError:
                            pass
                except FileNotFoundError:
                    pass
                except (OSError, ValueError, TypeError) as exc:
                    errors.append(f'retention {name}: {exc}')
                finally:
                    if fd is not None:
                        os.close(fd)
    finally:
        os.close(jobs_fd)
        os.close(root)
        if queue_fd is not None:
            os.close(queue_fd)
    return errors


if __name__ == '__main__':
    account = pwd.getpwnam(SITE_USER)
    issues = process(uid=account.pw_uid, gid=account.pw_gid,
                     queue=Path('/home/xn--9d0b27ilqohhkr7l/shorts-queue'))
    for issue in issues:
        print(issue, flush=True)
    raise SystemExit(bool(issues))
