"""Root-owned explicit operator entry; prints safe counts, never provider data."""
import json
import sys

sys.path.insert(0, '/usr/local/lib/sermon-shorts-review')
from enrich_endings import enrich
from review_handoff import ID

if len(sys.argv) != 2 or not ID.fullmatch(sys.argv[1]):
    raise SystemExit('Usage: enrich_endings_entry.py JOB_ID')
try:
    result = enrich(sys.argv[1])
except Exception:
    raise SystemExit('Ending enrichment unavailable; check job readiness and maintenance locks.') from None
print(json.dumps(result))
