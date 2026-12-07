"""Root-owned launcher; isolated Python must not import ubuntu-writable code."""
import sys

sys.path.insert(0, '/usr/local/lib/sermon-shorts-review')
from review_handoff import SITE_USER, process
from pathlib import Path
import pwd

account = pwd.getpwnam(SITE_USER)
errors = process(uid=account.pw_uid, gid=account.pw_gid,
                 queue=Path('/home/xn--9d0b27ilqohhkr7l/shorts-queue'))
for error in errors:
    print(error, flush=True)
raise SystemExit(bool(errors))
