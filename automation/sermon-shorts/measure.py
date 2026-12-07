"""Measure one bounded render and HTTP responsiveness; never uploads output."""
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parent
CGROUP = Path('/sys/fs/cgroup/system.slice/sermon-shorts-preview.service')
URLS = ['https://n8n.morilabs.dev/healthz', 'https://xn--9d0b27ilqohhkr7l.org/']


def http_samples(phase):
    samples = []
    for url in URLS:
        start = time.monotonic()
        try:
            with urllib.request.urlopen(url, timeout=8) as response:
                status = response.status
        except Exception as exc:
            status = str(exc)
        samples.append({'phase': phase, 'url': url, 'status': status,
                        'seconds': round(time.monotonic() - start, 3)})
    return samples


if __name__ == '__main__':
    directory = Path(sys.argv[1]).resolve()
    samples = http_samples('before')
    cgroups = []
    with (directory / 'render.log').open('w') as log:
        proc = subprocess.Popen(['bash', str(ROOT / 'run-limited.sh'),
                                 str(directory / 'manifest.json'),
                                 str(directory / 'preview.mp4')], stdout=log, stderr=log)
        while proc.poll() is None:
            entry = {}
            for name in ['cpu.max', 'cpu.stat', 'memory.peak', 'memory.max']:
                try:
                    entry[name] = (CGROUP / name).read_text().strip()
                except FileNotFoundError:
                    pass
            if entry:
                cgroups.append(entry)
            samples.extend(http_samples('during'))
            time.sleep(2)
    samples.extend(http_samples('after'))
    report = {'exitCode': proc.returncode, 'http': samples, 'cgroup': cgroups}
    (directory / 'benchmark.json').write_text(json.dumps(report, indent=2))
    print((directory / 'render.log').read_text())
    print(json.dumps(report, indent=2))
    sys.exit(proc.returncode)
