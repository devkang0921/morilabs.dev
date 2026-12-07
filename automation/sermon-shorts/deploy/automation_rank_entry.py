"""Root-owned fixed-path launcher; systemd executes as the existing ubuntu renderer."""
import sys
sys.path.insert(0, '/usr/local/lib/sermon-shorts-review')
from automation_rank import execute
from project_lifecycle import guard_local
from review_handoff import ID, JOBS
import fcntl
import os

if len(sys.argv) != 2 or not ID.fullmatch(sys.argv[1]):
    raise SystemExit('Invalid fixed automation arguments')
local = os.open(JOBS / sys.argv[1], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
try:
    fcntl.flock(local, fcntl.LOCK_EX | fcntl.LOCK_NB)
    guard_local(local)
    execute(JOBS / sys.argv[1])
finally:
    os.close(local)
