"""Render a local private preview with optional verified offline music.

Input subtitles must be clip-relative SRT; speed and retained ranges share a clock.
Use run-limited.sh on Linux to enforce aggregate resource limits.
"""
import argparse
import fcntl
import json
import math
from pathlib import Path
import resource
import shutil
import subprocess
import tempfile
import time

from slide_timing import normalize_timing, timeline, video_graph
from body_edit import normalize_silence, validate_ranges, detect_ranges, trim_filters, retime_srt
from review_handoff import persist_completion, utcnow, validate_record
from music_catalog import (attribution, music_path, normalize_music, normalize_speed,
                           normalize_music_start, normalize_music_volume)
from music_envelope import envelope, volume_filter, append_music_input
from audio_loudness import measure_loudness, measured_music, normalization, speech_filter
from ending_slide import (BACKGROUND_PATHS, DEFAULT_ENDING_SIZE, FONT_OPTIONS, korean_font, normalize_background,
                          normalize_endings, normalize_intro, normalize_font, normalize_ending_enabled,
                          normalize_source_published_date, normalize_intro_church,
                          normalize_slide_options, normalize_raw_endings, normalize_storyboard,
                          normalize_ending_parts, read_settings, wrap_text, write_ass,
                          write_ending_ass)


def number(value, name, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"{name} out of range")
    return value


def speech_boundary_fade(body_duration):
    """One fade pair on the final speech clock, never per kept range or on BGM."""
    if type(body_duration) not in (int, float) or not math.isfinite(body_duration) or body_duration <= 0:
        raise ValueError('Invalid speech duration')
    # Very short speech keeps nonoverlapping ramps with the same in/out ratio.
    scale = min(1.0, body_duration / (.08 + .15))
    fade_in, fade_out = .08 * scale, .15 * scale
    start = max(0.0, body_duration - fade_out)
    return (f'afade=t=in:st=0:d={fade_in:.9f},'
            f'afade=t=out:st={start:.9f}:d={fade_out:.9f}')


def media(path):
    p = Path(path).resolve(strict=True)
    if not p.is_file() or not p.stat().st_size:
        raise ValueError(f"Missing/empty media: {p}")
    return p


def probe(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(path),
    ]))


def validate(job):
    if job.get("status") != "ready":
        raise ValueError("Composition is not ready")
    if job.get("upload") != {"privacyStatus": "private", "autoPublish": False}:
        raise ValueError("Only private review manifests are accepted")
    segments = job["segments"]
    kinds = [s["kind"] for s in segments]
    normalize_endings(job)
    normalize_slide_options(job)
    normalize_timing(job)
    normalize_font(job)
    normalize_background(job)
    normalize_intro(job)
    normalize_source_published_date(job)
    normalize_intro_church(job)
    normalize_silence(job)
    normalize_storyboard(job)
    normalize_speed(job)
    normalize_music(job)
    if kinds != ['sermon']:
        if kinds not in (["title_card", "sermon", "ending_card"],
                         ["title_card", "sermon", "ending_card", "ending_card"]):
            raise ValueError("Expected sermon or legacy title/sermon/ending cards")
        if segments[0]["durationSeconds"] != 1:
            raise ValueError("Title must last 1 second")
        active_cards = segments[2:] if normalize_ending_enabled(job) else []
        for card in [segments[0], *active_cards]:
            media(card["image"])
        for card in segments[2:]:
            number(card["durationSeconds"], "card duration", 2, 4)
    clip = job["clip"]
    source = media(clip["source"])
    start = number(clip["startSeconds"], "clip start", 0, 86400)
    # Preserve legacy 31-second manifests; new AI candidates require at least 36.
    duration = number(clip["durationSeconds"], "clip duration", 31, 120)
    info = probe(source)
    types = {s["codec_type"] for s in info["streams"]}
    if "audio" not in types:
        raise ValueError("Source needs an audio stream")
    if start + duration > float(info["format"]["duration"]) + 0.05:
        raise ValueError("Clip extends beyond source")
    if clip.get("subtitles"):
        media(clip["subtitles"])
    return source, start, duration


def render(job, output, settings_wait=0, progress=None, *, review=False):
    from project_lifecycle import check_execution_cancelled
    check_execution_cancelled()
    job = dict(job)
    if job.get('useAdminEndingText') and 'endingTexts' not in job:
        settings = Path(output).parent / 'ending-settings.json'
        deadline = time.monotonic() + settings_wait
        while not settings.exists() and time.monotonic() < deadline:
            time.sleep(1)
        # The root worker snapshots once per job; missing/unreadable is an error.
        job['endingText'] = read_settings(settings, job_id=Path(output).parent.name,
                                         requested_at=job.get('requestedAt'))
    source, start, duration = validate(job)
    output = Path(output).resolve()
    if output.exists():
        raise ValueError("Output already exists; refusing to overwrite")
    output.parent.mkdir(parents=True, exist_ok=True)
    completion = output.with_suffix('.completion.json')
    if completion.exists():
        record = json.loads(completion.read_text())
        validate_record(record, output.parent.name)
    segments = job["segments"]
    legacy = segments[0]['kind'] == 'title_card'
    ending_enabled = normalize_ending_enabled(job)
    cards = segments[2:] if legacy and ending_enabled else []
    ending_texts = normalize_endings(job)
    raw_endings = normalize_raw_endings(job)
    raw_parts = normalize_ending_parts(job)
    active_parts = [pair for pair in raw_parts if any(pair)]
    # Timeline presence is separate from the persisted, body-only raw array.
    ending_presence = [heading or body for heading, body in raw_parts]
    storyboard_order = normalize_storyboard(job)
    rendered_endings = {f'ending-{raw_index}': index for index, raw_index in
                        enumerate(i for i, text in enumerate(ending_presence) if text)}
    timing = normalize_timing(job)
    ending_seconds = [value if value is not None else timing['endingDurationSeconds']
                      for text, value in zip(ending_presence,
                          timing.get('endingDurations', [None] * len(raw_endings))) if text]
    background_id = normalize_background(job)
    font_id = normalize_font(job)
    slide_options = normalize_slide_options(job)
    ending_backgrounds = slide_options.get('endingBackgroundIds')
    intro_font = slide_options['introFontId'] or font_id
    intro_background = slide_options['introBackgroundId'] or background_id
    ending_fonts = [value or font_id for value in
                    slide_options.get('endingFontIds', [None] * len(ending_texts))]
    # New snapshots carry explicit alignment; absent legacy styles retain 54/center.
    default_ending_size = DEFAULT_ENDING_SIZE if 'endingTextAlign' in job else 54
    ending_sizes = [value if value is not None else default_ending_size for value in
                    slide_options.get('endingFontSizes', [None] * len(ending_texts))]
    resolved_backgrounds = ([value or background_id for value in ending_backgrounds]
                            if ending_backgrounds is not None
                            else [background_id] * len(ending_texts))
    # Keep the raw storyboard/styles in metrics and snapshots. Only the active
    # render view drops endings, before input indices and timeline are computed.
    active_order = storyboard_order
    if not ending_enabled:
        active_order = [token for token in storyboard_order if not token.startswith('ending-')]
        ending_texts, ending_seconds = [], []
        ending_fonts, ending_sizes, resolved_backgrounds = [], [], []
        rendered_endings = {}
    intro_enabled = normalize_intro(job)
    intro_seconds = timing['introDurationSeconds'] if intro_enabled else 0
    # Legacy direct render manifests retain their historical 1x clock. New
    # body/final queue requests normalize missing speed to 1.2 before rendering.
    speed = normalize_speed({'speed': job.get('speed', 1)})
    music = music_path(job)
    music_credit = attribution(job)
    music_start = normalize_music_start(job)
    music_volume = normalize_music_volume(job)
    music_duration = None
    if music is not None:
        try:
            music_info = probe(music)
            music_duration = float(music_info['format']['duration'])
            if (not math.isfinite(music_duration) or music_duration <= 0 or
                    not any(stream['codec_type'] == 'audio' for stream in music_info['streams'])):
                raise ValueError('Invalid music stream')
        except (OSError, ValueError, TypeError, KeyError, OverflowError, subprocess.SubprocessError):
            raise ValueError('Selected music duration could not be verified') from None
        normalize_music_start(job, music_duration)
    has_video = any(s['codec_type'] == 'video' for s in probe(source)['streams'])
    remove_silence = normalize_silence(job)
    ranges = ([[0.0, duration]] if not remove_silence else
              validate_ranges(job['clip']['keepRanges'], duration) if 'keepRanges' in job['clip'] else
              detect_ranges(source, start, duration))
    body_duration = sum(end - begin for begin, end in ranges) / speed
    items, starts, total = timeline(active_order, ending_presence, timing,
                                    body_duration + sum(c['durationSeconds'] for c in cards))
    from review_handoff import AUTOMATION_ID
    automatic_final = (not review and output.name == 'preview.mp4'
                       and AUTOMATION_ID.fullmatch(output.parent.name) is not None)
    if automatic_final and not 60 <= total <= 120:
        raise ValueError('자동 쇼츠의 편집 후 길이가 60~120초 범위를 벗어났습니다.')
    body_start = starts['body']
    music_envelope = None
    music_normalization = None
    # All jobs using this Unix account share one lock, even across output folders.
    lock = Path.home() / ".sermon-shorts-render.lock"
    with lock.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if music is not None:
            # Measure real selected speech, including retained ranges and speed,
            # before padding/delay. Request metadata is never trusted as analysis.
            speech_loudness = measure_loudness(source, start=start, duration=duration,
                                               ranges=ranges if remove_silence else None,
                                               speed=speed)
            music_loudness = measured_music(music)
            music_normalization = normalization(speech_loudness, music_loudness, music_volume)
            music_envelope = envelope(total, body_start, body_duration, music_volume,
                                      effective_gain=music_normalization['effectiveGain'])
        with tempfile.TemporaryDirectory(prefix="shorts-", dir=output.parent) as tmp:
            work = Path(tmp)
            cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "warning",
                   "-filter_complex_threads", "1", "-threads", "2",
                   "-ss", str(start), "-t", str(duration), "-i", str(source)]
            image_cards = [segments[0], *cards] if legacy else []
            for card in image_cards:
                cmd += ["-loop", "1", "-framerate", "30", "-t",
                        str(card["durationSeconds"]), "-i", str(media(card["image"]))]
            # Resolve only the fixed selected asset, and only when a slide is needed.
            for ending_background, seconds in zip(resolved_backgrounds, ending_seconds):
                background = media(BACKGROUND_PATHS[ending_background])
                cmd += ['-loop', '1', '-framerate', '30', '-t', str(seconds), '-i', str(background)]
            if intro_enabled:
                background = media(BACKGROUND_PATHS[intro_background])
                cmd += ['-loop', '1', '-framerate', '30', '-t', str(intro_seconds), '-i', str(background)]
            music_filters = []
            music_input_count = 0
            if music is not None:
                music_index = 1 + len(image_cards) + len(ending_texts) + int(intro_enabled)
                music_filters = append_music_input(cmd, music, music_start, music_duration,
                                                  total, music_index)
                music_input_count = 1 + int(total > music_duration - music_start)
            if not has_video:
                cmd += ['-loop', '1', '-framerate', '30', '-t', str(body_duration),
                        '-i', str(media(BACKGROUND_PATHS[background_id]))]
            fit = ("scale=1080:1920:force_original_aspect_ratio=decrease,"
                   "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black,setsar=1,"
                   "fps=30,format=yuv420p,setpts=PTS-STARTPTS")
            body_index = 1 + len(image_cards) + len(ending_texts) + int(intro_enabled) + music_input_count
            filters = trim_filters(ranges, video=has_video) if remove_silence else []
            video_source = '[bodyv]' if remove_silence else '[0:v:0]'
            filters += ([f"{video_source}{fit},setpts=PTS/{speed}[body]"] if has_video else
                        [f"[{body_index}:v]scale=1080:1920:force_original_aspect_ratio=increase,"
                         "crop=1080:1920,setsar=1,fps=30,format=yuv420p,"
                         f"trim=duration={body_duration},setpts=PTS-STARTPTS[body]"])
            if legacy:
                filters += [f"[1:v]{fit}[title]",
                            "[body][title]overlay=eof_action=pass:enable='lt(t,1)'[opened]"]
            else:
                # Fixed black title/caption bands also protect portrait sources.
                filters.append('[body]drawbox=x=0:y=0:w=iw:h=652:color=black:t=fill,'
                               'drawbox=x=0:y=1268:w=iw:h=652:color=black:t=fill[opened]')
            # Copy the discovered font to a fixed filter-safe filename. All text
            # comes from UTF-8 files, with FFmpeg expansions disabled.
            church = normalize_intro_church(job)
            published = normalize_source_published_date(job)
            body_header = job.get('title') or church or published
            if intro_enabled or body_header or ending_texts or job['clip'].get('subtitles'):
                (work / 'fonts').mkdir()
                required_fonts = {font_id, *ending_fonts}
                if intro_enabled:
                    required_fonts.add(intro_font)
                for selected_font in sorted(required_fonts):
                    filename = 'font.ttf' if selected_font == font_id else selected_font + '.ttf'
                    shutil.copyfile(korean_font(selected_font), work / 'fonts' / filename)
            from body_fonts import normalize_body_fonts
            body_fonts = normalize_body_fonts(job)
            if body_header:
                write_ass(work / 'title.ass', job.get('title') or '', title=True, font_id=font_id,
                          font_size=body_fonts['bodyTitleFontSize'],
                          source_published_date=published, intro_church_name=church)
                filters.append('[opened]ass=title.ass:fontsdir=fonts[text]')
            else:
                filters.append('[opened]null[text]')
            caption_timing = {'mode': 'none', 'pages': 0}
            if job["clip"].get("subtitles"):
                from caption_timing import prepare_captions
                subtitle_source = media(job['clip']['subtitles'])
                # Resolve text pages on the ORIGINAL clip clock. Paginating
                # after silence cuts restarts long-cue text at every kept range.
                caption_timing = prepare_captions(
                    subtitle_source, work / 'paged.srt', duration, clip_start=start,
                    timing_path=(media(job['clip']['captionTiming'])
                                 if job['clip'].get('captionTiming') else None),
                    cached_transcript=source.parent / 'transcript.source.json',
                    require_timing=job['clip'].get('requireCaptionTiming', False),
                    font_size=body_fonts['bodyCaptionFontSize'])
                if caption_timing['approximateCues']:
                    import warnings
                    warnings.warn('Caption pagination remains approximate: provide real '
                                  'word/segment timing for long reviewed cues', RuntimeWarning)
                if remove_silence:
                    # Compact the source clock; the existing caption/body clock
                    # conversion below applies speed exactly once.
                    retime_srt(work / 'paged.srt', work / 'clip.srt', ranges, 1)
                else:
                    shutil.copyfile(work / 'paged.srt', work / 'clip.srt')
                family = FONT_OPTIONS[font_id][1]
                # SRT timestamps are source-relative. Burn captions on that
                # clock, then return to the sped-up, body-local timeline.
                caption_clock = f'setpts=PTS*{speed},' if speed != 1 else ''
                body_clock = f',setpts=PTS/{speed}' if speed != 1 else ''
                if (work / 'clip.srt').stat().st_size:
                    from caption_layout import write_caption_ass
                    write_caption_ass(work / 'clip.srt', work / 'captions.ass',
                                      sum(right - left for left, right in ranges), family, pre_paged=True,
                                      font_size=body_fonts['bodyCaptionFontSize'])
                    filters.append(f"[text]{caption_clock}ass=captions.ass:fontsdir=fonts"
                                   f"{body_clock}[main]")
                else:
                    filters.append('[text]null[main]')
            else:
                filters.append("[text]null[main]")
            if intro_enabled:
                intro_index = 1 + len(image_cards) + len(ending_texts)
                write_ass(work / 'intro.ass', wrap_text(job.get('title') or '', line_units=22),
                          intro=True, font_id=intro_font,
                          font_size=slide_options['introFontSize'],
                          source_published_date=normalize_source_published_date(job),
                          intro_church_name=normalize_intro_church(job))
                intro_text = ',ass=intro.ass:fontsdir=fonts'
                filters.append(f'[{intro_index}:v]'
                               'scale=1080:1920:force_original_aspect_ratio=increase,'
                               'crop=1080:1920,setsar=1,fps=30,format=yuv420p,'
                               f'trim=duration={intro_seconds},setpts=PTS-STARTPTS,'
                               'drawbox=x=0:y=0:w=iw:h=ih:color=black@0.58:t=fill'
                               f'{intro_text}[intro]')
            for i, card in enumerate(cards, 2):
                filters.append(f"[{i}:v]{fit},trim=duration={card['durationSeconds']}[c{i}]")
            for index, ending_text in enumerate(ending_texts):
                text_file = f'ending-{index + 1}.ass'
                heading, body = active_parts[index]
                write_ending_ass(work / text_file, heading, body,
                                 font_id=ending_fonts[index], font_size=ending_sizes[index],
                                 explicit='endingTitles' in job,
                                 text_align=slide_options.get('endingTextAlign', 'center'))
                filters.append(f'[{len(image_cards) + 1 + index}:v]'
                               'scale=1080:1920:force_original_aspect_ratio=increase,'
                               'crop=1080:1920,setsar=1,fps=30,format=yuv420p,'
                               f'trim=duration={ending_seconds[index]},setpts=PTS-STARTPTS,'
                               'drawbox=x=0:y=0:w=iw:h=ih:color=black@0.45:t=fill,'
                               f'ass={text_file}:fontsdir=fonts[ending{index}]')
            # Legacy image cards remain attached to the body; text slides use
            # raw identities while FFmpeg inputs retain compact nonblank indices.
            labels = []
            for token in storyboard_order:
                if token == 'intro':
                    labels.append('[intro]')
                elif token == 'body':
                    labels += ['[main]', *[f'[c{i}]' for i in range(2, 2 + len(cards))]]
                elif token in rendered_endings:
                    labels.append(f'[ending{rendered_endings[token]}]')
            if cards and any(effect != 'none' for _, _, effect in items[:-1]):
                body_labels = ['[main]', *[f'[c{i}]' for i in range(2, 2 + len(cards))]]
                filters.append(''.join(body_labels) +
                               f'concat=n={len(body_labels)}:v=1:a=0[legacybody]')
                labels = [('[legacybody]' if token == 'body' else '[intro]' if token == 'intro'
                           else f'[ending{rendered_endings[token]}]') for token, _, _ in items]
            if cards and all(effect == 'none' for _, _, effect in items[:-1]):
                filters.append(''.join(labels) + f'concat=n={len(labels)}:v=1:a=0[v]')
            else:
                filters.extend(video_graph(items, labels))
            audio_label = 'speech' if music is not None else 'a'
            delay_ms = f'{body_start * 1000:.6f}'.rstrip('0').rstrip('.')
            delay = f',adelay={delay_ms}:all=1' if body_start else ''
            audio_source = '[bodya]' if remove_silence else '[0:a:0]'
            # atempo can emit NOPTS on its first frame. Normalize by emitted
            # samples before fades/delay/amix so the intro music is not discarded.
            filters.append(f"{audio_source}{speech_filter(speed)},asetpts=N/SR/TB,"
                           f"{speech_boundary_fade(body_duration)}{delay},asetpts=N/SR/TB,apad,"
                           f"atrim=duration={total}[{audio_label}]")
            if music is not None:
                filters.extend(music_filters)
                filters.append('[musicraw]' + volume_filter(music_envelope) + '[bed]')
                filters.append('[speech][bed]amix=inputs=2:duration=first:normalize=0,'
                               'alimiter=limit=0.95:level=false:latency=true[a]')
            # Materialize timestamp gaps as samples before AAC encoding. A packet
            # clock gap can otherwise play differently across browser decoders.
            filters.append('[a]aresample=async=1:first_pts=0[continuousa]')
            video_map = '[v]'
            from review_handoff import TELEGRAM_JOB
            if review or TELEGRAM_JOB.fullmatch(output.parent.name):
                # Preserve native 1080p; bound bitrate below Bot API's 50 MB limit.
                bitrate = max(250, min(6000, int(46_000_000 * 8 / total / 1000) - 160))
                cmd += ['-maxrate', f'{bitrate}k', '-bufsize', f'{bitrate * 2}k']
            cmd += ["-filter_complex", ";".join(filters), "-map", video_map, "-map", "[continuousa]",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                    "-threads", "2", "-c:a", "aac", "-b:a", "128k",
                    "-t", str(total), "-movflags", "+faststart", str(work / "preview.mp4")]
            before = resource.getrusage(resource.RUSAGE_CHILDREN)
            began = time.monotonic()
            if progress is None:
                subprocess.run(cmd, cwd=work, check=True, timeout=900)
            else:
                import selectors
                # FFmpeg emits actual encoded timestamps, not timer-based estimates.
                cmd[1:1] = ['-progress', 'pipe:1', '-stats_period', '1']
                with subprocess.Popen(cmd, cwd=work, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True) as process:
                    selector = selectors.DefaultSelector()
                    selector.register(process.stdout, selectors.EVENT_READ)
                    try:
                        while process.poll() is None:
                            check_execution_cancelled()
                            if time.monotonic() - began > 900:
                                process.kill()
                                raise subprocess.TimeoutExpired(cmd, 900)
                            for key, _ in selector.select(timeout=1):
                                line = key.fileobj.readline().strip()
                                if line.startswith('out_time_us='):
                                    value = line.partition('=')[2]
                                    if value.isdigit():
                                        progress(min(99, float(value) / 1000000 / total * 100))
                        if process.returncode:
                            raise subprocess.CalledProcessError(process.returncode, cmd)
                    finally:
                        selector.close()
                        if process.poll() is None:
                            process.kill()
            if progress:
                progress(100)
            elapsed = time.monotonic() - began
            after = resource.getrusage(resource.RUSAGE_CHILDREN)
            result = probe(work / "preview.mp4")
            if not any(stream['codec_type'] == 'audio' for stream in result['streams']):
                raise RuntimeError('Output audio stream missing')
            video = next(s for s in result["streams"] if s["codec_type"] == "video")
            actual = float(result["format"]["duration"])
            if automatic_final and not 60 <= actual <= 120:
                raise RuntimeError('자동 쇼츠의 실제 파일 길이가 60~120초 범위를 벗어났습니다.')
            dimensions = (1080, 1920)
            if (video["width"], video["height"]) != dimensions or abs(actual-total) > 0.15:
                raise RuntimeError("Output dimensions/duration failed verification")
            if review and (work / 'preview.mp4').stat().st_size >= 49_000_000:
                raise RuntimeError('Review exceeds private Telegram delivery limit')
            # Atomic, non-overwriting publication after validation.
            import os
            (work / 'preview.mp4').chmod(0o600)
            check_execution_cancelled()
            # Private Telegram previews never acquire final retention/completion receipts.
            completion_record = {} if review else persist_completion(
                output, job.get('title', ''), extra={
                    'musicId': normalize_music(job), 'musicStartSeconds': music_start,
                    'musicVolume': music_volume, 'musicAttribution': music_credit,
                    'sourceJobId': job.get('parentId', job.get('id'))})
            size = (work / 'preview.mp4').stat().st_size
            os.link(work / "preview.mp4", output)
            metrics = {"output": str(output), "durationSeconds": actual,
                       "wallSeconds": round(elapsed, 2),
                       "cpuSeconds": round(after.ru_utime + after.ru_stime -
                                           before.ru_utime - before.ru_stime, 2),
                       "maxChildRssKiB": after.ru_maxrss,
                       "bytes": size, "musicIncluded": music is not None,
                       "musicId": normalize_music(job), "musicAttribution": music_credit,
                       "musicStartSeconds": music_start, "musicEnvelope": music_envelope,
                       "musicVolume": music_volume,
                       "musicNormalization": music_normalization,
                       "musicDurationSeconds": music_duration,
                       "completedAt": completion_record.get('completedAt'),
                       "renderPurpose": 'telegram-review' if review else 'final',
                       "expiresAt": None,
                       "endingText": ending_texts[0] if ending_texts else '',
                       "endingTexts": raw_endings,
                       **({'endingTitles': [heading for heading, _ in raw_parts]}
                          if 'endingTitles' in job else {}),
                       "endingEnabled": ending_enabled,
                       "backgroundId": background_id,
                       "fontId": font_id,
                       "endingBackgroundIds": [value or background_id for value in
                           job.get('endingBackgroundIds', [None] * len(raw_endings))],
                       "introFontId": intro_font,
                       "introFontSize": slide_options['introFontSize'],
                       "introBackgroundId": intro_background,
                       "endingFontIds": [value or font_id for value in
                           job.get('endingFontIds', [None] * len(raw_endings))],
                       "endingFontSizes": [value if value is not None else default_ending_size for value in
                           job.get('endingFontSizes', [None] * len(raw_endings))],
                       "endingTextAlign": slide_options.get('endingTextAlign', 'center'),
                       "introEnabled": intro_enabled,
                       "sourcePublishedDate": normalize_source_published_date(job),
                       "introChurchName": normalize_intro_church(job),
                       "storyboardOrder": storyboard_order,
                       **timing,
                       "bodyStartSeconds": body_start,
                       "speed": speed, "silenceRemoval": remove_silence,
                       "removeSilence": remove_silence, "bodyDurationSeconds": body_duration,
                       "keepRanges": ranges, "captionTiming": caption_timing, **body_fonts,
                       "testFixture": job.get("testFixture", False)}
            output.with_suffix(".metrics.json").write_text(json.dumps(metrics, indent=2))
            return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument('--settings-wait', type=int, default=0)
    args = parser.parse_args()
    print(json.dumps(render(json.loads(args.manifest.read_text()), args.output,
                            settings_wait=args.settings_wait), indent=2))
