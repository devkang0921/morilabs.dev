"""Uniform manual BGM gain on the final clock, with global edge fades only."""
import math

from music_catalog import DEFAULT_MUSIC_VOLUME, normalize_music_volume

# Compatibility aliases: body and slides now share the selected gain.
SLIDE_GAIN = BODY_GAIN = DEFAULT_MUSIC_VOLUME
FADE_IN_SECONDS = 0.8
FADE_OUT_SECONDS = 1.2


def envelope(total, body_start, body_duration, music_volume=DEFAULT_MUSIC_VOLUME,
             *, effective_gain=None):
    """Preserve the exact body clock for metrics, never for gain ducking."""
    values = (total, body_start, body_duration)
    if (any(isinstance(value, bool) or not isinstance(value, (int, float)) or
            not math.isfinite(value) for value in values) or
            total <= 0 or body_start < 0 or body_duration <= 0 or
            body_start + body_duration > total + 1e-6):
        raise ValueError('Invalid final music timeline')
    body_end = min(total, body_start + body_duration)
    manual = normalize_music_volume({'musicVolume': music_volume})
    gain = manual if effective_gain is None else effective_gain
    if (isinstance(gain, bool) or not isinstance(gain, (int, float))
            or not math.isfinite(gain) or not 0 <= gain <= 4):
        raise ValueError('Invalid effective music gain')
    return {'version': 3, 'musicVolume': manual, 'effectiveGain': gain,
            'slideGain': gain, 'bodyGain': gain,
            'bodyStartSeconds': body_start, 'bodyEndSeconds': body_end,
            'fadeInSeconds': min(FADE_IN_SECONDS, total / 2),
            'fadeOutSeconds': min(FADE_OUT_SECONDS, total / 2),
            'durationSeconds': total}


def gain_at(settings, seconds):
    """Reference amplitude for measurements, including quarter-sine edge fades."""
    if not 0 <= seconds <= settings['durationSeconds']:
        return 0.0
    gain = settings.get('effectiveGain', settings['musicVolume'])
    fade_in = math.sin(min(1, seconds / settings['fadeInSeconds']) * math.pi / 2)
    fade_out = math.sin(min(1, (settings['durationSeconds'] - seconds) /
                           settings['fadeOutSeconds']) * math.pi / 2)
    return gain * fade_in * fade_out


def volume_filter(settings):
    # Constant gain cannot accidentally switch at body/slide boundaries or NAN t.
    return (f"volume={settings.get('effectiveGain', settings['musicVolume'])},"
            f"afade=t=in:st=0:d={settings['fadeInSeconds']:.9f}:curve=qsin,"
            f"afade=t=out:st={settings['durationSeconds'] - settings['fadeOutSeconds']:.9f}"
            f":d={settings['fadeOutSeconds']:.9f}:curve=qsin")


def append_music_input(command, path, offset, track_duration, duration, first_index):
    """Seek once into the chosen tail, then (if needed) loop from file start.

    A separate loop input avoids FFmpeg's input -ss / -stream_loop interaction,
    which can otherwise loop the selected tail instead of the complete asset.
    All streams are decoded with two threads, normalized to stereo/48 kHz, and
    trimmed before concat so an infinite input cannot extend the final video.
    """
    first_duration = min(duration, track_duration - offset)
    if first_duration <= 0:
        raise ValueError('musicStartSeconds must be before the end of the selected music track')
    command += ['-threads', '2', '-ss', f'{offset:.9f}', '-i', str(path)]
    audio_format = ('aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,'
                    'asetpts=PTS-STARTPTS')
    filters = [f'[{first_index}:a:0]{audio_format},atrim=duration={first_duration:.9f},'
               'asetpts=PTS-STARTPTS[musictail]']
    if duration > first_duration:
        command += ['-threads', '2', '-stream_loop', '-1', '-i', str(path)]
        filters += [f'[{first_index + 1}:a:0]{audio_format},'
                    f'atrim=duration={duration - first_duration:.9f},asetpts=PTS-STARTPTS[musicloop]',
                    '[musictail][musicloop]concat=n=2:v=0:a=1[musicraw]']
    else:
        filters.append('[musictail]anull[musicraw]')
    return filters
