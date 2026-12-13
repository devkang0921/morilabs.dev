"""Offline, explicit automation maintenance only."""
import sys
sys.path.insert(0, '/usr/local/lib/sermon-shorts-review')
from automation_operator import main
raise SystemExit(main())
