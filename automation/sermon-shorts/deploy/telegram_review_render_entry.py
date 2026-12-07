#!/usr/bin/python3
"""Root-installed fixed private review render entry point."""
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, '/usr/local/lib/sermon-shorts-review')


def main():
    from project_lifecycle import PROJECT
    from queue_worker import JOBS
    from telegram_review_render import execute
    if len(sys.argv) != 3 or not all(PROJECT.fullmatch(value) for value in sys.argv[1:]):
        raise SystemExit('Invalid review identity')
    try:
        execute(JOBS / sys.argv[1], sys.argv[2])
    except BlockingIOError:
        return 75
    except Exception:
        # Only a stable code: no project content, provider payload or credentials.
        print('telegram_review_render_failed')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
