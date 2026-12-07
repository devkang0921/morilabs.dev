"""Send a selected sermon excerpt for bounded rendering and private admin review.

New jobs snapshot the optional admin ending message; Instagram is not required.
Legacy explicit card inputs remain supported. No YouTube upload or publication.
"""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

HOST = "ubuntu@144.24.89.55"
ROOT = "/home/ubuntu/sermon-shorts-private"
KEY = Path.home() / "key/ssh-key-2025-04-02.key"


def prepare(source, title_card, ending_cards, start, duration, title, subtitles, bundle, remote,
            ending_text=None, ending_texts=None):
    if not math.isfinite(start) or not 0 <= start <= 86400:
        raise ValueError("Start must be between 0 and 86400 seconds")
    if not math.isfinite(duration) or not 31 <= duration <= 51:
        raise ValueError("Duration must be 31–51 seconds, including the opening second")
    legacy = title_card is not None
    if (legacy and not 1 <= len(ending_cards) <= 2) or (not legacy and ending_cards):
        raise ValueError('Legacy cards require a title and 1–2 endings')
    if ending_text is not None and ending_texts is not None:
        raise ValueError('Choose ending_text or ending_texts, not both')
    if ending_texts is not None:
        from ending_slide import normalize_endings
        ending_texts = normalize_endings({'endingTexts': ending_texts})
    if ending_text is not None:
        from ending_slide import normalize_text
        ending_text = normalize_text(ending_text)
    files = [(source, 'source')]
    if legacy:
        files.append((title_card, 'title-card'))
    files += [(path, f"ending-{i}") for i, path in enumerate(ending_cards, 1)]
    if subtitles:
        files.append((subtitles, "captions"))
    resolved = []
    for path, name in files:
        path = Path(path).resolve(strict=True)
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError(f"Missing or empty input: {path}")
        # Fixed names prevent user filenames from becoming remote shell arguments.
        resolved.append((path, name))
    bundle.mkdir(mode=0o700)
    for path, name in resolved:
        shutil.copyfile(path, bundle / name)
        (bundle / name).chmod(0o600)
    job = {
        "status": "ready", "title": title,
        "segments": [
            {"kind": "title_card", "image": f"{remote}/title-card", "durationSeconds": 1},
            {"kind": "sermon"},
            *[{"kind": "ending_card", "image": f"{remote}/ending-{i}", "durationSeconds": 3}
              for i in range(1, len(ending_cards) + 1)],
        ],
        "clip": {"source": f"{remote}/source", "startSeconds": start,
                 "durationSeconds": duration},
        "upload": {"privacyStatus": "private", "autoPublish": False},
    }
    if not legacy:
        job['segments'] = [{'kind': 'sermon'}]
    if ending_texts is not None:
        job['endingTexts'] = ending_texts
    elif ending_text is not None:
        job['endingText'] = ending_text
    elif not legacy:
        job['useAdminEndingText'] = True
        job['requestedAt'] = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    if subtitles:
        job["clip"]["subtitles"] = f"{remote}/captions"
    (bundle / "manifest.json").write_text(json.dumps(job, ensure_ascii=False, indent=2))
    (bundle / "manifest.json").chmod(0o600)
    return job


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument('--title-card', type=Path, help='Optional legacy title card')
    parser.add_argument('--ending-card', type=Path, action='append', default=[],
                        help='Optional legacy carousel ending')
    parser.add_argument('--ending-text', default=None,
                        help='Override admin ending text; empty string disables the slide')
    parser.add_argument('--ending-slide', action='append', default=None,
                        help='Explicit per-slide message; repeat up to 10 times')
    parser.add_argument("--start", type=float, required=True)
    parser.add_argument("--duration", type=float, default=31)
    parser.add_argument("--title", default="")
    parser.add_argument("--subtitles", type=Path, help="Clip-relative SRT, not full-sermon timestamps")
    args = parser.parse_args()
    job_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:12]
    remote = f"{ROOT}/jobs/{job_id}"
    staging = f"{ROOT}/incoming/{job_id}.part"
    ssh = ["ssh", "-o", "BatchMode=yes", "-i", str(KEY), HOST]
    with tempfile.TemporaryDirectory(prefix="shorts-upload-") as temp:
        bundle = Path(temp) / "bundle"
        prepare(args.source, args.title_card, args.ending_card, args.start,
                args.duration, args.title, args.subtitles, bundle, remote,
                ending_text=args.ending_text, ending_texts=args.ending_slide)
        subprocess.run(["scp", "-o", "BatchMode=yes", "-i", str(KEY), "-r",
                        str(bundle), f"{HOST}:{staging}"], check=True)
        # Rename is the completion signal; incomplete transfers never reach jobs/.
        subprocess.run(ssh + [f"mv -T {staging} {remote}"], check=True)
        print(f"Received private job: {remote}", flush=True)
        subprocess.run(ssh + [
            f"umask 077; bash {ROOT}/tools/run-limited.sh "
            f"{remote}/manifest.json {remote}/preview.mp4"
        ], check=True)
    print(f'Private render result (until handoff): {HOST}:{remote}/preview.mp4')
    print(f'Admin review job: {job_id} (scheduled private handoff, normally within 1 minute)')
    print('The latest 20 completed videos are retained globally; originals are retained without age expiry.')
    print('No YouTube upload or publication performed.')


if __name__ == "__main__":
    main()
