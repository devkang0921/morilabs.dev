"""Unprivileged sequential AI/preview/final execution, fixed installed entry point."""
import json
import math
import os
from pathlib import Path
import sys

from ai_provider import (MAX_DURATION, choose, require_configured, save, transcribe,
                         validate_candidates)
from music_catalog import (normalize_music, normalize_speed, normalize_music_start,
                           normalize_music_volume)
from body_edit import REVISION, normalize_silence
from body_preview import final_preview, render_preview
from candidate_captions import (apply_captions, captions_from_transcript, read_srt,
                                validate_captions, validate_overrides)
from ending_slide import (normalize_background, normalize_intro, normalize_font,
                          normalize_storyboard_snapshot)
from render import probe, render
from youtube_source import YouTubeIngestionError, captions, download


def validate_selection(selection, candidates):
    common = {'speed', 'backgroundId', 'musicId'}
    if isinstance(selection, dict):
        common.update(key for key in ('design', 'removeSilence', 'bodyPreviewRevision',
                                      'autoUploadYoutube', 'candidateOverrides',
                                      'musicStartSeconds', 'musicVolume', 'captionsRevision') if key in selection)
        if 'speed' not in selection:
            common.discard('speed')
    if not isinstance(selection, dict) or set(selection) not in (
            common | {'candidateId'}, common | {'candidateIds'}):
        raise ValueError('Selection must contain candidateIds, speed, backgroundId, musicId only')
    identities = selection.get('candidateIds') if 'candidateIds' in selection else [selection['candidateId']]
    if (not isinstance(identities, list) or not 1 <= len(identities) <= 3 or
            any(not isinstance(value, str) or value not in ('1', '2', '3') for value in identities) or
            len(set(identities)) != len(identities)):
        raise ValueError('Expected one to three unique candidate IDs')
    if not set(identities).issubset({c['id'] for c in candidates}):
        raise ValueError('Selected candidate is unavailable')
    normalize_speed(selection)
    normalize_background(selection)
    normalize_music(selection)
    normalize_silence(selection)
    if not isinstance(selection.get('autoUploadYoutube', False), bool):
        raise ValueError('autoUploadYoutube must be boolean')
    if 'bodyPreviewRevision' in selection:
        revision = selection['bodyPreviewRevision']
        if ('candidateIds' in selection or not isinstance(revision, str) or
                not REVISION.fullmatch(revision) or 'removeSilence' not in selection):
            raise ValueError('Invalid single-candidate body preview revision')
    result = dict(selection)
    result['speed'] = normalize_speed(selection)
    result['musicStartSeconds'] = normalize_music_start(selection)
    result['musicVolume'] = normalize_music_volume(selection)
    if 'candidateOverrides' in selection:
        result['candidateOverrides'] = validate_overrides(selection, candidates, identities)
    if 'captionsRevision' in selection:
        revision = selection['captionsRevision']
        if (isinstance(revision, bool) or not isinstance(revision, int)
                or not 0 <= revision <= 2147483647 or len(identities) != 1):
            raise ValueError('Invalid single-candidate captions revision')
        frozen = next((row for row in result.get('candidateOverrides', [])
                       if row['id'] == identities[0]), None)
        candidate = next(row for row in candidates if row['id'] == identities[0])
        expected = frozen['captionsRevision'] if frozen else candidate.get('captionsRevision', 0)
        if revision != expected:
            raise ValueError('Final captions revision does not match frozen captions')
    if 'design' in selection:
        design = selection['design']
        allowed = {'title', 'endingTexts', 'endingTitles', 'endingBackgroundIds', 'fontId', 'backgroundId',
                   'introEnabled', 'endingEnabled', 'introFontId', 'introFontSize', 'introBackgroundId',
                   'sourcePublishedDate', 'introChurchName', 'bodyTitleFontSize', 'bodyCaptionFontSize',
                   'endingFontIds', 'endingFontSizes', 'endingTextAlign', 'storyboardOrder',
                   'introDurationSeconds', 'endingDurationSeconds', 'endingDurations',
                   'transitionEffect', 'introTransition', 'endingTransitions'}
        if not isinstance(design, dict) or set(design) - allowed:
            raise ValueError('Invalid final design fields')
        if not isinstance(design.get('title'), str) or not 1 <= len(design['title'].strip()) <= 100:
            raise ValueError('Invalid final title')
        from body_fonts import normalize_body_fonts
        result['design'] = dict(design)
        result['design'].update(normalize_body_fonts(design))
        result['design'].update(normalize_storyboard_snapshot(design))
        result['design']['introEnabled'] = normalize_intro(design)
        result['design']['fontId'] = normalize_font(design)
        result['design']['backgroundId'] = normalize_background(design)
        if ('bodyPreviewRevision' in selection and
                result['design']['backgroundId'] != selection['backgroundId']):
            raise ValueError('Final background must match the completed body preview')
    return result


PREVIEW_VERSION = 2


def render_candidates(job, manifest, chosen, progress, transcript=None):
    """Publish body-only previews; old unversioned media is never reused."""
    source = job / 'source'
    try:
        cached = json.loads((job / 'candidates.json').read_text())
    except FileNotFoundError:
        cached = []
    candidates = []
    for candidate in chosen:
        identity = candidate['id']
        caption_cues = candidate.get('captions')
        if caption_cues is None:
            if transcript is not None:
                caption_cues = captions_from_transcript(transcript, candidate)
            elif candidate.get('subtitles'):
                caption_cues = read_srt(candidate['subtitles'], candidate['durationSeconds'])
            else:
                raise ValueError('Cached candidate captions missing; regeneration never calls paid providers')
        caption_cues = validate_captions(caption_cues, candidate['durationSeconds'])
        clip = dict(manifest)
        clip['clip'] = {'source': str(source), 'startSeconds': candidate['startSeconds'],
                        'durationSeconds': candidate['durationSeconds']}
        clip.update(speed=1, musicId='none', introEnabled=False, endingEnabled=False,
                    endingTexts=[], title='', storyboardOrder=['body'], removeSilence=False)
        clip['segments'] = [{'kind': 'sermon'}]
        # STEP02 speech-only previews never inherit final music settings.
        clip.pop('musicStartSeconds', None)
        clip.pop('musicVolume', None)
        for key in ('endingTitles', 'endingBackgroundIds', 'endingFontIds', 'endingFontSizes',
                    'endingDurations', 'endingTransitions'):
            clip.pop(key, None)
        filename = 'preview-' + identity + '.mp4'
        output = job / filename
        old = next((row for row in cached if row['id'] == identity), {})
        reusable = (old.get('previewVersion') == PREVIEW_VERSION and output.exists() and
                    all(old.get(key) == candidate[key] for key in ('startSeconds', 'durationSeconds')))
        if reusable:
            checked = probe(output)
            reusable = (all(any(stream['codec_type'] == kind for stream in checked['streams'])
                            for kind in ('video', 'audio')) and
                        abs(float(checked['format']['duration']) - candidate['durationSeconds']) <= 0.15)
        if not reusable:
            progress('rendering_candidate_' + identity, 0)
            # Render separately so old private previews remain intact on failure.
            staging_root = job / '.step02-v2'
            staging_root.mkdir(mode=0o700, exist_ok=True)
            # Completion records derive their identity from the output directory.
            # Preserve the job ID even while publishing through private staging.
            staging = staging_root / job.name
            staging.mkdir(mode=0o700, exist_ok=True)
            target = staging / filename
            if target.exists():
                target.unlink()
            render(clip, target, progress=lambda value: progress('rendering_candidate_' + identity, value))
            os.replace(target, output)
            for suffix in ('.metrics.json', '.completion.json'):
                artifact = target.with_suffix(suffix)
                if artifact.exists():
                    os.replace(artifact, output.with_suffix(suffix))
        metadata = dict(candidate, **normalize_storyboard_snapshot(manifest))
        metadata.pop('musicStartSeconds', None)
        metadata.pop('musicVolume', None)
        # Real body-only media is the candidate preview's audible speech clock.
        # Never pass through AI/request-provided loudness values.
        from audio_loudness import measure_loudness
        metadata.pop('speechLoudnessDb', None)
        speech_loudness = measure_loudness(output)
        if speech_loudness is not None:
            metadata['speechLoudnessDb'] = speech_loudness
        metadata.update(previewFile=filename, previewVersion=PREVIEW_VERSION,
                        speed=1, musicId='none', backgroundId=manifest['backgroundId'],
                        fontId=manifest.get('fontId', 'nanum-gothic'),
                        introEnabled=False, endingEnabled=False, endingTexts=[],
                        storyboardOrder=['body'], captions=caption_cues, captionsRevision=0)
        metadata.pop('endingTitles', None)
        # Presentation-only pages keep the editable cue text and clocks intact.
        from caption_timing import timing_units, timed_pages
        try:
            observed = job / 'caption-timing.json'
            document = (json.loads(observed.read_text()) if observed.is_file() else
                        {'clock': 'source', 'segments': json.loads((job / 'transcript.source.json').read_text())})
            units = timing_units(document, candidate['startSeconds'], candidate['durationSeconds'])
            resolved = [timed_pages(cue, units) for cue in caption_cues]
            if caption_cues and all(page is not None for page in resolved):
                metadata['timedCaptions'] = [page for group in resolved for page in group]
                metadata['timedCaptionsSource'] = caption_cues
        except (OSError, ValueError, TypeError, KeyError):
            pass  # Legacy coarse transcripts keep an explicitly approximate preview.
        candidates.append(metadata)
    save(job / 'candidates.json', candidates)
    return candidates


def final_manifest(job, manifest, candidates, selection, *, review_dir=None, review_preview=None):
    """One storyboard contract for final and private human-review renders."""
    selection = validate_selection(selection, candidates)
    selected = next(c for c in candidates if c['id'] == selection['candidateId'])
    final = dict(manifest)
    final.update(selection)
    design = selection.get('design', {})
    if 'endingTexts' in design and 'endingTitles' not in design:
        final.pop('endingTitles', None)
    final.update(design)
    final['clip'] = {'source': manifest['clip']['source'],
                     'startSeconds': selected['startSeconds'],
                     'durationSeconds': selected['durationSeconds']}
    captions_target = (review_dir or job) / ('captions.srt' if review_dir else 'final-captions.srt')
    apply_captions(final['clip'], selected, selection, captions_target)
    if review_dir is not None and selection.get('bodyPreviewRevision') and review_preview is None:
        raise ValueError('Private review requires its frozen body preview manifest')
    preview = final_preview(job, selection) if review_dir is None else review_preview
    if preview is not None and selection['removeSilence']:
        final['clip']['keepRanges'] = preview['clip']['keepRanges']
    return final


def execute(job, mode):
    from project_lifecycle import execute_locked
    return execute_locked(job, lambda: _execute(job, mode))


def _execute(job, mode):
    if mode == 'ai-design':
        from ai_design_queue import execute_design
        return execute_design(job)
    if mode in ('download', 'analysis'):
        from source_analysis import execute_source
        return execute_source(job, mode)
    if mode == 'enrich-endings':
        from ending_suggestions import enrich_job
        enrich_job(job)
        return
    manifest = json.loads((job / 'manifest.json').read_text())
    manifest['introEnabled'] = normalize_intro(manifest)
    manifest['fontId'] = normalize_font(manifest)
    slide_options = normalize_storyboard_snapshot(manifest)
    manifest.update(slide_options)
    state_path = job / 'pipeline-state.json'
    current_stage = 'starting_analysis' if mode == 'analyze' else 'rendering_final'
    def progress(stage, value, extra=None):
        from project_lifecycle import check_execution_cancelled
        check_execution_cancelled()
        nonlocal current_stage
        current_stage = stage
        state = {'id': job.name, 'status': 'rendering' if mode == 'final' else 'analyzing',
                 'stage': stage, 'progress': value}
        state.update(extra or {})
        save(state_path, state)
    try:
        if mode == 'analyze':
            require_configured()
            source = job / 'source'
            if manifest.get('sourceType') == 'youtube' and not source.exists():
                stage = ('preparing_source' if os.environ.get('YOUTUBE_DOWNLOAD_PROVIDER') == 'rapidapi'
                         else 'downloading_source')
                progress(stage, None)
                download(manifest.get('youtubeUrl'), job, progress=progress)
            progress('inspecting_source', None)
            info = probe(source)
            duration = float(info['format']['duration'])
            if not math.isfinite(duration) or not 108 <= duration <= MAX_DURATION:
                raise ValueError('Source must be 108 seconds to four hours for three distinct excerpts')
            if not any(s['codec_type'] == 'audio' for s in info['streams']):
                raise ValueError('Source has no audio stream')
            progress('reading_captions', None)
            transcript = captions(job, duration) if manifest.get('sourceType') == 'youtube' else None
            if transcript is None:
                transcript = transcribe(source, job, duration, progress)
            save(job / 'transcript.source.json', transcript)
            from caption_correction import correct
            if not (job / 'candidates.json').exists():
                transcript = correct(transcript, job, allow_generate=True, progress=progress)
            chosen = choose(transcript, duration, job, progress)
            from ending_suggestions import suggest
            progress('suggesting_endings', None)
            chosen = suggest(chosen, transcript, job, allow_generate=True)
            candidates = render_candidates(job, manifest, chosen, progress, transcript)
            save(state_path, {'id': job.name, 'status': 'awaiting_selection',
                              'stage': 'candidates_ready', 'progress': 100, 'candidates': candidates})
        elif mode == 'regenerate':
            # Explicit cache-only maintenance phase; never download, choose or transcribe.
            if (job / 'selection.snapshot.json').exists():
                raise ValueError('Cannot regenerate candidates after final selection is snapshotted')
            if not (job / 'source').is_file():
                raise ValueError('Retained source is required for cache-only regeneration')
            cache = job / 'candidates.json'
            if not cache.exists():
                cache = job / 'chosen.json'
            chosen = json.loads(cache.read_text())
            if (not isinstance(chosen, list) or any(not isinstance(row, dict) for row in chosen)
                    or [row.get('id') for row in chosen] != ['1', '2', '3']):
                raise ValueError('Three cached chosen candidates are required')
            # Reuse the live-selection range/distinctness contract, but retain
            # the complete cached records (manual captions, revisions/design).
            # Each render still checks the actual retained-source duration.
            validate_candidates(chosen, MAX_DURATION)
            transcript = None
            if any('captions' not in row and not row.get('subtitles') for row in chosen):
                source_transcript = job / 'transcript.source.json'
                if source_transcript.exists():
                    transcript = json.loads(source_transcript.read_text())
                else:
                    from ai_provider import CHUNK_SECONDS
                    transcript = []
                    for path in sorted(job.glob('transcript-[0-9][0-9][0-9].json')):
                        offset = int(path.stem.split('-')[1]) * CHUNK_SECONDS
                        for segment in json.loads(path.read_text()).get('segments', []):
                            transcript.append(dict(segment, start=segment['start'] + offset,
                                                   end=segment['end'] + offset))
                    if not transcript and list(job.glob('*.json3')):
                        duration = float(probe(job / 'source')['format']['duration'])
                        transcript = captions(job, duration)
                    if not transcript:
                        raise ValueError('Cached transcripts required; regeneration never calls paid providers')
                from caption_correction import correct
                transcript = correct(transcript, job, allow_generate=False)
            from ending_suggestions import cached_transcript, suggest
            ending_transcript = transcript
            if ending_transcript is None:
                try:
                    ending_transcript = cached_transcript(job)
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            chosen = suggest(chosen, ending_transcript, job, allow_generate=False)
            candidates = render_candidates(job, manifest, chosen, progress, transcript)
            save(state_path, {'id': job.name, 'status': 'awaiting_selection',
                              'stage': 'candidates_ready', 'progress': 100, 'candidates': candidates})
        elif mode == 'preview':
            render_preview(job)
        elif mode == 'final':
            candidates = json.loads((job / 'candidates.json').read_text())
            selection = validate_selection(json.loads((job / 'selection.snapshot.json').read_text()), candidates)
            final = final_manifest(job, manifest, candidates, selection)
            save(job / 'final-render-manifest.json', final)
            if not (job / 'preview.mp4').exists():
                render(final, job / 'preview.mp4', progress=lambda value: progress('rendering_final', value))
            save(state_path, {'id': job.name, 'status': 'completed', 'stage': 'completed',
                              'progress': 100, 'candidates': candidates})
        else:
            raise ValueError('Unknown pipeline phase')
    except Exception as exc:
        error_details = {'errorCode': exc.code} if isinstance(exc, YouTubeIngestionError) else {}
        save(state_path, {'id': job.name, 'status': 'failed', 'stage': 'failed',
                          'failedStage': current_stage, 'progress': None,
                          'error': str(exc)[:500], **error_details})
        raise


if __name__ == '__main__':
    execute(Path(sys.argv[1]), sys.argv[2])
