"""Trusted Telegram completion lookup and atomic, metadata-only editor export."""
from contextlib import contextmanager
import json
import os
import re
import stat
import uuid

from automation_pipeline import SHARED_OWNER, identities
from project_lifecycle import clone_project, guard
from queue_worker import atomic_json, read_json
from review_handoff import TELEGRAM_JOB, child_dir, open_dir, regular


@contextmanager
def opened(fd):
    try:
        yield fd
    finally:
        os.close(fd)


def record_for(root, job_id, status):
    if not TELEGRAM_JOB.fullmatch(job_id):
        raise ValueError('Invalid Telegram identity')
    ledger = read_json(root, 'ledger.json', 128 * 1024 * 1024)
    matches = [(video, row) for video, row in ledger['records'].items() if row.get('id') == job_id]
    if len(matches) != 1:
        raise ValueError('Unknown Telegram identity')
    video, row = matches[0]
    ids = identities(video, True)
    if (not re.fullmatch(r'[A-Za-z0-9_-]{11}', video) or row.get('sourceVideoId') != video or
            ids['jobId'] != job_id or row.get('delivery') != 'telegram' or row.get('status') != status):
        raise ValueError('Invalid Telegram record')
    return ledger, row, ids


@contextmanager
def completed(root, job_id):
    with opened(open_dir(root)) as private:
        _, row, ids = record_for(private, job_id, 'completed')
        with opened(child_dir(private, 'queue')) as queue, opened(child_dir(queue, job_id)) as folder:
            guard(folder)
            request = read_json(folder, 'request.json', 65536)
            state = read_json(folder, 'status.json')
            expected = dict(ids, phase='analyze', requestPhase='analysis', analysisBatch=1,
                            owner=SHARED_OWNER, sourceType='youtube', sourceVideoId=row['sourceVideoId'])
            expected['id'] = expected.pop('jobId')
            if (any(request.get(k) != v for k, v in expected.items()) or
                    state.get('id') != job_id or state.get('status') != 'completed'):
                raise ValueError('Unverified Telegram completion')
            yield queue, folder, request, state


def clone_completed(request, jobs, job_id, record, manifest, uid, gid, root=None):
    from automation_worker import ROOT
    source_id = record['cloneFromJobId']
    with completed(root or ROOT, source_id) as (queue, _, original, state):
        if (original['projectId'] == record['projectId'] or
                record.get('sourceVideoId', original['sourceVideoId']) != original['sourceVideoId']):
            raise ValueError('Automation clone needs a new project')
        with opened(child_dir(jobs, source_id)) as source:
            local = read_json(source, 'manifest.json')
            if (any(local.get(k) != original[k] for k in ('projectId', 'owner', 'requestPhase', 'sourceJobId')) or
                    read_json(source, 'selection.snapshot.json') != state['selection']):
                raise ValueError('Automation cache identity mismatch')
        clone_project(queue, request, jobs, job_id, record, manifest, uid, gid)


def fields(data, names):
    result = {}
    for key in names.split():
        if key not in data:
            continue
        value = data[key]
        if key == 'endingFontSizes':
            from ending_slide import normalize_font_size
            if not isinstance(value, list) or len(value) != len(data['endingTexts']):
                raise ValueError('Invalid ending sizes')
            for size in value:
                if size is not None:
                    normalize_font_size(size)
        elif key in ('endingTexts', 'endingBackgroundIds', 'endingTitles', 'storyboardOrder'):
            if not isinstance(value, list) or len(value) > 16 or any(not isinstance(x, str) for x in value):
                raise ValueError('Invalid design list')
        elif value is not None and not isinstance(value, (str, int, float, bool)):
            raise ValueError('Invalid editor field')
        result[key] = value
    return result


def export_data(folder, request, state):
    common = 'backgroundId speed musicId musicStartSeconds musicVolume'
    public = fields(request, 'id phase owner projectId title sourceType sourceVideoId ' + common)
    public['youtubeUrl'] = 'https://www.youtube.com/watch?v=' + public['sourceVideoId']
    raw = read_json(folder, 'selection.json', 65536)
    if (raw.get('autoUploadYoutube') is not False or raw.get('candidateId') not in ('1', '2', '3') or
            raw != state['selection']):
        raise ValueError('Invalid Telegram selection')
    selection = fields(raw, 'candidateId captionsRevision autoUploadYoutube removeSilence ' + common)
    selection['design'] = fields(raw['design'], '''title backgroundId introEnabled endingEnabled
        endingTexts endingBackgroundIds endingTitles endingFontSizes bodyTitleFontSize bodyCaptionFontSize
        introFontId introFontSize introBackgroundId sourcePublishedDate introChurchName
        introDurationSeconds endingDurationSeconds transitionEffect introTransition storyboardOrder fontId''')
    return {'request.json': public, 'status.json': fields(state, 'id status completedAt'), 'selection.json': selection}


def publish_completed(root, manual, job_id, gid):
    with completed(root, job_id) as (_, folder, request, state):
        records = export_data(folder, request, state)
    name = '.automation-edits'
    with opened(open_dir(manual)) as queue:
        try:
            os.mkdir(name, 0o700, dir_fd=queue)
        except FileExistsError:
            pass
        with opened(child_dir(queue, name)) as exports:
            info = os.fstat(exports)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) not in (0o700, 0o750):
                raise ValueError('Untrusted export directory')
            os.fchown(exports, os.getuid(), gid)
            os.fchmod(exports, 0o750)
            staging = '.pending-' + uuid.uuid4().hex
            os.mkdir(staging, 0o700, dir_fd=exports)
            with opened(child_dir(exports, staging)) as stage:
                try:
                    for filename, data in records.items():
                        if len(json.dumps(data, allow_nan=False).encode()) > 65536:
                            raise ValueError('Oversized editor metadata')
                        atomic_json(stage, filename, data, os.getuid(), gid)
                        with opened(regular(stage, filename, 65536)) as fd:
                            os.fchmod(fd, 0o640)
                            os.fsync(fd)
                    os.fchown(stage, os.getuid(), gid)
                    os.fchmod(stage, 0o750)
                    os.fsync(stage)
                    try:
                        with opened(child_dir(exports, job_id)) as old:
                            if (set(os.listdir(old)) != set(records) or
                                    any(read_json(old, n, 65536) != v for n, v in records.items())):
                                raise ValueError('Conflicting Telegram export')
                    except FileNotFoundError:
                        os.rename(staging, job_id, src_dir_fd=exports, dst_dir_fd=exports)
                        staging = None
                        os.fsync(exports)
                        os.fsync(queue)
                finally:
                    if staging:
                        for filename in os.listdir(stage):
                            os.unlink(filename, dir_fd=stage)
                        os.rmdir(staging, dir_fd=exports)
