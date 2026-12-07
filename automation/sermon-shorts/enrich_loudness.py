"""Explicit cache-only maintenance. No AI, download, preview or final rendering.

Default is a read-only inventory. --write measures cached media and updates only
optional loudness metadata. Busy/active/deleted jobs are refused, never cancelled.
"""
import argparse
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path

import music_catalog
from audio_loudness import atomic_json, measure_loudness, measured_music, source_sha256
from project_lifecycle import check_execution_cancelled, execute_locked


def read_json(path):
    path = Path(path)
    if not path.is_file() or path.is_symlink():
        raise ValueError(f'Expected regular cached JSON: {path}')
    return json.loads(path.read_text())


def enrich_job(job, *, write=False):
    job = Path(job)

    def action():
        state_path = job / 'pipeline-state.json'
        candidates_path = job / 'candidates.json'
        if (job / 'selection.snapshot.json').exists():
            raise ValueError('Selected/final jobs must not be enriched')
        state = read_json(state_path)
        if state.get('status') != 'awaiting_selection':
            raise ValueError('Only idle awaiting_selection jobs can be enriched')
        candidates = read_json(candidates_path)
        if not isinstance(candidates, list):
            raise ValueError('Invalid candidate cache')
        original = candidates_path.read_bytes()
        source = job / 'source'
        if not source.is_file() or source.is_symlink():
            raise ValueError('Cached source media missing; no download is permitted')
        result = {'job': job.name, 'candidates': len(candidates), 'written': write}
        if not write:
            return result
        enriched = []
        for row in candidates:
            check_execution_cancelled()
            updated = dict(row)
            updated.pop('speechLoudnessDb', None)
            value = measure_loudness(source, start=row['startSeconds'],
                                     duration=row['durationSeconds'], speed=1)
            if value is not None:
                updated['speechLoudnessDb'] = value
            enriched.append(updated)
        # Do not overwrite concurrent corrections or state transitions.
        if read_json(state_path) != state or candidates_path.read_bytes() != original:
            raise ValueError('Job changed during analysis; refusing publication')
        check_execution_cancelled()
        atomic_json(candidates_path, enriched)
        # Queue/public projection can read either copy. Preserve every other field.
        if isinstance(state.get('candidates'), list):
            state['candidates'] = enriched
            atomic_json(state_path, state)
        result['measured'] = sum('speechLoudnessDb' in row for row in enriched)
        return result

    return execute_locked(job, action)


def enrich_music(*, write=False):
    music_catalog._CACHE = None
    rows = music_catalog.tracks()
    report_path = music_catalog.ROOT / 'decode-report.json'
    report = read_json(report_path) if report_path.exists() else {}
    if not isinstance(report, dict) or not isinstance(report.get('verified', {}), dict):
        raise ValueError('Invalid native music report')
    result = {'tracks': len(rows), 'written': write, 'report': str(report_path)}
    if not write:
        return result
    verified = report.setdefault('verified', {})
    measured = 0
    for identity, row in rows.items():
        path = music_catalog.ROOT / row['file']
        value = measured_music(path)
        digest = source_sha256(path)
        if digest != row['sha256']:
            raise ValueError('Licensed asset changed during analysis')
        previous = verified.get(identity, {})
        native = (dict(previous) if isinstance(previous, dict)
                  and previous.get('fileSha256') == digest else {})
        native.update(fileSha256=digest)
        native.pop('loudnessDb', None)
        if value is not None:
            native['loudnessDb'] = value
            measured += 1
        verified[identity] = native
    atomic_json(report_path, report)
    music_catalog._CACHE = None
    result['measured'] = measured
    return result


def refresh_candidate_status(job, queue, *, write=False):
    """Caller holds the queue directory lock; patch metadata only in idle status."""
    path = Path(queue) / Path(job).name / 'status.json'
    record = read_json(path)
    request = path.parent
    if (record.get('status') != 'awaiting_selection'
            or any((request / name).exists() for name in
                   ('selection.json', 'delete-request.json', '.project-deleted.json'))):
        raise ValueError('Public job is active, selected or deleting; refusing update')
    original = path.read_bytes()
    measured = read_json(Path(job) / 'candidates.json')
    by_id = {row['id']: row for row in measured}
    candidates = record.get('candidates')
    if not isinstance(candidates, list) or len(candidates) != len(measured):
        raise ValueError('Public candidate cache differs')
    for row in candidates:
        native = by_id.get(row['id'], {})
        if any(row.get(key) != native.get(key) for key in ('startSeconds', 'durationSeconds')):
            raise ValueError('Public candidate interval differs')
        row.pop('speechLoudnessDb', None)
        if 'speechLoudnessDb' in native:
            row['speechLoudnessDb'] = native['speechLoudnessDb']
    if write:
        if path.read_bytes() != original or (request / 'selection.json').exists():
            raise ValueError('Public job changed; refusing publication')
        atomic_json(path, record)


def refresh_capabilities(path, *, write=False):
    path = Path(path)
    if path.name != 'capabilities.json':
        raise ValueError('Expected existing capabilities.json')
    record = read_json(path)
    if not isinstance(record, dict):
        raise ValueError('Invalid capabilities cache')
    if write:
        music_catalog._CACHE = None
        record['music'] = music_catalog.catalog()
        record['musicUnavailableReason'] = (music_catalog.UNAVAILABLE_REASON
                                            if len(record['music']) == 1 else None)
        atomic_json(path, record)
    return {'capabilities': str(path), 'written': write}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--job', action='append', default=[], type=Path,
                        help='Explicit existing idle job directory (repeatable)')
    parser.add_argument('--music', action='store_true', help='Enrich SHA-bound native music report')
    parser.add_argument('--capabilities', type=Path, help='Refresh existing queue capabilities.json')
    parser.add_argument('--write', action='store_true', help='Opt in to measured metadata updates')
    args = parser.parse_args()
    if not (args.job or args.music or args.capabilities):
        parser.error('Choose --job, --music and/or --capabilities')
    # Queue bridge locks this directory too. Never race its active final pipeline.
    with ExitStack() as stack:
        if args.capabilities:
            folder = os.open(args.capabilities.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, folder)
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        results = []
        if args.music:
            results.append(enrich_music(write=args.write))
        for job in args.job:
            if args.capabilities:
                # Validate public idle state before touching the private cache.
                refresh_candidate_status(job, args.capabilities.parent, write=False)
            results.append(enrich_job(job, write=args.write))
            if args.capabilities:
                refresh_candidate_status(job, args.capabilities.parent, write=args.write)
        if args.capabilities:
            results.append(refresh_capabilities(args.capabilities, write=args.write))
        print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
