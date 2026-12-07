"""Automation adapter: unchanged queue validation, paid receipts and private uploader."""
from contextlib import contextmanager
import fcntl
import hashlib
import os
from pathlib import Path
import subprocess
from urllib.parse import urlencode, urlsplit

from ai_design_queue import immutable, mkdir, read_json
from project_lifecycle import OWNER, deletion_pending
from review_handoff import JOBS, REVIEW, child_dir, open_dir
from queue_worker import QUEUE, process_queue

SHARED_OWNER = hashlib.sha256(b'church-shorts-shared-v1').hexdigest()


class PipelineFailure(ValueError):
    pass


def identities(video_id):
    digest = hashlib.sha256(('sermon-automation-v1:' + video_id).encode()).hexdigest()
    key = digest[:24]
    return {'projectId': digest[:32], 'sourceJobId': 'auto-' + key + '-source',
            'jobId': 'auto-' + key + '-analysis'}


def review_url(origin, job_id):
    parsed = urlsplit(origin)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or
            parsed.query or parsed.fragment or parsed.path not in ('', '/')):
        raise ValueError('invalid_review_origin')
    return origin.rstrip('/') + '/DKEngine/shorts-review.php?' + urlencode({'action': 'video', 'id': job_id})


def run_best(job_id):
    from review_handoff import ID
    if not ID.fullmatch(job_id):
        raise ValueError('invalid_job')
    command = [
        '/usr/bin/systemd-run', '--unit=sermon-shorts-admin-render', '--wait', '--collect',
        '--uid=ubuntu', '--gid=ubuntu', '--setenv=HOME=/home/ubuntu',
        '-p', 'EnvironmentFile=-/etc/sermon-shorts/ai.env', '-p', 'CPUQuota=200%',
        '-p', 'MemoryMax=3G', '-p', 'TasksMax=64', '-p', 'Nice=15',
        '-p', 'RuntimeMaxSec=240', '-p', 'UMask=0077', '-p', 'NoNewPrivileges=yes',
        '-p', 'PrivateTmp=yes', '/usr/bin/python3', '-I',
        '/usr/local/lib/sermon-shorts-review/automation_rank_entry.py', job_id]
    subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   check=True, timeout=340)


class QueuePipeline:
    def __init__(self, root, owner, site_uid, site_gid, render_uid, render_gid,
                 jobs=JOBS, review=REVIEW, manual_queue=QUEUE, runner=None, best_runner=run_best):
        if not isinstance(owner, str) or not OWNER.fullmatch(owner):
            raise ValueError('automation_owner_not_configured')
        self.root, self.owner = Path(root), owner
        self.queue, self.jobs, self.review = self.root / 'queue', Path(jobs), Path(review)
        self.manual_queue = Path(manual_queue)
        self.uid, self.gid = site_uid, site_gid
        self.render_uid, self.render_gid = render_uid, render_gid
        self.runner, self.best_runner = runner, best_runner

    @contextmanager
    def serial(self):
        # Same directory flock as the manual queue: never overlap its transient unit.
        descriptor = open_dir(self.manual_queue)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(descriptor)

    def publish(self, job_id, name, value, subdirectory=None):
        root = open_dir(self.queue)
        folder = nested = None
        try:
            folder = mkdir(root, job_id, self.uid, self.gid)
            target = folder
            if subdirectory:
                nested = mkdir(folder, subdirectory, self.uid, self.gid)
                target = nested
            immutable(target, name, value, self.uid, self.gid)
        finally:
            if nested is not None:
                os.close(nested)
            if folder is not None:
                os.close(folder)
            os.close(root)

    def read(self, job_id, name, private=False):
        root = open_dir(self.jobs if private else self.queue)
        folder = None
        try:
            folder = child_dir(root, job_id)
            if deletion_pending(folder):
                raise PipelineFailure('cancelled')
            return read_json(folder, name, 4 * 1024 * 1024)
        finally:
            if folder is not None:
                os.close(folder)
            os.close(root)

    def status(self, job_id):
        try:
            value = self.read(job_id, 'status.json')
        except FileNotFoundError:
            return {}
        if value.get('status') in ('failed', 'stopping', 'deleted'):
            raise PipelineFailure('pipeline_' + value['status'])
        return value

    def process(self):
        from pipeline_queue import run_pipeline as pipeline_runner

        def run(job_id, mode, update):
            def progress():
                update()
                if getattr(self, 'on_progress', None):
                    self.on_progress(mode)
            return (self.runner or pipeline_runner)(job_id, mode, progress)

        errors = process_queue(self.queue, self.jobs, self.render_uid, self.render_gid,
                               self.uid, self.gid, review_path=self.review,
                               pipeline_runner=run)
        if errors:
            raise PipelineFailure('pipeline_failed')  # Never forward arbitrary provider/file text.

    def step(self, record):
        """One bounded material action per tick. Durable queue artifacts are the truth."""
        ids = identities(record['sourceVideoId'])
        source, job = ids['sourceJobId'], ids['jobId']
        settings = record['settings']
        with self.serial():
            base = {'phase': 'analyze', 'sourceType': 'youtube', 'owner': self.owner,
                    'projectId': ids['projectId'], 'title': record['title'],
                    'sourceVideoId': record['sourceVideoId'],
                    'youtubeUrl': 'https://www.youtube.com/watch?v=' + record['sourceVideoId'],
                    'backgroundId': settings['backgroundId'], 'speed': settings['speed'],
                    'musicId': settings['musicId'], 'musicStartSeconds': settings['musicStartSeconds'],
                    'musicVolume': settings['musicVolume']}
            self.publish(source, 'request.json', dict(base, id=source, requestPhase='download'))
            if self.status(source).get('status') != 'source_ready':
                self.process()
                self.status(source)
                return {'stage': 'download'}
            self.publish(job, 'request.json', dict(base, id=job, requestPhase='analysis',
                         sourceJobId=source, analysisBatch=1))
            status = self.status(job)
            if status.get('status') == 'completed':
                from review_handoff import deletion_requested, publish, read_record
                jobs_fd, review_fd = open_dir(self.jobs), open_dir(self.review)
                local = None
                try:
                    fcntl.flock(review_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    local = child_dir(jobs_fd, job)
                    if deletion_pending(local) or deletion_requested(review_fd, job):
                        raise PipelineFailure('cancelled')
                    completion = read_record(local, 'preview.completion.json', job)
                    publish(local, review_fd, job, completion, self.uid, self.gid,
                            blocked=lambda: deletion_pending(local))
                finally:
                    for descriptor in (local, review_fd, jobs_fd):
                        if descriptor is not None:
                            os.close(descriptor)
                upload = status.get('youtubeUpload', {})
                if upload.get('status') == 'uploaded':
                    from automation_discovery import VIDEO
                    if upload.get('privacyStatus') != 'private' or not VIDEO.fullmatch(upload.get('videoId', '')):
                        raise PipelineFailure('upload_confirmation_invalid')
                    return {'stage': 'completed', 'youtubeVideoId': upload['videoId'],
                            'reviewOutputId': completion['id'], 'analysisCompleted': True}
                if (upload.get('status') in ('not_configured', 'disabled') or
                        (upload.get('status') == 'failed' and 'retryAt' not in upload)):
                    raise PipelineFailure('private_upload_unconfirmed')
                self.process()
                return {'stage': 'private_upload', 'analysisCompleted': True}
            if status.get('status') != 'awaiting_selection':
                self.process()
                updated = self.status(job)
                return {'stage': 'analysis' if status.get('status') != 'rendering' else 'render',
                        'analysisCompleted': updated.get('status') in
                        ('awaiting_selection', 'rendering', 'completed')}
            candidates = self.read(job, 'candidates.json', private=True)
            from automation_rank import validate_result
            try:
                best = validate_result(self.read(job, 'automation-best.json', private=True), candidates)
            except FileNotFoundError:
                self.best_runner(job)
                validate_result(self.read(job, 'automation-best.json', private=True), candidates)
                return {'stage': 'choose_best', 'analysisCompleted': True}
            candidate = next(row for row in candidates if row['id'] == best['candidateId'])
            revision = hashlib.sha256((job + ':design-v1').encode()).hexdigest()[:32]
            root = open_dir(self.queue)
            public = designs = folder = None
            try:
                public = child_dir(root, job)
                designs = mkdir(public, 'ai-design', self.uid, self.gid)
                folder = mkdir(designs, revision, self.uid, self.gid)
                immutable(folder, 'request.json', {
                    'revision': revision, 'candidateId': candidate['id'],
                    'captionsRevision': candidate.get('captionsRevision', 0),
                    'candidateOverrides': [], 'projectId': ids['projectId'], 'projectRevision': 0,
                }, self.uid, self.gid)
                try:
                    design = read_json(folder, 'status.json')
                except FileNotFoundError:
                    design = {}
            finally:
                for descriptor in (folder, designs, public, root):
                    if descriptor is not None:
                        os.close(descriptor)
            if design.get('status') == 'failed':
                raise PipelineFailure('design_failed')
            if design.get('status') != 'completed':
                self.process()
                return {'stage': 'ai_design', 'analysisCompleted': True}
            result = design['result']
            selection = {key: value for key, value in settings.items()
                         if key not in ('introEnabled', 'endingEnabled')}
            selection.update(candidateId=candidate['id'], autoUploadYoutube=True,
                             captionsRevision=candidate.get('captionsRevision', 0),
                             design={'title': record['title'][:100],
                                     'backgroundId': settings['backgroundId'],
                                     'introEnabled': settings['introEnabled'],
                                     'endingEnabled': settings['endingEnabled'],
                                     'endingTexts': result['endingTexts'],
                                     'endingBackgroundIds': result['endingBackgroundIds']})
            if 'endingTitles' in result:
                selection['design']['endingTitles'] = result['endingTitles']
            if settings['removeSilence']:
                preview_revision = hashlib.sha256((job + ':body-v1').encode()).hexdigest()[:32]
                from body_preview import SETTING_KEYS, validate_preview_request
                preview_request = validate_preview_request(
                    dict({key: selection[key] for key in SETTING_KEYS}, revision=preview_revision), candidates)
                root = open_dir(self.queue)
                public = previews = folder = None
                try:
                    public = child_dir(root, job)
                    previews = mkdir(public, 'body-previews', self.uid, self.gid)
                    folder = mkdir(previews, preview_revision, self.uid, self.gid)
                    immutable(folder, 'request.json', preview_request, self.uid, self.gid)
                    try:
                        preview = read_json(folder, 'status.json')
                    except FileNotFoundError:
                        preview = {}
                finally:
                    for descriptor in (folder, previews, public, root):
                        if descriptor is not None:
                            os.close(descriptor)
                if preview.get('status') == 'failed':
                    raise PipelineFailure('body_preview_failed')
                if preview.get('status') != 'completed':
                    self.process()
                    return {'stage': 'body_preview', 'analysisCompleted': True}
                selection['bodyPreviewRevision'] = preview_revision
            from candidate_pipeline import validate_selection
            selection = validate_selection(selection, candidates)
            self.publish(job, 'selection.json', selection)
            self.process()
            self.status(job)
            return {'stage': 'render', 'analysisCompleted': True}
