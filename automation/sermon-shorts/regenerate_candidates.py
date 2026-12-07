"""Cache-only STEP02 maintenance under the same bounded queue/render locks."""
import fcntl
import os
import re
import stat

from pipeline_queue import run_pipeline, copy_candidate
from queue_worker import QUEUE, read_json, atomic_json
from review_handoff import ID, JOBS, child_dir, open_dir, stamp, utcnow


def regenerate(job_id, queue=QUEUE, jobs=JOBS, runner=run_pipeline):
    if not isinstance(job_id, str) or not ID.fullmatch(job_id):
        raise ValueError('Invalid candidate job ID')
    queue_fd = open_dir(queue)
    jobs_fd = request = local = drafts = owner_draft = None
    try:
        fcntl.flock(queue_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        jobs_fd = open_dir(jobs)
        request = child_dir(queue_fd, job_id)
        local = child_dir(jobs_fd, job_id)
        # Match shorts_draft_lock: owner is the opaque PHP identity digest,
        # never recomputed here and never accepted as a command-line path.
        owner_id = read_json(request, 'request.json').get('owner')
        if not isinstance(owner_id, str) or not re.fullmatch(r'[0-9a-f]{64}', owner_id):
            raise ValueError('A valid private request owner is required for draft locking')
        drafts = child_dir(queue_fd, '.drafts')
        owner_draft = child_dir(drafts, owner_id)
        lock = os.open('.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                       0o600, dir_fd=owner_draft)
        try:
            if not stat.S_ISREG(os.fstat(lock).st_mode):
                raise ValueError('Invalid owner draft lock')
            owner = os.fstat(request)
            os.fchown(lock, owner.st_uid, owner.st_gid)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for folder, filename in ((request, 'selection.json'), (local, 'selection.snapshot.json')):
                try:
                    read_json(folder, filename)
                except FileNotFoundError:
                    pass
                else:
                    raise ValueError('Cannot regenerate a candidate job after final selection')
            manifest = read_json(local, 'manifest.json')
            if manifest.get('phase') != 'analyze':
                raise ValueError('Only AI candidate jobs can be regenerated')
            runner(job_id, 'regenerate', lambda: None)
            candidates = read_json(local, 'candidates.json')
            if (not isinstance(candidates, list) or [row.get('id') for row in candidates] != ['1', '2', '3'] or
                    any(row.get('previewVersion') != 2 for row in candidates)):
                raise ValueError('Regeneration did not publish v2 candidates')
            for candidate in candidates:
                filename = 'preview-' + candidate['id'] + '.mp4'
                if candidate.get('previewFile') != filename:
                    raise ValueError('Invalid regenerated preview filename')
                copy_candidate(local, request, filename, owner.st_uid, owner.st_gid)
            atomic_json(request, 'status.json', {
                'id': job_id, 'status': 'awaiting_selection', 'stage': 'candidates_ready',
                'progress': 100, 'updatedAt': stamp(utcnow()), 'candidates': candidates,
            }, owner.st_uid, owner.st_gid)
            return {'id': job_id, 'previewVersion': 2, 'candidates': len(candidates)}
        finally:
            os.close(lock)
    finally:
        for fd in (owner_draft, drafts, local, request, jobs_fd, queue_fd):
            if fd is not None:
                os.close(fd)
