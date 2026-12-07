"""Read-only manual analysis completion notices; never start a pipeline.

Runs under the automation worker lock, even when automatic production is disabled.
The first scan baselines completed jobs so installing this feature cannot spam old
analyses. Receipts are durable before HTTP; unknown delivery is not retried.
"""
from datetime import datetime, timedelta, timezone
import os
import re
import unicodedata

from automation_pipeline import SHARED_OWNER
from queue_worker import QUEUE, read_json
from review_handoff import child_dir, open_dir

RECEIPTS = 'manual-analysis-notifications.json'
ADMIN_URL = 'https://xn--9d0b27ilqohhkr7l.org/admin'


def completed(queue=QUEUE):
    result = {}
    root = open_dir(queue)
    try:
        for name in sorted(os.listdir(root))[:4096]:
            if not re.fullmatch(r'[a-f0-9]{32}', name):
                continue
            folder = None
            try:
                folder = child_dir(root, name)
                if 'delete-request.json' in os.listdir(folder):
                    continue
                request = read_json(folder, 'request.json')
                status = read_json(folder, 'status.json')
                if (request.get('owner') != SHARED_OWNER or request.get('id') != name or
                        request.get('cloneFromJobId') or
                        request.get('requestPhase') == 'download' or
                        status.get('status') not in ('awaiting_selection', 'rendering', 'completed') or
                        not isinstance(status.get('candidates'), list) or
                        len(status['candidates']) != 3):
                    continue
                title = request.get('title', '')
                if not isinstance(title, str):
                    continue
                result[name] = ''.join(char for char in title
                                       if not unicodedata.category(char).startswith('C'))[:200]
            except (OSError, ValueError, TypeError, KeyError):
                continue
            finally:
                if folder is not None:
                    os.close(folder)
    finally:
        os.close(root)
    return result


def process(store, notify, queue=QUEUE, now=None, budget=4):
    now = now or datetime.now(timezone.utc)
    rows = completed(queue)
    ledger = store.load(RECEIPTS, None)
    if ledger is None:
        store.save(RECEIPTS, {'version': 1, 'receipts': {
            identity: {'status': 'baseline'} for identity in rows}})
        return 0
    if not isinstance(ledger, dict) or ledger.get('version') != 1 or not isinstance(ledger.get('receipts'), dict):
        raise ValueError('invalid_analysis_notification_receipts')
    receipts = ledger['receipts']
    sent = 0
    for identity, title in rows.items():
        previous = receipts.get(identity, {})
        if previous.get('status') == 'sending':
            receipts[identity] = dict(previous, status='ambiguous')
            store.save(RECEIPTS, ledger)
            continue
        if previous:
            if previous.get('status') != 'retry' or previous.get('attempts', 3) >= 3:
                continue
            try:
                retry = datetime.fromisoformat(previous['retryAt'].replace('Z', '+00:00'))
                if retry > now:
                    continue
            except (ValueError, TypeError, KeyError):
                continue
        if budget <= 0:
            break
        budget -= 1
        receipt = {'status': 'sending', 'attempts': previous.get('attempts', 0) + 1,
                   'attemptedAt': now.isoformat()}
        receipts[identity] = receipt
        store.save(RECEIPTS, ledger)
        text = (f'설교 쇼츠 AI 분석 완료 · 후보 3개 분석됨\n{title}\n'
                f'자동 검수 준비를 요청했다면 저장 완료 알림을 기다려 주세요.\n{ADMIN_URL}')
        response = notify(text)
        receipt['status'] = response['status']
        if response['status'] == 'retry':
            receipt['retryAt'] = (now + timedelta(seconds=response['delay'])).isoformat()
        elif response['status'] == 'sent':
            receipt['messageId'] = response['messageId']
            sent += 1
        store.save(RECEIPTS, ledger)
    return sent
