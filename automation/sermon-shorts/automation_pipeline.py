"""Automation adapter: unchanged queue validation, paid receipts and private uploader."""
from contextlib import contextmanager
from datetime import date
import unicodedata
import re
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


def automatic_title(record):
    """Only a valid, separated 20YY calendar prefix is a sermon date."""
    title = unicodedata.normalize('NFC', record['title']).strip()
    match = re.fullmatch(r'([0-9]{2})([0-9]{2})([0-9]{2})\s+(.+)', title, re.S)
    if match:
        try:
            published = date(2000 + int(match[1]), int(match[2]), int(match[3]))
        except ValueError:
            pass
        else:
            return match[4], published.isoformat()
    return title, record.get('sourcePublishedDate', '')


def automatic_design(record, result):
    """Repage the validated AI bodies without rewriting any grounded claim."""
    from ending_slide import DEFAULT_ENDING_SIZE, normalize_ending_parts
    title, published = automatic_title(record)
    settings = record['settings']
    background = record['slideBackgroundId']
    headings, texts = [], []
    for heading, body in normalize_ending_parts(result):
        # Grounded cards use blank lines, older receipts may have inline sentences.
        sentences = re.findall(r'''[^.!?。！？]+[.!?。！？]+[”’"']?''', body)
        if not sentences or ''.join(sentences) != body:
            raise PipelineFailure('invalid_ending_sentences')
        for index in range(0, len(sentences), 2):
            headings.append(heading)
            texts.append('\n\n'.join(line.strip() for line in sentences[index:index + 2]))
    return {'title': title[:100], 'sourcePublishedDate': published,
            'backgroundId': settings['backgroundId'], 'introEnabled': settings['introEnabled'],
            'introBackgroundId': background, 'endingEnabled': settings['endingEnabled'],
            'transitionEffect': 'fade',
            'endingTitles': headings, 'endingTexts': texts,
            'endingFontSizes': [DEFAULT_ENDING_SIZE] * len(texts),
            'endingBackgroundIds': [background] * len(texts)}


def identities(video_id, telegram=False):
    digest = hashlib.sha256(('sermon-automation-v1:' + video_id).encode()).hexdigest()
    if telegram:
        return {'projectId': digest[:32], 'sourceJobId': 'a070feed' + digest[:24],
                'jobId': 'a070feed' + digest[24:48]}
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
                               pipeline_runner=run, telegram_jobs=self.telegram_jobs, private_automation=True)
        if errors:
            if self.telegram_jobs:
                job = self.telegram_jobs[1]
                try:
                    receipt = self.read(job, 'selection.submission.json', private=True)
                    if receipt == {'jobId': job, 'analysisBatch': 1}:
                        try:
                            self.read(job, 'chosen.json', private=True)
                        except FileNotFoundError:
                            try:
                                failure = self.read(job, 'pipeline-state.json', private=True).get('errorCode')
                            except FileNotFoundError:
                                failure = None
                            if failure in ('selection_invalid', 'selection_provider_failed', 'selection_storage_failed'):
                                raise PipelineFailure(failure) from None
                            raise PipelineFailure('selection_submission_uncertain') from None
                except FileNotFoundError:
                    pass
            raise PipelineFailure('pipeline_failed')  # Never forward arbitrary provider/file text.

    def previous_backgrounds(self, record):
        if record.get('slideBackgroundId'):
            return {record['slideBackgroundId']}
        # Before the ledger tracked the choice, the intro and endings could differ.
        job = identities(record['sourceVideoId'], record.get('delivery') == 'telegram')['jobId']
        for name, private in (('final-render-manifest.json', True), ('selection.snapshot.json', True),
                              ('selection.json', False)):
            try:
                data = self.read(job, name, private=private)
            except (OSError, ValueError):
                continue
            design = data.get('design', data)
            return {design.get('introBackgroundId') or design.get('backgroundId'),
                    *design.get('endingBackgroundIds', [])}
        return {record.get('settings', {}).get('backgroundId')}

    def prepare_background(self, record, records):
        """Pin a per-source choice before the first queue action; never reroll on retry."""
        if record.get('slideBackgroundId'):
            return
        from ending_slide import BACKGROUND_PATHS
        previous = max((row for row in records.values() if row.get('status') == 'completed'
                        and row['sourceVideoId'] != record['sourceVideoId']),
                       key=lambda row: row.get('completedAt', ''), default=None)
        exclude = self.previous_backgrounds(previous) if previous else set()
        choices = sorted(key for key, path in BACKGROUND_PATHS.items()
                         if key not in exclude and path.is_file())
        if not choices:
            raise PipelineFailure('background_unavailable')
        digest = hashlib.sha256(('slides-v1:' + record['sourceVideoId']).encode()).digest()
        record['slideBackgroundId'] = choices[int.from_bytes(digest, 'big') % len(choices)]

    def compose(self, record):
        from automation_music import compose_once
        try:
            return compose_once(self.root, self.manual_queue, record)
        except BlockingIOError:
            raise  # library in use, resume the same receipt on the next tick
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            raise PipelineFailure('composition_failed') from exc

    def step(self, record):
        """One bounded material action per tick. Durable queue artifacts are the truth."""
        telegram = record.get('delivery') == 'telegram'
        ids = identities(record['sourceVideoId'], telegram)
        source, job = ids['sourceJobId'], ids['jobId']
        self.telegram_jobs = (source, job) if telegram else None
        settings = record['settings']
        self.prepare_background(record, {})
        if (record.get('freshMusic') and record.get('stage') == 'music_generation'
                and not record.get('composedMusicId')):
            if self.status(job).get('status') != 'awaiting_selection':
                raise PipelineFailure('composition_failed')
            record['composedMusicId'] = self.compose(record)
            return {'stage': 'music_ready', 'analysisCompleted': True}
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
                if telegram:
                    if status.get('youtubeUpload', {}).get('status') != 'disabled':
                        raise PipelineFailure('unexpected_upload_state')
                    return {'stage': 'completed', 'reviewOutputId': job, 'analysisCompleted': True}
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
            selection.update(candidateId=candidate['id'], autoUploadYoutube=not telegram,
                             captionsRevision=candidate.get('captionsRevision', 0),
                             design=automatic_design(record, result))
            if record.get('freshMusic'):
                if not record.get('composedMusicId'):
                    from automation_music import arrangement_for
                    record['musicArrangement'] = arrangement_for(selection['design'], candidate)
                    return {'stage': 'music_generation', 'analysisCompleted': True}
                selection.update(musicId=record['composedMusicId'], musicStartSeconds=0)
            elif telegram and selection['musicId'] == 'none':
                from music_catalog import eligible_tracks
                tracks = eligible_tracks()
                track = result.get('musicId')
                if not tracks:
                    raise PipelineFailure('music_unavailable')
                selection.update(musicId=track if track in tracks else sorted(tracks)[0],
                                 musicStartSeconds=result.get('musicStartSeconds', 0) if track in tracks else 0)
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
