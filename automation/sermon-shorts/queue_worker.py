"""Fixed-path admin queue intake. Install root-owned; never run site-owned code."""
import fcntl
import json
import os
from pathlib import Path
import pwd
import subprocess
import uuid
from datetime import datetime

from music_catalog import normalize_music, normalize_music_start, normalize_music_volume

from ending_slide import (normalize_background, normalize_endings, normalize_intro,
                          normalize_font, normalize_storyboard_snapshot)
from review_handoff import (ID, JOBS, REVIEW, SITE_USER, child_dir, open_dir, regular,
                            read_record, stamp, utcnow)

QUEUE = Path('/home/xn--9d0b27ilqohhkr7l/shorts-queue')
TOOLS = Path('/usr/local/lib/sermon-shorts-review')
MAX_SOURCE = 2 * 1024 * 1024 * 1024


def validate_request(record, job_id):
    if not isinstance(record, dict) or record.get('id') != job_id or not ID.fullmatch(job_id):
        raise ValueError('Invalid request id')
    title = record.get('title')
    if not isinstance(title, str) or len(title) > 200:
        raise ValueError('Title must be a string of at most 200 characters')
    # Intro titles support explicit line breaks, including restored designs.
    import unicodedata
    title = unicodedata.normalize('NFC', title.replace('\r\n', '\n').replace('\r', '\n'))
    if any(char != '\n' and unicodedata.category(char).startswith('C') for char in title):
        raise ValueError('Title contains unsupported control characters')
    phase = record.get('phase', 'legacy')
    if phase not in ('legacy', 'analyze'):
        raise ValueError('Invalid request phase')
    bounds = () if phase == 'analyze' else (('startSeconds', 0, 86400), ('durationSeconds', 31, 51))
    for key, minimum, maximum in bounds:
        import math
        value = record.get(key)
        if (isinstance(value, bool) or not isinstance(value, (int, float)) or
                not math.isfinite(value) or not minimum <= value <= maximum):
            raise ValueError(f'Invalid {key}')
    endings = normalize_endings(record)
    manifest = {'status': 'ready', 'title': title, 'segments': [{'kind': 'sermon'}],
            'clip': {'source': str(JOBS / job_id / 'source'),
                     'startSeconds': record.get('startSeconds', 0),
                     'durationSeconds': record.get('durationSeconds', 31)},
            'endingTexts': endings,
            'backgroundId': normalize_background(record),
            'musicId': normalize_music(record),
            'musicStartSeconds': normalize_music_start(record),
            'musicVolume': normalize_music_volume(record),
            'introEnabled': normalize_intro(record),
            'upload': {'privacyStatus': 'private', 'autoPublish': False}}
    manifest['fontId'] = normalize_font(record)
    manifest.update(normalize_storyboard_snapshot(record))
    if 'projectId' in record:
        from project_lifecycle import PROJECT, OWNER
        if (not isinstance(record['projectId'], str) or not PROJECT.fullmatch(record['projectId']) or
                not isinstance(record.get('owner'), str) or not OWNER.fullmatch(record['owner'])):
            raise ValueError('Invalid private project identity')
        manifest.update(projectId=record['projectId'], owner=record['owner'])
    if 'requestPhase' in record:
        from source_analysis import validate_phase
        manifest.update(validate_phase(record, job_id))
    from review_handoff import AUTOMATION_ID, TELEGRAM_JOB
    if 'cloneFromAutomation' in record:
        from automation_pipeline import SHARED_OWNER
        if (record['cloneFromAutomation'] is not True or 'projectId' not in manifest or
                record.get('owner') != SHARED_OWNER or
                not isinstance(record.get('cloneFromJobId'), str) or
                not TELEGRAM_JOB.fullmatch(record['cloneFromJobId']) or
                not PROJECT.fullmatch(job_id) or AUTOMATION_ID.fullmatch(job_id) or
                'sourceJobId' in record or 'requestPhase' in record or
                type(record.get('analysisBatch', 1)) is not int or record.get('analysisBatch', 1) != 1 or
                record.get('autoUploadYoutube', False) is not False):
            raise ValueError('Invalid automation clone')
        manifest['cloneFromAutomation'] = True
    if 'cloneFromJobId' in record:
        source_id = record['cloneFromJobId']
        if (phase != 'analyze' or not isinstance(source_id, str) or not ID.fullmatch(source_id) or
                source_id == job_id or 'projectId' not in manifest or
                (AUTOMATION_ID.fullmatch(source_id) and not record.get('cloneFromAutomation'))):
            raise ValueError('Invalid clone request')
        manifest.update(phase='analyze', sourceType='upload', cloneFromJobId=source_id)
        return manifest  # Independent cached source; never download the old URL.
    if phase == 'analyze':
        manifest['phase'] = phase
        source_type = record.get('sourceType', 'upload')
        if source_type not in ('upload', 'youtube'):
            raise ValueError('Invalid sourceType')
        manifest['sourceType'] = source_type
        if source_type == 'youtube':
            from youtube_source import canonical_url
            manifest['youtubeUrl'] = canonical_url(record.get('youtubeUrl'))
    return manifest


def atomic_json(parent, name, record, uid, gid, replace=True):
    temporary = '.queue-state-' + uuid.uuid4().hex
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(record, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
            os.fchown(stream.fileno(), uid, gid)
        if replace:
            os.rename(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
        else:
            os.link(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)
    finally:
        try:
            os.unlink(temporary, dir_fd=parent)
        except FileNotFoundError:
            pass


# Caption-bearing status/selection records can contain three bounded 100k-char
# Unicode cue sets. Keep the fd-based reader bounded without truncating those.
JSON_LIMIT = 4 * 1024 * 1024


def read_json(parent, name, limit=JSON_LIMIT):
    with os.fdopen(regular(parent, name, limit)) as stream:
        return json.load(stream)


def completion_time(state):
    """Use durable completion time, or the untouched legacy status timestamp."""
    value = state.get('completedAt') if 'completedAt' in state else state.get('updatedAt')
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.tzinfo is not None and parsed.utcoffset() is not None:
            return parsed
    except ValueError:
        pass
    return None


def dismiss_expired(queue_fd, uid, gid):
    """Hide completed queue entries only; never mutate status or review/media."""
    now = utcnow()
    errors = []
    for job_id in sorted(os.listdir(queue_fd)):
        if not ID.fullmatch(job_id):
            continue
        parent = None
        try:
            parent = child_dir(queue_fd, job_id)
            state = read_json(parent, 'status.json')
            if (not isinstance(state, dict) or state.get('id', job_id) != job_id or
                    state.get('status') != 'completed'):
                continue
            completed = completion_time(state)
            if completed is None or (now - completed).total_seconds() < 86400:
                continue
            try:
                # Atomic no-replace publication also protects concurrent manual
                # dismissal. Never follow or replace an existing marker path.
                atomic_json(parent, 'dismissed.json', {
                    'id': job_id, 'reason': 'expired', 'dismissedAt': stamp(now),
                }, uid, gid, replace=False)
            except FileExistsError:
                pass
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError) as exc:
            # Housekeeping errors must never turn a terminal success into failure.
            errors.append(f'queue dismissal {job_id}: {exc}')
        finally:
            if parent is not None:
                os.close(parent)
    return errors


def copy_source(source, target):
    before = os.fstat(source)
    total = 0
    while True:
        block = os.read(source, 1024 * 1024)
        if not block:
            break
        total += len(block)
        if total > MAX_SOURCE:
            raise ValueError('Original exceeds 2 GiB limit')
        target.write(block)
    after = os.fstat(source)
    if total != before.st_size or after.st_size != before.st_size or after.st_mtime_ns != before.st_mtime_ns:
        raise ValueError('Original changed during intake')
    target.flush()
    os.fsync(target.fileno())


def materialize(queue_job, jobs, job_id, manifest, uid, gid):
    """Original stays in queue; hidden copy becomes a complete ubuntu-owned job."""
    try:
        existing = child_dir(jobs, job_id)
    except FileNotFoundError:
        existing = None
    if existing is not None:
        try:
            frozen = read_json(existing, 'manifest.json')
            frozen = dict(frozen, musicVolume=normalize_music_volume(frozen))
            current = dict(manifest, musicVolume=normalize_music_volume(manifest))
            if frozen != current:
                raise ValueError('Existing render job conflicts with request')
            if manifest.get('sourceType') != 'youtube' and manifest.get('requestPhase') != 'analysis':
                source = regular(existing, 'source', MAX_SOURCE)
                os.close(source)
        finally:
            os.close(existing)
        return
    staging = '.queue-' + job_id
    try:
        old = child_dir(jobs, staging)
    except FileNotFoundError:
        old = None
    if old is not None:
        try:
            # Only reserved incomplete copies; never recursive traversal.
            for name in ('source', 'manifest.json'):
                try:
                    os.unlink(name, dir_fd=old)
                except FileNotFoundError:
                    pass
        finally:
            os.close(old)
        os.rmdir(staging, dir_fd=jobs)
    source = (regular(queue_job, 'source', MAX_SOURCE)
              if manifest.get('sourceType') != 'youtube' and manifest.get('requestPhase') != 'analysis'
              else None)
    stage = None
    try:
        os.mkdir(staging, 0o700, dir_fd=jobs)
        stage = child_dir(jobs, staging)
        if source is not None:
            out = os.open('source', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=stage)
            with os.fdopen(out, 'wb') as stream:
                copy_source(source, stream)
                os.fchown(stream.fileno(), uid, gid)
        atomic_json(stage, 'manifest.json', manifest, uid, gid, replace=False)
        os.fchown(stage, uid, gid)
        os.fsync(stage)
        os.rename(staging, job_id, src_dir_fd=jobs, dst_dir_fd=jobs)
        os.fsync(jobs)
    finally:
        if source is not None:
            os.close(source)
        if stage is not None:
            os.close(stage)


def run_bounded(job_id):
    """Only validated IDs enter fixed args; renderer/modules are root-owned."""
    if not ID.fullmatch(job_id):
        raise ValueError('Invalid job id')
    job = JOBS / job_id
    command = [
        '/usr/bin/systemd-run', '--unit=sermon-shorts-admin-render', '--wait', '--collect',
        '--uid=ubuntu', '--gid=ubuntu', '--setenv=HOME=/home/ubuntu',
        '-p', 'CPUQuota=200%', '-p', 'CPUQuotaPeriodSec=100ms', '-p', 'CPUWeight=10',
        '-p', 'MemoryMax=3G', '-p', 'MemorySwapMax=0', '-p', 'TasksMax=64',
        '-p', 'Nice=15', '-p', 'IOWeight=10', '-p', 'RuntimeMaxSec=1000',
        '-p', 'UMask=0077', '-p', 'NoNewPrivileges=yes', '-p', 'PrivateTmp=yes',
        '/usr/bin/python3', '-I', str(TOOLS / 'render_entry.py'),
        str(job / 'manifest.json'), str(job / 'preview.mp4'),
    ]
    subprocess.run(command, check=True, timeout=1100,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def completed_result(local, job_id, review_path):
    try:
        record = read_record(local, 'preview.completion.json', job_id)
    except FileNotFoundError:
        return None
    try:
        video = regular(local, 'preview.mp4', MAX_SOURCE)
        os.close(video)
        return record
    except FileNotFoundError:
        pass
    root = bundle = None
    try:
        root = open_dir(review_path)
        bundle = child_dir(root, job_id)
        if read_record(bundle, 'review.json', job_id) != record:
            raise ValueError('Review completion conflicts with job')
        video = regular(bundle, 'preview.mp4', MAX_SOURCE)
        os.close(video)
        return record
    except FileNotFoundError:
        return None  # Clock may have persisted just before an interrupted link.
    finally:
        if bundle is not None:
            os.close(bundle)
        if root is not None:
            os.close(root)


def process_queue(queue=QUEUE, jobs_path=JOBS, render_uid=None, render_gid=None,
                  site_uid=None, site_gid=None, runner=None, review_path=REVIEW, pipeline_runner=None, telegram_jobs=None,
                  automation_root=None, private_automation=False):
    """Dismiss expired completions, then process at most one sequential job."""
    runner = run_bounded if runner is None else runner
    render_uid = os.getuid() if render_uid is None else render_uid
    render_gid = os.getgid() if render_gid is None else render_gid
    site_uid = os.getuid() if site_uid is None else site_uid
    site_gid = os.getgid() if site_gid is None else site_gid
    from review_handoff import AUTOMATION_ID
    queue_fd = open_dir(queue)
    jobs = None
    errors = []
    try:
        fcntl.flock(queue_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        from pipeline_queue import capabilities, process_analysis, run_pipeline
        pipeline_runner = run_pipeline if pipeline_runner is None else pipeline_runner
        if telegram_jobs is None:
            capabilities(queue_fd, site_uid, site_gid)
        jobs = open_dir(jobs_path)
        from project_lifecycle import (clone_project, delete_project, deletion_pending,
                                       guard, prepare_clone, stopping)
        # Cleanup has priority over starting another expensive analysis.
        for job_id in sorted(os.listdir(queue_fd)):
            if (not ID.fullmatch(job_id) or (telegram_jobs is not None and job_id not in telegram_jobs) or
                    (telegram_jobs is None and AUTOMATION_ID.fullmatch(job_id) and not private_automation)):
                continue
            pending = None
            try:
                pending = child_dir(queue_fd, job_id)
                if deletion_pending(pending):
                    delete_project(pending, jobs, job_id, jobs_path, site_uid, site_gid, review_path)
            except (OSError, ValueError, TypeError) as exc:
                errors.append(f'delete {job_id}: {exc}')
            finally:
                if pending is not None:
                    os.close(pending)
        errors.extend(dismiss_expired(queue_fd, site_uid, site_gid))
        for job_id in sorted(os.listdir(queue_fd)):
            if (not ID.fullmatch(job_id) or (telegram_jobs is not None and job_id not in telegram_jobs) or
                    (telegram_jobs is None and AUTOMATION_ID.fullmatch(job_id) and not private_automation)):
                continue
            request_dir = None
            try:
                request_dir = child_dir(queue_fd, job_id)
                if deletion_pending(request_dir):
                    continue  # Includes malformed markers and completed tombstones.
                try:
                    state = read_json(request_dir, 'status.json')
                    if not isinstance(state, dict) or state.get('id', job_id) != job_id:
                        raise ValueError('Invalid queue status')
                    if state.get('status') == 'completed':
                        if telegram_jobs is not None:
                            continue
                        # Terminal render success does not imply terminal upload success.
                        # OAuth/upload failures must never replace completed render status.
                        upload_local = None
                        try:
                            upload_local = child_dir(jobs, job_id)
                            from youtube_upload import process_completed
                            attempted = process_completed(request_dir, upload_local, jobs, job_id,
                                                          state, site_uid, site_gid, review_path)
                            if attempted:
                                break
                        except (OSError, ValueError, TypeError, KeyError, AttributeError):
                            pass  # Deletion/malformed legacy records fail closed, without rerendering.
                        finally:
                            if upload_local is not None:
                                os.close(upload_local)
                        continue
                    if state.get('status') in ('failed', 'source_ready'):
                        continue
                    if state.get('status') == 'awaiting_selection':
                        try:
                            selected = regular(request_dir, 'selection.json', JSON_LIMIT)
                            os.close(selected)
                        except FileNotFoundError:
                            from body_preview import pending_previews
                            from ai_design_queue import pending_designs
                            if not pending_previews(request_dir) and not pending_designs(request_dir):
                                continue
                    if state.get('status') not in ('queued', 'analyzing', 'downloading', 'awaiting_selection', 'rendering'):
                        raise ValueError('Invalid queue status')
                except FileNotFoundError:
                    pass
                request = read_json(request_dir, 'request.json')
                manifest = validate_request(request, job_id)
                if manifest.get('requestPhase') == 'analysis':
                    if not private_automation and AUTOMATION_ID.fullmatch(manifest['sourceJobId']):
                        raise ValueError('Reserved automation source')
                    from source_analysis import guard_source_request
                    guard_source_request(queue_fd, request)
                # Tests may use isolated roots; production remains fixed-path.
                manifest['clip']['source'] = str(Path(jobs_path) / job_id / 'source')
                if request.get('cloneFromAutomation'):
                    from automation_edits import clone_completed
                    clone_completed(request_dir, jobs, job_id, request, manifest,
                                    render_uid, render_gid, automation_root)
                elif 'cloneFromJobId' in request:
                    clone_project(queue_fd, request_dir, jobs, job_id, request, manifest,
                                  render_uid, render_gid)
                else:
                    materialize(request_dir, jobs, job_id, manifest, render_uid, render_gid)
                local = child_dir(jobs, job_id)
                try:
                    def guarded_runner(identity, phase, callback):
                        guard(request_dir)
                        if request.get('requestPhase') == 'analysis':
                            guard_source_request(queue_fd, request)
                        def update():
                            if deletion_pending(request_dir):
                                from project_lifecycle import request_execution_cancel
                                try:
                                    request_execution_cancel(request_dir, jobs, job_id, identity,
                                                             jobs_path, render_uid, render_gid)
                                except (OSError, ValueError, TypeError):
                                    pass  # Malformed markers block work but cannot authorize cancellation.
                                atomic_json(request_dir, 'status.json', stopping(job_id),
                                            site_uid, site_gid)
                            else:
                                callback()
                        pipeline_runner(identity, phase, update)
                        guard(request_dir)  # Never begin the next phase after deletion.
                    if request.get('phase') == 'analyze':
                        if 'cloneFromJobId' in request:
                            prepare_clone(request_dir, local, job_id, site_uid, site_gid,
                                          guarded_runner)
                        recovered = completed_result(local, job_id, review_path)
                        if recovered is not None:
                            from pipeline_queue import copy_candidate, youtube_upload_state
                            try:
                                selection = read_json(local, 'selection.snapshot.json')
                            except FileNotFoundError:
                                selection = {}
                            final_preview = {}
                            try:
                                copy_candidate(local, request_dir, 'preview.mp4', site_uid, site_gid,
                                               target='final-preview.mp4')
                                final_preview['finalPreviewFile'] = 'final-preview.mp4'
                            except FileNotFoundError:
                                pass  # Existing authenticated review bundle remains available.
                            atomic_json(request_dir, 'status.json', {
                                'id': job_id, 'status': 'completed', 'stage': 'completed',
                                'progress': 100, 'completedAt': recovered['completedAt'],
                                'expiresAt': None, 'selection': selection,
                                'youtubeUpload': youtube_upload_state(selection), **final_preview,
                                'musicAttribution': recovered.get('musicAttribution', '')
                            }, site_uid, site_gid)
                            break
                        process_analysis(request_dir, local, job_id, site_uid, site_gid,
                                         render_uid, render_gid, runner=guarded_runner,
                                         jobs=jobs, review_path=review_path)
                        guard(request_dir)
                        break
                    completed = completed_result(local, job_id, review_path)
                    if completed is None:
                        atomic_json(request_dir, 'status.json', {
                            'id': job_id, 'status': 'rendering', 'updatedAt': stamp(utcnow())
                        }, site_uid, site_gid)
                        guard(request_dir)
                        runner(job_id)
                        guard(request_dir)
                        completed = completed_result(local, job_id, review_path)
                        if completed is None:
                            raise ValueError('Renderer did not publish a verified output')
                    atomic_json(request_dir, 'status.json', {
                        'id': job_id, 'status': 'completed', 'updatedAt': stamp(utcnow()),
                        'completedAt': completed['completedAt'], 'expiresAt': None,
                        'stage': 'completed', 'progress': 100
                    }, site_uid, site_gid)
                finally:
                    os.close(local)
                break
            except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError) as exc:
                if request_dir is not None and deletion_pending(request_dir):
                    atomic_json(request_dir, 'status.json', stopping(job_id), site_uid, site_gid)
                    delete_project(request_dir, jobs, job_id, jobs_path, site_uid, site_gid, review_path)
                    break
                errors.append(f'queue {job_id}: {exc}')
                if request_dir is not None:
                    atomic_json(request_dir, 'status.json', {
                        'id': job_id, 'status': 'failed', 'updatedAt': stamp(utcnow()),
                        'error': str(exc)[:500],
                    }, site_uid, site_gid)
                # Symlink/non-directory entries must not starve valid jobs.
                if request_dir is not None:
                    break  # At most one materialized/render attempt per tick.
            finally:
                if request_dir is not None:
                    os.close(request_dir)
    finally:
        if jobs is not None:
            os.close(jobs)
        os.close(queue_fd)
    return errors


def main():
    renderer = pwd.getpwnam('ubuntu')
    site = pwd.getpwnam(SITE_USER)
    errors = process_queue(render_uid=renderer.pw_uid, render_gid=renderer.pw_gid,
                           site_uid=site.pw_uid, site_gid=site.pw_gid)
    for error in errors:
        print(error, flush=True)
    return bool(errors)


if __name__ == '__main__':
    raise SystemExit(main())
