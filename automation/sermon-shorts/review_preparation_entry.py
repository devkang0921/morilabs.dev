#!/usr/bin/python3
"""Root-installed, isolated launcher for one manual recommendation (never render)."""
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, '/usr/local/lib/sermon-shorts-review')


def main():
    from project_lifecycle import PROJECT, execute_locked
    from queue_worker import JOBS
    from review_preparation_rank import execute
    if len(sys.argv) != 3 or not all(PROJECT.fullmatch(value) for value in sys.argv[1:]):
        raise SystemExit('Invalid preparation identity')
    job = JOBS / sys.argv[1]
    try:
        execute_locked(job, lambda: execute(job, sys.argv[2]))
    except BlockingIOError:
        return 75
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
