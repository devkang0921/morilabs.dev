"""Explicit paid ending-only maintenance under queue + shared PHP draft locks."""
import fcntl
import os
import re
import stat

from ending_suggestions import validate_suggestions
from pipeline_queue import run_pipeline
from queue_worker import QUEUE, read_json, atomic_json
from review_handoff import ID, JOBS, child_dir, open_dir, stamp, utcnow


def enrich(job_id, queue=QUEUE, jobs=JOBS, runner=run_pipeline):
    if not isinstance(job_id, str) or not ID.fullmatch(job_id):
        raise ValueError('Invalid candidate job ID')
    queue_fd = open_dir(queue)
    jobs_fd = request = local = drafts = owner_draft = lock = None
    try:
        fcntl.flock(queue_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        jobs_fd = open_dir(jobs)
        request = child_dir(queue_fd, job_id)
        local = child_dir(jobs_fd, job_id)
        owner_id = read_json(request, 'request.json').get('owner')
        if not isinstance(owner_id, str) or not re.fullmatch(r'[0-9a-f]{64}', owner_id):
            raise ValueError('A valid private request owner is required for draft locking')
        drafts = child_dir(queue_fd, '.drafts')
        owner_draft = child_dir(drafts, owner_id)
        lock = os.open('.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                       0o600, dir_fd=owner_draft)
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
                raise ValueError('Cannot enrich a candidate job after final selection')
        status = read_json(request, 'status.json')
        if status.get('status') != 'awaiting_selection':
            raise ValueError('Only candidates awaiting selection can be enriched')
        if read_json(local, 'manifest.json').get('phase') != 'analyze':
            raise ValueError('Only AI candidate jobs can be enriched')
        before = read_json(local, 'candidates.json')
        runner(job_id, 'enrich-endings', lambda: None)
        candidates = read_json(local, 'candidates.json')
        if (not isinstance(candidates, list) or len(candidates) != 3 or
                any(not isinstance(row, dict) for row in candidates) or
                [row.get('id') for row in candidates] != ['1', '2', '3']):
            raise ValueError('Enrichment did not preserve three candidates')
        optional = {'endingSuggestions', 'endingSuggestionsState', 'endingSuggestionsRetryable'}
        unchanged = lambda rows: [{k: v for k, v in row.items() if k not in optional} for row in rows]
        if unchanged(before) != unchanged(candidates):
            raise ValueError('Enrichment changed existing candidate metadata')
        ready = 0
        for row in candidates:
            if 'endingSuggestions' in row:
                validate_suggestions(row['endingSuggestions'])
                if row.get('endingSuggestionsState') != 'ready' or row.get('endingSuggestionsRetryable') is not False:
                    raise ValueError('Invalid ending readiness metadata')
                ready += 1
            elif row.get('endingSuggestionsState') != 'missing' or row.get('endingSuggestionsRetryable') is not True:
                raise ValueError('Invalid missing ending metadata')
        status.update(candidates=candidates, updatedAt=stamp(utcnow()))
        atomic_json(request, 'status.json', status, owner.st_uid, owner.st_gid)
        return {'id': job_id, 'candidates': len(candidates), 'endingSuggestionsReady': ready,
                'retryable': ready != len(candidates)}
    finally:
        for fd in (lock, owner_draft, drafts, local, request, jobs_fd, queue_fd):
            if fd is not None:
                os.close(fd)
