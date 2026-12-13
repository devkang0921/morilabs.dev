"""Offline, single-ID maintenance. Never call the pipeline, network or providers."""
from contextlib import ExitStack
import argparse
import fcntl
import os
import pwd

from automation_edits import opened, publish_completed, record_for
from automation_pipeline import SHARED_OWNER
from automation_worker import Store
from project_lifecycle import exists, guard, guard_local
from queue_worker import QUEUE, atomic_json, read_json
from review_handoff import JOBS, child_dir, open_dir, regular
from source_analysis import validate_ready, transcript_valid


def selection(store, job_id, jobs=JOBS, manual=QUEUE, *, authorize=False):
    ledger, row, ids = record_for(store.fd, job_id, 'failed')
    source_id = ids['sourceJobId']
    receipt = {'jobId': job_id, 'analysisBatch': 1}
    with ExitStack() as stack:
        def directory(parent, name):
            return stack.enter_context(opened(child_dir(parent, name)))
        queue = directory(store.fd, 'queue')
        private = stack.enter_context(opened(open_dir(jobs)))
        lock = stack.enter_context(opened(open_dir(manual)))
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        public, local = directory(queue, job_id), directory(private, job_id)
        download, source = directory(queue, source_id), directory(private, source_id)
        for folder, cache, identity, status, phase in (
                (public, local, job_id, 'failed', 'analysis'),
                (download, source, source_id, 'source_ready', 'download')):
            guard(folder)
            fcntl.flock(cache, fcntl.LOCK_EX | fcntl.LOCK_NB)
            guard_local(cache)
            request = read_json(folder, 'request.json')
            manifest = read_json(cache, 'manifest.json')
            if (request['id'] != identity or request['sourceVideoId'] != row['sourceVideoId'] or
                    any(data.get('owner') != SHARED_OWNER or data.get('projectId') != ids['projectId'] or
                        data.get('requestPhase') != phase or (phase == 'analysis' and
                        (data.get('sourceJobId') != source_id or data.get('analysisBatch') != 1))
                        for data in (request, manifest))):
                raise ValueError('Invalid automation owner or job')
            for location, name in ((folder, 'status.json'), (cache, 'pipeline-state.json')):
                state = read_json(location, name)
                if state.get('id') != identity or state.get('status') != status:
                    raise ValueError('Unexpected state')
        if (read_json(local, 'selection.submission.json') != receipt or row.get('videoReceipt') or
                exists(public, 'selection.json') or any(exists(local, n) for n in (
                    'chosen.json', 'candidates.json', 'selection.snapshot.json', 'selection.resubmission.json'))):
            raise ValueError('Not an ambiguous first submission')
        info = validate_ready(source, manifest, source_id)
        transcript = transcript_valid(read_json(source, 'transcript.source.json', 32 * 1024 ** 2),
                                      info['durationSeconds'])
        if transcript != read_json(local, 'transcript.source.json', 32 * 1024 ** 2):
            raise ValueError('Transcript mismatch')
        with opened(regular(local, 'source', 2 * 1024 ** 3)) as video:
            size = os.fstat(video).st_size
        if os.stat('source', dir_fd=source, follow_symlinks=False).st_size != size:
            raise ValueError('Source mismatch')
        if authorize:
            if any(other is not row and other.get('status') == 'running' for other in ledger['records'].values()):
                raise ValueError('Another automation is running')
            if exists(local, 'selection.resume.json'):
                if read_json(local, 'selection.resume.json') != receipt:
                    raise ValueError('Resume conflict')
            else:
                atomic_json(local, 'selection.resume.json', receipt, os.getuid(), os.fstat(local).st_gid,
                            replace=False)
                with opened(regular(local, 'selection.resume.json', 1024)) as marker:
                    os.fchmod(marker, 0o640)
            atomic_json(public, 'status.json', {'id': job_id, 'status': 'analyzing'}, store.uid, store.gid)
            row.update(status='running', stage='analysis')
            row.pop('error', None)
            store.save('ledger.json', ledger)
        return {'sourceBytes': size, 'cachedSegments': len(transcript), 'submission': 'ambiguous',
                'authorized': authorize}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=('export', 'diagnose', 'resume-selection-once'))
    parser.add_argument('job_id')
    parser.add_argument('--accept-possible-second-charge', action='store_true')
    args = parser.parse_args()
    authorize = args.command == 'resume-selection-once'
    if os.geteuid() or authorize != args.accept_possible_second_charge:
        parser.error('Requires root; only resume-selection-once requires --accept-possible-second-charge')
    site = pwd.getpwnam('xn--9d0b27ilqohhkr7l')
    store = Store(uid=site.pw_uid, gid=site.pw_gid)
    try:
        with store.lock('.worker.lock', nonblocking=True):
            if args.command == 'export':
                publish_completed(store.root, QUEUE, args.job_id, store.gid)
                print('exported', args.job_id)
            else:
                print(selection(store, args.job_id, authorize=authorize))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise SystemExit('Refused: busy, missing or inconsistent automation record/cache') from None
    finally:
        store.close()
