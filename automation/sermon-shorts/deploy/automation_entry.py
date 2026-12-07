"""Root-owned, fixed-path automation controller launcher. Does not enable automation."""
import sys
sys.path.insert(0, '/usr/local/lib/sermon-shorts-review')
from automation_worker import main
raise SystemExit(main())
