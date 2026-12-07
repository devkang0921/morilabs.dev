"""Root-owned renderer launcher, executed only as ubuntu by the queue worker."""
import json
from pathlib import Path
import sys

sys.path.insert(0, '/usr/local/lib/sermon-shorts-review')
from render import render
from project_lifecycle import check_execution_cancelled, execute_locked

if len(sys.argv) != 3:
    raise SystemExit('Expected fixed manifest and output paths')
output = Path(sys.argv[2])
print(json.dumps(execute_locked(output.parent, lambda: render(
    json.loads(Path(sys.argv[1]).read_text()), output,
    progress=lambda value: check_execution_cancelled()))))
