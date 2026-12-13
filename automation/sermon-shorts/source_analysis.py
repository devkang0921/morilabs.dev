"""Download-only readiness and immutable, explicitly requested analysis rounds.

PHP owns the project acceptance/history ledger (five analysis + five design
attempts). The private ledger below is defense in depth: restarts and reuse of a
batch/revision never buy another attempt. Nothing here writes a project draft.
"""
import fcntl
import hashlib
import math
import os

from ai_design_queue import immutable, mkdir, read_json
from project_lifecycle import (OWNER, PROJECT, check_execution_cancelled, exists,
                               guard_local)
from review_handoff import ID, child_dir, open_dir, regular

MAX_ATTEMPTS = 5
SAFE_FAILURE = '원본 준비 또는 AI 분석을 완료하지 못했습니다. 기존 후보와 자막은 유지됩니다.'


def reserve(local, kind, identity, value, uid, gid):
    """Durable per-owner/project mirror, serialized across jobs and worker restarts."""
    manifest = read_json(local, 'manifest.json')
    if (not isinstance(manifest.get('owner'), str) or not OWNER.fullmatch(manifest['owner']) or
            not isinstance(manifest.get('projectId'), str) or not PROJECT.fullmatch(manifest['projectId'])):
        raise ValueError('Missing project ownership')
    key = hashlib.sha256((manifest['owner'] + ':' + manifest['projectId']).encode()).hexdigest()
    jobs = os.open('..', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=local)
    ledger = project = None
    try:
        ledger = mkdir(jobs, '.ai-attempts', uid, gid)
        project = mkdir(ledger, key, uid, gid)
        fcntl.flock(project, fcntl.LOCK_EX)
        name = kind + '-' + identity + '.json'
        if exists(project, name):
            if read_json(project, name) != value:
                raise ValueError('AI attempt identity already reserved')
            return
        previous = [name for name in os.listdir(project) if name.startswith(kind + '-') and name.endswith('.json')]
        if len(previous) >= MAX_ATTEMPTS:
            raise ValueError('Project AI attempt limit reached')
        immutable(project, name, value, uid, gid)
    finally:
        if project is not None:
            os.close(project)
        if ledger is not None:
            os.close(ledger)
        os.close(jobs)


def reserve_design(local, request, uid, gid):
    state = read_json(local, 'pipeline-state.json')
    from ai_design import encoded
    reserve(local, 'design', request['revision'],
            {'jobId': state['id'], 'revision': request['revision'],
             'requestSha256': hashlib.sha256(encoded(request)).hexdigest()}, uid, gid)


def validate_phase(record, job_id):
    phase = record.get('requestPhase')
    if phase not in ('download', 'analysis') or record.get('phase') != 'analyze':
        raise ValueError('Invalid source/analysis request phase')
    if (not isinstance(record.get('owner'), str) or not OWNER.fullmatch(record['owner']) or
            not isinstance(record.get('projectId'), str) or not PROJECT.fullmatch(record['projectId']) or
            'cloneFromJobId' in record):
        raise ValueError('Source/analysis request requires project ownership')
    if phase == 'download':
        if 'sourceJobId' in record or 'analysisBatch' in record:
            raise ValueError('Download cannot spend an analysis attempt')
    elif (not isinstance(record.get('sourceJobId'), str) or not ID.fullmatch(record['sourceJobId']) or
          record['sourceJobId'] == job_id or type(record.get('analysisBatch')) is not int or
          not 1 <= record['analysisBatch'] <= MAX_ATTEMPTS):
        raise ValueError('Invalid immutable analysis round')
    result = {'requestPhase': phase}
    if phase == 'analysis':
        result.update(sourceJobId=record['sourceJobId'], analysisBatch=record['analysisBatch'])
        from review_handoff import AUTOMATION_ID
        if AUTOMATION_ID.fullmatch(job_id):
            result['automaticSpeed'] = record.get('speed', 1.2)
    return result


def guard_source_request(queue, request):
    from project_lifecycle import guard
    source = child_dir(queue, request['sourceJobId'])
    try:
        guard(source)
        original = read_json(source, 'request.json')
        state = read_json(source, 'status.json')
        if (original.get('id') != request['sourceJobId'] or
                original.get('owner') != request['owner'] or
                original.get('projectId') != request['projectId'] or
                state.get('status') not in ('source_ready', 'awaiting_selection', 'completed')):
            raise ValueError('Analysis source is not a verified owned project')
    finally:
        os.close(source)


def fingerprint(directory):
    descriptor = regular(directory, 'source', 2 * 1024 ** 3)
    digest = hashlib.sha256()
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    if info.st_size <= 0:
        raise ValueError('Empty source')
    return {'sourceSha256': digest.hexdigest(), 'sourceBytes': info.st_size}


def transcript_valid(value, duration):
    if not isinstance(value, list) or not value or len(value) > 50_000:
        raise ValueError('Missing cached source transcript')
    previous = 0
    for row in value:
        if (not isinstance(row, dict) or
                any(type(row.get(key)) not in (int, float) or not math.isfinite(row[key])
                    for key in ('start', 'end')) or
                not previous <= row['start'] < row['end'] <= duration + 0.01 or
                not isinstance(row.get('text'), str) or not row['text'].strip()):
            raise ValueError('Invalid cached source transcript')
        previous = row['start']
    return value


def ready(job, local, manifest, progress):
    from ai_provider import MAX_DURATION
    from render import probe
    from youtube_source import captions
    progress('inspecting_source', None)
    # Opening a fixed regular file first rejects a symlink before ffprobe sees it.
    identity = fingerprint(local)
    info = probe(job / 'source')
    duration = float(info['format']['duration'])
    if (not math.isfinite(duration) or not 108 <= duration <= MAX_DURATION or
            not any(row.get('codec_type') == 'audio' for row in info['streams'])):
        raise ValueError('Source duration/audio is not suitable for analysis')
    if job.name.startswith('a070feed') and (duration < 181 or not any(
            stream.get('codec_type') == 'video' and stream.get('width', 0) > stream.get('height', 0) > 0
            for stream in info['streams'])):
        raise ValueError('Automatic source must be a landscape sermon')
    value = dict(identity, id=job.name, durationSeconds=duration,
                 owner=manifest['owner'], projectId=manifest['projectId'])
    immutable(local, 'source.ready.json', value, os.getuid(), os.getgid())
    if not exists(local, 'transcript.source.json') and manifest.get('sourceType') == 'youtube':
        transcript = captions(job, duration)
        if transcript:
            immutable(local, 'transcript.source.json', transcript_valid(transcript, duration),
                      os.getuid(), os.getgid())
    return value


def validate_ready(local, manifest, identity):
    value = read_json(local, 'source.ready.json')
    if (value.get('id') != identity or value.get('owner') != manifest.get('owner') or
            value.get('projectId') != manifest.get('projectId') or
            type(value.get('durationSeconds')) not in (int, float) or
            not math.isfinite(value['durationSeconds']) or not 108 <= value['durationSeconds'] <= 14400 or
            any(value.get(key) != item for key, item in fingerprint(local).items())):
        raise ValueError('Source changed after verification')
    return value


def copy_cache(source, destination, name, maximum):
    """Independent immutable files keep prior rounds playable when sources change."""
    import uuid
    from queue_worker import copy_source
    incoming = regular(source, name, maximum)
    temporary = '.source-cache-' + uuid.uuid4().hex
    try:
        if exists(destination, name):
            existing = regular(destination, name, maximum)
            def digest(descriptor):
                result = hashlib.sha256()
                while block := os.read(descriptor, 1024 * 1024):
                    result.update(block)
                return result.digest()
            try:
                if digest(incoming) != digest(existing):
                    raise ValueError('Immutable source cache changed')
                return
            finally:
                os.close(existing)
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=destination)
        with os.fdopen(descriptor, 'wb') as stream:
            copy_source(incoming, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, name, src_dir_fd=destination, dst_dir_fd=destination, follow_symlinks=False)
        os.fsync(destination)
    finally:
        os.close(incoming)
        try:
            os.unlink(temporary, dir_fd=destination)
        except FileNotFoundError:
            pass


def previous_ranges(jobs, manifest, current):
    ranges = []
    for name in sorted(os.listdir(jobs)):
        if name == current or not ID.fullmatch(name):
            continue
        folder = None
        try:
            folder = child_dir(jobs, name)
            other = read_json(folder, 'manifest.json')
            if (other.get('owner') != manifest['owner'] or other.get('projectId') != manifest['projectId'] or
                    (name != manifest['sourceJobId'] and other.get('sourceJobId') != manifest['sourceJobId'])):
                continue
            for candidate in read_json(folder, 'candidates.json'):
                start, duration = candidate.get('startSeconds'), candidate.get('durationSeconds')
                if (type(start) in (int, float) and type(duration) in (int, float) and
                        math.isfinite(start) and math.isfinite(duration) and start >= 0 and 36 <= duration <= 120):
                    ranges.append({'startSeconds': start, 'durationSeconds': duration})
        except (OSError, ValueError, KeyError, TypeError):
            continue
        finally:
            if folder is not None:
                os.close(folder)
    return ranges[-15:]


def restore_cached_transcript(job, local, duration=None):
    """Reconstruct legacy chunk caches, never download or call an AI provider."""
    if exists(local, 'transcript.source.json'):
        return read_json(local, 'transcript.source.json', 32 * 1024 * 1024)
    from ai_provider import CHUNK_SECONDS, MAX_DURATION
    if duration is None:
        from render import probe
        fingerprint(local)
        duration = float(probe(job / 'source')['format']['duration'])
    if not math.isfinite(duration) or not 108 <= duration <= MAX_DURATION:
        raise ValueError('Invalid cached source duration')
    transcript = []
    for index in range(math.ceil(duration / CHUNK_SECONDS)):
        cached = read_json(local, f'transcript-{index:03d}.json')
        offset = index * CHUNK_SECONDS
        segments = transcript_valid(cached.get('segments'), CHUNK_SECONDS + 1)
        for row in segments:
            if row['start'] >= duration - offset:
                raise ValueError('Cached transcript exceeds source duration')
            transcript.append({'start': round(row['start'] + offset, 3),
                               'end': round(min(duration, row['end'] + offset), 3),
                               'text': row['text']})
    transcript = transcript_valid(transcript, duration)
    immutable(local, 'transcript.source.json', transcript, os.getuid(), os.getgid())
    return transcript


def analyze(job, local, manifest, progress):
    from ai_provider import choose, require_configured, save, transcribe
    from candidate_pipeline import render_candidates
    from ending_suggestions import suggest
    source_id = manifest['sourceJobId']
    receipt = {'jobId': job.name, 'analysisBatch': manifest['analysisBatch']}
    resume = False
    if not exists(local, 'chosen.json') and exists(local, 'selection.submission.json'):
        from review_handoff import TELEGRAM_JOB
        if (not TELEGRAM_JOB.fullmatch(job.name) or not exists(local, 'selection.resume.json') or
                exists(local, 'selection.resubmission.json') or
                read_json(local, 'selection.resume.json') != receipt or
                read_json(local, 'selection.submission.json') != receipt):
            raise ValueError('Previous selection submission is ambiguous; no automatic repeat')
        resume = True
    jobs = os.open('..', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=local)
    source = None
    try:
        source = child_dir(jobs, source_id)
        fcntl.flock(source, fcntl.LOCK_EX | fcntl.LOCK_NB)
        guard_local(source)
        origin = read_json(source, 'manifest.json')
        state = read_json(source, 'pipeline-state.json')
        if (origin.get('owner') != manifest['owner'] or origin.get('projectId') != manifest['projectId'] or
                state.get('status') not in ('source_ready', 'awaiting_selection', 'completed')):
            raise ValueError('Analysis requires a verified owned source')
        source_job = job.parent / source_id
        if not exists(source, 'source.ready.json'):
            # Legacy cached projects may opt into explicit reanalysis without migration/download.
            if origin.get('requestPhase') == 'download':
                raise ValueError('Download has not been verified complete')
            ready(source_job, source, origin, progress)
        source_info = validate_ready(source, origin, source_id)
        batch = manifest['analysisBatch']
        reserve(local, 'analysis', str(batch), {'jobId': job.name, 'sourceJobId': source_id,
                                               'analysisBatch': batch}, os.getuid(), os.getgid())
        duration = source_info['durationSeconds']
        if resume and not exists(source, 'transcript.source.json'):
            raise ValueError('Resume requires cached transcript')
        if not exists(source, 'analysis-first.json'):
            immutable(source, 'analysis-first.json', {'jobId': job.name, 'analysisBatch': batch},
                      os.getuid(), os.getgid())
        first = read_json(source, 'analysis-first.json')
        if not exists(source, 'transcript.source.json') and origin.get('requestPhase') != 'download':
            # Older completed analyses may only retain per-chunk ASR caches.
            # Reconstruct those without a new ASR/download; incomplete caches fail closed.
            restore_cached_transcript(source_job, source, duration)
        if not exists(source, 'transcript.source.json'):
            if first.get('jobId') != job.name or exists(source, 'asr.submission.json'):
                raise ValueError('Cached transcript unavailable; reanalysis never repeats ASR')
            require_configured()
            immutable(source, 'asr.submission.json', {'jobId': job.name, 'analysisBatch': batch},
                      os.getuid(), os.getgid())
            transcript = transcribe(source_job / 'source', source_job, duration, progress)
            immutable(source, 'transcript.source.json', transcript_valid(transcript, duration),
                      os.getuid(), os.getgid())
        transcript = transcript_valid(read_json(source, 'transcript.source.json', 32 * 1024 * 1024), duration)
        check_execution_cancelled()
        guard_local(source)
        copy_cache(source, local, 'source', 2 * 1024 ** 3)
        copy_cache(source, local, 'transcript.source.json', 32 * 1024 * 1024)
        if exists(source, 'caption-timing.json'):
            copy_cache(source, local, 'caption-timing.json', 32 * 1024 * 1024)
        if not exists(local, 'candidates.json'):
            from caption_correction import correct, cache_name, MAX_CACHE
            original = transcript
            transcript = correct(original, source_job, allow_generate=not resume, progress=progress)
            try:
                correction_cache = cache_name(original)
                if exists(source, correction_cache):
                    copy_cache(source, local, correction_cache, MAX_CACHE)
            except ValueError:
                pass  # Oversized/invalid optional correction retains original captions.
        prior = previous_ranges(jobs, manifest, job.name)
    finally:
        if source is not None:
            os.close(source)
        os.close(jobs)
    if not exists(local, 'chosen.json'):
        require_configured()
        check_execution_cancelled()
        name = 'selection.resubmission.json' if resume else 'selection.submission.json'
        fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=local)
        with os.fdopen(fd, 'w') as stream:
            import json
            json.dump(receipt, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(local)
    options = {'prior_ranges': prior}
    if 'automaticSpeed' in manifest:
        options['automatic_speed'] = manifest['automaticSpeed']
    chosen = choose(transcript, duration, job, progress, **options)
    # Ending AI remains explicit in STEP03; ASR correction above is internally cached.
    chosen = suggest(chosen, transcript, job, allow_generate=False)
    candidates = render_candidates(job, manifest, chosen, progress, transcript)
    save(job / 'pipeline-state.json', {'id': job.name, 'status': 'awaiting_selection',
         'stage': 'candidates_ready', 'progress': 100, 'candidates': candidates,
         'sourceJobId': source_id, 'analysisBatch': batch})


def execute_source(job, mode):
    from ai_provider import save
    from youtube_source import download
    # Fixed launcher/job lifecycle already validates the parent. Do not require
    # directory-list permission on searchable system ancestors such as /home.
    local = os.open(job, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        manifest = read_json(local, 'manifest.json')
        if manifest.get('requestPhase') != mode:
            raise ValueError('Request phase mismatch')
        validate_phase(dict(manifest, phase='analyze'), job.name)
        def progress(stage, value, extra=None):
            check_execution_cancelled()
            state = {'id': job.name, 'status': 'downloading' if mode == 'download' else 'analyzing',
                     'stage': stage, 'progress': value}
            state.update(extra or {})
            save(job / 'pipeline-state.json', state)
        try:
            guard_local(local)
            if mode == 'download':
                if exists(local, 'source.ready.json'):
                    source_info = validate_ready(local, manifest, job.name)
                else:
                    if manifest.get('sourceType') == 'youtube' and not exists(local, 'source'):
                        progress('downloading_source', None)
                        download(manifest.get('youtubeUrl'), job, progress=progress)
                    source_info = ready(job, local, manifest, progress)
                check_execution_cancelled()
                save(job / 'pipeline-state.json', {'id': job.name, 'status': 'source_ready',
                     'stage': 'source_ready', 'progress': 100, 'sourceJobId': job.name,
                     'durationSeconds': source_info['durationSeconds']})
            else:
                analyze(job, local, manifest, progress)
        except Exception as exc:
            error = SAFE_FAILURE
            detail = {}
            if exists(local, 'selection.submission.json') and not exists(local, 'chosen.json'):
                from ai_provider import ProviderError
                code = 'selection_submission_uncertain'
                if isinstance(exc, ProviderError):
                    code = ('selection_invalid' if str(exc) == 'AI returned unusable excerpts'
                            else 'selection_provider_failed')
                elif isinstance(exc, OSError):
                    code = 'selection_storage_failed'
                detail = {'errorCode': code, 'failedStage': 'selecting_excerpts'}
                error = 'AI 구간 선택 요청 후 결과가 저장되지 않았습니다. 중복 결제를 방지하기 위해 자동 재시도를 중단했습니다.'
            save(job / 'pipeline-state.json', {'id': job.name, 'status': 'failed',
                 'stage': 'failed', 'progress': None, 'error': error, **detail})
            raise ValueError(error) from None
    finally:
        os.close(local)
