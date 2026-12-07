"""Install root-owned, alongside all imported modules; execute only as ubuntu."""
from pathlib import Path
import sys
sys.path.insert(0, '/usr/local/lib/sermon-shorts-review')
from candidate_pipeline import execute
from review_handoff import ID, JOBS

MODES = ('analyze', 'regenerate', 'enrich-endings', 'preview', 'final',
         'ai-design', 'download', 'analysis')
if len(sys.argv) != 3 or not ID.fullmatch(sys.argv[1]) or sys.argv[2] not in MODES:
    raise SystemExit('Invalid fixed pipeline arguments')
execute(JOBS / sys.argv[1], sys.argv[2])
