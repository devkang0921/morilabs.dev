#!/usr/bin/python3
"""Finite consumer tick or explicit one-project legacy enqueue; never bulk resend."""
import argparse
import pwd
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, '/usr/local/lib/sermon-shorts-review')


def main():
    from automation_worker import Store
    from project_lifecycle import PROJECT
    from review_preparation import Bridge
    from telegram_review import Bot, Controller, enabled, enqueue
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--enqueue-current', metavar='PROJECT_ID')
    actions.add_argument('--refresh-keyboard', metavar='PROJECT_ID',
                         help='Update exactly one live pending video keyboard; never resend or approve')
    args = parser.parse_args()
    if not enabled():
        print('telegram-review: disabled')
        return 0
    site = pwd.getpwnam('xn--9d0b27ilqohhkr7l')
    renderer = pwd.getpwnam('ubuntu')
    store = Store(uid=site.pw_uid, gid=site.pw_gid)
    bridge = Bridge(site.pw_uid, site.pw_gid)
    try:
        if args.enqueue_current:
            if not PROJECT.fullmatch(args.enqueue_current):
                raise ValueError('invalid_project_id')
            matches = [item for item in bridge('scan')['items']
                       if item['projectId'] == args.enqueue_current and item['state'] == 'ready']
            if len(matches) != 1:
                raise ValueError('current_preparation_not_ready')
            queued = enqueue(store, matches[0], explicit=True)
            print('telegram-review: ' + ('enqueued-current' if queued else 'busy'))
            return 0 if queued else 75
        controller = Controller(store, bridge, renderer.pw_uid, renderer.pw_gid, Bot())
        result = (controller.refresh_keyboard(args.refresh_keyboard)
                  if args.refresh_keyboard else controller.tick())
        print('telegram-review: ' + result)
        return 0
    except Exception:
        print('telegram-review: failed-closed')
        return 1
    finally:
        store.close()


if __name__ == '__main__':
    raise SystemExit(main())
