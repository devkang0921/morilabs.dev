"""Install root-owned beside worker modules; explicitly invoked by an operator."""
import json
import sys

sys.path.insert(0, '/usr/local/lib/sermon-shorts-review')
from regenerate_candidates import regenerate
from review_handoff import ID

if len(sys.argv) != 2 or not ID.fullmatch(sys.argv[1]):
    raise SystemExit('Usage: regenerate_entry.py JOB_ID')
print(json.dumps(regenerate(sys.argv[1])))
