"""Native full audio decode audit, resumable in small batches; no dependencies installed."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import wave
from collect_music import atomic
from media_root import media_root


def verify(root, batch=12):
    root = Path(root)
    records = json.loads((root / 'metadata.json').read_text())['tracks']
    report_path = root / 'decode-report.json'
    report = json.loads(report_path.read_text()) if report_path.exists() else {'verified': {}, 'failed': {}}
    ffmpeg, afconvert = shutil.which('ffmpeg'), shutil.which('afconvert')
    if not ffmpeg and not afconvert:
        raise ValueError('Neither native ffmpeg nor afconvert is available; decode check not performed')
    todo = [row for row in records if report['verified'].get(row['id'], {}).get('fileSha256') != row['sha256']][:batch]
    for row in todo:
        path = root / row['file']
        try:
            if hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
                raise ValueError('Cached file hash mismatch')
            with tempfile.TemporaryDirectory(prefix='.decode-', dir=root) as temporary:
                output = Path(temporary) / 'audio.wav'
                if ffmpeg:
                    command = [ffmpeg, '-v', 'error', '-nostdin', '-threads', '2', '-i', str(path),
                               '-vn', '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', str(output)]
                else:
                    command = [afconvert, '-f', 'WAVE', '-d', 'LEI16@16000', '-c', '1', str(path), str(output)]
                subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               check=True, timeout=60)
                with wave.open(str(output)) as audio:
                    duration = audio.getnframes() / audio.getframerate()
                    if not 5 <= duration <= 3600:
                        raise ValueError('Audio duration outside 5 seconds–1 hour')
                    digest = hashlib.sha256()
                    while True:
                        frames = audio.readframes(16000)
                        if not frames:
                            break
                        digest.update(frames)
                pcm_hash = digest.hexdigest()
                duplicate = next((identity for identity, previous in report['verified'].items()
                                  if identity != row['id'] and previous['pcmSha256'] == pcm_hash), None)
                if duplicate:
                    raise ValueError('Duplicate decoded audio: ' + duplicate)
                report['verified'][row['id']] = {'fileSha256': row['sha256'], 'pcmSha256': pcm_hash,
                                                 'durationSeconds': round(duration, 3),
                                                 'decoder': 'ffmpeg' if ffmpeg else 'Apple afconvert'}
                report['failed'].pop(row['id'], None)
                print(f'Decoded {row["id"]}: {duration:.2f}s', flush=True)
        except (ValueError, OSError, subprocess.SubprocessError, wave.Error) as exc:
            report['failed'][row['id']] = str(exc)[:200]
            print(f'Decode failed {row["id"]}: {str(exc)[:100]}', flush=True)
        atomic(report_path, report)
    active = {row['id'] for row in records}
    count = len(active.intersection(report['verified']))
    print(f'Native verified {count}/{len(records)}; failed {len(active.intersection(report["failed"]))}', flush=True)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=media_root() / 'music')
    parser.add_argument('--batch', type=int, default=12)
    args = parser.parse_args()
    if not 1 <= args.batch <= 100:
        parser.error('batch must be 1–100')
    verify(args.root, args.batch)
