"""Offline music picker, immutable replacement, and crash-replay contracts."""
import copy
import json
import unittest
from unittest.mock import patch

import telegram_review as tr
import telegram_review_render as rr
from test_telegram_review import FakeBot, ReviewContractTests, write


class MusicBot(FakeBot):
    def __init__(self):
        super().__init__()
        self.caption = ''
        self.edit_date = 1000
        self.tamper = None

    def request(self, method, payload, video=None):
        result = super().request(method, payload, video)
        if method == 'sendVideo':
            self.caption = payload['caption']
        if method == 'editMessageReplyMarkup':
            self.edit_date += 1
            result = {'message_id': payload['message_id'], 'chat': {'id': 42},
                      'from': {'id': 99, 'is_bot': True},
                      'video': {'file_unique_id': 'video-unique'},
                      'caption': self.caption, 'edit_date': self.edit_date}
            if self.tamper:
                result.update(self.tamper)
        return result


class MusicReviewTests(unittest.TestCase):
    row = ReviewContractTests.row
    ready = ReviewContractTests.ready
    launch = ReviewContractTests.launch
    deliver = ReviewContractTests.deliver

    def setUp(self):
        ReviewContractTests.setUp(self)
        self.bot = MusicBot()
        self.controller.bot = self.bot
        self.tracks = [{'id': f'cc0-track-{n}', 'label': f'음악 {n}'} for n in range(14)]
        self.current_music = 'cc0-track-0'
        self.replacement = dict(self.item, preparationId='f' * 32)
        self.change_receipts = {}
        self.change_count = 0
        self.fail_after_commit = False
        self.catalog_override = None
        self.next_query = 0

    def bridge(self, command, item=None, **fields):
        if command not in {'telegram-music-list', 'telegram-music-change'}:
            return ReviewContractTests.bridge(self, command, item, **fields)
        self.bridge_calls.append((command, fields))
        receipt = dict(tr.identity(item), state=self.bridge_state,
                       title=item['title'], reviewHash=self.hash)
        if command == 'telegram-music-list':
            if self.catalog_override is not None:
                return self.catalog_override
            return dict(receipt, tracks=self.tracks, musicId=self.current_music)
        request = fields['requestId']
        if request in self.change_receipts:
            return self.change_receipts[request]
        if (self.bridge_state != 'snapshot-ready' or self.now >= fields['expiresAt'] or
                fields['musicId'] not in {track['id'] for track in self.tracks} | {'none'}):
            return dict(receipt, state='stale', replacement=None)
        self.change_count += 1
        self.current_music = fields['musicId']
        result = dict(receipt, state='music-changed', replacement=self.replacement)
        self.change_receipts[request] = result
        public = self.queue / self.item['id'] / 'telegram-review' / self.replacement['preparationId']
        write(public / 'snapshot.json', dict(tr.identity(self.replacement), version=1,
              reviewHash=self.hash, selection={'candidateId': '1', 'musicId': self.current_music}))
        if self.fail_after_commit:
            raise OSError('simulated lost committed receipt')
        return result

    def callback(self, row, action='m', token=None):
        callback = ReviewContractTests.callback(self, row, action)
        self.next_query += 1
        callback['id'] = f'music-query-{self.next_query}'
        if token:
            callback['data'] = 'rv:s:' + token
        if 'keyboardEditDate' in row:
            callback['message']['edit_date'] = row['keyboardEditDate']
            callback['message']['caption'] = row['keyboardCaption']
        return callback

    def open(self):
        self.current_music = 'cc0-track-13'
        row = self.ready()
        self.deliver(self.callback(row, 'x'), update=1)
        return self.row()

    def pick(self, row, action, **fields):
        token = next(token for token, choice in row['musicMenu']['callbacks'].items()
                     if choice == dict(action=action, **fields))
        return self.callback(row, token=token)

    def test_main_exact_buttons_and_ordinary_change_has_no_chooser(self):
        row = self.ready()
        main = tr.review_keyboard(row)['inline_keyboard']
        self.assertEqual([b['text'] for line in main for b in line],
                         ['승인하고 제작', '배경음악 변경', '이 배경음악 제거하고 변경'])
        self.deliver(self.callback(row), update=1)
        self.assertEqual(self.change_count, 1)
        self.assertEqual(self.current_music, 'cc0-track-1')
        self.assertNotIn('musicMenu', self.row())
        changes = [fields for command, fields in self.bridge_calls
                   if command == 'telegram-music-change']
        self.assertNotIn('excludeMusicId', changes[0])

    def test_confirmation_cancel_restart_and_replayed_tokens_do_not_mutate(self):
        row = self.open()
        self.assertEqual(self.change_count, 0)
        old = self.pick(row, 'exclude')
        cancel = self.pick(row, 'cancel')
        self.controller.ledger = None
        self.deliver(cancel, update=2)
        self.deliver(cancel, update=3)
        self.deliver(old, update=4)
        self.assertNotIn('musicMenu', self.row())
        self.assertEqual(self.row()['state'], 'awaiting-approval')
        self.assertEqual(self.change_count, 0)
        self.assertEqual(sum(m == 'sendVideo' for m, _, _ in self.bot.calls), 1)

    def test_confirmed_removal_binds_current_track_and_replays_exact_intent(self):
        row = self.open()
        confirm = self.pick(row, 'exclude')
        self.controller.ledger = None
        self.deliver(confirm, update=2)
        self.deliver(confirm, update=3)
        self.assertEqual(self.change_count, 1)
        self.assertEqual(self.current_music, 'cc0-track-0')
        self.assertEqual(self.row()['musicIntent']['excludeMusicId'], 'cc0-track-13')
        changes = [fields for command, fields in self.bridge_calls
                   if command == 'telegram-music-change']
        self.assertTrue(all(fields['excludeMusicId'] == 'cc0-track-13' for fields in changes))
        new = tr.load(self.store)['reviews'][self.row()['replacementKey']]
        self.assertEqual(new['musicHistory'], ['cc0-track-0', 'cc0-track-13'])

    def test_history_avoids_previous_tracks_and_exhaustion_preserves_settings(self):
        row = self.ready()
        ledger = tr.load(self.store)
        ledger['reviews'][self.key]['musicHistory'] = [track['id'] for track in self.tracks]
        self.store.save(tr.RECEIPTS, ledger)
        self.deliver(self.callback(row), update=1)
        self.assertEqual(self.current_music, 'cc0-track-0')
        self.assertEqual(self.change_count, 0)
        self.assertEqual(self.row()['state'], 'awaiting-approval')
        self.assertIn('적합한 다른 음악이 없어', self.bot.calls[-1][1]['text'])
        ledger = tr.load(self.store)
        ledger['reviews'][self.key]['musicHistory'].remove('cc0-track-5')
        self.store.save(tr.RECEIPTS, ledger)
        self.deliver(self.callback(self.row()), update=2)
        self.assertEqual(self.current_music, 'cc0-track-5')

    def test_choice_new_immutable_preview_requires_new_approval_and_dedupes(self):
        row = self.ready()
        callback = self.callback(row)
        self.deliver(callback, update=2)
        self.assertEqual(self.row()['state'], 'music-changed')
        self.deliver(callback, update=3)
        self.assertEqual(self.change_count, 1)
        rows = tr.load(self.store)['reviews']
        self.assertEqual(len(rows), 2)
        new = rows[self.row()['replacementKey']]
        self.assertEqual(new['state'], 'rendering')
        frozen = json.loads((rr.folder(self.replacement, self.jobs) / 'input.json').read_text())
        self.assertEqual(frozen['snapshot']['selection']['musicId'], 'cc0-track-1')
        old = json.loads((rr.folder(self.item, self.jobs) / 'input.json').read_text())
        self.assertEqual(old['snapshot']['selection']['musicId'], 'none')
        self.assertFalse((self.queue / self.item['id'] / 'selection.json').exists())
        self.assertFalse(any(c[0] == 'telegram-approve' for c in self.bridge_calls))
        target = rr.folder(self.replacement, self.jobs)
        import hashlib
        content = b'new immutable music preview'
        (target / 'review.mp4').write_bytes(content)
        write(target / 'render-status.json', {'state': 'ready', 'reviewHash': self.hash,
              'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()})
        self.bot.updates = []
        self.controller.tick()
        new = tr.load(self.store)['reviews'][self.row()['replacementKey']]
        self.assertEqual(new['state'], 'awaiting-approval')
        self.assertEqual(sum(m == 'sendVideo' for m, _, _ in self.bot.calls), 2)
        self.deliver(self.callback(row, 'a'), update=4)
        self.assertFalse(any(c[0] == 'telegram-approve' for c in self.bridge_calls))
        self.deliver(self.callback(new, 'a'), update=5)
        self.assertEqual(sum(c[0] == 'telegram-approve' for c in self.bridge_calls), 1)
        self.controller.tick()
        self.assertEqual(sum(m == 'sendVideo' for m, _, _ in self.bot.calls), 2)

    def test_uncertain_replacement_send_is_never_retried(self):
        import hashlib
        row = self.ready()
        self.deliver(self.callback(row), update=2)
        target = rr.folder(self.replacement, self.jobs)
        content = b'replacement video'
        (target / 'review.mp4').write_bytes(content)
        write(target / 'render-status.json', {'state': 'ready', 'reviewHash': self.hash,
              'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()})
        self.bot.error = 'sendVideo'
        self.bot.updates = []
        self.controller.tick()
        self.bot.error = None
        self.controller.tick()
        replacement = tr.load(self.store)['reviews'][self.row()['replacementKey']]
        self.assertEqual(replacement['state'], 'delivery-unknown')
        self.assertEqual(sum(m == 'sendVideo' for m, _, _ in self.bot.calls), 2)
        self.assertEqual(self.change_count, 1)
        self.assertFalse(any(c[0] == 'telegram-approve' for c in self.bridge_calls))

    def test_auto_change_crash_after_php_commit_replays_one_intent(self):
        row = self.ready()
        self.fail_after_commit = True
        actual = self.bridge
        unconfirmed = True

        def bridge(command, item=None, **fields):
            result = actual(command, item, **fields)
            if command == 'telegram-music-change' and unconfirmed:
                raise OSError('lost replay too')
            return result

        self.controller.bridge = bridge
        self.deliver(self.callback(row), update=2)
        self.assertEqual(self.row()['state'], 'music-changing')
        intent = self.row()['musicIntent']
        self.assertEqual(self.change_count, 1)
        self.now = row['expiresAt'] + 1  # Replay committed result even after expiry.
        unconfirmed = False
        self.bot.updates = []
        self.controller.ledger = None
        self.controller.tick()
        self.assertEqual(self.row()['state'], 'music-changed')
        self.assertEqual(self.change_count, 1)
        changes = [fields for command, fields in self.bridge_calls if command == 'telegram-music-change']
        self.assertTrue(all(fields['requestId'] == intent['requestId'] for fields in changes))
        self.assertEqual(self.current_music, 'cc0-track-1')
        self.controller.tick()
        self.assertEqual(sum(m == 'sendMessage' for m, _, _ in self.bot.calls), 3)

    def test_missing_removed_and_invalid_tracks_fail_closed(self):
        row = self.open()
        self.tracks = []  # The authoritative catalog can change after menu display.
        self.deliver(self.pick(row, 'exclude'), update=2)
        self.assertEqual(self.row()['state'], 'awaiting-approval')
        self.assertNotIn('musicIntent', self.row())
        self.assertEqual(self.change_count, 0)
        self.assertEqual(len(tr.load(self.store)['reviews']), 1)

    def test_invalid_missing_catalog_and_empty_catalog_are_safe(self):
        row = self.ready()
        self.catalog_override = {}
        self.deliver(self.callback(row), update=1)
        self.assertNotIn('musicMenu', self.row())
        self.assertEqual(self.row()['state'], 'awaiting-approval')
        self.catalog_override = None
        self.tracks = []
        self.deliver(self.callback(self.row()), update=2)
        self.assertNotIn('musicMenu', self.row())
        self.assertEqual(self.change_count, 0)

    def test_auth_message_edits_approved_expired_and_stale_guards(self):
        row = self.open()
        original = self.pick(row, 'exclude')
        variants = []
        for area, field, value in [('from', 'id', 7), ('message', 'message_id', 13),
                                   ('message', 'edit_date', 999), ('message', 'caption', 'edited')]:
            changed = copy.deepcopy(original)
            changed[area][field] = value
            variants.append(changed)
        for value in ({'id': 99, 'type': 'private'}, {'id': -42, 'type': 'group'}):
            changed = copy.deepcopy(original)
            changed['message']['chat'] = value
            variants.append(changed)
        changed = copy.deepcopy(original)
        changed['message']['caption_entities'] = [{'type': 'bold', 'offset': 0, 'length': 1}]
        variants.append(changed)
        for index, callback in enumerate(variants, 2):
            self.deliver(callback, update=index)
        self.assertEqual(self.change_count, 0)
        self.assertEqual(self.row()['state'], 'awaiting-approval')
        self.hash = 'e' * 64
        self.deliver(original, update=20)
        self.assertEqual(self.row()['state'], 'stale')
        self.assertEqual(self.change_count, 0)

    def test_expiry_and_approved_review_cannot_open_picker(self):
        row = self.ready()
        self.now = row['expiresAt']
        self.deliver(self.callback(row), update=1)
        self.assertEqual(self.row()['state'], 'expired')
        ledger = tr.load(self.store)
        ledger['reviews'][self.key]['state'] = 'approved'
        self.store.save(tr.RECEIPTS, ledger)
        self.deliver(self.callback(row), update=2)
        self.assertFalse(any(c[0] == 'telegram-music-list' for c in self.bridge_calls))

    def test_group_menu_remains_owned_by_opener(self):
        row = self.open()
        ledger = tr.load(self.store)
        ledger['reviews'][self.key]['chatId'] = '-42'
        self.store.save(tr.RECEIPTS, ledger)
        self.bot.chat, self.bot.approvers = '-42', {42, 7}
        callback = self.pick(row, 'exclude')
        callback['message']['chat'] = {'id': -42, 'type': 'supergroup'}
        callback['from']['id'] = 7
        self.deliver(callback, update=2)
        self.assertEqual(self.change_count, 0)

    def test_ambiguous_keyboard_and_maintenance_are_safe_and_no_resend(self):
        row = self.ready()
        self.current_music = 'cc0-track-13'
        self.bot.error = 'editMessageReplyMarkup'
        self.deliver(self.callback(row, 'x'), update=1)
        self.assertEqual(self.row()['keyboardStatus'], 'unknown')
        self.deliver(self.callback(self.row(), 'a'), update=2)
        self.assertEqual(self.row()['state'], 'awaiting-approval')
        self.bot.error = None
        self.assertEqual(self.controller.refresh_keyboard(self.item['projectId']), 'keyboard-updated')
        row = self.row()
        self.assertNotIn('musicMenu', row)
        self.assertEqual(row['keyboardStatus'], 'ready')
        self.assertEqual(sum(m == 'sendVideo' for m, _, _ in self.bot.calls), 1)
        self.assertEqual(len(self.launched), 1)
        self.assertFalse(any(c[0] == 'telegram-approve' for c in self.bridge_calls))
        self.deliver(self.callback(row, 'a'), update=3)
        self.assertEqual(self.row()['state'], 'approved')

    def test_maintenance_rejects_deleted_expired_and_altered_caption(self):
        row = self.ready()
        self.bridge_state = 'stale'
        with self.assertRaisesRegex(ValueError, 'review_stale'):
            self.controller.refresh_keyboard(self.item['projectId'])
        self.bridge_state = 'snapshot-ready'
        self.bot.tamper = {'caption': 'edited externally'}
        self.assertEqual(self.controller.refresh_keyboard(self.item['projectId']), 'keyboard-unknown')
        self.now = row['expiresAt']
        self.assertEqual(self.controller.refresh_keyboard(self.item['projectId']), 'pending_review_not_unique')
        self.assertEqual(sum(m == 'sendVideo' for m, _, _ in self.bot.calls), 1)

    def test_catalog_schema_path_urls_duplicates_and_missing_are_rejected(self):
        valid = dict(tr.identity(self.item), state='snapshot-ready', title='', reviewHash=self.hash,
                     musicId='none', tracks=self.tracks)
        self.assertEqual(tr.validate_music_catalog(valid, self.item), valid)
        invalid = [None, {}, dict(valid, tracks=None), dict(valid, musicId=None),
                   dict(valid, tracks=[self.tracks[0]] * 2)]
        for track in ({'id': '../secret', 'label': 'x'}, {'id': 'https://x', 'label': 'x'},
                      {'id': 'none', 'label': 'x'}, {'id': 'cc0-x', 'label': '\n'},
                      {'id': 'cc0-x', 'label': 'x', 'path': '/secret'}):
            invalid.append(dict(valid, tracks=[track]))
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                tr.validate_music_catalog(value, self.item)

    def test_uncommitted_intent_expires_on_restart_without_mutation(self):
        row = self.open()
        ledger = tr.load(self.store)
        row = ledger['reviews'][self.key]
        row['state'] = 'music-changing'
        row['musicIntent'] = {'musicId': 'none', 'requestId': '1' * 32}
        self.store.save(tr.RECEIPTS, ledger)
        self.now = row['expiresAt'] + 1
        self.bot.updates = []
        self.controller.tick()
        self.assertEqual(self.row()['state'], 'stale')
        self.assertEqual(self.change_count, 0)
        self.assertEqual(len(tr.load(self.store)['reviews']), 1)

    def test_bridge_validates_fixed_music_input_and_receipts_with_native_pipes(self):
        import subprocess
        import sys
        import review_preparation as review
        actual = subprocess.Popen
        receipt = dict(tr.identity(self.item), state='snapshot-ready', title='', reviewHash=self.hash,
                       tracks=self.tracks, musicId='none')
        fields = {'reviewHash': self.hash}
        for command, exclusion in (('telegram-music-list', None),
                                   ('telegram-music-change', None),
                                   ('telegram-music-change', 'cc0-current')):
            if command.endswith('change'):
                fields = dict(fields, musicId='none', requestId='1' * 32, expiresAt=2000)
                if exclusion:
                    fields['excludeMusicId'] = exclusion
                receipt = dict(tr.identity(self.item), state='music-changed', title='',
                               reviewHash=self.hash, replacement=self.replacement)
            expected = dict(tr.identity(self.item), **fields)

            def spawn(argv, **kwargs):
                self.assertEqual(argv, ['/usr/bin/php', review.HELPER, command])
                self.assertEqual((kwargs['user'], kwargs['group']), (123, 456))
                self.assertNotIn('shell', kwargs)
                script = ('import sys,json; value=json.load(sys.stdin); assert value == ' + repr(expected) +
                          '; print(' + repr(json.dumps(receipt)) + ')')
                return actual([sys.executable, '-c', script], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

            with patch('review_preparation.subprocess.Popen', side_effect=spawn):
                self.assertEqual(review.Bridge(123, 456)(command, self.item, **fields), receipt)
        invalid = [{}, dict(fields, musicId=None), dict(fields, musicId='../secret'),
                   dict(fields, musicId='https://x'), dict(fields, requestId='bad'),
                   dict(fields, expiresAt=True), dict(fields, expiresAt=0),
                   dict(fields, reviewHash='bad'), dict(fields, unexpected=1),
                   dict(fields, excludeMusicId=None), dict(fields, excludeMusicId='none'),
                   dict(fields, excludeMusicId='../audio'), dict(fields, excludeMusicId='UPPER'),
                   dict(fields, excludeMusicId='cc0-' + 'a' * 97),
                   dict(fields, musicId='cc0-current', excludeMusicId='cc0-current')]
        with patch('review_preparation.subprocess.Popen') as spawn:
            for value in invalid:
                with self.subTest(value=value), self.assertRaises(ValueError):
                    review.Bridge(123, 456)('telegram-music-change', self.item, **value)
            spawn.assert_not_called()

    def test_change_receipt_requires_same_identity_new_ready_preparation(self):
        value = dict(tr.identity(self.item), state='music-changed', title='', reviewHash=self.hash,
                     replacement=self.replacement)
        self.assertEqual(tr.validate_music_change(value, self.item), value)
        for replacement in (None, {}, self.item, dict(self.replacement, state='failed'),
                            dict(self.replacement, projectId='9' * 32),
                            dict(self.replacement, id='9' * 32)):
            with self.subTest(replacement=replacement), self.assertRaises((ValueError, TypeError)):
                tr.validate_music_change(dict(value, replacement=replacement), self.item)


if __name__ == '__main__':
    unittest.main()
