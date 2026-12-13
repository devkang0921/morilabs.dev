"""Immutable AI design revisions; privileged intake and unprivileged execution.

Only revision status is changed. PHP exclusively owns the project draft. A durable
submission receipt is written BEFORE the one paid attempt, so an ambiguous crash
cannot cause an automatic repeat. A saved validated result can always be recovered.
"""
import hashlib
import json
import os
import uuid

from ai_design import (DesignError, INVALID_CONTEXT, INVALID_RESULT, TOO_LARGE,
                       catalogs, encoded, generate, prepare, validate_result)
from body_edit import MAX_REVISIONS, REVISION
from candidate_captions import validate_overrides, snapshot_corrections
from project_lifecycle import (OWNER, PROJECT, DeletionPending as ProjectDeleted, check_execution_cancelled,
                               deletion_pending, exists, guard_local)
from review_handoff import child_dir, open_dir, regular

FIELDS = {'revision', 'candidateId', 'captionsRevision', 'candidateOverrides',
          'projectId', 'projectRevision'}
FAILED = 'AI 디자인을 완료하지 못했습니다. 기존 자막과 디자인은 그대로 유지됩니다.'
STALE = '선택 구간이나 자막·프로젝트 상태가 바뀌었습니다. AI 디자인을 다시 요청해 주세요.'
AMBIGUOUS = '이 AI 요청의 결과를 확인할 수 없어 자동 재호출하지 않았습니다. 필요하면 새 요청을 만들어 주세요.'
SAFE_ERRORS = {FAILED, STALE, AMBIGUOUS, INVALID_CONTEXT, INVALID_RESULT, TOO_LARGE,
               '검증된 배경 사진·음악 목록을 읽을 수 없습니다.',
               '사용할 수 있는 라이선스 검증 배경 사진이 없습니다.',
               '이 작업의 AI 디자인 요청 한도에 도달했습니다.'}


def safe_error(value):
    return value if isinstance(value, str) and value in SAFE_ERRORS else FAILED


def read_json(directory, name, maximum=2 * 1024 * 1024):
    descriptor = regular(directory, name, maximum)
    with os.fdopen(descriptor, 'rb') as stream:
        return json.load(stream)


def immutable(directory, name, value, uid, gid):
    """Atomic publish-if-absent, fsync, exact equality on replay. No mutable input."""
    temporary = '.design-' + uuid.uuid4().hex
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=directory)
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(encoded(value))
            stream.flush()
            os.fchown(stream.fileno(), uid, gid)
            os.fsync(stream.fileno())
        try:
            os.link(temporary, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        except FileExistsError:
            if read_json(directory, name) != value:
                raise DesignError(STALE) from None
        finally:
            os.unlink(temporary, dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass


def status(directory, revision, state, uid, gid, *, result=None, error=None):
    from queue_worker import atomic_json
    value = {'revision': revision, 'status': state}
    if state == 'completed':
        value['result'] = result
    elif error is not None:
        value['error'] = safe_error(error)
    atomic_json(directory, 'status.json', value, uid, gid)
    return value


def validate_request(value, revision, candidates):
    if (not isinstance(value, dict) or set(value) != FIELDS or value.get('revision') != revision or
            not isinstance(revision, str) or not REVISION.fullmatch(revision) or
            not isinstance(value.get('candidateId'), str) or value['candidateId'] not in ('1', '2', '3') or
            not isinstance(value.get('projectId'), str) or not PROJECT.fullmatch(value['projectId']) or
            any(type(value.get(key)) is not int or value[key] < 0
                for key in ('captionsRevision', 'projectRevision'))):
        raise DesignError(STALE)
    if (not isinstance(candidates, list) or len(candidates) != 3 or
            [row.get('id') for row in candidates if isinstance(row, dict)] != ['1', '2', '3']):
        raise DesignError(STALE)
    overrides = validate_overrides(value, candidates, [value['candidateId']])
    if overrides != value['candidateOverrides']:
        raise DesignError(STALE)
    return dict(value, candidateOverrides=overrides)


def current(request, local, value, candidates):
    """Owner/project/state + exact corrected-caption snapshot, never trust browser text."""
    if deletion_pending(request):
        raise ProjectDeleted('Project deletion requested')
    guard_local(local)
    if exists(request, 'selection.json') or exists(local, 'selection.snapshot.json'):
        raise DesignError(STALE)
    public = read_json(request, 'request.json')
    manifest = read_json(local, 'manifest.json')
    if (not isinstance(public, dict) or not isinstance(manifest, dict) or
            not isinstance(manifest.get('owner'), str) or not OWNER.fullmatch(manifest['owner']) or
            public.get('owner') != manifest['owner'] or
            public.get('projectId') != manifest.get('projectId') or
            manifest.get('projectId') != value['projectId'] or
            read_json(local, 'pipeline-state.json').get('status') != 'awaiting_selection'):
        raise DesignError(STALE)
    public_status = read_json(request, 'status.json')
    if public_status.get('status') != 'awaiting_selection':
        raise DesignError(STALE)
    snapshot_corrections(request, value, candidates)
    overrides = value['candidateOverrides']
    selected = next(row for row in candidates if row['id'] == value['candidateId'])
    corrected = next((row for row in overrides if row['id'] == selected['id']), None)
    expected = corrected['captionsRevision'] if corrected else selected.get('captionsRevision', 0)
    if value['captionsRevision'] != expected or overrides != value['candidateOverrides']:
        raise DesignError(STALE)
    return selected


def mkdir(parent, name, uid, gid):
    try:
        os.mkdir(name, 0o700, dir_fd=parent)
    except FileExistsError:
        pass
    descriptor = child_dir(parent, name)
    os.fchown(descriptor, uid, gid)
    os.fchmod(descriptor, 0o700)
    return descriptor


def pending(private, revision):
    try:
        value = read_json(private, 'status.json')
    except (OSError, ValueError):
        return True
    return (not isinstance(value, dict) or value.get('revision') != revision or
            value.get('status') not in ('completed', 'failed'))


def pending_designs(request):
    try:
        root = child_dir(request, 'ai-design')
    except (OSError, ValueError):
        return False
    try:
        for revision in sorted(name for name in os.listdir(root) if REVISION.fullmatch(name)):
            folder = None
            try:
                folder = child_dir(root, revision)
                if not exists(folder, 'request.json'):
                    continue
                try:
                    value = read_json(folder, 'status.json')
                except (OSError, ValueError):
                    return True
                if not isinstance(value, dict) or value.get('status') not in ('completed', 'failed'):
                    return True
            except (OSError, ValueError, AttributeError):
                continue
            finally:
                if folder is not None:
                    os.close(folder)
    finally:
        os.close(root)
    return False


def process_design(request, local, job_id, candidates, uid, gid, render_uid, render_gid, runner):
    """Malformed/symlink design files must never fail the existing candidate job."""
    try:
        return _process_design(request, local, job_id, candidates, uid, gid, render_uid, render_gid, runner)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        root = folder = None
        try:
            root = child_dir(request, 'ai-design')
            for revision in sorted(name for name in os.listdir(root) if REVISION.fullmatch(name)):
                try:
                    folder = child_dir(root, revision)
                    if exists(folder, 'request.json') and pending(folder, revision) and not deletion_pending(request):
                        status(folder, revision, 'failed', uid, gid, error=FAILED)
                        return True
                except (OSError, ValueError, TypeError, AttributeError):
                    continue
                finally:
                    if folder is not None:
                        os.close(folder)
                        folder = None
        except (OSError, ValueError):
            pass
        finally:
            if root is not None:
                os.close(root)
        return False


def _process_design(request, local, job_id, candidates, uid, gid, render_uid, render_gid, runner):
    """Service one revision per tick, independently from body preview."""
    try:
        public_root = child_dir(request, 'ai-design')
    except (OSError, ValueError):
        return False
    try:
        revisions = sorted(name for name in os.listdir(public_root) if REVISION.fullmatch(name))
        private_root = mkdir(local, 'ai-design', render_uid, render_gid)
        try:
            for index, revision in enumerate(revisions):
                try:
                    public = child_dir(public_root, revision)
                except (OSError, ValueError):
                    continue
                try:
                    # PHP publishes request.json last. Half-submitted directories are ignored.
                    if not exists(public, 'request.json'):
                        continue
                    private = mkdir(private_root, revision, render_uid, render_gid)
                    try:
                        if not pending(private, revision):
                            saved = read_json(private, 'status.json')
                            if saved['status'] == 'completed':
                                saved = {'revision': revision, 'status': 'completed', 'result': recovered(private)}
                            else:
                                saved = {'revision': revision, 'status': 'failed',
                                         'error': safe_error(saved.get('error'))}
                            try:
                                visible = read_json(public, 'status.json')
                            except (OSError, ValueError):
                                visible = None
                            if saved != visible and not deletion_pending(request):
                                from queue_worker import atomic_json
                                atomic_json(public, 'status.json', saved, uid, gid)
                                return True
                            continue
                        try:
                            if index >= MAX_REVISIONS:
                                raise DesignError('이 작업의 AI 디자인 요청 한도에 도달했습니다.')
                            value = validate_request(read_json(public, 'request.json'), revision, candidates)
                            current(request, local, value, candidates)
                            immutable(private, 'request.json', value, render_uid, render_gid)
                            # The renderer cannot traverse the private site queue. Pass only
                            # the validated exclusion IDs, never credentials or site paths.
                            from queue_worker import atomic_json
                            from music_catalog import excluded_ids
                            atomic_json(private, 'music-exclusions.json',
                                        {'version': 1, 'excluded': sorted(excluded_ids())},
                                        render_uid, render_gid)
                            # Reserve per-project backend spend cap only after local validation.
                            from source_analysis import reserve_design
                            reserve_design(local, value, render_uid, render_gid)
                            status(private, revision, 'queued', render_uid, render_gid)
                            status(public, revision, 'processing', uid, gid)
                            try:
                                runner(job_id, 'ai-design', lambda: None)
                            except Exception:
                                # Even a supervisor failure can follow a successfully saved result.
                                if not exists(private, 'result.json'):
                                    raise DesignError(AMBIGUOUS if exists(private, 'submission.json') else FAILED)
                            current(request, local, value, candidates)
                            execution = read_json(private, 'status.json')
                            if execution.get('status') == 'failed' and not exists(private, 'result.json'):
                                raise DesignError(execution.get('error', FAILED))
                            result = recovered(private)
                            status(private, revision, 'completed', render_uid, render_gid, result=result)
                            if not deletion_pending(request):
                                status(public, revision, 'completed', uid, gid, result=result)
                        except ProjectDeleted:
                            return True
                        except Exception as exc:
                            error = str(exc) if isinstance(exc, DesignError) else FAILED
                            status(private, revision, 'failed', render_uid, render_gid, error=error)
                            if not deletion_pending(request):
                                status(public, revision, 'failed', uid, gid, error=error)
                        return True
                    finally:
                        os.close(private)
                finally:
                    os.close(public)
        finally:
            os.close(private_root)
    finally:
        os.close(public_root)
    return False


def recovered(directory):
    value = read_json(directory, 'result.json')
    submission = read_json(directory, 'submission.json')
    inputs = read_json(directory, 'input.json')
    if (submission.get('requestSha256') != hashlib.sha256(encoded(read_json(directory, 'request.json'))).hexdigest() or
            submission.get('inputSha256') != hashlib.sha256(encoded(inputs)).hexdigest() or
            not isinstance(value, dict) or value.get('model') != submission.get('model')):
        raise DesignError(STALE)
    return validate_result({key: val for key, val in value.items() if key != 'model'},
                           inputs['catalog'], submission['model'])


def execute_design(job):
    """Called under the existing exclusive job lifecycle lock, with renderer identity."""
    # The fixed launcher validates this job beneath JOBS. Ancestors may be
    # searchable but not listable by ubuntu; the job itself must be no-follow.
    local = os.open(job, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        guard_local(local)
        if exists(local, 'selection.snapshot.json') or read_json(local, 'pipeline-state.json').get('status') != 'awaiting_selection':
            return
        parent = child_dir(local, 'ai-design')
        try:
            for revision in sorted(name for name in os.listdir(parent) if REVISION.fullmatch(name)):
                directory = child_dir(parent, revision)
                try:
                    if not exists(directory, 'request.json') or not pending(directory, revision):
                        continue
                    uid, gid = os.getuid(), os.getgid()
                    try:
                        candidates = read_json(local, 'candidates.json')
                        value = validate_request(read_json(directory, 'request.json'), revision, candidates)
                        manifest = read_json(local, 'manifest.json')
                        if manifest.get('projectId') != value['projectId']:
                            raise DesignError(STALE)
                        if exists(directory, 'result.json'):
                            result = recovered(directory)
                        elif exists(directory, 'submission.json'):
                            raise DesignError(AMBIGUOUS)
                        else:
                            selected = next(row for row in candidates if row['id'] == value['candidateId'])
                            from source_analysis import restore_cached_transcript
                            transcript = restore_cached_transcript(job, local)
                            snapshot = read_json(directory, 'music-exclusions.json')
                            if not isinstance(snapshot, dict):
                                raise DesignError(FAILED)
                            catalog = catalogs(exclusion_snapshot=snapshot)
                            body, model = prepare(transcript, selected, value['candidateOverrides'], catalog)
                            from ai_provider import require_configured
                            require_configured()
                            inputs = {'catalog': catalog, 'payload': json.loads(body)}
                            immutable(directory, 'input.json', inputs, uid, gid)
                            receipt = {'revision': revision, 'model': model,
                                       'requestSha256': hashlib.sha256(encoded(value)).hexdigest(),
                                       'inputSha256': hashlib.sha256(encoded(inputs)).hexdigest()}
                            check_execution_cancelled()
                            immutable(directory, 'submission.json', receipt, uid, gid)
                            status(directory, revision, 'processing', uid, gid)
                            token = hashlib.sha256((job.name + ':' + revision + ':design-v1').encode()).hexdigest()
                            result = generate(body, catalog, model, token,
                                              audit=lambda evidence: immutable(
                                                  directory, 'grounding.private.json', evidence, uid, gid),
                                              response_audit=lambda response: immutable(
                                                  directory, 'response.private.json', response, uid, gid))
                            # Save paid result before cancellation/status; a restart never re-calls.
                            immutable(directory, 'result.json', result, uid, gid)
                        check_execution_cancelled()
                        status(directory, revision, 'completed', uid, gid, result=result)
                    except ProjectDeleted:
                        return
                    except Exception as exc:
                        status(directory, revision, 'failed', uid, gid,
                               error=str(exc) if isinstance(exc, DesignError) else FAILED)
                    return
                finally:
                    os.close(directory)
        finally:
            os.close(parent)
    finally:
        os.close(local)
