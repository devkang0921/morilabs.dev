"""Root-owned isolated launcher for the fixed-path admin render queue."""
import sys

sys.path.insert(0, '/usr/local/lib/sermon-shorts-review')
from queue_worker import main

raise SystemExit(main())
