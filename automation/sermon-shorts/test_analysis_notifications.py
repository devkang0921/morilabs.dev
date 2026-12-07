import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from analysis_notifications import process, completed, RECEIPTS
from automation_pipeline import SHARED_OWNER


class Store:
    def __init__(self):
        self.data = {}

    def load(self, name, default):
        return copy.deepcopy(self.data.get(name, default))

    def save(self, name, value):
        self.data[name] = copy.deepcopy(value)


class AnalysisNotificationsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.queue = Path(self.temp.name).resolve()
        self.store = Store()
        self.now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        self.send = Mock(return_value={'status': 'sent', 'messageId': 9})

    def job(self, number, state='awaiting_selection', **fields):
        identity = f'{number:032x}'
        root = self.queue / identity
        root.mkdir(exist_ok=True)
        request = dict(id=identity, owner=SHARED_OWNER, title='두 줄\n제목',
                       phase='analyze', requestPhase='analysis', **fields)
        (root / 'request.json').write_text(json.dumps(request))
        (root / 'status.json').write_text(json.dumps({'status': state, 'candidates': [{'id': str(i)} for i in range(1, 4)]}))
        return identity

    def tick(self):
        return process(self.store, self.send, self.queue, self.now)

    def test_baseline_pending_then_ready_and_restart_dedup(self):
        old = self.job(1)
        new = self.job(2, 'analyzing')
        self.assertEqual(self.tick(), 0)
        self.assertEqual(self.store.data[RECEIPTS]['receipts'][old]['status'], 'baseline')
        self.job(2)
        self.assertEqual(self.tick(), 1)
        self.assertIn('AI 분석 완료', self.send.call_args.args[0])
        self.assertIn('/admin', self.send.call_args.args[0])
        self.assertEqual(self.tick(), 0)
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(self.store.data[RECEIPTS]['receipts'][new]['status'], 'sent')

    def test_missing_invalid_deleted_foreign_and_clone_are_excluded(self):
        self.job(1, 'failed')
        clone = self.job(2, cloneFromJobId='a' * 32)
        deleted = self.job(3)
        (self.queue / deleted / 'delete-request.json').write_text('{}')
        foreign = self.job(4)
        p = self.queue / foreign / 'request.json'
        d = json.loads(p.read_text()); d['owner'] = 'f' * 64; p.write_text(json.dumps(d))
        (self.queue / clone / 'status.json').write_text('{')
        (self.queue / ('a' * 32)).symlink_to(self.queue / foreign)
        self.assertEqual(completed(self.queue), {})
        self.tick()
        self.assertFalse(self.send.called)

    def test_receipt_before_send_ambiguous_and_bounded_429(self):
        self.tick()
        ident = self.job(1)
        def response(text):
            self.assertEqual(self.store.data[RECEIPTS]['receipts'][ident]['status'], 'sending')
            return {'status': 'retry', 'delay': 60}
        self.send.side_effect = response
        self.tick()
        self.tick()
        self.assertEqual(self.send.call_count, 1)
        for _ in range(4):
            self.now += timedelta(seconds=61)
            self.tick()
        self.assertEqual(self.send.call_count, 3)
        self.store.data[RECEIPTS]['receipts'][ident]['status'] = 'sending'
        self.tick()
        self.assertEqual(self.store.data[RECEIPTS]['receipts'][ident]['status'], 'ambiguous')
        self.assertEqual(self.send.call_count, 3)

    def test_malformed_ledger_fails_without_send(self):
        self.store.data[RECEIPTS] = {'version': 2}
        with self.assertRaises(ValueError):
            self.tick()
        self.assertFalse(self.send.called)
