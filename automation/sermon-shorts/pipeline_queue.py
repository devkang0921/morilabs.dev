"""Privileged bridge for AI jobs. All executable paths fixed; fd-based publication."""
import json
import os
from pathlib import Path
import subprocess
import time
import uuid

from candidate_pipeline import validate_selection
from body_preview import process_preview, validate_final_revision
from candidate_captions import snapshot_corrections
from ai_provider import configured
from music_catalog import (catalog, UNAVAILABLE_REASON, normalize_music_start,
                           normalize_music_volume)
from review_handoff import ID, JOBS, child_dir, regular, stamp, utcnow

CONFIG = '/etc/sermon-shorts/ai.env'
TOOLS = '/usr/local/lib/sermon-shorts-review'


def capabilities(queue, uid, gid):
    from queue_worker import atomic_json
    from youtube_oauth import configured as youtube_configured
    from music_generation import configured as music_generation_configured
    atomic_json(queue, 'capabilities.json', {'aiConfigured': configured(),
                'youtubeUploadConfigured': youtube_configured(), 'music': catalog(),
                'telegramReviewConfigured': Path('/etc/sermon-shorts/telegram-review.enabled').is_file(),
                'musicMaintenanceConfigured': Path('/etc/sermon-shorts/music-maintenance.enabled').is_file(),
                'musicDeleteConfigured': Path('/etc/sermon-shorts/music-maintenance.enabled').is_file(),
                'musicGenerationConfigured': (Path('/etc/sermon-shorts/music-maintenance.enabled').is_file()
                                              and music_generation_configured()),
                'musicUnavailableReason': UNAVAILABLE_REASON if len(catalog()) == 1 else None}, uid, gid)


def run_pipeline(job_id, mode, update):
    if not ID.fullmatch(job_id) or mode not in ('analyze', 'regenerate', 'enrich-endings', 'preview', 'final',
                                              'ai-design', 'download', 'analysis'):
        raise ValueError('Invalid pipeline invocation')
    runtime = 240 if mode == 'ai-design' else 10800
    supervisor_timeout = runtime + 100
    command = ['/usr/bin/systemd-run', '--unit=sermon-shorts-admin-render', '--wait', '--collect',
               '--uid=ubuntu', '--gid=ubuntu', '--setenv=HOME=/home/ubuntu',
               '-p', 'EnvironmentFile=-' + CONFIG, '-p', 'CPUQuota=200%',
               '-p', 'CPUQuotaPeriodSec=100ms', '-p', 'CPUWeight=10', '-p', 'MemoryMax=3G',
               '-p', 'MemorySwapMax=0', '-p', 'TasksMax=64', '-p', 'Nice=15', '-p', 'IOWeight=10',
               '-p', f'RuntimeMaxSec={runtime}', '-p', 'UMask=0077', '-p', 'NoNewPrivileges=yes',
               '-p', 'PrivateTmp=yes', '/usr/bin/python3', '-I', TOOLS + '/pipeline_entry.py',
               job_id, mode]
    began = time.monotonic()
    with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
        while process.poll() is None:
            update()
            if time.monotonic() - began > supervisor_timeout:
                process.kill()
                # RuntimeMaxSec terminates the actual unit even if supervisor dies.
                raise subprocess.TimeoutExpired(command, supervisor_timeout)
            time.sleep(1)
        update()
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, command)


def youtube_upload_state(selection):
    """Rendering succeeds independently from the opt-in private upload worker."""
    from youtube_upload import state
    return state(selection)


def copy_candidate(local, request, filename, uid, gid, *, target=None):
    from queue_worker import MAX_SOURCE, copy_source
    source = regular(local, filename, MAX_SOURCE)
    temporary = '.candidate-' + uuid.uuid4().hex
    try:
        output = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=request)
        with os.fdopen(output, 'wb') as stream:
            copy_source(source, stream)
            os.fchown(stream.fileno(), uid, gid)
        os.rename(temporary, target or filename, src_dir_fd=request, dst_dir_fd=request)
        os.fsync(request)
    finally:
        os.close(source)
        try:
            os.unlink(temporary, dir_fd=request)
        except FileNotFoundError:
            pass


def selected_job_id(parent_id, candidate_id):
    import hashlib
    return hashlib.sha256(('selected-short-v1:' + parent_id + ':' + candidate_id).encode()).hexdigest()[:32]


def process_selected(request, local, jobs, job_id, candidates, snapshot, uid, gid,
                     render_uid, render_gid, runner, review_path):
    """Sequential child jobs; the durable receipt survives handoff and retention."""
    from queue_worker import atomic_json, completed_result, read_json
    identities = snapshot['candidateIds']
    try:
        results = read_json(local, 'selected.results.json')
    except FileNotFoundError:
        results = []
    if (not isinstance(results, list) or len(results) > len(identities) or
            any(not isinstance(result, dict) or result.get('candidateId') != identities[index] or
                result.get('id') != selected_job_id(job_id, identities[index])
                for index, result in enumerate(results))):
        raise ValueError('Invalid selected output receipts')

    def publish(status, stage, value, current=None, error=None):
        state = {'id': job_id, 'updatedAt': stamp(utcnow()), 'status': status,
                 'stage': stage, 'progress': value, 'candidates': candidates,
                 'selection': snapshot, 'results': results, 'completedCount': len(results),
                 'totalCount': len(identities), 'currentCandidateId': current}
        if error:
            state['error'] = error
        if status == 'completed':
            state.update(completedAt=max(result['completedAt'] for result in results), expiresAt=None,
                         youtubeUpload=youtube_upload_state(snapshot))
        from project_lifecycle import deletion_pending, stopping
        if deletion_pending(request):
            state = stopping(job_id)
        atomic_json(request, 'status.json', state, uid, gid)

    for identity in identities[len(results):]:
        from project_lifecycle import guard
        guard(request)
        child_id = selected_job_id(job_id, identity)
        try:
            os.mkdir(child_id, 0o700, dir_fd=jobs)
        except FileExistsError:
            pass
        child = child_dir(jobs, child_id)
        try:
            os.fchown(child, render_uid, render_gid)
            manifest = read_json(local, 'manifest.json')
            manifest['parentId'] = job_id
            manifest['candidateId'] = identity
            selection = {key: value for key, value in snapshot.items() if key != 'candidateIds'}
            selection['candidateId'] = identity
            if 'candidateOverrides' in selection:
                selection['candidateOverrides'] = [row for row in selection['candidateOverrides']
                                                   if row['id'] == identity]
            for filename, record in (('manifest.json', manifest), ('candidates.json', candidates),
                                     ('selection.snapshot.json', selection)):
                try:
                    existing = read_json(child, filename)
                    if filename in ('manifest.json', 'selection.snapshot.json'):
                        existing = dict(existing, musicStartSeconds=normalize_music_start(existing),
                                        musicVolume=normalize_music_volume(existing))
                        record = dict(record, musicStartSeconds=normalize_music_start(record),
                                      musicVolume=normalize_music_volume(record))
                    if existing != record:
                        raise ValueError('Conflicting selected child snapshot')
                except FileNotFoundError:
                    atomic_json(child, filename, record, render_uid, render_gid, replace=False)
            os.fsync(jobs)

            def update():
                try:
                    state = read_json(child, 'pipeline-state.json')
                except FileNotFoundError:
                    state = {}
                value = state.get('progress', 0)
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    value = 0
                value = max(0, min(100, value))
                publish('rendering', state.get('stage', 'rendering_final'),
                        (len(results) * 100 + value) / len(identities), identity)

            publish('rendering', 'rendering_final', len(results) * 100 / len(identities), identity)
            completion = completed_result(child, child_id, review_path)
            if completion is None:
                runner(child_id, 'final', update)
                completion = completed_result(child, child_id, review_path)
                if completion is None:
                    raise ValueError('Selected renderer did not publish a verified output')
            results.append({'candidateId': identity, 'id': child_id, 'sourceJobId': job_id,
                            'completedAt': completion['completedAt'], 'expiresAt': None,
                            'musicId': completion.get('musicId', selection['musicId']),
                            'musicStartSeconds': normalize_music_start(completion),
                            'musicVolume': normalize_music_volume(completion),
                            'musicAttribution': completion.get('musicAttribution', '')})
            atomic_json(local, 'selected.results.json', results, render_uid, render_gid)
        except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
            publish('failed', 'failed', len(results) * 100 / len(identities), identity, str(exc)[:500])
            return
        finally:
            os.close(child)
    publish('completed', 'completed', 100)


def process_analysis(request, local, job_id, uid, gid, render_uid, render_gid, runner=None,
                     jobs=None, review_path=None):
    from queue_worker import atomic_json, read_json
    runner = runner or run_pipeline
    def publish(state):
        from project_lifecycle import deletion_pending, stopping
        state = (stopping(job_id) if deletion_pending(request) else
                 dict(state, id=job_id, updatedAt=stamp(utcnow())))
        atomic_json(request, 'status.json', state, uid, gid)
    def update():
        try:
            state = read_json(local, 'pipeline-state.json')
            if not isinstance(state, dict) or state.get('id') != job_id:
                raise ValueError('Invalid pipeline state')
            # Never expose a ready state before all private preview copies exist.
            if state.get('status') not in ('awaiting_selection', 'completed'):
                publish(state)
        except FileNotFoundError:
            pass
    try:
        manifest = read_json(local, 'manifest.json')
    except FileNotFoundError:
        manifest = {}  # Preserve replay of legacy candidate fixtures/jobs.
    request_phase = manifest.get('requestPhase')
    if request_phase == 'download':
        try:
            state = read_json(local, 'pipeline-state.json')
        except FileNotFoundError:
            state = {}
        if state.get('status') != 'source_ready':
            publish({'status': 'downloading', 'stage': 'downloading_source', 'progress': None})
            runner(job_id, 'download', update)
            state = read_json(local, 'pipeline-state.json')
        if state.get('status') != 'source_ready':
            raise ValueError('Download worker did not verify source readiness')
        publish(state)
        return
    try:
        candidates = read_json(local, 'candidates.json')
    except FileNotFoundError:
        publish({'status': 'analyzing', 'stage': 'starting_analysis', 'progress': None})
        if request_phase == 'analysis':
            from source_analysis import reserve
            reserve(local, 'analysis', str(manifest['analysisBatch']),
                    {'jobId': job_id, 'sourceJobId': manifest['sourceJobId'],
                     'analysisBatch': manifest['analysisBatch']}, render_uid, render_gid)
        try:
            runner(job_id, 'analysis' if request_phase == 'analysis' else 'analyze', update)
        except subprocess.SubprocessError:
            update()
            try:
                failed = read_json(local, 'pipeline-state.json')
                if failed.get('status') == 'failed':
                    return
            except FileNotFoundError:
                pass
            raise ValueError('Analysis worker failed; check server dependencies and provider configuration') from None
        candidates = read_json(local, 'candidates.json')
    if (not isinstance(candidates, list) or len(candidates) != 3 or
            [c.get('id') for c in candidates] != ['1', '2', '3']):
        raise ValueError('Invalid persisted candidate set')
    try:
        selected_snapshot = read_json(local, 'selection.snapshot.json')
    except FileNotFoundError:
        selected_snapshot = None
    try:
        published = read_json(request, 'status.json').get('candidates', [])
    except FileNotFoundError:
        published = []
    for candidate in candidates:
        if selected_snapshot is not None:
            continue
        expected = 'preview-' + candidate['id'] + '.mp4'
        if candidate.get('previewFile') != expected:
            raise ValueError('Invalid candidate filename')
        previous = next((row for row in published if row.get('id') == candidate['id']), {})
        if candidate.get('previewVersion', 0) != previous.get('previewVersion', 0):
            copy_candidate(local, request, expected, uid, gid)
        else:
            try:
                fd = regular(request, expected, 2 * 1024 ** 3)
                os.close(fd)
            except FileNotFoundError:
                copy_candidate(local, request, expected, uid, gid)
    try:
        snapshot = read_json(local, 'selection.snapshot.json')
    except FileNotFoundError:
        try:
            selection = read_json(request, 'selection.json')
        except FileNotFoundError:
            publish({'status': 'awaiting_selection', 'stage': 'candidates_ready',
                     'progress': 100, 'candidates': candidates})
            from ai_design_queue import process_design
            handled = process_design(request, local, job_id, candidates, uid, gid,
                                     render_uid, render_gid, runner)
            if not handled:
                process_preview(request, local, job_id, candidates, uid, gid,
                                render_uid, render_gid, runner)
            return
        snapshot = validate_selection(selection, candidates)
        if request_phase == 'analysis' and len(snapshot.get('candidateIds', [snapshot.get('candidateId')])) != 1:
            raise ValueError('An analysis round selects exactly one candidate')
        snapshot_corrections(request, snapshot, candidates)
        validate_final_revision(local, snapshot)
        atomic_json(local, 'selection.snapshot.json', snapshot, render_uid, render_gid, replace=False)
        # Only newly created immutable selections enter this upload integration.
        from youtube_upload import enroll
        enroll(local, snapshot)
    snapshot = validate_selection(snapshot, candidates)
    if 'candidateIds' in snapshot:
        process_selected(request, local, jobs, job_id, candidates, snapshot, uid, gid,
                         render_uid, render_gid, runner, review_path)
        return
    # The first durable snapshot wins. Later PHP changes cannot affect retries.
    try:
        completion = read_json(local, 'preview.completion.json')
        output = regular(local, 'preview.mp4', 2 * 1024 ** 3)
        os.close(output)
    except FileNotFoundError:
        publish({'status': 'rendering', 'stage': 'rendering_final', 'progress': 0,
                 'candidates': candidates})
        try:
            runner(job_id, 'final', update)
        except subprocess.SubprocessError:
            update()
            failed = read_json(local, 'pipeline-state.json')
            if failed.get('status') == 'failed':
                return
            raise ValueError('Final renderer failed') from None
        completion = read_json(local, 'preview.completion.json')
        output = regular(local, 'preview.mp4', 2 * 1024 ** 3)
        os.close(output)
    from project_lifecycle import guard
    guard(request)
    copy_candidate(local, request, 'preview.mp4', uid, gid, target='final-preview.mp4')
    guard(request)
    publish({'status': 'completed', 'stage': 'completed', 'progress': 100,
             'completedAt': completion['completedAt'], 'expiresAt': None,
             'candidates': candidates, 'selection': snapshot,
             'finalPreviewFile': 'final-preview.mp4',
             'youtubeUpload': youtube_upload_state(snapshot),
             'musicId': completion.get('musicId', snapshot['musicId']),
             'musicStartSeconds': normalize_music_start(completion),
             'musicVolume': normalize_music_volume(completion),
             'musicAttribution': completion.get('musicAttribution', '')})
