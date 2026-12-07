"""Offline bridge, snapshot, paid-receipt and notification lifecycle checks."""
import copy
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ai_design import encoded
from automation_pipeline import SHARED_OWNER
from automation_worker import Store, manual_observers
import review_preparation as review
import review_preparation_rank as rank
from test_grounded_endings import SERMON, CANDIDATE


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False))


class Harness(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.queue, self.jobs = self.root / 'queue', self.root / 'jobs'
        self.item = {'state': 'recommendation', 'id': 'a' * 32, 'projectId': 'b' * 32,
                     'preparationId': 'c' * 32, 'title': '영적 알츠하이머'}
        self.public, self.local = self.queue / self.item['id'], self.jobs / self.item['id']
        request = {'id': self.item['id'], 'projectId': self.item['projectId'], 'owner': SHARED_OWNER}
        write(self.public / 'request.json', request)
        write(self.public / 'status.json', {'status': 'awaiting_selection'})
        write(self.local / 'manifest.json', request)
        write(self.local / 'pipeline-state.json', {'status': 'awaiting_selection'})
        self.candidates = [dict(copy.deepcopy(CANDIDATE), id=str(index)) for index in range(1, 4)]
        write(self.local / 'candidates.json', self.candidates)
        write(self.local / 'transcript.source.json', SERMON)
        self.state_root = self.root / 'state'
        self.state_root.mkdir()
        self.store = Store(self.state_root)
        self.addCleanup(self.store.close)
        self.calls, self.saved, self.opted_in = [], False, True
        self.notify = Mock(return_value={'status': 'sent', 'messageId': 17})
        self.preparation = review.Preparation(self.bridge, os.getuid(), os.getgid(),
                                               self.queue, self.jobs, runner=self.runner)
        self.provider = Mock(return_value={'output': [{'type': 'message', 'content': [
            {'type': 'output_text', 'text': '{"candidateId":"2","reason":"설교 전체의 결론과 연결된다."}'}]}]})
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch('ai_provider.request', self.provider))
        stack.enter_context(patch('ai_provider.require_configured'))
        stack.enter_context(patch.dict(os.environ, {}, clear=True))

    @property
    def design(self):
        return self.public / 'ai-design' / self.item['preparationId']

    @property
    def receipt(self):
        return self.local / 'review-preparation' / self.item['preparationId']

    def bridge(self, command, item=None, **fields):
        self.calls.append(command)
        if (self.public / 'delete-request.json').exists():
            self.item['state'] = 'cancelled'
        if command == 'scan':
            return {'items': [dict(self.item)] if self.opted_in else []}
        if review.identity(item) != review.identity(self.item):
            raise ValueError('preparation_changed')
        if self.item['state'] in {'cancelled', 'stale'}:
            return dict(self.item)
        if command == 'reserve':
            self.assertEqual(fields['candidateId'], '2')
            self.item['state'] = 'design'
            write(self.design / 'request.json', {
                'revision': self.item['preparationId'], 'projectId': self.item['projectId'],
                'projectRevision': 1, 'candidateId': fields['candidateId'],
                'captionsRevision': 0, 'candidateOverrides': []})
            write(self.design / 'status.json', {'revision': self.item['preparationId'], 'status': 'queued'})
        elif command == 'apply':
            self.assertEqual(json.loads((self.design / 'status.json').read_text())['status'], 'completed')
            self.saved = True
            self.item['state'] = 'ready'
        elif command == 'fail':
            self.assertIn(fields['error'], review.ERRORS)
            self.item['state'] = 'failed'
        else:
            raise AssertionError(command)
        return dict(self.item)

    def runner(self, identity, preparation_id):
        rank.execute(self.jobs / identity, preparation_id)
        return 0

    def tick(self, notify=True, **kwargs):
        return review.process(self.store, self.preparation, self.notify if notify else None, **kwargs)

    def assert_no_render(self):
        self.assertFalse((self.public / 'selection.json').exists())
        self.assertFalse((self.local / 'selection.snapshot.json').exists())
        self.assertFalse(list(self.local.glob('**/*.mp4')))


class PreparationTests(Harness):
    def test_recommend_once_wait_apply_saved_then_notify_restart_no_respend(self):
        with patch('render.render') as renderer:
            self.assertEqual(self.tick(), ['design'])
            self.provider.assert_called_once()
            self.assertNotIn('apply', self.calls)
            self.notify.assert_not_called()
            self.tick()
            self.assertEqual(self.provider.call_count, 1)
            write(self.design / 'status.json', {'revision': self.item['preparationId'], 'status': 'completed'})
            self.assertEqual(self.tick(), ['ready'])
            self.assertTrue(self.saved)
            self.notify.assert_called_once()
            self.assertIn('직접 최종 렌더', self.notify.call_args.args[0])
            self.assertIn('?projectId=' + self.item['projectId'], self.notify.call_args.args[0])
            restarted = Store(self.state_root)
            try:
                review.process(restarted, self.preparation, self.notify)
            finally:
                restarted.close()
            self.assertEqual(self.provider.call_count, 1)
            self.notify.assert_called_once()
            renderer.assert_not_called()
        self.assert_no_render()

    def test_explicit_current_candidate_bypasses_rank_and_telegram_oauth_gates(self):
        self.bridge('reserve', self.item, candidateId='2')
        self.tick(notify=False)
        self.provider.assert_not_called()
        write(self.design / 'status.json', {'revision': self.item['preparationId'], 'status': 'completed'})
        self.tick(notify=False)
        self.assertTrue(self.saved)
        self.assertFalse(self.store.load(review.RECEIPTS, {'receipts': {}})['receipts'])
        self.tick()
        self.notify.assert_called_once()
        self.assert_no_render()

    def test_no_optin_no_historical_work_analysis_wait_or_busy_never_spins(self):
        self.opted_in = False
        self.assertEqual(self.tick(), [])
        self.opted_in = True
        self.item['state'] = 'analysis'
        self.assertEqual(self.tick(), [])
        self.item['state'] = 'recommendation'
        self.preparation.runner = Mock(return_value=75)
        self.assertEqual(self.tick(), [])
        self.preparation.runner.assert_called_once()
        self.assertNotIn('reserve', self.calls)
        self.provider.assert_not_called()
        self.notify.assert_not_called()

    def test_rank_failure_receipt_restart_does_not_reissue_paid_call(self):
        self.provider.side_effect = TimeoutError('SECRET provider trace')
        self.tick()
        self.assertTrue((self.receipt / 'submission.json').exists())
        self.assertEqual(self.item['state'], 'failed')
        self.notify.assert_called_once()
        message = self.notify.call_args.args[0]
        self.assertIn('AI 장면 추천', message)
        self.assertNotIn('SECRET', message)
        self.tick()
        self.provider.assert_called_once()
        self.notify.assert_called_once()
        self.item['state'] = 'recommendation'  # Simulated stale PHP delivery after a crash.
        self.tick()
        self.provider.assert_called_once()
        self.assert_no_render()

    def test_completed_rank_receipt_replay_and_immutable_context(self):
        first = self.preparation.recommend(dict(self.item))
        second = self.preparation.recommend(dict(self.item))
        self.assertEqual(first, second)
        self.provider.assert_called_once()
        snapshot = json.loads((self.receipt / 'request.json').read_text())
        snapshot['transcriptSha256'] = '0' * 64
        write(self.receipt / 'request.json', snapshot)
        with self.assertRaises(ValueError):
            rank.execute(self.local, self.item['preparationId'])
        self.provider.assert_called_once()

    def test_deleted_stale_edited_source_or_caption_prevent_reserve_apply_and_ready(self):
        def deleting(*args):
            result = self.runner(*args)
            write(self.public / 'delete-request.json', {})
            return result
        self.preparation.runner = deleting
        self.tick()
        self.assertNotIn('reserve', self.calls)
        self.assertFalse(self.saved)
        self.notify.assert_not_called()
        self.assert_no_render()

    def test_corrected_all_three_snapshots_and_revisions_are_frozen(self):
        corrected = {'candidateId': '1', 'captionsRevision': 1,
                     'captions': [{'start': 0, 'end': 36, 'text': '교정된 은혜를 기억하는 말씀이다.'}]}
        write(self.public / 'candidate-captions' / '1.json', corrected)
        self.preparation.recommend(dict(self.item))
        data = json.loads(json.loads(self.provider.call_args.args[1])['input'])
        self.assertEqual(data['candidates'][0]['captions'], corrected['captions'])
        self.assertEqual(data['fullOriginalSermon'][-1]['end'], 1800)
        corrected['captionsRevision'] = 2
        write(self.public / 'candidate-captions' / '1.json', corrected)
        with self.assertRaises(ValueError):
            self.preparation.recommend(dict(self.item))
        self.provider.assert_called_once()

    def test_design_failure_and_analysis_failure_notify_once_not_ready(self):
        self.bridge('reserve', self.item, candidateId='2')
        write(self.design / 'status.json', {'revision': self.item['preparationId'], 'status': 'failed'})
        self.tick()
        self.tick()
        self.notify.assert_called_once()
        self.assertIn('디자인·엔딩', self.notify.call_args.args[0])
        self.assertNotIn('준비 완료', self.notify.call_args.args[0])
        self.assertFalse(self.saved)
        self.item.update(preparationId='d' * 32, state='failed')
        self.tick()
        self.assertEqual(self.notify.call_count, 2)
        self.assertIn('분석 또는', self.notify.call_args.args[0])

    def test_replacement_identity_or_missing_job_cannot_apply(self):
        self.preparation.recommend(dict(self.item))
        self.item['preparationId'] = 'd' * 32
        with self.assertRaises(ValueError):
            self.bridge('reserve', dict(self.item, preparationId='c' * 32), candidateId='2')
        (self.local / 'manifest.json').unlink()
        self.tick()
        self.assertFalse(self.saved)
        self.assertNotIn('apply', self.calls)

    def test_private_rank_runner_has_unique_unit_no_shared_stop_and_fixed_argv(self):
        with patch('review_preparation.subprocess.run', return_value=SimpleNamespace(returncode=0)) as run:
            review.run_recommendation(self.item['id'], self.item['preparationId'])
        args = run.call_args.args[0]
        self.assertIn('--unit=sermon-shorts-review-rank-' + self.item['preparationId'], args)
        self.assertNotIn('stop', args)
        self.assertNotIn('shell', run.call_args.kwargs)
        with self.assertRaises(ValueError):
            review.run_recommendation('../../bad', self.item['preparationId'])


class NotificationTests(Harness):
    def test_unknown_delivery_no_retry_writeahead_sending_is_ambiguous(self):
        self.item['state'] = 'ready'
        self.notify.side_effect = TimeoutError('secret')
        self.tick()
        self.tick()
        self.notify.assert_called_once()
        key = self.item['projectId'] + ':' + self.item['preparationId'] + ':ready'
        ledger = self.store.load(review.RECEIPTS, {})
        self.assertEqual(ledger['receipts'][key]['status'], 'ambiguous')
        ledger['receipts'][key]['status'] = 'sending'
        self.store.save(review.RECEIPTS, ledger)
        self.tick()
        self.notify.assert_called_once()

    def test_definite_rejection_delayed_bounded_retry_and_terminal_type_dedupe(self):
        now = datetime.now(timezone.utc)
        self.item['state'] = 'failed'
        self.notify.return_value = {'status': 'retry', 'delay': 30}
        self.tick(now=now)
        self.tick(now=now + timedelta(seconds=10))
        self.notify.assert_called_once()
        self.notify.return_value = {'status': 'sent', 'messageId': 20}
        self.tick(now=now + timedelta(seconds=31))
        self.assertEqual(self.notify.call_count, 2)
        self.item['state'] = 'ready'
        self.tick(now=now + timedelta(seconds=32))
        self.assertEqual(self.notify.call_count, 3)
        self.assertEqual(len(self.store.load(review.RECEIPTS, {})['receipts']), 2)

    def test_stale_cancelled_do_not_send_ready_or_failure(self):
        for state in ('stale', 'cancelled'):
            self.item['state'] = state
            self.tick()
        self.notify.assert_not_called()

    def test_manual_worker_independent_from_telegram_oauth_and_other_observer_errors(self):
        account = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())
        with patch('review_preparation.process', return_value=[]) as prep, \
                patch('analysis_notifications.process') as analysis, \
                patch('automation_worker.telegram_configured', return_value=False):
            result = manual_observers(self.store, account, account)
        prep.assert_called_once()
        self.assertIsNone(prep.call_args.args[2])
        analysis.assert_not_called()
        self.assertEqual(result['preparation'], [])
        with patch('review_preparation.process', side_effect=ValueError('broken')), \
                patch('analysis_notifications.process', return_value=1) as analysis, \
                patch('automation_worker.telegram_configured', return_value=True):
            result = manual_observers(self.store, account, account)
        analysis.assert_called_once()
        self.assertEqual(result, {'preparation': 'not_ready', 'analysis': 1})


class BridgeTests(unittest.TestCase):
    def test_fixed_php_site_uid_bounded_json_and_invalid_input(self):
        item = {'state': 'design', 'id': 'a' * 32, 'projectId': 'b' * 32,
                'preparationId': 'c' * 32, 'title': '설교'}
        actual = subprocess.Popen
        def spawn(argv, **kwargs):
            self.assertEqual(argv, ['/usr/bin/php', review.HELPER, 'reserve'])
            self.assertEqual(kwargs['user'], 123)
            self.assertEqual(kwargs['group'], 456)
            self.assertNotIn('shell', kwargs)
            script = 'import sys; sys.stdin.read(); print(' + repr(json.dumps(item)) + ')'
            return actual([sys.executable, '-c', script], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        with patch('review_preparation.subprocess.Popen', side_effect=spawn):
            self.assertEqual(review.Bridge(123, 456)('reserve', item, candidateId='2'), item)
        with patch('review_preparation.subprocess.Popen') as process:
            for value in (None, {}, dict(item, state=[]), dict(item, preparationId='../bad')):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    review.Bridge(123, 456)('apply', value)
            for command, fields in (('run', {}), ('reserve', {'candidateId': '../evil'}),
                                    ('apply', {'url': 'https://bad.invalid'}),
                                    ('fail', {'error': 'SECRET'})):
                with self.assertRaises(ValueError):
                    review.Bridge(123, 456)(command, item, **fields)
            process.assert_not_called()

    def test_oversized_or_wrong_identity_receipt_is_rejected(self):
        actual = subprocess.Popen
        for payload in ('x' * 65537, '{"items":[],"secret":"bad"}', '{"items":[],"items":[]}'):
            def spawn(*args, **kwargs):
                return actual([sys.executable, '-c', 'import sys;sys.stdin.read();print(' + repr(payload) + ')'],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            with patch('review_preparation.subprocess.Popen', side_effect=spawn), self.assertRaises(ValueError):
                review.Bridge(os.getuid(), os.getgid())('scan')


if __name__ == '__main__':
    unittest.main()
