"""Private, bounded review rendering. No final pipeline state, AI, or downloads."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from ai_provider import save
from candidate_pipeline import final_manifest
from project_lifecycle import PROJECT, execute_locked
from queue_worker import JOBS, QUEUE, read_json
from review_handoff import child_dir, open_dir, regular


def _folders(parent, names, uid, gid):
    current = os.dup(parent)
    try:
        for name in names:
            try:
                os.mkdir(name, 0o700, dir_fd=current)
            except FileExistsError:
                pass
            nested = child_dir(current, name)
            os.close(current)
            current = nested
            os.fchown(current, uid, gid)
        return os.dup(current)
    finally:
        os.close(current)

ENTRY = '/usr/local/lib/sermon-shorts-review/telegram_review_render_entry.py'
MAX_BYTES = 49_000_000  # Public Bot API sendVideo limit is 50 MB; keep headroom.


def folder(item, jobs=JOBS):
    if any(not isinstance(item.get(key), str) or not PROJECT.fullmatch(item[key])
           for key in ('id', 'preparationId', 'projectId')):
        raise ValueError('invalid_review_identity')
    return Path(jobs) / item['id'] / 'telegram-review' / item['preparationId']


def read_snapshot(item, queue=QUEUE):
    folder(item)  # Validate every path component before opening anything.
    if not isinstance(item.get('reviewHash'), str) or not re.fullmatch(r'[a-f0-9]{64}', item['reviewHash']):
        raise ValueError('invalid_review_hash')
    descriptors = []
    try:
        current = open_dir(queue)
        descriptors.append(current)
        for name in (item['id'], 'telegram-review', item['preparationId']):
            current = child_dir(current, name)
            descriptors.append(current)
        value = read_json(current, 'snapshot.json', 8 * 1024 * 1024)
        if (not isinstance(value, dict) or set(value) != {
                'version', 'projectId', 'id', 'preparationId', 'reviewHash', 'selection'} or
                type(value['version']) is not int or value['version'] != 1 or
                any(value[key] != item[key] for key in ('projectId', 'id', 'preparationId', 'reviewHash')) or
                not isinstance(value['selection'], dict)):
            raise ValueError('invalid_review_snapshot')
        return value
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def video_bytes(path):
    path = Path(path)
    parent = open_dir(path.parent)
    try:
        with os.fdopen(regular(parent, path.name, MAX_BYTES - 1), 'rb') as handle:
            return handle.read(MAX_BYTES)
    finally:
        os.close(parent)


def render_status(item, jobs=JOBS):
    parent = open_dir(folder(item, jobs))
    try:
        try:
            return read_json(parent, 'render-status.json', 65536)
        except FileNotFoundError:
            return {}
    finally:
        os.close(parent)


def final_status(item, queue=QUEUE, jobs=JOBS):
    """Read-only final outcome, tied to the exact selection reviewed here."""
    private = open_dir(folder(item, jobs))
    root = public = None
    try:
        frozen = read_json(private, 'input.json', 16 * 1024 * 1024)['snapshot']['selection']
        root = open_dir(queue)
        public = child_dir(root, item['id'])
        if read_json(public, 'selection.json') != frozen:
            raise ValueError('final_selection_not_reviewed')
        return read_json(public, 'status.json')
    finally:
        for descriptor in (public, root, private):
            if descriptor is not None:
                os.close(descriptor)


def stage(item, uid, gid, queue=QUEUE, jobs=JOBS):
    """Copy site-owned authority once; never publish selection.json."""
    from queue_worker import atomic_json
    snapshot = read_snapshot(item, queue)
    root = open_dir(jobs)
    job = target = None
    try:
        job = child_dir(root, item['id'])
        manifest = read_json(job, 'manifest.json')
        candidates = read_json(job, 'candidates.json')
        target = _folders(job, ('telegram-review', item['preparationId']), uid, gid)
        preview, subtitles = _freeze_side_inputs(job, Path(jobs) / item['id'],
                                                  snapshot['selection'], candidates)
        value = {'snapshot': snapshot, 'manifest': manifest, 'candidates': candidates,
                 'preview': preview, 'subtitles': subtitles}
        try:
            if read_json(target, 'input.json') != value:
                raise ValueError('review_input_changed')
        except FileNotFoundError:
            atomic_json(target, 'input.json', value, uid, gid)
        return folder(item, jobs)
    finally:
        for descriptor in (target, job, root):
            if descriptor is not None:
                os.close(descriptor)


def _freeze_side_inputs(job, path, selection, candidates):
    from body_preview import validate_final_revision
    from music_catalog import normalize_music_start, normalize_music_volume
    preview = None
    if selection.get('bodyPreviewRevision'):
        validate_final_revision(job, selection)
        root = child_dir(job, 'body-previews')
        nested = None
        try:
            nested = child_dir(root, selection['bodyPreviewRevision'])
            request = read_json(nested, 'request.json')
            preview = read_json(nested, 'render-manifest.json')
            if (normalize_music_start(preview) != normalize_music_start(request) or
                    normalize_music_volume(preview) != normalize_music_volume(request)):
                raise ValueError('review_preview_music_changed')
        finally:
            if nested is not None:
                os.close(nested)
            os.close(root)
    candidate = next((row for row in candidates if row['id'] == selection['candidateId']), {})
    overridden = any(row['id'] == candidate.get('id') for row in selection.get('candidateOverrides', []))
    subtitles = None
    if candidate.get('subtitles') and not overridden:
        source = Path(candidate['subtitles']).absolute()
        # Candidate SRTs are native files inside this job; never read a user path as root.
        relative = source.relative_to(path.absolute())
        current = os.dup(job)
        try:
            for part in relative.parts[:-1]:
                if part in {'.', '..'}:
                    raise ValueError('invalid_review_caption_path')
                nested = child_dir(current, part)
                os.close(current)
                current = nested
            with os.fdopen(regular(current, relative.name, 4 * 1024 * 1024), 'r') as handle:
                subtitles = handle.read()
        finally:
            os.close(current)
    return preview, subtitles


def launch(item, uid, gid, runner=subprocess.run):
    suffix = hashlib.sha256(item['token'].encode()).hexdigest()[:10]
    unit = 'sermon-telegram-' + item['id'] + '-' + item['preparationId'] + '-' + suffix
    runner(['/usr/bin/systemd-run', '--quiet', '--collect', '--unit=' + unit,
            '-p', 'User=' + str(uid), '-p', 'Group=' + str(gid),
            '-p', 'UMask=0077', '-p', 'NoNewPrivileges=yes',
            '-p', 'EnvironmentFile=-/etc/sermon-shorts/ai.env',
            '-p', 'Environment=HOME=/home/ubuntu', '-p', 'PrivateNetwork=yes',
            '-p', 'ProtectSystem=strict', '-p', 'ProtectHome=read-only',
            '-p', 'ReadWritePaths=' + str(JOBS / item['id']) + ' /home/ubuntu/.sermon-shorts-render.lock',
            '-p', 'PrivateTmp=yes', '-p', 'Nice=15', '-p', 'CPUQuota=150%',
            '-p', 'MemoryMax=3G', '-p', 'MemorySwapMax=0', '-p', 'CPUWeight=10',
            '-p', 'IOWeight=10', '-p', 'TasksMax=64', '-p', 'RuntimeMaxSec=1200',
            '-p', 'Environment=PYTHONDONTWRITEBYTECODE=1',
            '/usr/bin/python3', '-I', ENTRY, item['id'], item['preparationId']],
           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    return unit


def active(unit, runner=subprocess.run):
    result = runner(['/usr/bin/systemctl', 'show', unit, '--property=ActiveState', '--value'],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, check=False)
    return result.returncode == 0 and result.stdout.decode().strip() in {'active', 'activating'}


def execute(job, preparation_id):
    job = Path(job)
    if not PROJECT.fullmatch(job.name) or not PROJECT.fullmatch(preparation_id):
        raise ValueError('invalid_review_identity')
    return execute_locked(job, lambda: _execute(job, preparation_id))


def _execute(job, preparation_id):
    from render import render
    target = job / 'telegram-review' / preparation_id
    root = open_dir(target)
    try:
        inputs = read_json(root, 'input.json', 16 * 1024 * 1024)
    finally:
        os.close(root)
    snapshot = inputs['snapshot']
    output = target / 'review.mp4'
    status = target / 'render-status.json'
    if status.exists() and json.loads(status.read_text()).get('state') == 'ready':
        return  # An immutable completed review is never rendered twice.
    if output.exists():
        raise ValueError('review_render_outcome_unknown')
    save(status, {'state': 'rendering', 'reviewHash': snapshot['reviewHash']})
    try:
        candidates = inputs['candidates']
        if inputs.get('subtitles') is not None:
            caption_path = target / 'original-captions.srt'
            caption_path.write_text(inputs['subtitles'])
            selected = next(row for row in candidates if row['id'] == snapshot['selection']['candidateId'])
            selected['subtitles'] = str(caption_path)
        final = final_manifest(job, inputs['manifest'], candidates,
                               snapshot['selection'], review_dir=target,
                               review_preview=inputs.get('preview'))
        # final_manifest uses the exact final caption/storyboard/speed/music helpers.
        save(target / 'render-manifest.json', final)
        render(final, output, review=True)
        if not 0 < output.stat().st_size < MAX_BYTES:
            raise ValueError('review_size_limit')
        save(status, {'state': 'ready', 'reviewHash': snapshot['reviewHash'],
                      'bytes': output.stat().st_size,
                      'sha256': hashlib.sha256(output.read_bytes()).hexdigest()})
    except Exception:
        save(status, {'state': 'failed', 'reviewHash': snapshot['reviewHash'],
                      'error': 'review_render_failed'})
        raise
