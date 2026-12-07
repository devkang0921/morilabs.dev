"""Create an explicitly synthetic 31-second source and preview manifest.

Run this setup inside the same CPU-limited scope as rendering on shared hosts.
"""
import argparse
import json
from pathlib import Path
import subprocess


def make_fixture(directory):
    root = Path(directory).resolve()
    root.mkdir(parents=True, exist_ok=True)
    source = root / "test-source.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-nostdin", "-n", "-filter_threads", "1",
        "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
        "-t", "31", "-c:v", "libx264", "-preset", "ultrafast", "-threads", "2",
        "-pix_fmt", "yuv420p", "-c:a", "aac", str(source),
    ], check=True, timeout=300)
    # PPM requires no external imaging package and is decoded natively by FFmpeg.
    for name, color in [("title", (30, 60, 110)), ("ending", (90, 45, 30))]:
        (root / f"{name}.ppm").write_bytes(b"P6\n864 1080\n255\n" + bytes(color) * 864 * 1080)
    captions = root / "clip.srt"
    captions.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nTITLE: AUDIO STARTS NOW\n\n"
        "2\n00:00:01,000 --> 00:00:15,000\nSYNTHETIC RENDER TEST - NOT A SERMON\n\n"
        "3\n00:00:15,000 --> 00:00:31,000\n1080 x 1920 / 30 FPS / CPU LIMIT 2 CORES\n"
    )
    job = {
        "status": "ready", "testFixture": True, "title": "RENDER BENCHMARK",
        "segments": [
            {"kind": "title_card", "image": str(root / "title.ppm"), "durationSeconds": 1},
            {"kind": "sermon"},
            {"kind": "ending_card", "image": str(root / "ending.ppm"), "durationSeconds": 3},
        ],
        "clip": {"source": str(source), "startSeconds": 0, "durationSeconds": 31,
                 "subtitles": str(captions)},
        "upload": {"privacyStatus": "private", "autoPublish": False},
    }
    (root / "manifest.json").write_text(json.dumps(job, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory")
    make_fixture(parser.parse_args().directory)
