"""Private project deletion and cache-only cloning; callers hold the queue lock.

All destructive traversal is rooted in already-open, no-follow directory fds.
A marker survives cleanup. Active executors own a job lock and cooperate with
per-job cancellation; shared systemd units are never stopped or signalled.
"""
import fcntl
from contextvars import ContextVar
import os
import re
import stat
import sys
from datetime import datetime
from pathlib import Path

from review_handoff import ID, child_dir, regular, stamp, utcnow

DELETE_REQUEST = 'delete-request.json'
LOCAL_TOMBSTONE = '.project-deleted.json'
CANCEL_REQUEST = '.project-cancel.json'
EXECUTION = ContextVar('project_execution', default=None)


def check_execution_cancelled():
    folder = EXECUTION.get()
    if folder is not None and (exists(folder, CANCEL_REQUEST) or exists(folder, LOCAL_TOMBSTONE)):
        raise DeletionPending('Explicit output deletion cancelled this execution')


def request_execution_cancel(request, jobs, job_id, identity, jobs_path, uid, gid):
    """Signal only a validated private execution, never the shared systemd unit."""
    from queue_worker import atomic_json, read_json
    record, _ = marker(request, job_id)
    if record.get('deleteOutputs') is not True:
        return
    original = read_json(request, 'request.json')
    if (not isinstance(original, dict) or original.get('id') != job_id or
            not isinstance(original.get('owner'), str) or
            not OWNER.fullmatch(original['owner'])):
        raise ValueError('Invalid private project ownership')
    from pipeline_queue import selected_job_id
    children = {selected_job_id(job_id, candidate): candidate for candidate in ('1', '2', '3')}
    if identity != job_id and identity not in children:
        raise ValueError('Invalid execution identity')
    folder = child_dir(jobs, identity)
    try:
        _validate_private_owner(folder, original, job_id, identity, children, jobs_path)
        atomic_json(folder, CANCEL_REQUEST, {'id': identity}, uid, gid)
    finally:
        os.close(folder)


def _validate_private_owner(folder, original, job_id, identity, children, jobs_path):
    from queue_worker import read_json
    manifest = read_json(folder, 'manifest.json')
    if not isinstance(manifest, dict):
        raise ValueError('Invalid private manifest')
    if manifest.get('owner', original['owner']) != original['owner']:
        raise ValueError('Private project owner mismatch')
    if ('projectId' in original and
            manifest.get('projectId', original['projectId']) != original['projectId']):
        raise ValueError('Private project identity mismatch')
    if identity in children and (
            not isinstance(manifest.get('clip'), dict) or
            manifest.get('parentId') != job_id or
            manifest.get('candidateId') != children[identity] or
            manifest.get('clip', {}).get('source') != str(Path(jobs_path) / job_id / 'source')):
        raise ValueError('Selected child ownership cannot be verified')


OWNER = re.compile(r'[0-9a-f]{64}\Z')
PROJECT = re.compile(r'[0-9a-f]{32}\Z')


class DeletionPending(ValueError):
    pass


def exists(parent, name):
    try:
        os.stat(name, dir_fd=parent, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


def deletion_pending(request):
    # Even malformed/symlink markers block work and handoff; cleanup validates them.
    return exists(request, DELETE_REQUEST)


def stopping(job_id, error=None):
    state = {'id': job_id, 'status': 'deleting', 'stage': 'stopping',
             'progress': None, 'updatedAt': stamp(utcnow())}
    if error:
        state.update(stage='delete_failed', error=str(error)[:500])
    return state


def guard(request):
    if deletion_pending(request):
        raise DeletionPending('Deletion requested; waiting for active work to stop safely')


def guard_local(folder):
    if exists(folder, CANCEL_REQUEST) or exists(folder, LOCAL_TOMBSTONE):
        raise DeletionPending('Project execution was cancelled or deleted')


def marker(request, job_id):
    from queue_worker import read_json
    record = read_json(request, DELETE_REQUEST, 4096)
    if (not isinstance(record, dict) or set(record) not in (
            {'id', 'requestedAt'}, {'id', 'requestedAt', 'deleteOutputs'}) or
            ('deleteOutputs' in record and type(record['deleteOutputs']) is not bool) or
            record.get('id') != job_id or not isinstance(record.get('requestedAt'), str)):
        raise ValueError('Invalid deletion request')
    value = record['requestedAt']
    try:
        when = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if when.utcoffset() is None or when.utcoffset().total_seconds() != 0:
            raise ValueError('Expected UTC deletion timestamp')
    except (ValueError, TypeError):
        raise ValueError('Invalid deletion request timestamp') from None
    if when > utcnow():
        raise ValueError('Deletion timestamp is in the future')
    return record, when


def queue_tombstoned(queue, job_id):
    if queue is None or not isinstance(job_id, str) or not ID.fullmatch(job_id):
        return False
    folder = None
    try:
        folder = child_dir(queue, job_id)
        return deletion_pending(folder)
    except FileNotFoundError:
        return False
    finally:
        if folder is not None:
            os.close(folder)


def handoff_blocked(job, queue, job_id):
    from queue_worker import read_json
    if (exists(job, LOCAL_TOMBSTONE) or exists(job, CANCEL_REQUEST) or
            queue_tombstoned(queue, job_id)):
        return True
    try:
        manifest = read_json(job, 'manifest.json')
    except FileNotFoundError:
        return False
    if not isinstance(manifest, dict):
        raise ValueError('Invalid project manifest')
    parent = manifest.get('parentId')
    return queue_tombstoned(queue, parent)


def execute_locked(job, action):
    """Held by the actual executor, so an orphaned systemd unit cannot race cleanup."""
    # The privileged launcher already validated the fixed parent path. This is
    # also used by standalone unprivileged renders (e.g. macOS /var -> /private/var).
    folder = os.open(job, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        token = EXECUTION.set(folder)
        try:
            check_execution_cancelled()
            result = action()
            check_execution_cancelled()
            return result
        finally:
            EXECUTION.reset(token)
    finally:
        os.close(folder)


def _preflight_tree(folder, *, depth=0, budget=None):
    """Reject unsafe nodes before deleting anything, including hardlinks/mounts."""
    budget = [10000] if budget is None else budget
    if depth > 8:
        raise ValueError('Project directory nesting exceeds cleanup limit')
    for name in os.listdir(folder):
        budget[0] -= 1
        if budget[0] < 0:
            raise ValueError('Project directory exceeds cleanup limit')
        info = os.stat(name, dir_fd=folder, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            child = child_dir(folder, name)
            try:
                if os.fstat(child).st_dev != os.fstat(folder).st_dev:
                    raise ValueError('Mounted project directories cannot be removed')
                _preflight_tree(child, depth=depth + 1, budget=budget)
            finally:
                os.close(child)
        elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('Unsafe linked or special project file; deletion stopped')


def _clear_tree(folder, keep=()):
    # Recheck every opened node; never follow links even if replaced after preflight.
    for name in os.listdir(folder):
        if name in keep:
            continue
        info = os.stat(name, dir_fd=folder, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            child = child_dir(folder, name)
            try:
                if os.fstat(child).st_dev != os.fstat(folder).st_dev:
                    raise ValueError('Mounted project directory')
                _clear_tree(child)
            finally:
                os.close(child)
            os.rmdir(name, dir_fd=folder)
        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            os.unlink(name, dir_fd=folder)
        else:
            raise ValueError('Project changed during deletion')
    os.fsync(folder)


def _protect_dependencies(jobs, job_id, jobs_path, ignore=(), preserve_source=False):
    """Read-only check; explicit deletion may retain a shared original source."""
    from queue_worker import read_json
    retained = False
    target = Path(jobs_path) / job_id
    for name in os.listdir(jobs):
        if not ID.fullmatch(name) or name == job_id or name in ignore:
            continue
        other = child_dir(jobs, name)
        try:
            try:
                manifest = read_json(other, 'manifest.json')
            except FileNotFoundError:
                continue
            if not isinstance(manifest, dict):
                raise ValueError('Cannot verify another job reference')
            clip = manifest.get('clip', {})
            if not isinstance(clip, dict):
                raise ValueError('Cannot verify another job source')
            source = clip.get('source')
            if preserve_source and isinstance(source, str) and Path(source).is_absolute():
                if Path(os.path.abspath(source)) == target / 'source':
                    retained = True
                    continue
            if manifest.get('parentId') == job_id:
                raise ValueError('Project is retained by a selected review job')
            if isinstance(source, str):
                # Lexical normalization, not symlink resolution outside our root.
                path = Path(os.path.abspath(source))
                if path == target or target in path.parents:
                    raise ValueError('Project source is retained by another job')
                # A legacy symlink source could indirectly reference this project.
                # Only fixed job-local source files are provably independent.
                try:
                    relative = path.relative_to(Path(jobs_path))
                except ValueError:
                    raise ValueError('Cannot safely verify an external legacy source reference') from None
                if (not Path(source).is_absolute() or len(relative.parts) != 2 or
                        not ID.fullmatch(relative.parts[0]) or relative.parts[1] != 'source'):
                    raise ValueError('Cannot safely verify a legacy source reference')
                owner = child_dir(jobs, relative.parts[0])
                try:
                    try:
                        info = os.stat('source', dir_fd=owner, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if not stat.S_ISREG(info.st_mode):
                        raise ValueError('Unsafe linked legacy source reference')
                finally:
                    os.close(owner)
        finally:
            os.close(other)
    return retained


def _delete_outputs(request, jobs, job_id, jobs_path, uid, gid, review_path):
    """Explicit destructive deletion, serialized with executors and review handoff."""
    from queue_worker import atomic_json, read_json
    from pipeline_queue import selected_job_id
    from review_handoff import DELETE_MARKER, DELETE_PREFIX, deletion_requested, open_dir
    original = read_json(request, 'request.json')
    if (not isinstance(original, dict) or original.get('id') != job_id or
            not isinstance(original.get('owner'), str) or not OWNER.fullmatch(original['owner'])):
        raise ValueError('Invalid private project ownership')
    children = {selected_job_id(job_id, candidate): candidate for candidate in ('1', '2', '3')}
    names = (job_id, '.queue-' + job_id, '.clone-' + job_id, *children)
    folders, bundles = [], []
    root = None
    try:
        for name in names:
            try:
                folder = child_dir(jobs, name)
            except FileNotFoundError:
                continue
            folders.append((name, folder))
            # A tombstone never overrides contradictory surviving ownership data.
            if exists(folder, 'manifest.json') or not exists(folder, LOCAL_TOMBSTONE):
                _validate_private_owner(folder, original, job_id, name, children, jobs_path)
                if name == job_id or name in children:
                    atomic_json(folder, CANCEL_REQUEST, {'id': name}, uid, gid)
            else:
                deleted = read_json(folder, LOCAL_TOMBSTONE)
                if not isinstance(deleted, dict) or deleted.get('id') not in (job_id, name):
                    raise ValueError('Invalid private project tombstone')
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _preflight_tree(folder)
        retained_sources = set()
        for name, _ in folders:
            if ID.fullmatch(name) and _protect_dependencies(
                    jobs, name, jobs_path, ignore=names, preserve_source=True):
                retained_sources.add(name)
        _preflight_tree(request)
        root = open_dir(review_path)
        fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
        output_ids = (job_id, *children)
        for identity in output_ids:
            # Validate even pre-existing markers; never overwrite an unsafe tombstone.
            already_deleted = deletion_requested(root, identity)
            try:
                bundle = child_dir(root, identity)
            except FileNotFoundError:
                continue
            bundles.append(bundle)
            _preflight_tree(bundle)
            try:
                review = read_json(bundle, 'review.json')
            except FileNotFoundError:
                if not already_deleted and identity in children and identity not in dict(folders):
                    raise ValueError('Orphan selected review ownership cannot be verified')
                continue
            if (not isinstance(review, dict) or review.get('id') != identity or
                    review.get('sourceJobId', job_id if identity == job_id else None) != job_id):
                raise ValueError('Review output ownership cannot be verified')
        for identity in output_ids:
            if not deletion_requested(root, identity):
                fd = os.open(DELETE_PREFIX + identity,
                             os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=root)
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(DELETE_MARKER)
                    stream.flush()
                    os.fsync(stream.fileno())
                    os.fchown(stream.fileno(), uid, gid)
                os.fsync(root)
        for name, folder in folders:
            atomic_json(folder, LOCAL_TOMBSTONE,
                        {'id': name, 'deletedAt': stamp(utcnow())}, uid, gid)
        for bundle in bundles:
            _clear_tree(bundle)
        for name, folder in folders:
            keep = (LOCAL_TOMBSTONE, 'source') if name in retained_sources else (LOCAL_TOMBSTONE,)
            _clear_tree(folder, keep=keep)
        _clear_tree(request, keep=('request.json', DELETE_REQUEST, 'status.json'))
        atomic_json(request, 'status.json', {'id': job_id, 'status': 'deleted',
                    'stage': 'deleted', 'progress': None, 'deletedAt': stamp(utcnow()),
                    'deleteOutputs': True}, uid, gid)
    finally:
        for folder in bundles:
            os.close(folder)
        if root is not None:
            os.close(root)
        for _, folder in folders:
            os.close(folder)


def delete_project(request, jobs, job_id, jobs_path, uid, gid, review_path=None):
    """Legacy cleanup retains completed outputs; explicit true opts into deletion."""
    from queue_worker import atomic_json, read_json
    folders = []
    try:
        record, requested = marker(request, job_id)
        if record.get('deleteOutputs') is True:
            from review_handoff import REVIEW
            _delete_outputs(request, jobs, job_id, jobs_path, uid, gid,
                            REVIEW if review_path is None else review_path)
            return
        try:
            state = read_json(request, 'status.json')
        except FileNotFoundError:
            state = {}
        if state.get('status') == 'deleted':
            return
        if (state.get('status') == 'completed' or state.get('results') or
                state.get('protectedCompleted')):
            # The project leaves the editor list; completed-review dependencies stay
            # archived and may only be read by an explicit cache-only re-edit.
            atomic_json(request, 'status.json', {
                'id': job_id, 'status': 'deleted', 'stage': 'deleted', 'progress': 100,
                'protectedCompleted': True, 'updatedAt': stamp(utcnow()),
                'deletedAt': stamp(utcnow()), 'results': state.get('results', []),
            }, uid, gid)
            return
        original = read_json(request, 'request.json')
        if original.get('id') != job_id or not OWNER.fullmatch(original.get('owner', '')):
            raise ValueError('Invalid private project ownership')
        from pipeline_queue import selected_job_id
        children = {selected_job_id(job_id, identity): identity for identity in ('1', '2', '3')}
        names = (job_id, '.queue-' + job_id, '.clone-' + job_id, *children)
        for name in names:
            try:
                folder = child_dir(jobs, name)
            except FileNotFoundError:
                continue
            folders.append((name, folder))
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if name in children:
                # Only the three exact deterministic outputs are ours to clean;
                # arbitrary parentId references remain protected dependencies.
                child_manifest = read_json(folder, 'manifest.json')
                if (child_manifest.get('parentId') != job_id or
                        child_manifest.get('candidateId') != children[name] or
                        child_manifest.get('clip', {}).get('source') != str(Path(jobs_path) / job_id / 'source')):
                    raise ValueError('Selected child ownership cannot be verified')
            try:
                completion = read_json(folder, 'preview.completion.json')
                completed = datetime.fromisoformat(completion['completedAt'].replace('Z', '+00:00'))
                if completed <= requested:
                    raise ValueError('Completed review source must be retained')
            except FileNotFoundError:
                pass
            if exists(folder, 'selected.results.json'):
                if read_json(folder, 'selected.results.json'):
                    raise ValueError('Completed selected review sources must be retained')
            _preflight_tree(folder)
        owned = {name for name, _ in folders}
        for name in owned | {job_id}:
            if ID.fullmatch(name):
                _protect_dependencies(jobs, name, jobs_path, ignore=owned)
        _preflight_tree(request)
        atomic_json(request, 'status.json', stopping(job_id), uid, gid)
        for name, folder in folders:
            atomic_json(folder, LOCAL_TOMBSTONE, record, os.fstat(folder).st_uid,
                        os.fstat(folder).st_gid)
            _clear_tree(folder, (LOCAL_TOMBSTONE,))
        _clear_tree(request, (DELETE_REQUEST, 'status.json'))
        atomic_json(request, 'status.json', {
            'id': job_id, 'status': 'deleted', 'stage': 'deleted', 'progress': 100,
            'updatedAt': stamp(utcnow()), 'deletedAt': stamp(utcnow()),
        }, uid, gid)
    except BlockingIOError:
        atomic_json(request, 'status.json', stopping(job_id), uid, gid)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        atomic_json(request, 'status.json', stopping(job_id, exc), uid, gid)
    finally:
        for _, folder in folders:
            os.close(folder)


def _reflink_media(incoming, out):
    """Try Linux copy-on-write into a fresh exclusive file, never a hardlink."""
    if not sys.platform.startswith('linux'):
        return False
    before = os.fstat(incoming)
    try:
        # FICLONE is not exposed by fcntl before Python 3.12.
        fcntl.ioctl(out, getattr(fcntl, 'FICLONE', 0x40049409), incoming)
    except OSError:
        # Unsupported filesystem or cross-device copy. Reset any partial result.
        os.ftruncate(out, 0)
        os.lseek(out, 0, os.SEEK_SET)
        os.lseek(incoming, 0, os.SEEK_SET)
        return False
    after = os.fstat(incoming)
    if (os.fstat(out).st_size != before.st_size or after.st_size != before.st_size or
            after.st_mtime_ns != before.st_mtime_ns):
        raise ValueError('Original changed during media clone')
    os.fsync(out)
    return True


def _copy_file(source, target, name, uid, gid, limit):
    from queue_worker import copy_source
    incoming = regular(source, name, limit)
    try:
        out = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                      0o600, dir_fd=target)
        with os.fdopen(out, 'wb') as stream:
            if not (name == 'source' or name.endswith('.mp4')) or not _reflink_media(incoming, out):
                copy_source(incoming, stream)
            os.fchown(stream.fileno(), uid, gid)
    finally:
        os.close(incoming)


def _caption_records(source_request, source, candidates):
    from candidate_captions import validate_overrides
    from queue_worker import read_json
    records = {}
    # The final immutable snapshot wins over any later draft modifications.
    try:
        selection = read_json(source, 'selection.snapshot.json')
    except FileNotFoundError:
        selection = {}
    for row in validate_overrides(selection, candidates, ['1', '2', '3']):
        records[row['id']] = {'candidateId': row['id'], 'captions': row['captions'],
                              'captionsRevision': row['captionsRevision']}
    try:
        folder = child_dir(source_request, 'candidate-captions')
    except FileNotFoundError:
        return records
    try:
        for identity in ('1', '2', '3'):
            try:
                saved = read_json(folder, identity + '.json')
            except FileNotFoundError:
                continue
            if (not isinstance(saved, dict) or
                    set(saved) != {'candidateId', 'captions', 'captionsRevision'} or
                    saved.get('candidateId') != identity):
                raise ValueError('Invalid cached caption correction')
            validate_overrides({'candidateOverrides': [dict(id=identity,
                captions=saved['captions'], captionsRevision=saved['captionsRevision'])]},
                candidates, ['1', '2', '3'])
            records.setdefault(identity, saved)
    finally:
        os.close(folder)
    return records


def retained_completion(request, job_id):
    """A legacy project deletion may archive (not destroy) a finished source."""
    from queue_worker import read_json
    if not deletion_pending(request):
        return False
    deletion, _ = marker(request, job_id)
    state = read_json(request, 'status.json')
    return deletion.get('deleteOutputs') is not True and state.get('protectedCompleted') is True


def guard_clone_source(request, job_id):
    if not retained_completion(request, job_id):
        guard(request)


def clone_project(queue, request, jobs, job_id, record, manifest, uid, gid):
    """Copy only caches. Never copy receipts, snapshots, paths or a final selection."""
    from candidate_captions import captions_from_transcript, validate_captions
    from queue_worker import MAX_SOURCE, JSON_LIMIT, atomic_json, read_json
    source_id = record['cloneFromJobId']
    if (not isinstance(source_id, str) or not ID.fullmatch(source_id) or source_id == job_id or
            not OWNER.fullmatch(record.get('owner', '')) or
            not PROJECT.fullmatch(record.get('projectId', ''))):
        raise ValueError('Invalid clone identity or owner')
    source_request = source = stage = None
    staging = '.clone-' + job_id
    try:
        source_request = child_dir(queue, source_id)
        guard_clone_source(source_request, source_id)
        previous = read_json(source_request, 'request.json')
        state = read_json(source_request, 'status.json')
        if (previous.get('id') != source_id or previous.get('owner') != record['owner'] or
                (state.get('status') not in ('awaiting_selection', 'completed') and
                 not retained_completion(source_request, source_id))):
            raise ValueError('Clone requires an analyzed source batch owned by this user')
        source = child_dir(jobs, source_id)
        fcntl.flock(source, fcntl.LOCK_SH | fcntl.LOCK_NB)
        if exists(source, LOCAL_TOMBSTONE):
            raise ValueError('Source project was deleted')
        if record.get('sourceType') == 'youtube' or record.get('youtubeUrl'):
            from youtube_source import canonical_url
            url = canonical_url(record.get('youtubeUrl'))
            video = url.rsplit('=', 1)[1]
            # A prior cache-only clone has an upload manifest by design. Its
            # queue request still identifies the original YouTube video.
            origin = read_json(source, 'manifest.json')
            if (canonical_url(previous.get('youtubeUrl')) != url or
                    (origin.get('sourceType') == 'youtube' and canonical_url(origin.get('youtubeUrl')) != url) or
                    any(item.get('sourceVideoId', video) != video for item in (record, previous))):
                raise ValueError('Clone YouTube source mismatch')
        try:
            existing = child_dir(jobs, job_id)
        except FileNotFoundError:
            existing = None
        if existing is not None:
            try:
                if read_json(existing, 'manifest.json') != manifest:
                    raise ValueError('Clone conflicts with existing project')
                guard(request)
                return
            finally:
                os.close(existing)
        # Failed private staging can be discarded, but only after full validation.
        try:
            old = child_dir(jobs, staging)
        except FileNotFoundError:
            old = None
        if old is not None:
            try:
                _preflight_tree(old)
                _clear_tree(old)
            finally:
                os.close(old)
            os.rmdir(staging, dir_fd=jobs)
        if exists(request, 'selection.json'):
            raise ValueError('A new clone must open for editing without a frozen selection')
        candidates = read_json(source, 'candidates.json')
        if (not isinstance(candidates, list) or len(candidates) != 3 or
                any(not isinstance(row, dict) for row in candidates) or
                [row.get('id') for row in candidates] != ['1', '2', '3']):
            raise ValueError('Three cached candidates are required for re-editing')
        from ai_provider import CHUNK_SECONDS, MAX_DURATION, validate_candidates
        validate_candidates(candidates, MAX_DURATION)
        try:
            transcript = read_json(source, 'transcript.source.json')
        except FileNotFoundError:
            transcript = []
            for name in sorted(os.listdir(source)):
                if re.fullmatch(r'transcript-[0-9]{3}\.json', name):
                    offset = int(name[11:14]) * CHUNK_SECONDS
                    chunk = read_json(source, name)
                    for segment in chunk['segments']:
                        transcript.append(dict(segment, start=segment['start'] + offset,
                                               end=segment['end'] + offset))
            if not transcript:
                transcript = None
        if transcript:
            from caption_correction import cache_name, reuse, MAX_CACHE
            try:
                transcript = reuse(transcript, read_json(source, cache_name(transcript), MAX_CACHE))
            except (OSError, ValueError, TypeError, KeyError):
                pass  # Cloning is strictly cache-only, including optional ASR corrections.
        for row in candidates:
            cues = row.get('captions')
            if cues is None:
                if transcript is None:
                    raise ValueError('Cached transcript/captions missing; no paid recovery is allowed')
                cues = captions_from_transcript(transcript, row)
            row['captions'] = validate_captions(cues, row['durationSeconds'])
            row.pop('subtitles', None)  # Never preserve a path into the old job.
            row['previewFile'] = 'preview-' + row['id'] + '.mp4'
        corrections = _caption_records(source_request, source, candidates)
        os.mkdir(staging, 0o700, dir_fd=jobs)
        stage = child_dir(jobs, staging)
        os.fchown(stage, uid, gid)
        _copy_file(source, stage, 'source', uid, gid, MAX_SOURCE)
        for name in os.listdir(source):
            if (name in ('transcript.source.json', 'caption-timing.json', 'chosen.json', 'ending-suggestions.json') or
                    re.fullmatch(r'transcript-[0-9]{3}\.json', name) or
                    re.fullmatch(r'transcript-correction-[0-9a-f]{64}\.json', name)):
                _copy_file(source, stage, name, uid, gid, JSON_LIMIT)
        from candidate_pipeline import PREVIEW_VERSION
        for row in candidates:
            name = row['previewFile']
            if row.get('previewVersion') == PREVIEW_VERSION and exists(source, name):
                _copy_file(source, stage, name, uid, gid, MAX_SOURCE)
        atomic_json(stage, 'candidates.json', candidates, uid, gid)
        atomic_json(stage, 'manifest.json', manifest, uid, gid)
        atomic_json(stage, 'clone-captions.json', corrections, uid, gid)
        guard_clone_source(source_request, source_id)
        guard(request)
        os.fsync(stage)
        os.rename(staging, job_id, src_dir_fd=jobs, dst_dir_fd=jobs)
        os.fsync(jobs)
    finally:
        for folder in (stage, source, source_request):
            if folder is not None:
                os.close(folder)


def prepare_clone(request, local, job_id, uid, gid, runner):
    """Publish corrections and regenerate missing previews locally, without analysis."""
    from queue_worker import atomic_json, read_json
    guard(request)
    candidates = read_json(local, 'candidates.json')
    from candidate_pipeline import PREVIEW_VERSION
    if any(row.get('previewVersion') != PREVIEW_VERSION or
           not exists(local, 'preview-' + row['id'] + '.mp4') for row in candidates):
        runner(job_id, 'regenerate', lambda: atomic_json(
            request, 'status.json', stopping(job_id) if deletion_pending(request) else {
                'id': job_id, 'status': 'analyzing', 'stage': 'restoring_cached_previews',
                'progress': None, 'updatedAt': stamp(utcnow())}, uid, gid))
        guard(request)
    # Cache-hit clones do not run the pipeline. Publish its ready state as well
    # so a later explicit analysis can reuse this clone as its source.
    if not exists(local, 'pipeline-state.json'):
        local_stat = os.fstat(local)
        atomic_json(local, 'pipeline-state.json', {
            'id': job_id, 'status': 'awaiting_selection', 'stage': 'awaiting_selection',
        }, local_stat.st_uid, local_stat.st_gid)
    corrections = read_json(local, 'clone-captions.json')
    if corrections:
        try:
            os.mkdir('candidate-captions', 0o700, dir_fd=request)
        except FileExistsError:
            pass
        folder = child_dir(request, 'candidate-captions')
        try:
            os.fchown(folder, uid, gid)
            for identity, saved in corrections.items():
                if identity not in ('1', '2', '3'):
                    raise ValueError('Invalid clone correction identity')
                # Never overwrite edits made after the first publication/retry.
                if not exists(folder, identity + '.json'):
                    atomic_json(folder, identity + '.json', saved, uid, gid, replace=False)
        finally:
            os.close(folder)
