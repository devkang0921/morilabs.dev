"""Immutable authenticated body-preview revisions; filesystem bridge only, no HTTP."""
import json
import math
import os
from pathlib import Path
import subprocess

from body_edit import REVISION, MAX_REVISIONS, normalize_silence, detect_ranges
from music_catalog import (normalize_speed, normalize_music, normalize_music_start,
                           normalize_music_volume)
from ending_slide import normalize_background
from review_handoff import child_dir, regular
from candidate_captions import apply_captions, validate_overrides, snapshot_corrections

SETTING_KEYS = ('candidateId', 'speed', 'removeSilence', 'backgroundId', 'musicId',
                'musicStartSeconds', 'musicVolume')


def validate_preview_request(record, candidates):
    required = {'revision', *SETTING_KEYS} - {'speed', 'musicStartSeconds', 'musicVolume'}
    if (not isinstance(record, dict) or not required.issubset(record) or
            set(record) - required - {'speed', 'musicStartSeconds', 'musicVolume',
                                     'candidateOverrides'}):
        raise ValueError('Invalid body preview request fields')
    revision = record['revision']
    if not isinstance(revision, str) or not REVISION.fullmatch(revision):
        raise ValueError('Invalid body preview revision')
    if (not isinstance(record['candidateId'], str) or
            record['candidateId'] not in {candidate['id'] for candidate in candidates}):
        raise ValueError('Invalid body preview candidate')
    result = {'revision': revision, 'candidateId': record['candidateId'],
              'speed': normalize_speed(record), 'removeSilence': normalize_silence(record),
              'backgroundId': normalize_background(record), 'musicId': normalize_music(record),
              'musicStartSeconds': normalize_music_start(record),
              'musicVolume': normalize_music_volume(record)}
    if 'candidateOverrides' in record:
        result['candidateOverrides'] = validate_overrides(record, candidates, [record['candidateId']])
    return result


def matches_selection(request, selection):
    return (all(request[key] == selection.get(key, False if key == 'removeSilence' else None)
                for key in SETTING_KEYS if key not in ('musicStartSeconds', 'musicVolume')) and
            normalize_music_start(request) == normalize_music_start(selection) and
            normalize_music_volume(request) == normalize_music_volume(selection) and
            request.get('candidateOverrides', []) == selection.get('candidateOverrides', []))


def final_preview(job, selection):
    """Read the privately snapshotted completed revision, not mutable public settings."""
    revision = selection.get('bodyPreviewRevision')
    if revision is None:
        return None  # Existing pre-revision single/multiple selections remain replayable.
    if not isinstance(revision, str) or not REVISION.fullmatch(revision):
        raise ValueError('Invalid body preview revision')
    folder = Path(job) / 'body-previews' / revision
    request = json.loads((folder / 'request.json').read_text())
    state = json.loads((folder / 'status.json').read_text())
    if (state.get('revision') != revision or state.get('status') != 'completed' or
            not matches_selection(request, selection) or not (folder / 'preview.mp4').is_file()):
        raise ValueError('Final settings require a matching completed body preview')
    manifest = json.loads((folder / 'render-manifest.json').read_text())
    if (normalize_music_start(manifest) != normalize_music_start(request) or
            normalize_music_volume(manifest) != normalize_music_volume(request)):
        raise ValueError('Final music settings require a matching completed body preview')
    return manifest


def render_preview(job):
    from ai_provider import save as atomic
    from render import render
    pointer = json.loads((job / 'body-preview.snapshot.json').read_text())
    revision = pointer.get('revision')
    if not isinstance(revision, str) or not REVISION.fullmatch(revision):
        raise ValueError('Invalid body preview revision')
    folder = job / 'body-previews' / revision
    candidates = json.loads((job / 'candidates.json').read_text())
    request = validate_preview_request(json.loads((folder / 'request.json').read_text()), candidates)
    if request['revision'] != revision:
        raise ValueError('Body preview revision mismatch')
    manifest = json.loads((job / 'manifest.json').read_text())
    candidate = next(row for row in candidates if row['id'] == request['candidateId'])
    state = dict(request, status='rendering')
    atomic(folder / 'status.json', state)
    try:
        preview = dict(manifest)
        preview.update({key: request[key] for key in SETTING_KEYS})
        preview['clip'] = {'source': manifest['clip']['source'],
                           'startSeconds': candidate['startSeconds'],
                           'durationSeconds': candidate['durationSeconds']}
        apply_captions(preview['clip'], candidate, request, folder / 'captions.srt')
        preview.update(introEnabled=False, endingTexts=[], storyboardOrder=['body'])
        for key in ('endingTitles', 'endingBackgroundIds', 'endingFontIds', 'endingFontSizes',
                    'endingDurations', 'endingTransitions'):
            preview.pop(key, None)
        # This is the actual retained range snapshot subsequently reused by final.
        if request['removeSilence']:
            preview['clip']['keepRanges'] = detect_ranges(
                preview['clip']['source'], preview['clip']['startSeconds'], preview['clip']['durationSeconds'])
        atomic(folder / 'render-manifest.json', preview)
        render(preview, folder / 'preview.mp4')
        ranges = preview['clip'].get('keepRanges', [[0, candidate['durationSeconds']]])
        body_duration = sum(end - start for start, end in ranges) / request['speed']
        atomic(folder / 'status.json', dict(request, status='completed',
                                           bodyDurationSeconds=body_duration))
    except Exception as exc:
        atomic(folder / 'status.json', dict(request, status='failed', error=str(exc)[:500]))
        raise


def _directories(parent, name, uid, gid):
    try:
        os.mkdir(name, 0o700, dir_fd=parent)
    except FileExistsError:
        pass
    fd = child_dir(parent, name)
    os.fchown(fd, uid, gid)
    return fd


def pending_previews(request):
    from queue_worker import read_json
    try:
        root = child_dir(request, 'body-previews')
    except FileNotFoundError:
        return False
    try:
        revisions = [name for name in os.listdir(root) if REVISION.fullmatch(name)]
        if len(revisions) > MAX_REVISIONS:
            raise ValueError('Too many body preview revisions')
        for revision in sorted(revisions):
            child = child_dir(root, revision)
            try:
                try:
                    state = read_json(child, 'status.json')
                except FileNotFoundError:
                    return True
                if state.get('status') not in ('completed', 'failed'):
                    return True
            finally:
                os.close(child)
        return False
    finally:
        os.close(root)


def process_preview(request, local, job_id, candidates, uid, gid, render_uid, render_gid, runner):
    """At most one revision render per queue tick, under the existing bounded unit."""
    from queue_worker import atomic_json, read_json
    from pipeline_queue import copy_candidate
    try:
        public_root = child_dir(request, 'body-previews')
    except FileNotFoundError:
        return False
    private_root = None
    try:
        revisions = [name for name in os.listdir(public_root) if REVISION.fullmatch(name)]
        if len(revisions) > MAX_REVISIONS:
            raise ValueError('Too many body preview revisions')
        private_root = _directories(local, 'body-previews', render_uid, render_gid)
        for revision in sorted(revisions):
            public = child_dir(public_root, revision)
            private = None
            try:
                try:
                    state = read_json(public, 'status.json')
                    if state.get('status') in ('completed', 'failed'):
                        continue
                except FileNotFoundError:
                    pass
                record = validate_preview_request(read_json(public, 'request.json'), candidates)
                if record['revision'] != revision:
                    raise ValueError('Body preview revision mismatch')
                private = _directories(private_root, revision, render_uid, render_gid)
                try:
                    existing = read_json(private, 'request.json')
                    if dict(existing, musicStartSeconds=normalize_music_start(existing),
                            musicVolume=normalize_music_volume(existing)) != record:
                        raise ValueError('Immutable body preview request changed')
                except FileNotFoundError:
                    snapshot_corrections(request, record, candidates)
                    atomic_json(private, 'request.json', record, render_uid, render_gid, replace=False)
                atomic_json(local, 'body-preview.snapshot.json', {'revision': revision}, render_uid, render_gid)
                atomic_json(public, 'status.json', dict(record, status='rendering'), uid, gid)
                try:
                    previous = read_json(private, 'status.json')
                except FileNotFoundError:
                    previous = {}
                if previous.get('status') != 'completed':
                    runner(job_id, 'preview', lambda: None)
                result = read_json(private, 'status.json')
                if result.get('revision') != revision or result.get('status') != 'completed':
                    raise ValueError(result.get('error', 'Body preview renderer did not complete'))
                copy_candidate(private, public, 'preview.mp4', uid, gid)
                completed = dict(record, status='completed')
                duration = result.get('bodyDurationSeconds')
                if (isinstance(duration, (int, float)) and not isinstance(duration, bool) and
                        math.isfinite(duration) and duration > 0):
                    completed['bodyDurationSeconds'] = duration
                atomic_json(public, 'status.json', completed, uid, gid)
            except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
                atomic_json(public, 'status.json', {'revision': revision, 'status': 'failed',
                                                  'error': str(exc)[:500]}, uid, gid)
            finally:
                if private is not None:
                    os.close(private)
                os.close(public)
            return True
        return False
    finally:
        if private_root is not None:
            os.close(private_root)
        os.close(public_root)


def validate_final_revision(local, selection):
    """Privileged queue validation uses no-follow file descriptors throughout."""
    from queue_worker import read_json
    revision = selection.get('bodyPreviewRevision')
    if revision is None:
        return
    root = child_dir(local, 'body-previews')
    try:
        child = child_dir(root, revision)
        try:
            record = read_json(child, 'request.json')
            state = read_json(child, 'status.json')
            if (state.get('revision') != revision or state.get('status') != 'completed' or
                    not matches_selection(record, selection)):
                raise ValueError('Final settings require a matching completed body preview')
            video = regular(child, 'preview.mp4', 2 * 1024 ** 3)
            os.close(video)
        finally:
            os.close(child)
    finally:
        os.close(root)
